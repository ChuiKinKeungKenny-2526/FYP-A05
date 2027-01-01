"""Unit and API tests for BigQuery 3-layer scorecard, TuningAdvisor, and Canary guardrail."""

from __future__ import annotations

import asyncio
import json
import urllib.error
from typing import Any

import pytest
import sqlglot
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.scoring_config import (
    InMemoryScoringConfigBackend,
    OVERLAY_DELTA_BOUNDS,
    PARAM_BOUNDS,
    ScoringConfigDocument,
    ScoringConfigStore,
    ScoringConfigUpdateRequest,
    ScoringWeights,
)
from app.tuning_advisor import (
    TuningAdvisor,
    TuningProposalReport,
    VertexTuningAdvisorClient,
    sanitize_proposal_payload,
)
from app.tuning_scorecard import (
    ArmMetrics,
    GuardrailThresholds,
    ScorecardService,
    evaluate_canary,
    generate_dry_run_scorecard,
    scorecard_sql,
)
from main import create_app


class _FakeHttpResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeHttpResponse":
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False


class _FakeClock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class _DummyRepo:
    async def close(self) -> None:
        return None


class _DummySnapshots:
    async def load_regions(self) -> list[Any]:
        return []


class _FakeScorecardClient:
    def __init__(self, rows: list[dict[str, Any]] | None = None, *, error: Exception | None = None) -> None:
        self.rows = rows if rows is not None else []
        self.error = error
        self.queries: list[str] = []

    def query_scorecard(self, sql: str) -> list[dict[str, Any]]:
        self.queries.append(sql)
        if self.error is not None:
            raise self.error
        return self.rows


