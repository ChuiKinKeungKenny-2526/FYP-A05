"""Unit and API tests for 4-layer dynamic scoring config governance."""

from __future__ import annotations

import asyncio
import hashlib
import unittest
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.firestore import FirestoreRepository
from app.models import CarparkSnapshot, RegionSnapshot
from app.scoring_config import (
    ContextOverlayRule,
    InMemoryScoringConfigBackend,
    PARAM_BOUNDS,
    ScoringConfigDocument,
    ScoringConfigStore,
    ScoringConfigUpdateRequest,
    ScoringWeights,
    is_canary_session,
    resolve_effective_config,
)
from main import create_app

HKT = ZoneInfo("Asia/Hong_Kong")
DEST = (22.3152, 114.1685)


class _FakeSnapshotObj:
    def __init__(self, data: dict[str, Any] | None) -> None:
        self._data = data
        self.exists = data is not None

    def to_dict(self) -> dict[str, Any] | None:
        return dict(self._data) if self._data is not None else None


class _FakeDocRef:
    def __init__(self, store: dict[str, dict[str, Any]], doc_id: str) -> None:
        self._store = store
        self._doc_id = doc_id
        self._subcollections: dict[str, dict[str, dict[str, Any]]] = {}

    async def get(self) -> _FakeSnapshotObj:
        return _FakeSnapshotObj(self._store.get(self._doc_id))

    async def set(self, data: dict[str, Any], merge: bool = False) -> None:
        if merge and self._doc_id in self._store:
            merged = dict(self._store[self._doc_id])
            merged.update(data)
            self._store[self._doc_id] = merged
        else:
            self._store[self._doc_id] = dict(data)

    def collection(self, name: str) -> "_FakeCollectionRef":
        sub = self._subcollections.setdefault(name, {})
        return _FakeCollectionRef(sub)


class _FakeQuery:
    def __init__(self, store: dict[str, dict[str, Any]]) -> None:
        self._store = store

    def where(self, *_args: Any, **_kwargs: Any) -> "_FakeQuery":
        return self

    async def stream(self):
        for data in self._store.values():
            yield _FakeSnapshotObj(data)


class _FakeCollectionRef:
    def __init__(self, store: dict[str, dict[str, Any]]) -> None:
        self._store = store
        self._doc_refs: dict[str, _FakeDocRef] = {}

    def document(self, doc_id: str) -> _FakeDocRef:
        if doc_id not in self._doc_refs:
            self._doc_refs[doc_id] = _FakeDocRef(self._store, doc_id)
        return self._doc_refs[doc_id]

    def where(self, *_args: Any, **_kwargs: Any) -> _FakeQuery:
        return _FakeQuery(self._store)


class _FakeFirestoreClient:
    def __init__(self, initial: dict[str, dict[str, dict[str, Any]]] | None = None) -> None:
        self.collections: dict[str, dict[str, dict[str, Any]]] = initial or {}
        self._col_refs: dict[str, _FakeCollectionRef] = {}

    def collection(self, name: str) -> _FakeCollectionRef:
        if name not in self._col_refs:
            store = self.collections.setdefault(name, {})
            self._col_refs[name] = _FakeCollectionRef(store)
        return self._col_refs[name]

    def close(self) -> None:
        return None


class _MemoryFirestoreRepo(FirestoreRepository):
    def __init__(self, settings: Settings, client: _FakeFirestoreClient) -> None:
        self._settings = settings
        self._client = client

    async def touch_session(self, session_id: str, destination: Any = None, **kwargs: Any) -> None:
        sessions = self._client.collections.setdefault("active_sessions", {})
        sessions.setdefault(session_id, {"status": "ACTIVE"})


class _FakeSnapshots:
    def __init__(self, regions: list[RegionSnapshot]) -> None:
        self.regions = regions

    async def load_regions(self) -> list[RegionSnapshot]:
        return self.regions


