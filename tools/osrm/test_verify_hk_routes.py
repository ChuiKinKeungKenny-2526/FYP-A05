"""Offline pytest unit tests for tools/osrm/verify_hk_routes.py."""

from __future__ import annotations

import io
import subprocess
import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest

TOOLS_OSRM_DIR = Path(__file__).resolve().parent
if str(TOOLS_OSRM_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_OSRM_DIR))

import verify_hk_routes as verifier  # noqa: E402


def _make_mock_fetcher(
    *,
    cross_harbour_dist: float = 6200.0,
    cross_harbour_dur: float = 680.0,
    one_way_dist: float = 850.0,
    one_way_dur: float = 210.0,
    highway_dist: float = 10800.0,
    highway_dur: float = 950.0,
    table_distances: list[Any] | None = None,
    table_durations: list[Any] | None = None,
    table_latency_ms: float = 45.0,
    table_code: str = "Ok",
    route_latency_ms: float = 25.0,
    record_calls: list[tuple[str, dict[str, str], float]] | None = None,
):
    if table_distances is None:
        table_distances = [850.0, 2900.0, 4100.0, 1750.0, 4800.0]
    if table_durations is None:
        table_durations = [190.0, 420.0, 560.0, 310.0, 620.0]

    def fetcher(
        url: str, headers: dict[str, str], timeout_s: float
    ) -> tuple[int, dict[str, Any] | None, float, str | None]:
        if record_calls is not None:
            record_calls.append((url, dict(headers), timeout_s))
        if "/table/v1/driving/" in url:
            return (
                200,
                {
                    "code": table_code,
                    "distances": [table_distances],
                    "durations": [table_durations],
                },
                table_latency_ms,
                None,
            )
        if "114.158000,22.285500;114.168800,22.295000" in url:
            return (
                200,
                {"code": "Ok", "routes": [{"distance": cross_harbour_dist, "duration": cross_harbour_dur}]},
                route_latency_ms,
                None,
            )
        if "114.182200,22.278300;114.183800,22.280000" in url:
            return (
                200,
                {"code": "Ok", "routes": [{"distance": one_way_dist, "duration": one_way_dur}]},
                route_latency_ms,
                None,
            )
        if "114.188300,22.381400;114.168600,22.318600" in url:
            return (
                200,
                {"code": "Ok", "routes": [{"distance": highway_dist, "duration": highway_dur}]},
                route_latency_ms,
                None,
            )
        return 404, None, 10.0, f"unexpected URL in test: {url}"

    return fetcher