class _FakeAdvisorClient:
    def __init__(self, response: dict[str, Any] | None = None, *, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def generate_proposal(self, prompt_payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(prompt_payload)
        if self.error is not None:
            raise self.error
        return self.response if self.response is not None else {}


def _arm(
    *,
    arm: str,
    version: str,
    sample_size: int = 100,
    bad_rate: float = 0.10,
    ok_rate: float = 0.30,
    good_rate: float = 0.60,
    perk_invalid_rate: float = 0.05,
    crowd_full_rate: float = 0.10,
    rank1_acceptance_rate: float = 0.70,
    mid_trip_reroute_rate: float = 0.15,
    post_hoc_vacancy_hit_rate: float = 0.80,
) -> ArmMetrics:
    return ArmMetrics(
        config_version=version,
        experiment_arm=arm,  # type: ignore[arg-type]
        sample_size=sample_size,
        bad_rate=bad_rate,
        ok_rate=ok_rate,
        good_rate=good_rate,
        perk_invalid_rate=perk_invalid_rate,
        crowd_full_rate=crowd_full_rate,
        rank1_acceptance_rate=rank1_acceptance_rate,
        mid_trip_reroute_rate=mid_trip_reroute_rate,
        post_hoc_vacancy_hit_rate=post_hoc_vacancy_hit_rate,
    )


def _build_test_client(
    *,
    store: ScoringConfigStore | None = None,
    scorecard_service: ScorecardService | None = None,
    tuning_advisor: TuningAdvisor | None = None,
    internal_api_key: str = "test-internal-key",
    admin_api_key: str = "test-admin-key",
) -> tuple[TestClient, ScoringConfigStore, dict[str, str]]:
    cfg = Settings(
        internal_api_key=internal_api_key,
        admin_api_key=admin_api_key,
        gcs_state_bucket="unused-bucket",
        voice_cloud_enabled=False,
    )
    resolved_store = store or ScoringConfigStore(cfg, backend=InMemoryScoringConfigBackend())
    app = create_app(
        cfg,
        repository=_DummyRepo(),
        snapshots=_DummySnapshots(),  # type: ignore[arg-type]
        scoring_config_store=resolved_store,
        scorecard_service=scorecard_service,
        tuning_advisor=tuning_advisor,
    )
    headers = {"X-Admin-API-Key": admin_api_key}
    return TestClient(app), resolved_store, headers


# --------------------------------------------------------------------------- SQL & Guardrails


def test_scorecard_sql_parses_as_bigquery_and_joins_post_hoc_window() -> None:
    sql = scorecard_sql("my-gcp-project", "hkparking_history", lookback_days=14)
    parsed = sqlglot.parse_one(sql, read="bigquery")
    assert parsed is not None
    assert "report_tags_history" in sql
    assert "grid_occupancy_history" in sql
    assert "INTERVAL 10 MINUTE" in sql
    assert "INTERVAL 15 MINUTE" in sql
    assert "INTERVAL 14 DAY" in sql
    assert "vacancy_status = 'COUNT'" in sql
    assert "vacant_count > 0" in sql
    assert "config_version" in sql
    assert "experiment_arm" in sql


@pytest.mark.parametrize(
    ("project", "dataset", "days"),
    [
        ("", "hkparking_history", 14),
        ("bad project; DROP TABLE x", "hkparking_history", 14),
        ("valid-proj", "bad-dataset", 14),
        ("valid-proj", "hkparking_history", 0),
        ("valid-proj", "hkparking_history", 91),
    ],
)
def test_scorecard_sql_rejects_invalid_inputs(project: str, dataset: str, days: int) -> None:
    with pytest.raises(ValueError):
        scorecard_sql(project, dataset, lookback_days=days)


def test_evaluate_canary_hold_when_missing_arm_or_low_sample() -> None:
    active = _arm(arm="active", version="v1", sample_size=100)
    missing = evaluate_canary(active_metrics=active, canary_metrics=None)
    assert missing.verdict == "HOLD_INSUFFICIENT_DATA"
    assert missing.deltas is None
    assert missing.triggered_guardrails == []

    small_canary = _arm(arm="canary", version="v2-canary", sample_size=29, bad_rate=0.90)
    low_sample = evaluate_canary(
        active_metrics=active,
        canary_metrics=small_canary,
        thresholds=GuardrailThresholds(min_sample_size=30),
    )
    assert low_sample.verdict == "HOLD_INSUFFICIENT_DATA"
    assert low_sample.deltas is not None
    assert low_sample.triggered_guardrails == []


def test_evaluate_canary_exact_boundary_passes_and_just_over_fails() -> None:
    active = _arm(
        arm="active",
        version="v1",
        bad_rate=0.13,
        post_hoc_vacancy_hit_rate=0.80,
        mid_trip_reroute_rate=0.15,
        crowd_full_rate=0.10,
        rank1_acceptance_rate=0.70,
    )

    # Exact thresholds: +0.05 bad_rate, -0.05 post_hoc_vacancy_hit_rate, +0.08 mid_trip_reroute_rate.
    boundary_pass = _arm(
        arm="canary",
        version="v2-canary",
        bad_rate=0.18,
        post_hoc_vacancy_hit_rate=0.75,
        mid_trip_reroute_rate=0.23,
        crowd_full_rate=0.18,
        rank1_acceptance_rate=0.60,
    )
    res_pass = evaluate_canary(active_metrics=active, canary_metrics=boundary_pass)
    assert res_pass.verdict == "PASS"
    assert res_pass.triggered_guardrails == []

    # Just over bad_rate limit.
    bad_fail = evaluate_canary(
        active_metrics=active,
        canary_metrics=_arm(arm="canary", version="v2-canary", bad_rate=0.181),
    )
    assert bad_fail.verdict == "FAIL_AUTO_ROLLBACK"
    assert [v.code for v in bad_fail.triggered_guardrails] == ["BAD_RATE_REGRESSION"]

    # Just over post_hoc_vacancy_hit_rate drop limit.
    vac_fail = evaluate_canary(
        active_metrics=active,
        canary_metrics=_arm(arm="canary", version="v2-canary", post_hoc_vacancy_hit_rate=0.749),
    )
    assert vac_fail.verdict == "FAIL_AUTO_ROLLBACK"
    assert [v.code for v in vac_fail.triggered_guardrails] == ["POST_HOC_VACANCY_HIT_DROP"]

    # Just over mid_trip_reroute_rate spike limit.
    reroute_fail = evaluate_canary(
        active_metrics=active,
        canary_metrics=_arm(arm="canary", version="v2-canary", mid_trip_reroute_rate=0.231),
    )
    assert reroute_fail.verdict == "FAIL_AUTO_ROLLBACK"
    assert [v.code for v in reroute_fail.triggered_guardrails] == ["MID_TRIP_REROUTE_SPIKE"]


def test_generate_dry_run_scorecard_good_and_bad() -> None:
    good = generate_dry_run_scorecard("good", "v2", "v3-canary", lookback_days=7)
    assert good.verdict == "PASS"
    assert good.is_dry_run is True
    assert good.dry_run_scenario == "good"
    assert good.data_source == "dry_run"
    assert good.lookback_days == 7
    assert good.triggered_guardrails == []
    assert good.active_metrics is not None and good.active_metrics.config_version == "v2"
    assert good.canary_metrics is not None and good.canary_metrics.config_version == "v3-canary"

    bad = generate_dry_run_scorecard("bad", "v2", "v3-canary", lookback_days=14)
    assert bad.verdict == "FAIL_AUTO_ROLLBACK"
    assert bad.is_dry_run is True
    assert bad.dry_run_scenario == "bad"
    codes = {v.code for v in bad.triggered_guardrails}
    assert "BAD_RATE_REGRESSION" in codes
    assert "POST_HOC_VACANCY_HIT_DROP" in codes
    assert "MID_TRIP_REROUTE_SPIKE" in codes


def test_scorecard_service_handles_bigquery_rows_and_errors_gracefully() -> None:
    cfg = Settings(project_id="demo-proj")
    doc = ScoringConfigDocument(active_version="v1", canary_version="v2-canary")

    fake_bq = _FakeScorecardClient(
        rows=[
            {
                "config_version": "v1",
                "experiment_arm": "active",
                "sample_size": 80,
                "bad_rate": 0.12,
                "ok_rate": 0.28,
                "good_rate": 0.60,
                "perk_invalid_rate": 0.05,
                "crowd_full_rate": 0.10,
                "rank1_acceptance_rate": 0.72,
                "mid_trip_reroute_rate": 0.14,
                "post_hoc_vacancy_hit_rate": 0.81,
                "top_issue_tags": [{"tag": "EXIT_QUEUE_SLOW", "tag_count": 10}],
            },
            {
                "config_version": "v2-canary",
                "experiment_arm": "canary",
                "sample_size": 60,
                "bad_rate": 0.10,
                "ok_rate": 0.25,
                "good_rate": 0.65,
                "perk_invalid_rate": 0.04,
                "crowd_full_rate": 0.08,
                "rank1_acceptance_rate": 0.75,
                "mid_trip_reroute_rate": 0.12,
                "post_hoc_vacancy_hit_rate": 0.84,
                "top_issue_tags": [],
            },
        ]
    )
    svc = ScorecardService(cfg, query_client=fake_bq)
    result = asyncio.run(svc.get_scorecard(config_doc=doc, lookback_days=14))
    assert result.verdict == "PASS"
    assert result.data_source == "bigquery"
    assert len(fake_bq.queries) == 1

    # Query failure must degrade to HOLD_INSUFFICIENT_DATA without raising.
    failing_svc = ScorecardService(cfg, query_client=_FakeScorecardClient(error=RuntimeError("BQ offline")))
    degraded = asyncio.run(failing_svc.get_scorecard(config_doc=doc))
    assert degraded.verdict == "HOLD_INSUFFICIENT_DATA"
    assert degraded.data_source == "unavailable"


# --------------------------------------------------------------------------- Tuning Advisor


def test_tuning_advisor_vertex_ai_normal_response_and_strict_no_mutation() -> None:
    cfg = Settings(project_id="demo-proj", voice_cloud_enabled=True, voice_cloud_provider="vertex_ai")
    store = ScoringConfigStore(cfg, backend=InMemoryScoringConfigBackend())
    doc_before = asyncio.run(store.get_config())
    evaluation = generate_dry_run_scorecard("bad", "v1", "v2-canary")

    fake_client = _FakeAdvisorClient(
        response={
            "summary_zh_hk": "實驗組空位命中率跌得太勁，建議加返啲空位權重同縮短過時門檻。",
            "proposed_weight_deltas": {"w_vac": 5.0, "stale_tier1_minutes": -2.0},
            "proposed_overlays": [
                {
                    "rule_id": "evening_peak_guard",
                    "description": "傍晚繁忙時間加強空位權重",
                    "time_window": "17:30-20:00",
                    "deltas": {"w_vac": 5.0},
                }
            ],
            "expected_impact": "Expected to recover post-hoc vacancy hit rate by 4-6%.",
            "risk_level": "MEDIUM",
        }
    )
    advisor = TuningAdvisor(cfg, client=fake_client)
    report = asyncio.run(advisor.propose(config_doc=doc_before, evaluation=evaluation))

    assert report.source == "vertex_ai"
    assert report.bounds_validated is True
    assert report.auto_applied is False
    assert report.bounds_adjustments == []
    assert report.proposed_weight_deltas == {"w_vac": 5.0, "stale_tier1_minutes": -2.0}
    assert len(report.proposed_overlays) == 1
    assert len(fake_client.calls) == 1

    # Online scoring config must remain completely untouched.
    doc_after = asyncio.run(store.get_config(force_refresh=True))
    assert doc_after.active_version == doc_before.active_version
    assert doc_after.active_weights == doc_before.active_weights
    assert doc_after.overlays == doc_before.overlays
    assert doc_after.canary_version == doc_before.canary_version
    assert doc_after.canary_weights == doc_before.canary_weights
    assert doc_after.canary_rollout_pct == doc_before.canary_rollout_pct
    assert doc_after.history == doc_before.history


def test_tuning_advisor_clamps_and_filters_out_of_bounds_ai_suggestions() -> None:
    cfg = Settings(project_id="demo-proj", voice_cloud_enabled=True, voice_cloud_provider="vertex_ai")
    active_weights = ScoringWeights(w_vac=90.0, stale_tier1_minutes=20.0, stale_tier2_minutes=25.0)
    doc = ScoringConfigDocument(active_version="v3", active_weights=active_weights, canary_version="v4-canary")
    evaluation = generate_dry_run_scorecard("bad", "v3", "v4-canary")

    fake_client = _FakeAdvisorClient(
        response={
            "summary_zh_hk": "進取調整測試",
            "proposed_weight_deltas": {
                "w_vac": 50.0,  # exceeds both OVERLAY_DELTA_BOUNDS (+30) and PARAM_BOUNDS (max 100 from 90 -> +10)
                "stale_tier1_minutes": 10.0,  # 20+10=30 > stale_tier2_minutes (25) -> invariant enforced
                "unknown_param": 99.0,  # dropped
                "w_dist": float("nan"),  # dropped
                "perk_bonus_points": True,  # bool dropped
            },
            "proposed_overlays": [
                {
                    "rule_id": "over_delta_rule",
                    "district": "Mong Kok",
                    "deltas": {
                        "w_dist": 999.0,  # clamped to +30.0
                        "bogus_key": 10.0,  # dropped
                    },
                },
                {
                    "rule_id": "no_matcher_rule",
                    "deltas": {"w_vac": 5.0},  # dropped (no matcher)
                },
                {
                    "rule_id": "bad_time_rule",
                    "time_window": "99:99-00:00",  # dropped (invalid matcher)
                    "deltas": {"w_vac": 5.0},
                },
            ],
            "expected_impact": "Stress test bounds clamping.",
            "risk_level": "EXTREME",  # normalized to MEDIUM
        }
    )

    advisor = TuningAdvisor(cfg, client=fake_client)
    report = asyncio.run(advisor.propose(config_doc=doc, evaluation=evaluation))

    assert report.source == "vertex_ai"
    assert report.bounds_validated is True
    assert report.auto_applied is False
    assert report.risk_level == "MEDIUM"
    assert report.proposed_weight_deltas["w_vac"] == 10.0  # 90 + 10 = 100 (PARAM_BOUNDS ceiling)
    assert "unknown_param" not in report.proposed_weight_deltas
    assert "w_dist" not in report.proposed_weight_deltas
    assert "perk_bonus_points" not in report.proposed_weight_deltas
    # Verify tier2 >= tier1 invariant holds after applying deltas.
    final_t1 = active_weights.stale_tier1_minutes + report.proposed_weight_deltas.get("stale_tier1_minutes", 0.0)
    final_t2 = active_weights.stale_tier2_minutes + report.proposed_weight_deltas.get("stale_tier2_minutes", 0.0)
    assert final_t2 >= final_t1
    assert len(report.proposed_overlays) == 1
    assert report.proposed_overlays[0].rule_id == "over_delta_rule"
    assert report.proposed_overlays[0].deltas == {"w_dist": OVERLAY_DELTA_BOUNDS["w_dist"][1]}
    assert len(report.bounds_adjustments) >= 5
    # Verify active_weights max bound respected.
    assert active_weights.w_vac + report.proposed_weight_deltas["w_vac"] <= PARAM_BOUNDS["w_vac"][1]


def test_tuning_advisor_falls_back_on_error_and_disabled() -> None:
    cfg = Settings(project_id="demo-proj", voice_cloud_enabled=False, voice_cloud_provider="vertex_ai")
    doc = ScoringConfigDocument(active_version="v1", canary_version="v2-canary")
    evaluation = generate_dry_run_scorecard("bad", "v1", "v2-canary")

    # Disabled -> never invokes client.
    disabled_client = _FakeAdvisorClient(response={"summary_zh_hk": "should not be used"})
    advisor_disabled = TuningAdvisor(cfg, client=disabled_client, vertex_enabled=False)
    res_disabled = asyncio.run(advisor_disabled.propose(config_doc=doc, evaluation=evaluation))
    assert res_disabled.source == "heuristic_fallback"
    assert res_disabled.fallback_reason == "vertex_ai_disabled"
    assert res_disabled.auto_applied is False
    assert disabled_client.calls == []
    assert res_disabled.proposed_weight_deltas  # heuristic produces corrective deltas on FAIL

    # Runtime exception -> safe heuristic fallback.
    failing_client = _FakeAdvisorClient(error=RuntimeError("Vertex AI 503"))
    advisor_failing = TuningAdvisor(cfg, client=failing_client, vertex_enabled=True)
    res_failing = asyncio.run(advisor_failing.propose(config_doc=doc, evaluation=evaluation))
    assert res_failing.source == "heuristic_fallback"
    assert "RuntimeError" in (res_failing.fallback_reason or "")
    assert res_failing.auto_applied is False
    assert res_failing.bounds_validated is True
    assert res_failing.risk_level == "HIGH"


def test_tuning_proposal_report_forbids_auto_applied_true() -> None:
    with pytest.raises(ValidationError):
        TuningProposalReport(
            proposal_id="prop-1",
            source="heuristic_fallback",
            summary_zh_hk="測試",
            expected_impact="none",
            risk_level="LOW",
            auto_applied=True,  # type: ignore[arg-type]
            based_on_verdict="PASS",
            active_version="v1",
        )


def test_vertex_advisor_client_metadata_token_cache_and_401_retry() -> None:
    clock = _FakeClock(now=100.0)
    metadata_calls = 0
    vertex_calls = 0
    urls_seen: list[str] = []
    auth_seen: list[str] = []

    def fake_opener(request: Any, timeout: float):
        nonlocal metadata_calls, vertex_calls
        headers = {k.lower(): v for k, v in request.header_items()}
        if request.full_url.startswith("http://metadata.google.internal/"):
            assert headers.get("metadata-flavor") == "Google"
            metadata_calls += 1
            return _FakeHttpResponse({"access_token": f"tok-{metadata_calls}", "expires_in": 3600})

        vertex_calls += 1
        urls_seen.append(request.full_url)
        auth_seen.append(headers.get("authorization", ""))
        if vertex_calls == 2:
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)  # type: ignore[arg-type]
        return _FakeHttpResponse(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "summary_zh_hk": "建議保持保守調整",
                                            "proposed_weight_deltas": {"w_vac": 2.0},
                                            "proposed_overlays": [],
                                            "expected_impact": "Minor gain",
                                            "risk_level": "LOW",
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            }
        )

    cfg = Settings(
        project_id="demo-proj",
        voice_cloud_enabled=True,
        voice_cloud_provider="vertex_ai",
        vertex_ai_location="global",
        gemini_flash_lite_model="gemini-3.1-flash-lite",
        vertex_token_cache_ttl_seconds=2700,
    )
    client = VertexTuningAdvisorClient(cfg, opener=fake_opener, clock=clock)

    first = client.generate_proposal({"test": 1})
    second = client.generate_proposal({"test": 2})

    assert first["risk_level"] == "LOW"
    assert second["proposed_weight_deltas"] == {"w_vac": 2.0}
    assert urls_seen[0] == (
        "https://aiplatform.googleapis.com/v1/projects/demo-proj"
        "/locations/global/publishers/google/models/gemini-3.1-flash-lite:generateContent"
    )
    assert metadata_calls == 2
    assert auth_seen == ["Bearer tok-1", "Bearer tok-1", "Bearer tok-2"]


