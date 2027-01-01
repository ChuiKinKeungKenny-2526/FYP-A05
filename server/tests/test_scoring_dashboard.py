"""Unit and API tests for the scoring governance admin dashboard and config endpoint."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi.testclient import TestClient

from app.config import Settings
from app.scoring_config import (
    ContextOverlayRule,
    InMemoryScoringConfigBackend,
    ScoringConfigStore,
    ScoringConfigUpdateRequest,
    ScoringWeights,
    serialized_overlay_delta_bounds,
    serialized_param_bounds,
)
from main import create_app


class _DummyRepo:
    async def close(self) -> None:
        return None


class _DummySnapshots:
    async def load_regions(self) -> list[Any]:
        return []


def _build_client(
    *,
    internal_api_key: str = "mobile-internal-key",
    admin_api_key: str = "super-secret-dashboard-admin-key",
    store: ScoringConfigStore | None = None,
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
    )
    headers = {"X-Admin-API-Key": admin_api_key}
    return TestClient(app), resolved_store, headers


def test_dashboard_html_public_shell_security_headers_and_no_storage() -> None:
    internal_key = "mobile-internal-key"
    admin_key = "super-secret-dashboard-admin-key"
    raw_client, _store, _headers = _build_client(
        internal_api_key=internal_key,
        admin_api_key=admin_key,
    )
    with raw_client as client:
        resp = client.get("/admin/scoring-dashboard")
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
        assert resp.headers.get("x-content-type-options") == "nosniff"
        assert resp.headers.get("x-frame-options") == "DENY"
        assert resp.headers.get("referrer-policy") == "no-referrer"

        html = resp.text
        assert admin_key not in html
        assert internal_key not in html
        assert "X-Admin-API-Key" in html
        assert "X-Internal-API-Key" not in html
        assert "localStorage" not in html
        assert "sessionStorage" not in html
        assert "document.cookie" not in html
        assert "https://cdn" not in html
        assert "https://fonts" not in html
        assert "http://" not in html
        assert "https://" not in html

        # HEAD should also serve the static shell headers safely.
        head_resp = client.head("/admin/scoring-dashboard")
        assert head_resp.status_code == 200
        assert head_resp.headers.get("x-frame-options") == "DENY"


def test_dashboard_html_available_even_when_admin_api_key_missing() -> None:
    raw_client, _store, _headers = _build_client(
        internal_api_key="mobile-internal-key",
        admin_api_key="",
    )
    with raw_client as client:
        dash = client.get("/admin/scoring-dashboard")
        assert dash.status_code == 200
        assert "text/html" in dash.headers.get("content-type", "")

        for hdrs in (
            {},
            {"X-Internal-API-Key": "mobile-internal-key"},
            {"X-Admin-API-Key": "mobile-internal-key"},
        ):
            cfg_resp = client.get("/v1/admin/scoring/config", headers=hdrs)
            assert cfg_resp.status_code == 503
            assert cfg_resp.json() == {"detail": "Admin API key not configured"}


def test_admin_get_scoring_config_auth_and_payload_schema() -> None:
    raw_client, store, headers = _build_client()
    with raw_client as client:
        for bad_headers in (
            {},
            {"X-Admin-API-Key": "wrong-key"},
            {"X-Internal-API-Key": "mobile-internal-key"},
        ):
            bad_resp = client.get("/v1/admin/scoring/config", headers=bad_headers)
            assert bad_resp.status_code == 401
            assert bad_resp.json() == {"detail": "Invalid admin API key"}

        initial = client.get("/v1/admin/scoring/config", headers=headers)
        assert initial.status_code == 200
        body = initial.json()
        for required_key in (
            "active_version",
            "active_weights",
            "overlays",
            "canary_version",
            "canary_weights",
            "canary_rollout_pct",
            "history",
            "updated_at",
            "updated_by",
            "change_reason",
            "bounds",
            "overlay_bounds",
        ):
            assert required_key in body
        assert body["bounds"] == serialized_param_bounds()
        assert body["overlay_bounds"] == serialized_overlay_delta_bounds()
        assert body["canary_rollout_pct"] == 0

    # Update config with overlay + canary and verify GET returns fresh values.
    asyncio.run(
        store.update_config(
            ScoringConfigUpdateRequest(
                overlays=[
                    ContextOverlayRule(
                        rule_id="mk_evening",
                        description="Mong Kok peak",
                        district="Mong Kok",
                        time_window="17:30-20:00",
                        deltas={"w_vac": 5.0},
                    )
                ],
                canary_version="v2-canary",
                canary_weights=ScoringWeights(w_dist=45.0, w_vac=45.0),
                canary_rollout_pct=15,
                updated_by="ops-user",
                change_reason="enable_overlay_and_canary",
            )
        )
    )
    with raw_client as client:
        after = client.get("/v1/admin/scoring/config", headers=headers)
        assert after.status_code == 200
        data = after.json()
        assert data["active_version"] == "v2"
        assert data["canary_version"] == "v2-canary"
        assert data["canary_rollout_pct"] == 15
        assert len(data["overlays"]) == 1
        assert data["overlays"][0]["rule_id"] == "mk_evening"
        assert len(data["history"]) == 1
        assert data["updated_by"] == "ops-user"
        assert data["change_reason"] == "enable_overlay_and_canary"


def test_end_to_end_canary_dry_run_bad_auto_rollback_preserves_active() -> None:
    raw_client, _store, headers = _build_client()
    baseline_weights = ScoringWeights(w_dist=54.0, w_vac=36.0, perk_bonus_points=14.0)
    canary_weights = ScoringWeights(w_dist=25.0, w_vac=65.0, perk_bonus_points=25.0)

    with raw_client as client:
        # Step 1: Set baseline Active weights.
        active_put = client.put(
            "/v1/admin/scoring/config",
            headers=headers,
            json={
                "active_weights": baseline_weights.model_dump(),
                "updated_by": "qa-tester",
                "change_reason": "set_baseline_active",
            },
        )
        assert active_put.status_code == 200

        # Step 2: Enable 10% Canary.
        canary_put = client.put(
            "/v1/admin/scoring/config",
            headers=headers,
            json={
                "canary_version": "v3-canary",
                "canary_weights": canary_weights.model_dump(),
                "canary_rollout_pct": 10,
                "updated_by": "qa-tester",
                "change_reason": "start_10pct_canary",
            },
        )
        assert canary_put.status_code == 200
        cfg_before = client.get("/v1/admin/scoring/config", headers=headers).json()
        assert cfg_before["canary_rollout_pct"] == 10
        assert cfg_before["canary_version"] == "v3-canary"

        # Step 3: dry_run=good keeps Canary active.
        good_res = client.post(
            "/v1/admin/scoring/canary/evaluate-and-guard",
            headers=headers,
            json={
                "lookback_days": 14,
                "dry_run": "good",
                "auto_rollback": True,
                "updated_by": "dashboard-guard",
            },
        )
        assert good_res.status_code == 200
        assert good_res.json()["evaluation"]["verdict"] == "PASS"
        assert good_res.json()["rollback_executed"] is False
        assert client.get("/v1/admin/scoring/config", headers=headers).json()["canary_rollout_pct"] == 10

        # Step 4: dry_run=bad with auto_rollback=True disables Canary to 0% without touching active_weights.
        bad_res = client.post(
            "/v1/admin/scoring/canary/evaluate-and-guard",
            headers=headers,
            json={
                "lookback_days": 14,
                "dry_run": "bad",
                "auto_rollback": True,
                "updated_by": "dashboard-guard",
            },
        )
        assert bad_res.status_code == 200
        bad_body = bad_res.json()
        assert bad_body["evaluation"]["verdict"] == "FAIL_AUTO_ROLLBACK"
        assert bad_body["rollback_executed"] is True

        cfg_after = client.get("/v1/admin/scoring/config", headers=headers).json()
        assert cfg_after["canary_rollout_pct"] == 0
        assert cfg_after["canary_version"] is None
        assert cfg_after["canary_weights"] is None
        assert ScoringWeights.model_validate(cfg_after["active_weights"]) == baseline_weights
        assert cfg_after["active_version"] == cfg_before["active_version"]
        assert cfg_after["updated_by"] == "dashboard-guard"


def test_advisor_propose_never_mutates_and_history_rollback_restores_version() -> None:
    raw_client, _store, headers = _build_client()
    v2_weights = ScoringWeights(w_dist=58.0, w_vac=32.0)

    with raw_client as client:
        update_resp = client.put(
            "/v1/admin/scoring/config",
            headers=headers,
            json={
                "active_weights": v2_weights.model_dump(),
                "canary_version": "v2-canary",
                "canary_weights": ScoringWeights(w_dist=40.0, w_vac=50.0).model_dump(),
                "canary_rollout_pct": 10,
                "updated_by": "ops",
                "change_reason": "bump_to_v2",
            },
        )
        assert update_resp.status_code == 200

        before_advisor = client.get("/v1/admin/scoring/config", headers=headers).json()
        proposal = client.post(
            "/v1/admin/scoring/advisor/propose",
            headers=headers,
            json={"lookback_days": 14, "dry_run": "bad"},
        )
        assert proposal.status_code == 200
        proposal_body = proposal.json()
        assert proposal_body["auto_applied"] is False
        assert proposal_body["bounds_validated"] is True
        assert proposal_body["based_on_verdict"] == "FAIL_AUTO_ROLLBACK"

        after_advisor = client.get("/v1/admin/scoring/config", headers=headers).json()
        assert after_advisor == before_advisor

        # Roll back to v1 from history.
        rb = client.post(
            "/v1/admin/scoring/rollback",
            headers=headers,
            json={
                "target_version": "v1",
                "disable_canary_only": False,
                "updated_by": "ops",
                "change_reason": "dashboard_restore:v1",
            },
        )
        assert rb.status_code == 200
        restored = client.get("/v1/admin/scoring/config", headers=headers).json()
        assert restored["active_version"] == "v1"
        assert restored["canary_rollout_pct"] == 0
        assert restored["canary_version"] is None
        assert restored["canary_weights"] is None
        assert ScoringWeights.model_validate(restored["active_weights"]) == ScoringWeights()