class _FailingBackend:
    def __init__(self, *, should_fail: bool = True, data: dict[str, Any] | None = None) -> None:
        self.should_fail = should_fail
        self.data = data
        self.calls = 0

    async def get_document(self) -> dict[str, Any] | None:
        self.calls += 1
        if self.should_fail:
            raise RuntimeError("Firestore temporarily unavailable")
        return self.data

    async def set_document(self, data: dict[str, Any]) -> None:
        if self.should_fail:
            raise RuntimeError("Firestore temporarily unavailable")
        self.data = data


def _carpark(cid: str, meters: float, vacancies: int) -> CarparkSnapshot:
    return CarparkSnapshot(
        carpark_id=cid,
        name=cid,
        type="INDOOR",
        lat=DEST[0] + meters / 111195,
        lng=DEST[1],
        vacancies=vacancies,
    )


def _sample_regions() -> list[RegionSnapshot]:
    now_iso = datetime.now(UTC).isoformat()
    return [
        RegionSnapshot(
            region_id="MK",
            source_snapshot_ts=now_iso,
            processed_at=now_iso,
            source_status="ok",
            carparks=[
                _carpark("NEAR_LOW_VAC", 100, 2),
                _carpark("FAR_HIGH_VAC", 800, 15),
            ],
        ),
        RegionSnapshot(
            region_id="CENTRAL",
            source_snapshot_ts=now_iso,
            processed_at=now_iso,
            source_status="ok",
            carparks=[],
        ),
    ]


class ScoringBoundsAndValidationTests(unittest.TestCase):
    def test_defaults_lie_within_param_bounds(self) -> None:
        weights = ScoringWeights()
        for name, (lo, hi) in PARAM_BOUNDS.items():
            value = getattr(weights, name)
            self.assertGreaterEqual(value, lo, f"{name} below min bound")
            self.assertLessEqual(value, hi, f"{name} above max bound")
        self.assertEqual(weights.detour_threshold_seconds, 180.0)
        self.assertEqual(weights.detour_penalty_per_minute, 5.0)
        self.assertEqual(weights.vacancy_unknown_threshold_seconds, 450.0)

    def test_out_of_bounds_and_invalid_weights_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            ScoringWeights(w_dist=500.0)
        with self.assertRaises(ValidationError):
            ScoringWeights(w_vac=-5.0)
        with self.assertRaises(ValidationError):
            ScoringWeights(perks_verified_threshold=0.2)
        with self.assertRaises(ValidationError):
            ScoringWeights(random_jitter_max_points=float("nan"))
        with self.assertRaises(ValidationError):
            ScoringWeights(d_max_meters=float("inf"))
        with self.assertRaises(ValidationError):
            ScoringWeights(stale_tier1_minutes=30.0, stale_tier2_minutes=20.0)

    def test_overlay_validation_rejects_bad_keys_deltas_and_empty_matchers(self) -> None:
        with self.assertRaises(ValidationError):
            ContextOverlayRule(rule_id="no_matcher", deltas={"w_dist": 5.0})
        with self.assertRaises(ValidationError):
            ContextOverlayRule(rule_id="unknown_key", district="MK", deltas={"bogus": 5.0})
        with self.assertRaises(ValidationError):
            ContextOverlayRule(rule_id="huge_delta", district="MK", deltas={"w_dist": 80.0})
        with self.assertRaises(ValidationError):
            ContextOverlayRule(rule_id="bad_window", time_window="25:00-26:00", deltas={"w_dist": 5.0})
        with self.assertRaises(ValidationError):
            ContextOverlayRule(rule_id="empty_delta", district="MK", deltas={})

    def test_to_effective_settings_never_mutates_global_settings(self) -> None:
        base = Settings(internal_api_key="k", w_dist=50, w_vac=40)
        custom = ScoringWeights(w_dist=80.0, w_vac=20.0)
        effective = custom.to_effective_settings(base)
        self.assertEqual(effective.w_dist, 80.0)
        self.assertEqual(effective.w_vac, 20.0)
        # Global base settings untouched.
        self.assertEqual(base.w_dist, 50)
        self.assertEqual(base.w_vac, 40)