def test_sanitize_proposal_payload_handles_non_dict_safely() -> None:
    deltas, overlays, summary, impact, risk, adjustments = sanitize_proposal_payload(
        {"proposed_weight_deltas": "invalid", "proposed_overlays": "invalid"},
        active_weights=ScoringWeights(),
    )
    assert deltas == {}
    assert overlays == []
    assert summary
    assert impact
    assert risk == "MEDIUM"
    assert len(adjustments) == 2


# --------------------------------------------------------------------------- Admin API Endpoints


def test_admin_endpoints_require_admin_api_key_and_fail_closed() -> None:
    raw_client, _store, _headers = _build_test_client()
    with raw_client as client:
        for bad_headers in (
            {},
            {"X-Internal-API-Key": "test-internal-key"},
            {"X-Admin-API-Key": "wrong-admin-key"},
        ):
            sc = client.get("/v1/admin/scoring/scorecard", headers=bad_headers)
            assert sc.status_code == 401
            assert sc.json() == {"detail": "Invalid admin API key"}

            adv = client.post("/v1/admin/scoring/advisor/propose", headers=bad_headers)
            assert adv.status_code == 401
            assert adv.json() == {"detail": "Invalid admin API key"}

            grd = client.post(
                "/v1/admin/scoring/canary/evaluate-and-guard",
                headers=bad_headers,
            )
            assert grd.status_code == 401
            assert grd.json() == {"detail": "Invalid admin API key"}

    # Fail-closed 503 when admin_api_key is empty even if internal_api_key is configured.
    unconfigured_client, _store2, _headers2 = _build_test_client(
        internal_api_key="test-internal-key",
        admin_api_key="",
    )
    with unconfigured_client as client:
        for hdrs in (
            {},
            {"X-Internal-API-Key": "test-internal-key"},
            {"X-Admin-API-Key": "test-internal-key"},
        ):
            sc = client.get("/v1/admin/scoring/scorecard", headers=hdrs)
            assert sc.status_code == 503
            assert sc.json() == {"detail": "Admin API key not configured"}

            adv = client.post("/v1/admin/scoring/advisor/propose", headers=hdrs)
            assert adv.status_code == 503
            assert adv.json() == {"detail": "Admin API key not configured"}

            grd = client.post("/v1/admin/scoring/canary/evaluate-and-guard", headers=hdrs)
            assert grd.status_code == 503
            assert grd.json() == {"detail": "Admin API key not configured"}


