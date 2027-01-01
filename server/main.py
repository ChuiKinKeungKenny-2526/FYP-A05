import ipaddress
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings
from app.demo import DEFAULT_DEMO_SCENARIO_ID, SCENARIO_ID_PATTERN, resolve_demo_scenario
from app.firestore import ContentionError, FirestoreRepository, LockFullError
from app.lock_policy import LockConflictError
from app.models import (
    CommitRequest,
    CrowdReportRequest,
    DemoReportRequest,
    RecommendRequest,
    ReleaseRequest,
    SyncOutboxRequest,
    TripReportRequest,
)
from app.osrm_client import OsrmClient
from app.poi import PoiCatalog, PoiCatalogUnavailable
from app.recommend import RecommendationService
from app.scoring_config import (
    InMemoryScoringConfigBackend,
    RepositoryScoringConfigBackend,
    ScoringConfigRollbackRequest,
    ScoringConfigStore,
    ScoringConfigUpdateRequest,
    ScoringConfigValidationError,
    ScoringConfigVersionNotFoundError,
    ScoringContext,
    serialized_overlay_delta_bounds,
    serialized_param_bounds,
)
from app.snapshots import GcsSnapshotSource, SnapshotSource, SnapshotUnavailable
from app.tuning_advisor import TuningAdvisor
from app.tuning_scorecard import (
    DEFAULT_LOOKBACK_DAYS,
    MAX_LOOKBACK_DAYS,
    MIN_LOOKBACK_DAYS,
    ScorecardService,
)
from app.utility_lookup import UtilityLookupService
from app.voice_intent_schema import VoiceIntentRequest, VoiceIntentResponse
from app.voice_intent_service import VoiceIntentService, VoiceIntentValidationError

_ADMIN_DASHBOARD_HTML_PATH = (
    Path(__file__).resolve().parent / "app" / "static" / "admin_scoring_dashboard.html"
)
_ADMIN_DASHBOARD_SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class AdvisorProposeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lookback_days: int = Field(
        default=DEFAULT_LOOKBACK_DAYS, ge=MIN_LOOKBACK_DAYS, le=MAX_LOOKBACK_DAYS
    )
    dry_run: Literal["good", "bad"] | None = None


class CanaryEvaluateAndGuardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lookback_days: int = Field(
        default=DEFAULT_LOOKBACK_DAYS, ge=MIN_LOOKBACK_DAYS, le=MAX_LOOKBACK_DAYS
    )
    dry_run: Literal["good", "bad"] | None = None
    auto_rollback: bool = False
    updated_by: str = Field(default="canary_guardrail", min_length=1, max_length=128)