class OverlayResolutionTests(unittest.TestCase):
    def test_overlay_matches_only_targeted_district_and_weather_and_clamps(self) -> None:
        doc = ScoringConfigDocument(
            active_version="v3",
            active_weights=ScoringWeights(w_dist=90.0, w_vac=40.0),
            overlays=[
                ContextOverlayRule(
                    rule_id="mk_rain_boost",
                    district="MK",
                    weather_tag="RAINING",
                    deltas={"w_dist": 25.0, "detour_penalty_per_minute": 5.0},
                ),
                ContextOverlayRule(
                    rule_id="night_vac_bias",
                    time_window="22:00-06:00",
                    deltas={"w_vac": 10.0},
                ),
                ContextOverlayRule(
                    rule_id="disabled_rule",
                    enabled=False,
                    district="MK",
                    deltas={"perk_bonus_points": 10.0},
                ),
                ContextOverlayRule(
                    rule_id="poi_specific",
                    grid_id="poi_langham",
                    perk_mode="INDOOR_ONLY",
                    deltas={"perk_bonus_points": 5.0},
                ),
            ],
        )

        # Matching district + weather at daytime HKT -> clamped w_dist=100, night overlay not applied.
        day_hkt = datetime(2027, 1, 2, 14, 0, tzinfo=HKT)
        eff_mk_rain = resolve_effective_config(
            "sess_1",
            {"district": "mk", "weather_tag": "raining", "now": day_hkt},
            config=doc,
        )
        self.assertEqual(eff_mk_rain.applied_overlays, ["mk_rain_boost"])
        self.assertEqual(eff_mk_rain.weights.w_dist, 100.0)
        self.assertEqual(eff_mk_rain.weights.detour_penalty_per_minute, 10.0)
        self.assertEqual(eff_mk_rain.weights.w_vac, 40.0)

        # Non-matching district -> untouched.
        eff_central = resolve_effective_config(
            "sess_1",
            {"district": "CENTRAL", "weather_tag": "RAINING", "now": day_hkt},
            config=doc,
        )
        self.assertEqual(eff_central.applied_overlays, [])
        self.assertEqual(eff_central.weights.w_dist, 90.0)
        self.assertEqual(eff_central.weights.detour_penalty_per_minute, 5.0)

        # Overnight time_window matches 01:30 HKT.
        night_hkt = datetime(2027, 1, 2, 1, 30, tzinfo=HKT)
        eff_night = resolve_effective_config(
            "sess_1",
            {"district": "CENTRAL", "grid_id": "poi_langham", "perk_mode": "INDOOR_ONLY", "now": night_hkt},
            config=doc,
        )
        self.assertEqual(eff_night.applied_overlays, ["night_vac_bias", "poi_specific"])
        self.assertEqual(eff_night.weights.w_vac, 50.0)
        self.assertEqual(eff_night.weights.perk_bonus_points, 20.0)

        # Original document weights are never mutated.
        self.assertEqual(doc.active_weights.w_dist, 90.0)