def test_scorecard_endpoint_dry_run_and_unavailable_fallback() -> None:
    raw_client, _store, headers = _build_test_client()
    with raw_client as client:
        # No dry_run and no BigQuery configured -> safe 200 HOLD_INSUFFICIENT_DATA.
        unavail = client.get("/v1/admin/scoring/scorecard", headers=headers)
        assert unavail.status_code == 200
        body_unavail = unavail.json()
        assert body_unavail["verdict"] == "HOLD_INSUFFICIENT_DATA"
        assert body_unavail["data_source"] == "unavailable"

        good = client.get("/v1/admin/scoring/scorecard?lookback_days=7&dry_run=good", headers=headers)
        assert good.status_code == 200
        assert good.json()["verdict"] == "PASS"
        assert good.json()["lookback_days"] == 7

        bad = client.get("/v1/admin/scoring/scorecard?dry_run=bad", headers=headers)
        assert bad.status_code == 200
        assert bad.json()["verdict"] == "FAIL_AUTO_ROLLBACK"
        assert len(bad.json()["triggered_guardrails"]) >= 3

        invalid_days = client.get("/v1/admin/scoring/scorecard?lookback_days=0", headers=headers)
        assert invalid_days.status_code == 422


def test_advisor_propose_endpoint_is_read_only_human_in_the_loop() -> None:
    raw_client, store, headers = _build_test_client()
    initial = asyncio.run(
        store.update_config(
            ScoringConfigUpdateRequest(
                active_weights=ScoringWeights(w_dist=52.0, w_vac=38.0),
                canary_version="v3-canary",
                canary_weights=ScoringWeights(w_dist=60.0, w_vac=30.0),
                canary_rollout_pct=20,
                updated_by="tester",
                change_reason="setup_canary",
            )
        )
    )

    with raw_client as client:
        resp_bad = client.post(
            "/v1/admin/scoring/advisor/propose",
            headers=headers,
            json={"lookback_days": 14, "dry_run": "bad"},
        )
        assert resp_bad.status_code == 200
        data_bad = resp_bad.json()
        assert data_bad["auto_applied"] is False
        assert data_bad["bounds_validated"] is True
        assert data_bad["based_on_verdict"] == "FAIL_AUTO_ROLLBACK"
        assert data_bad["source"] == "heuristic_fallback"
        assert data_bad["summary_zh_hk"]

        resp_empty = client.post("/v1/admin/scoring/advisor/propose", headers=headers)
        assert resp_empty.status_code == 200
        assert resp_empty.json()["based_on_verdict"] == "HOLD_INSUFFICIENT_DATA"
        assert resp_empty.json()["auto_applied"] is False

    # Config document must remain completely unchanged.
    after = asyncio.run(store.get_config(force_refresh=True))
    assert after == initial