def test_all_golden_routes_pass_and_use_lng_lat_order(capsys: pytest.CaptureFixture[str]) -> None:
    calls: list[tuple[str, dict[str, str], float]] = []
    code = verifier.main(
        ["--url", "http://127.0.0.1:8080/"],
        fetcher=_make_mock_fetcher(record_calls=calls),
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "4/4 Hong Kong golden route checks passed." in out
    assert "Cross-harbour tunnel" in out
    assert "One-way street routing" in out
    assert "Cross-district highway" in out
    assert "1-to-5 /table matrix" in out
    assert "Haversine" in out
    assert "Ratio" in out
    assert "Latency" in out

    assert len(calls) == 4
    # Catch any lat,lng swap bugs.
    assert "114.158000,22.285500" in calls[0][0]
    assert "22.285500,114.158000" not in calls[0][0]
    assert "sources=0&destinations=1;2;3;4;5&annotations=distance,duration" in calls[3][0]


def test_cross_harbour_ratio_violation_fails() -> None:
    # ~1530m straight-line; 3000m gives ratio ~1.96 <= 2.5 and < 4000m.
    results = verifier.run_checks(
        "http://osrm.local",
        fetcher=_make_mock_fetcher(cross_harbour_dist=3000.0),
    )
    assert not results[0].passed
    assert "ratio" in results[0].detail
    assert all(r.passed for r in results[1:])


def test_cross_harbour_distance_out_of_range_fails() -> None:
    results = verifier.run_checks(
        "http://osrm.local",
        fetcher=_make_mock_fetcher(cross_harbour_dist=11200.0),
    )
    assert not results[0].passed
    assert "outside [4000, 9500]m" in results[0].detail


def test_one_way_street_shorter_than_haversine_fails() -> None:
    # Straight-line distance Times Square -> Hysan Place is ~250m.
    results = verifier.run_checks(
        "http://osrm.local",
        fetcher=_make_mock_fetcher(one_way_dist=200.0),
    )
    assert not results[1].passed
    assert "haversine" in results[1].detail
    assert "outside [300, 3500]m" in results[1].detail


def test_one_way_street_exceeding_max_fails() -> None:
    results = verifier.run_checks(
        "http://osrm.local",
        fetcher=_make_mock_fetcher(one_way_dist=4200.0),
    )
    assert not results[1].passed
    assert "outside [300, 3500]m" in results[1].detail


def test_cross_district_highway_bounds() -> None:
    res_fast = verifier.run_checks(
        "http://osrm.local",
        fetcher=_make_mock_fetcher(highway_dur=300.0),
    )
    assert not res_fast[2].passed
    assert "duration 300s outside [420, 1800]s" in res_fast[2].detail

    res_far = verifier.run_checks(
        "http://osrm.local",
        fetcher=_make_mock_fetcher(highway_dist=19000.0),
    )
    assert not res_far[2].passed
    assert "distance 19000m outside [8000, 16500]m" in res_far[2].detail


@pytest.mark.parametrize(
    "kwargs,expected_fragment",
    [
        ({"table_distances": [850.0, None, 4100.0, 1750.0, 4800.0]}, "invalid distance"),
        ({"table_durations": [190.0, 0.0, 560.0, 310.0, 620.0]}, "invalid duration"),
        ({"table_distances": [850.0, -5.0, 4100.0, 1750.0, 4800.0]}, "invalid distance"),
        ({"table_distances": [850.0, 2900.0]}, "must have length 5"),
        ({"table_latency_ms": 4500.0}, "latency 4500ms > budget 3000ms"),
        ({"table_code": "NoRoute"}, "expected 'Ok'"),
    ],
)
def test_table_matrix_failure_modes(kwargs: dict[str, Any], expected_fragment: str) -> None:
    results = verifier.run_checks("http://osrm.local", fetcher=_make_mock_fetcher(**kwargs))
    assert not results[3].passed
    assert expected_fragment in results[3].detail


def test_bearer_token_header_injection() -> None:
    calls: list[tuple[str, dict[str, str], float]] = []
    code = verifier.main(
        ["--url", "https://osrm-hk.run.app", "--bearer-token", "tok-123"],
        fetcher=_make_mock_fetcher(record_calls=calls),
    )
    assert code == 0
    assert all(headers.get("Authorization") == "Bearer tok-123" for _, headers, _ in calls)


def test_use_gcloud_token_injects_bearer_header() -> None:
    calls: list[tuple[str, dict[str, str], float]] = []
    audiences: list[str] = []

    def fake_provider(audience: str) -> str:
        audiences.append(audience)
        return "gcloud-id-token"

    code = verifier.main(
        ["--url", "https://osrm-hk.run.app", "--use-gcloud-token"],
        fetcher=_make_mock_fetcher(record_calls=calls),
        gcloud_token_provider=fake_provider,
    )
    assert code == 0
    assert audiences == ["https://osrm-hk.run.app"]
    assert all(headers.get("Authorization") == "Bearer gcloud-id-token" for _, headers, _ in calls)


def test_reject_conflicting_token_flags() -> None:
    code = verifier.main(
        ["--url", "https://osrm-hk.run.app", "--bearer-token", "a", "--use-gcloud-token"],
        fetcher=_make_mock_fetcher(),
    )
    assert code == 2


def test_fetch_gcloud_identity_token_uses_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_cmds: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        seen_cmds.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="mock-jwt\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    token = verifier.fetch_gcloud_identity_token("https://osrm-hk.run.app")
    assert token == "mock-jwt"
    assert seen_cmds[0] == [
        "gcloud",
        "auth",
        "print-identity-token",
        "--audiences=https://osrm-hk.run.app",
    ]


def test_default_fetcher_handles_http_and_url_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_http(_req, timeout=None):
        raise urllib.error.HTTPError("http://x", 503, "Service Unavailable", {}, io.BytesIO(b""))

    monkeypatch.setattr(urllib.request, "urlopen", raise_http)
    status, payload, latency_ms, err = verifier.default_fetcher("http://x", {}, 1.0)
    assert status == 503
    assert payload is None
    assert latency_ms >= 0.0
    assert err is not None and "503" in err

    def raise_url(_req, timeout=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", raise_url)
    status2, payload2, _lat2, err2 = verifier.default_fetcher("http://x", {}, 1.0)
    assert status2 == 0
    assert payload2 is None
    assert err2 is not None and "connection refused" in err2