class CanaryRoutingTests(unittest.TestCase):
    def test_deterministic_sha256_splitting_and_distribution(self) -> None:
        doc = ScoringConfigDocument(
            active_version="v1",
            active_weights=ScoringWeights(w_dist=50.0),
            canary_version="v2-canary",
            canary_weights=ScoringWeights(w_dist=80.0),
            canary_rollout_pct=10,
        )

        # Determinism check for identical session_id.
        first = resolve_effective_config("session-abc-123", config=doc)
        second = resolve_effective_config("session-abc-123", config=doc)
        self.assertEqual(first, second)

        # Verify exact SHA-256 contract.
        expected_canary_count = 0
        actual_canary_count = 0
        for idx in range(1000):
            sid = f"driver-session-{idx}"
            digest = hashlib.sha256(f"{sid}:v2-canary".encode("utf-8")).digest()
            expected = (int.from_bytes(digest, "big") % 100) < 10
            actual = is_canary_session(sid, "v2-canary", 10)
            self.assertEqual(actual, expected)
            eff = resolve_effective_config(sid, config=doc)
            if expected:
                expected_canary_count += 1
                self.assertEqual(eff.experiment_arm, "canary")
                self.assertEqual(eff.config_version, "v2-canary")
                self.assertEqual(eff.weights.w_dist, 80.0)
            else:
                self.assertEqual(eff.experiment_arm, "active")
                self.assertEqual(eff.config_version, "v1")
                self.assertEqual(eff.weights.w_dist, 50.0)
            if eff.experiment_arm == "canary":
                actual_canary_count += 1

        self.assertEqual(actual_canary_count, expected_canary_count)
        self.assertGreaterEqual(actual_canary_count, 60)
        self.assertLessEqual(actual_canary_count, 140)

    def test_zero_percent_rollout_sends_everyone_to_active(self) -> None:
        doc = ScoringConfigDocument(
            active_version="v1",
            active_weights=ScoringWeights(w_dist=50.0),
            canary_version="v2-canary",
            canary_weights=ScoringWeights(w_dist=80.0),
            canary_rollout_pct=0,
        )
        arms = {resolve_effective_config(f"s-{i}", config=doc).experiment_arm for i in range(200)}
        self.assertEqual(arms, {"active"})


class StoreFallbackAndCacheTests(unittest.TestCase):
    def test_missing_doc_falls_back_to_settings_defaults(self) -> None:
        settings = Settings(internal_api_key="k", w_dist=55, w_vac=35)
        store = ScoringConfigStore(settings, backend=InMemoryScoringConfigBackend(None))
        doc = asyncio.run(store.get_config())
        self.assertEqual(doc.active_version, "v1")
        self.assertEqual(doc.active_weights.w_dist, 55.0)
        self.assertEqual(doc.active_weights.w_vac, 35.0)

    def test_backend_error_falls_back_without_crash_and_recovers(self) -> None:
        settings = Settings(internal_api_key="k", w_dist=50)
        backend = _FailingBackend(should_fail=True)
        store = ScoringConfigStore(settings, backend=backend, ttl_seconds=60.0)

        fallback_doc = asyncio.run(store.get_config())
        self.assertEqual(fallback_doc.active_weights.w_dist, 50.0)
        self.assertEqual(backend.calls, 1)

        # Once backend recovers, next call loads live data immediately (error not pinned in cache).
        backend.should_fail = False
        backend.data = ScoringConfigDocument(
            active_version="v5",
            active_weights=ScoringWeights(w_dist=72.0),
        ).model_dump(mode="json")
        recovered_doc = asyncio.run(store.get_config())
        self.assertEqual(recovered_doc.active_version, "v5")
        self.assertEqual(recovered_doc.active_weights.w_dist, 72.0)

    def test_ttl_cache_avoids_repeated_reads_until_expiry(self) -> None:
        now_val = [100.0]
        backend = _FailingBackend(
            should_fail=False,
            data=ScoringConfigDocument(active_version="v1").model_dump(mode="json"),
        )
        store = ScoringConfigStore(
            Settings(internal_api_key="k"),
            backend=backend,
            ttl_seconds=60.0,
            monotonic_clock=lambda: now_val[0],
        )

        asyncio.run(store.get_config())
        self.assertEqual(backend.calls, 1)

        now_val[0] = 159.0
        asyncio.run(store.get_config())
        self.assertEqual(backend.calls, 1)

        now_val[0] = 160.0
        asyncio.run(store.get_config())
        self.assertEqual(backend.calls, 2)


class ScoringConfigApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime.now(UTC)
        self.firestore_client = _FakeFirestoreClient(
            {
                "active_sessions": {
                    "sess_legacy": {
                        "status": "PARKED_CONFIRMED",
                        "ratable": True,
                        "expire_at": self.now + timedelta(hours=12),
                    },
                    "sess_exp": {
                        "status": "PARKED_CONFIRMED",
                        "ratable": True,
                        "expire_at": self.now + timedelta(hours=12),
                    },
                }
            }
        )
        self.settings = Settings(
            internal_api_key="test-key",
            admin_api_key="test-admin-key",
            gcs_state_bucket="unused",
            crowd_ip_hash_secret="test-secret",
        )
        self.repo = _MemoryFirestoreRepo(self.settings, self.firestore_client)
        self.snapshots = _FakeSnapshots(_sample_regions())
        self.app = create_app(
            self.settings,
            repository=self.repo,
            snapshots=self.snapshots,
        )
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.headers = {"X-Internal-API-Key": "test-key"}
        self.admin_headers = {"X-Admin-API-Key": "test-admin-key"}

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)

    def test_auth_required_on_new_endpoints(self) -> None:
        # Mobile/client endpoint requires X-Internal-API-Key and rejects X-Admin-API-Key.
        self.assertEqual(self.client.get("/v1/scoring/config").status_code, 401)
        self.assertEqual(
            self.client.get("/v1/scoring/config", headers=self.admin_headers).status_code,
            401,
        )
        self.assertEqual(
            self.client.get("/v1/scoring/config", headers=self.headers).status_code,
            200,
        )

        # Admin endpoints reject missing key, wrong X-Admin-API-Key, and mobile X-Internal-API-Key.
        wrong_admin = {"X-Admin-API-Key": "wrong-admin-key"}
        for bad_headers in ({}, wrong_admin, self.headers):
            get_resp = self.client.get("/v1/admin/scoring/config", headers=bad_headers)
            self.assertEqual(get_resp.status_code, 401)
            self.assertEqual(get_resp.json(), {"detail": "Invalid admin API key"})

            put_resp = self.client.put(
                "/v1/admin/scoring/config",
                headers=bad_headers,
                json={"updated_by": "x"},
            )
            self.assertEqual(put_resp.status_code, 401)
            self.assertEqual(put_resp.json(), {"detail": "Invalid admin API key"})

            rb_resp = self.client.post(
                "/v1/admin/scoring/rollback",
                headers=bad_headers,
                json={},
            )
            self.assertEqual(rb_resp.status_code, 401)
            self.assertEqual(rb_resp.json(), {"detail": "Invalid admin API key"})

    def test_admin_endpoints_fail_closed_503_when_admin_key_unconfigured(self) -> None:
        settings = Settings(
            internal_api_key="test-key",
            admin_api_key="",
            gcs_state_bucket="unused",
            crowd_ip_hash_secret="test-secret",
        )
        app = create_app(
            settings,
            repository=_MemoryFirestoreRepo(settings, _FakeFirestoreClient({})),
            snapshots=self.snapshots,
        )
        with TestClient(app) as client:
            for hdrs in (
                {},
                {"X-Internal-API-Key": "test-key"},
                {"X-Admin-API-Key": "test-key"},
            ):
                resp = client.get("/v1/admin/scoring/config", headers=hdrs)
                self.assertEqual(resp.status_code, 503)
                self.assertEqual(resp.json(), {"detail": "Admin API key not configured"})
            # Mobile endpoint stays unaffected.
            mobile = client.get("/v1/scoring/config", headers={"X-Internal-API-Key": "test-key"})
            self.assertEqual(mobile.status_code, 200)

    def test_get_update_canary_and_rollback_endpoints(self) -> None:
        # Initial default config.
        get_resp = self.client.get("/v1/scoring/config", headers=self.headers)
        self.assertEqual(get_resp.status_code, 200)
        body = get_resp.json()
        self.assertEqual(body["config_version"], "v1")
        self.assertEqual(body["experiment_arm"], "active")
        self.assertIn("detour_threshold_seconds", body["weights"])
        self.assertIn("w_dist", body["bounds"])

        # Out-of-bounds update must be rejected with 422.
        bad_resp = self.client.put(
            "/v1/admin/scoring/config",
            headers=self.admin_headers,
            json={
                "active_weights": {"w_dist": 999.0},
                "updated_by": "tester",
                "change_reason": "should_fail",
            },
        )
        self.assertEqual(bad_resp.status_code, 422)

        # Valid update bumps version, stores v1 in history, adds MK overlay and canary.
        update_resp = self.client.put(
            "/v1/admin/scoring/config",
            headers=self.admin_headers,
            json={
                "active_weights": {"w_dist": 70.0, "w_vac": 25.0},
                "overlays": [
                    {
                        "rule_id": "mk_heavy_rain",
                        "district": "MK",
                        "weather_tag": "RAINING",
                        "deltas": {"w_dist": 20.0},
                    }
                ],
                "canary_version": "v2-canary",
                "canary_weights": {"w_dist": 15.0, "w_vac": 90.0},
                "canary_rollout_pct": 10,
                "updated_by": "kenny",
                "change_reason": "rain tuning and canary test",
            },
        )
        self.assertEqual(update_resp.status_code, 200)
        updated = update_resp.json()
        self.assertEqual(updated["active_version"], "v2")
        self.assertEqual(updated["canary_rollout_pct"], 10)
        self.assertEqual(updated["history"][-1]["version"], "v1")

        # Verify Firestore single document persistence.
        stored_doc = self.firestore_client.collections["system_config"]["scoring_config"]
        self.assertEqual(stored_doc["active_version"], "v2")

        # Find one canary session and one active session for deterministic checks.
        canary_sid = next(
            f"s-{i}" for i in range(500) if is_canary_session(f"s-{i}", "v2-canary", 10)
        )
        active_sid = next(
            f"s-{i}" for i in range(500) if not is_canary_session(f"s-{i}", "v2-canary", 10)
        )

        # GET with matching overlay applies delta; other district unaffected.
        mk_cfg = self.client.get(
            "/v1/scoring/config",
            headers=self.headers,
            params={"district": "MK", "weather_tag": "RAINING", "session_id": active_sid},
        ).json()
        self.assertEqual(mk_cfg["experiment_arm"], "active")
        self.assertEqual(mk_cfg["weights"]["w_dist"], 90.0)
        self.assertEqual(mk_cfg["applied_overlays"], ["mk_heavy_rain"])

        central_cfg = self.client.get(
            "/v1/scoring/config",
            headers=self.headers,
            params={"district": "CENTRAL", "weather_tag": "RAINING"},
        ).json()
        self.assertEqual(central_cfg["applied_overlays"], [])
        self.assertEqual(central_cfg["weights"]["w_dist"], 70.0)

        # Active favors NEAR_LOW_VAC (high w_dist), Canary favors FAR_HIGH_VAC (high w_vac).
        active_rec = self.client.post(
            "/v1/recommend-and-route",
            headers=self.headers,
            json={
                "session_id": active_sid,
                "origin_lat": 22.30,
                "origin_lng": 114.16,
                "dest_lat": DEST[0],
                "dest_lng": DEST[1],
            },
        )
        self.assertEqual(active_rec.status_code, 200)
        active_json = active_rec.json()
        self.assertEqual(active_json["config_version"], "v2")
        self.assertEqual(active_json["experiment_arm"], "active")
        self.assertEqual(active_json["cards"][0]["carpark_id"], "NEAR_LOW_VAC")

        canary_rec = self.client.post(
            "/v1/recommend-and-route",
            headers=self.headers,
            json={
                "session_id": canary_sid,
                "origin_lat": 22.30,
                "origin_lng": 114.16,
                "dest_lat": DEST[0],
                "dest_lng": DEST[1],
            },
        )
        self.assertEqual(canary_rec.status_code, 200)
        canary_json = canary_rec.json()
        self.assertEqual(canary_json["config_version"], "v2-canary")
        self.assertEqual(canary_json["experiment_arm"], "canary")
        self.assertEqual(canary_json["cards"][0]["carpark_id"], "FAR_HIGH_VAC")

        # Global Settings remained untouched throughout.
        self.assertEqual(self.settings.w_dist, 50)
        self.assertEqual(self.settings.w_vac, 40)

        # Disable canary only and verify residual canary fields are cleared.
        stop_canary = self.client.post(
            "/v1/admin/scoring/rollback",
            headers=self.admin_headers,
            json={"disable_canary_only": True, "updated_by": "oncall"},
        )
        self.assertEqual(stop_canary.status_code, 200)
        stop_data = stop_canary.json()
        self.assertEqual(stop_data["canary_rollout_pct"], 0)
        self.assertIsNone(stop_data["canary_version"])
        self.assertIsNone(stop_data["canary_weights"])
        self.assertEqual(stop_data["active_version"], "v2")
        stored_after_stop = self.firestore_client.collections["system_config"]["scoring_config"]
        self.assertEqual(stored_after_stop["canary_rollout_pct"], 0)
        self.assertIsNone(stored_after_stop["canary_version"])
        self.assertIsNone(stored_after_stop["canary_weights"])

        # Unknown target_version returns 404.
        missing_ver = self.client.post(
            "/v1/admin/scoring/rollback",
            headers=self.admin_headers,
            json={"target_version": "v999"},
        )
        self.assertEqual(missing_ver.status_code, 404)

        # Re-enable canary before testing full rollback to previous active version (v1).
        re_canary = self.client.put(
            "/v1/admin/scoring/config",
            headers=self.admin_headers,
            json={
                "canary_version": "v3-canary",
                "canary_weights": {"w_dist": 20.0, "w_vac": 80.0},
                "canary_rollout_pct": 15,
                "updated_by": "kenny",
                "change_reason": "canary before full rollback",
            },
        )
        self.assertEqual(re_canary.status_code, 200)
        self.assertEqual(re_canary.json()["canary_rollout_pct"], 15)

        # Default rollback restores previous active version (v2) and clears canary fields.
        rb_prev = self.client.post(
            "/v1/admin/scoring/rollback",
            headers=self.admin_headers,
            json={"updated_by": "oncall", "change_reason": "restore previous"},
        )
        self.assertEqual(rb_prev.status_code, 200)
        rb_prev_data = rb_prev.json()
        self.assertEqual(rb_prev_data["active_version"], "v2")
        self.assertEqual(rb_prev_data["canary_rollout_pct"], 0)
        self.assertIsNone(rb_prev_data["canary_version"])
        self.assertIsNone(rb_prev_data["canary_weights"])

        # Re-enable canary and test target_version rollback to v1 clears canary fields too.
        re_canary_2 = self.client.put(
            "/v1/admin/scoring/config",
            headers=self.admin_headers,
            json={
                "canary_version": "v4-canary",
                "canary_weights": {"w_dist": 25.0, "w_vac": 75.0},
                "canary_rollout_pct": 10,
                "updated_by": "kenny",
                "change_reason": "canary before target rollback",
            },
        )
        self.assertEqual(re_canary_2.status_code, 200)

        rb_resp = self.client.post(
            "/v1/admin/scoring/rollback",
            headers=self.admin_headers,
            json={"target_version": "v1", "updated_by": "oncall", "change_reason": "restore v1"},
        )
        self.assertEqual(rb_resp.status_code, 200)
        rb_data = rb_resp.json()
        self.assertEqual(rb_data["active_version"], "v1")
        self.assertEqual(rb_data["active_weights"]["w_dist"], 50.0)
        self.assertEqual(rb_data["overlays"], [])
        self.assertEqual(rb_data["canary_rollout_pct"], 0)
        self.assertIsNone(rb_data["canary_version"])
        self.assertIsNone(rb_data["canary_weights"])

    def test_backward_compat_and_experiment_label_persistence(self) -> None:
        # Legacy /v1/recommend-and-route without context fields still works.
        rec = self.client.post(
            "/v1/recommend-and-route",
            headers=self.headers,
            json={
                "session_id": "sess_legacy",
                "origin_lat": 22.30,
                "origin_lng": 114.16,
                "dest_lat": DEST[0],
                "dest_lng": DEST[1],
            },
        )
        self.assertEqual(rec.status_code, 200)
        self.assertEqual(rec.json()["config_version"], "v1")
        self.assertEqual(rec.json()["experiment_arm"], "active")

        # Legacy trip report (no config_version / experiment_arm).
        legacy_trip = self.client.post(
            "/v1/feedback/trip-report",
            headers=self.headers,
            json={
                "session_id": "sess_legacy",
                "trip_timestamp": 1791823900,
                "feedback": {
                    "rating_tag": "GOOD",
                    "perk_status_tag": "VALID",
                    "perk_notes": "",
                },
            },
        )
        self.assertEqual(legacy_trip.status_code, 200)
        legacy_saved = self.firestore_client.collections["active_sessions"]["sess_legacy"]["trip_report"]
        self.assertNotIn("config_version", legacy_saved)
        self.assertNotIn("experiment_arm", legacy_saved)

        # New trip report WITH experiment labels.
        exp_trip = self.client.post(
            "/v1/feedback/trip-report",
            headers=self.headers,
            json={
                "session_id": "sess_exp",
                "trip_timestamp": 1791823901,
                "config_version": "v2-canary",
                "experiment_arm": "canary",
                "feedback": {
                    "rating_tag": "OK",
                    "perk_status_tag": "NONE",
                    "perk_notes": "canary ok",
                },
            },
        )
        self.assertEqual(exp_trip.status_code, 200)
        exp_saved = self.firestore_client.collections["active_sessions"]["sess_exp"]["trip_report"]
        self.assertEqual(exp_saved["config_version"], "v2-canary")
        self.assertEqual(exp_saved["experiment_arm"], "canary")

        # Legacy crowd report (no config_version / experiment_arm).
        legacy_crowd = self.client.post(
            "/v1/feedback/crowd-report",
            headers={**self.headers, "X-Load-Balancer-Client-IP": "203.0.113.10"},
            json={
                "session_id": "sess_legacy",
                "carpark_id": "NEAR_LOW_VAC",
                "report_type": "BLOCKED_OCCUPIED",
                "client_timestamp": 1791823900,
            },
        )
        self.assertEqual(legacy_crowd.status_code, 200)

        # New crowd report WITH experiment labels.
        exp_crowd = self.client.post(
            "/v1/feedback/crowd-report",
            headers={**self.headers, "X-Load-Balancer-Client-IP": "203.0.113.11"},
            json={
                "session_id": "sess_exp",
                "carpark_id": "NEAR_LOW_VAC",
                "report_type": "BLOCKED_OCCUPIED",
                "client_timestamp": 1791823901,
                "config_version": "v2-canary",
                "experiment_arm": "canary",
            },
        )
        self.assertEqual(exp_crowd.status_code, 200)
        pain_ref = self.firestore_client.collection("carpark_pain_points").document("NEAR_LOW_VAC")
        reports_store = pain_ref.collection("reports")._store
        exp_report_doc = next(v for k, v in reports_store.items() if k.startswith("sess_exp_"))
        self.assertEqual(exp_report_doc["config_version"], "v2-canary")
        self.assertEqual(exp_report_doc["experiment_arm"], "canary")
        legacy_report_doc = next(v for k, v in reports_store.items() if k.startswith("sess_legacy_"))
        self.assertNotIn("config_version", legacy_report_doc)
        self.assertNotIn("experiment_arm", legacy_report_doc)

        # Invalid experiment_arm rejected with 422.
        invalid_trip = self.client.post(
            "/v1/feedback/trip-report",
            headers=self.headers,
            json={
                "session_id": "sess_legacy",
                "trip_timestamp": 1791823900,
                "experiment_arm": "invalid_arm",
                "feedback": {
                    "rating_tag": "GOOD",
                    "perk_status_tag": "NONE",
                    "perk_notes": "",
                },
            },
        )
        self.assertEqual(invalid_trip.status_code, 422)


if __name__ == "__main__":
    unittest.main()