def test_canary_evaluate_and_guard_rollback_semantics() -> None:
    raw_client, store, headers = _build_test_client()
    active_weights = ScoringWeights(w_dist=55.0, w_vac=35.0, perk_bonus_points=12.0)
    canary_weights = ScoringWeights(w_dist=25.0, w_vac=65.0, perk_bonus_points=25.0)
    setup_doc = asyncio.run(
        store.update_config(
            ScoringConfigUpdateRequest(
                active_weights=active_weights,
                canary_version="v3-canary",
                canary_weights=canary_weights,
                canary_rollout_pct=20,
                updated_by="tester",
                change_reason="start_canary",
            )
        )
    )
    assert setup_doc.canary_rollout_pct == 20

    with raw_client as client:
        # 1. bad + auto_rollback=False -> reports FAIL_AUTO_ROLLBACK but does NOT mutate config.
        no_rb = client.post(
            "/v1/admin/scoring/canary/evaluate-and-guard",
            headers=headers,
            json={"lookback_days": 14, "dry_run": "bad", "auto_rollback": False},
        )
        assert no_rb.status_code == 200
        body_no_rb = no_rb.json()
        assert body_no_rb["evaluation"]["verdict"] == "FAIL_AUTO_ROLLBACK"
        assert body_no_rb["rollback_executed"] is False
        assert body_no_rb["scoring_config"]["canary_rollout_pct"] == 20

        # 2. good + auto_rollback=True -> PASS, does NOT roll back.
        good_rb = client.post(
            "/v1/admin/scoring/canary/evaluate-and-guard",
            headers=headers,
            json={"lookback_days": 14, "dry_run": "good", "auto_rollback": True},
        )
        assert good_rb.status_code == 200
        body_good_rb = good_rb.json()
        assert body_good_rb["evaluation"]["verdict"] == "PASS"
        assert body_good_rb["rollback_executed"] is False
        assert body_good_rb["scoring_config"]["canary_rollout_pct"] == 20

        # 3. bad + auto_rollback=True -> disables Canary ONLY, preserving active_version & active_weights.
        bad_rb = client.post(
            "/v1/admin/scoring/canary/evaluate-and-guard",
            headers=headers,
            json={"lookback_days": 14, "dry_run": "bad", "auto_rollback": True},
        )
        assert bad_rb.status_code == 200
        body_bad_rb = bad_rb.json()
        assert body_bad_rb["evaluation"]["verdict"] == "FAIL_AUTO_ROLLBACK"
        assert body_bad_rb["rollback_executed"] is True
        assert body_bad_rb["scoring_config"]["canary_rollout_pct"] == 0
        assert body_bad_rb["scoring_config"]["canary_version"] is None
        assert body_bad_rb["scoring_config"]["canary_weights"] is None
        assert body_bad_rb["scoring_config"]["active_version"] == setup_doc.active_version
        assert ScoringWeights.model_validate(body_bad_rb["scoring_config"]["active_weights"]) == active_weights

    # Persisted state in store reflects disabled Canary and intact active weights.
    persisted = asyncio.run(store.get_config(force_refresh=True))
    assert persisted.canary_rollout_pct == 0
    assert persisted.canary_version is None
    assert persisted.canary_weights is None
    assert persisted.active_version == setup_doc.active_version
    assert persisted.active_weights == active_weights