def create_app(
    settings: Settings | None = None,
    *,
    repository: Any | None = None,
    snapshots: SnapshotSource | None = None,
    poi_catalog: PoiCatalog | None = None,
    utility_lookup: UtilityLookupService | None = None,
    voice_intent_service: VoiceIntentService | None = None,
    osrm_client: OsrmClient | None = None,
    scoring_config_store: ScoringConfigStore | None = None,
    scorecard_service: ScorecardService | None = None,
    tuning_advisor: TuningAdvisor | None = None,
) -> FastAPI:
    config = settings if settings is not None else Settings()
    catalog = (
        poi_catalog
        if poi_catalog is not None
        else PoiCatalog(config.poi_catalog_path)
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        firestore_repository = (
            repository if repository is not None else FirestoreRepository(config)
        )
        snapshot_source = snapshots
        if snapshot_source is None:
            snapshot_source = GcsSnapshotSource(
                config.gcs_state_bucket,
                config.snapshot_memory_cache_ttl_seconds,
                settings=config,
            )
        shared_osrm = osrm_client if osrm_client is not None else OsrmClient(config)
        app.state.osrm_client = shared_osrm
        app.state.repository = firestore_repository
        app.state.snapshots = snapshot_source
        if scoring_config_store is not None:
            resolved_scoring_store = scoring_config_store
        elif hasattr(firestore_repository, "get_scoring_config") and hasattr(
            firestore_repository, "set_scoring_config"
        ):
            resolved_scoring_store = ScoringConfigStore(
                config,
                backend=RepositoryScoringConfigBackend(firestore_repository),
            )
        else:
            resolved_scoring_store = ScoringConfigStore(
                config,
                backend=InMemoryScoringConfigBackend(),
            )
        app.state.scoring_config = resolved_scoring_store
        app.state.scorecard = (
            scorecard_service if scorecard_service is not None else ScorecardService(config)
        )
        app.state.tuning_advisor = (
            tuning_advisor if tuning_advisor is not None else TuningAdvisor(config)
        )
        app.state.recommendations = RecommendationService(
            config,
            catalog,
            snapshot_source,
            firestore_repository,
            osrm_client=shared_osrm,
            scoring_config_store=resolved_scoring_store,
        )
        lookup_service = (
            utility_lookup
            if utility_lookup is not None
            else UtilityLookupService(config, osrm_client=shared_osrm)
        )
        app.state.utility_lookup = lookup_service
        app.state.voice_intent = (
            voice_intent_service
            if voice_intent_service is not None
            else VoiceIntentService(config, lookup_service)
        )
        yield
        close = getattr(firestore_repository, "close", None)
        if close is not None:
            await close()

    app = FastAPI(title="Hong Kong Parking API", version="2.11.0", lifespan=lifespan, redirect_slashes=False)

    @app.exception_handler(ContentionError)
    async def contention(_request: Request, _error: ContentionError):
        return JSONResponse(status_code=503, content={"status": "CONTENTION"}, headers={"Retry-After": "1"})
    app.state.settings = config

    @app.middleware("http")
    async def authenticate_client(request: Request, call_next):
        # /health only — Cloud Run GFE intercepts paths ending in "z" (e.g. /healthz).
        # /admin/scoring-dashboard serves a static HTML shell with zero secrets or config.
        normalized_path = request.url.path.rstrip("/")
        if normalized_path in ("/health", "/admin/scoring-dashboard") and request.method in (
            "GET",
            "HEAD",
        ):
            return await call_next(request)
        if normalized_path == "/v1/admin" or normalized_path.startswith("/v1/admin/"):
            if not config.admin_api_key:
                return JSONResponse(
                    status_code=503,
                    content={"detail": "Admin API key not configured"},
                )
            supplied_admin = request.headers.get("X-Admin-API-Key", "")
            if not secrets.compare_digest(supplied_admin, config.admin_api_key):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Invalid admin API key"},
                )
            return await call_next(request)
        if not config.internal_api_key:
            return JSONResponse(
                status_code=503,
                content={"detail": "INTERNAL_API_KEY is not configured"},
            )
        supplied = request.headers.get("X-Internal-API-Key", "")
        if not secrets.compare_digest(supplied, config.internal_api_key):
            return JSONResponse(status_code=401, content={"detail": "Invalid API key"})
        return await call_next(request)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.api_route("/admin/scoring-dashboard", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def admin_scoring_dashboard():
        try:
            html = _ADMIN_DASHBOARD_HTML_PATH.read_text(encoding="utf-8")
        except OSError as error:
            raise HTTPException(
                status_code=503, detail="Admin scoring dashboard asset unavailable"
            ) from error
        return HTMLResponse(
            content=html,
            status_code=200,
            headers=_ADMIN_DASHBOARD_SECURITY_HEADERS,
        )

    def conflict(error: LockConflictError) -> JSONResponse:
        return JSONResponse(
            status_code=error.http_status,
            content={"status": error.code, "detail": str(error)},
        )

    @app.post("/v1/recommend-and-route")
    async def recommend(body: RecommendRequest, request: Request):
        try:
            return await request.app.state.recommendations.recommend(body)
        except LockConflictError as error:
            return conflict(error)
        except SnapshotUnavailable as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        except PoiCatalogUnavailable as error:
            raise HTTPException(status_code=503, detail=str(error)) from error

    @app.post("/v1/session/commit")
    async def commit(body: CommitRequest, request: Request):
        try:
            # Firestore transactions cannot read the GCS snapshot itself.
            vacancies = await request.app.state.recommendations.current_vacancies(
                body.target_carpark_id
            )
            lock = await request.app.state.repository.commit_lock(
                body.session_id,
                body.target_carpark_id,
                vacancies,
                destination_epoch=body.destination_epoch,
                idempotency_key=body.idempotency_key,
            )
        except LockConflictError as error:
            return conflict(error)
        except LockFullError:
            return JSONResponse(
                status_code=409,
                content={
                    "status": "LOCK_FULL",
                    "spoken_cue": "呢個停車場啱啱滿咗，有冇第二個？",
                },
            )
        except SnapshotUnavailable as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        response: dict[str, Any] = {"status": "COMMITTED", "session_id": body.session_id}
        if body.destination_epoch is not None and isinstance(lock, dict):
            response.update(
                contract_version=2,
                lock_id=lock["lock_id"],
                lock_revision=lock["lock_revision"],
                destination_epoch=lock["destination_epoch"],
                replayed=lock["replayed"],
            )
        return response

    @app.post("/v1/session/release")
    async def release(body: ReleaseRequest, request: Request):
        try:
            result = await request.app.state.repository.release_lock(
                body.session_id,
                body.target_carpark_id,
                reason=body.reason.value,
                lock_revision=body.lock_revision,
                new_destination_epoch=body.new_destination_epoch,
            )
        except LockConflictError as error:
            return conflict(error)
        response: dict[str, Any] = {
            "status": body.reason.value,
            "session_id": body.session_id,
            "ratable": False,
        }
        if isinstance(result, dict):
            response.update(result)
            response["ratable"] = False
        return response

    @app.post("/v1/sync/outbox")
    async def sync_outbox(body: SyncOutboxRequest, request: Request):
        if body.event_type != "DRIVER_CONFIRMED":
            raise HTTPException(status_code=422, detail="event_type must be DRIVER_CONFIRMED")
        try:
            await request.app.state.repository.confirm_parked(
                body.session_id,
                body.timestamp,
                lock_revision=body.lock_revision,
                contract_version=body.contract_version,
                destination_epoch=body.destination_epoch,
            )
        except LockConflictError as error:
            return conflict(error)
        return {
            "status": "PARKED_CONFIRMED",
            "session_id": body.session_id,
            "ratable": True,
        }

    @app.post("/v1/feedback/crowd-report")
    async def crowd_report(body: CrowdReportRequest, request: Request):
        try:
            client_ip = client_ip_from_request(request)
            extra: dict[str, Any] = {}
            if body.config_version is not None:
                extra["config_version"] = body.config_version
            if body.experiment_arm is not None:
                extra["experiment_arm"] = body.experiment_arm
            result = await request.app.state.repository.add_crowd_report(
                session_id=body.session_id,
                carpark_id=body.carpark_id,
                report_type=body.report_type,
                client_ip=client_ip,
                client_timestamp=body.client_timestamp,
                **extra,
            )
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        return result

    @app.post("/v1/feedback/trip-report")
    async def trip_report(body: TripReportRequest, request: Request):
        try:
            extra: dict[str, Any] = {}
            if body.config_version is not None:
                extra["config_version"] = body.config_version
            if body.experiment_arm is not None:
                extra["experiment_arm"] = body.experiment_arm
            await request.app.state.repository.submit_trip_report(
                body.session_id,
                body.trip_timestamp,
                body.feedback.model_dump(),
                **extra,
            )
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except PermissionError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return {"status": "ACCEPTED", "session_id": body.session_id}

    @app.get("/v1/scoring/config")
    async def get_scoring_config(
        request: Request,
        session_id: str | None = Query(default=None, min_length=1, max_length=128),
        district: str | None = Query(default=None, min_length=1, max_length=64),
        grid_id: str | None = Query(default=None, min_length=1, max_length=128),
        weather_tag: str | None = Query(default=None, min_length=1, max_length=64),
        perk_mode: str | None = Query(default=None, min_length=1, max_length=64),
    ):
        context = ScoringContext(
            district=district,
            grid_id=grid_id,
            weather_tag=weather_tag,
            perk_mode=perk_mode,
        )
        effective = await request.app.state.scoring_config.resolve_effective_config(
            session_id,
            context=context,
        )
        return {
            "config_version": effective.config_version,
            "experiment_arm": effective.experiment_arm,
            "weights": effective.weights.model_dump(),
            "applied_overlays": effective.applied_overlays,
            "bounds": serialized_param_bounds(),
        }

    @app.get("/v1/admin/scoring/config")
    async def get_admin_scoring_config(request: Request):
        doc = await request.app.state.scoring_config.get_config(force_refresh=True)
        payload = doc.model_dump(mode="json")
        payload["bounds"] = serialized_param_bounds()
        payload["overlay_bounds"] = serialized_overlay_delta_bounds()
        return payload

    @app.put("/v1/admin/scoring/config")
    async def update_scoring_config(
        body: ScoringConfigUpdateRequest,
        request: Request,
    ):
        try:
            updated = await request.app.state.scoring_config.update_config(body)
        except ScoringConfigValidationError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return updated.model_dump(mode="json")

    @app.post("/v1/admin/scoring/rollback")
    async def rollback_scoring_config(
        request: Request,
        body: ScoringConfigRollbackRequest | None = None,
    ):
        rollback_req = body if body is not None else ScoringConfigRollbackRequest()
        try:
            restored = await request.app.state.scoring_config.rollback(rollback_req)
        except ScoringConfigVersionNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ScoringConfigValidationError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        return restored.model_dump(mode="json")

    @app.get("/v1/admin/scoring/scorecard")
    async def get_scoring_scorecard(
        request: Request,
        lookback_days: int = Query(
            default=DEFAULT_LOOKBACK_DAYS, ge=MIN_LOOKBACK_DAYS, le=MAX_LOOKBACK_DAYS
        ),
        dry_run: Literal["good", "bad"] | None = Query(default=None),
    ):
        config_doc = await request.app.state.scoring_config.get_config()
        evaluation = await request.app.state.scorecard.get_scorecard(
            config_doc=config_doc,
            lookback_days=lookback_days,
            dry_run=dry_run,
        )
        return evaluation.model_dump(mode="json")

    @app.post("/v1/admin/scoring/advisor/propose")
    async def propose_scoring_tuning(
        request: Request,
        body: AdvisorProposeRequest | None = None,
    ):
        req = body if body is not None else AdvisorProposeRequest()
        config_doc = await request.app.state.scoring_config.get_config()
        evaluation = await request.app.state.scorecard.get_scorecard(
            config_doc=config_doc,
            lookback_days=req.lookback_days,
            dry_run=req.dry_run,
        )
        report = await request.app.state.tuning_advisor.propose(
            config_doc=config_doc,
            evaluation=evaluation,
        )
        return report.model_dump(mode="json")

    @app.post("/v1/admin/scoring/canary/evaluate-and-guard")
    async def evaluate_and_guard_canary(
        request: Request,
        body: CanaryEvaluateAndGuardRequest | None = None,
    ):
        req = body if body is not None else CanaryEvaluateAndGuardRequest()
        config_doc = await request.app.state.scoring_config.get_config(force_refresh=True)
        evaluation = await request.app.state.scorecard.get_scorecard(
            config_doc=config_doc,
            lookback_days=req.lookback_days,
            dry_run=req.dry_run,
        )
        rollback_executed = False
        post_action_config = config_doc

        if evaluation.verdict == "FAIL_AUTO_ROLLBACK" and req.auto_rollback:
            codes = ",".join(v.code for v in evaluation.triggered_guardrails) or "GUARDRAIL_TRIGGERED"
            reason = f"auto_rollback_canary:{codes}"[:300]
            post_action_config = await request.app.state.scoring_config.rollback(
                ScoringConfigRollbackRequest(
                    disable_canary_only=True,
                    updated_by=req.updated_by,
                    change_reason=reason,
                )
            )
            rollback_executed = True

        return {
            "evaluation": evaluation.model_dump(mode="json"),
            "auto_rollback_requested": req.auto_rollback,
            "rollback_executed": rollback_executed,
            "scoring_config": post_action_config.model_dump(mode="json"),
        }

    @app.get("/v1/demo/scenarios")
    async def demo_scenarios(
        request: Request,
        scenario_id: str = Query(
            default=DEFAULT_DEMO_SCENARIO_ID,
            min_length=1,
            max_length=64,
            pattern=SCENARIO_ID_PATTERN,
        ),
    ):
        try:
            doc = await request.app.state.repository.get_demo_scenario(scenario_id)
            return resolve_demo_scenario(scenario_id, doc)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.post("/v1/demo/reports", status_code=201)
    async def demo_reports(body: DemoReportRequest, request: Request):
        try:
            return await request.app.state.repository.create_demo_report(
                body.model_dump()
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.post("/v1/voice/intent", response_model=VoiceIntentResponse)
    async def voice_intent(body: VoiceIntentRequest, request: Request):
        try:
            return await request.app.state.voice_intent.handle(body)
        except VoiceIntentValidationError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    return app


def client_ip_from_request(request: Request) -> str:
    forwarded_for = request.headers.get("X-Load-Balancer-Client-IP")
    if not forwarded_for:
        raise ValueError("Missing load-balancer client IP header")
    last_address = forwarded_for.split(",")[-1].strip()
    try:
        return str(ipaddress.ip_address(last_address))
    except ValueError as error:
        raise ValueError("Invalid load-balancer client IP header") from error


app = create_app()
