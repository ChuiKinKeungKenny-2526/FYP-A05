"""Comprehensive offline unit tests for OsrmClient and backend integration."""

from __future__ import annotations

import asyncio
import io
import json
import urllib.error
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.models import CarparkSnapshot, RecommendRequest, RegionSnapshot
from app.osrm_client import (
    DISTANCE_SOURCE_HAVERSINE,
    DISTANCE_SOURCE_OSRM,
    OsrmClient,
    format_osrm_coord,
    haversine_meters,
)
from app.poi import PoiCatalog
from app.recommend import RecommendationService
from app.utility_lookup import UtilityLookupService


class _FakeHttpResponse:
    def __init__(self, body: bytes | str) -> None:
        self._data = body.encode("utf-8") if isinstance(body, str) else body

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> "_FakeHttpResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _FakeRepository:
    async def touch_session(self, session_id, destination=None, **kwargs):
        return None

    async def count_locks(self, carpark_id, *, exclude_session_id=None):
        return 0

    async def get_pain_point(self, carpark_id):
        return {}

    async def get_perk(self, carpark_id):
        return {}


class _FakeSnapshots:
    def __init__(self, regions: list[RegionSnapshot]) -> None:
        self.regions = regions

    async def load_regions(self):
        return self.regions


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "internal_api_key": "test-key",
        "gcs_state_bucket": "unused",
        "osrm_enabled": True,
        "osrm_base_url": "https://osrm-hk.run.app/",
        "osrm_timeout_seconds": 2.5,
        "osrm_use_gcp_metadata_token": True,
        "osrm_token_cache_ttl_seconds": 300,
    }
    base.update(overrides)
    return Settings(**base)


def test_default_config_disables_osrm() -> None:
    cfg = Settings(internal_api_key="k", gcs_state_bucket="b")
    assert cfg.osrm_enabled is False
    assert cfg.osrm_base_url == ""
    assert cfg.osrm_timeout_seconds == 2.5


def test_format_osrm_coord_uses_lng_lat_order() -> None:
    assert format_osrm_coord(22.2855, 114.1580) == "114.158000,22.285500"


def test_route_happy_path_and_coord_order() -> None:
    seen: list[tuple[str, dict[str, str], float]] = []

    def opener(req, timeout):
        seen.append((req.full_url, dict(req.header_items()), timeout))
        return _FakeHttpResponse(json.dumps({"code": "Ok", "routes": [{"distance": 6210.4, "duration": 681.26}]}))

    client = OsrmClient(_settings(), opener=opener, token_provider=lambda _aud: "tok-abc")
    est = client.route((22.2855, 114.1580), (22.2950, 114.1688))

    assert est.distance_source == DISTANCE_SOURCE_OSRM
    assert est.distance_m == 6210
    assert est.duration_s == 681.3
    assert len(seen) == 1
    url, headers, timeout = seen[0]
    assert url == "https://osrm-hk.run.app/route/v1/driving/114.158000,22.285500;114.168800,22.295000?overview=false"
    assert "22.285500,114.158000" not in url
    assert headers.get("Authorization") == "Bearer tok-abc"
    assert timeout == 2.5


def test_table_happy_path_and_partial_null_fallback() -> None:
    seen_urls: list[str] = []

    def opener(req, timeout):
        seen_urls.append(req.full_url)
        return _FakeHttpResponse(
            json.dumps(
                {
                    "code": "Ok",
                    "distances": [[850.2, None, 4120.7]],
                    "durations": [[190.4, 300.0, 560.9]],
                }
            )
        )

    origin = (22.2800, 114.1838)
    dests = [
        (22.2783, 114.1822),
        (22.2773, 114.1653),
        (22.2855, 114.1580),
    ]
    client = OsrmClient(_settings(), opener=opener, token_provider=lambda _aud: "tok-1")
    results = client.table(origin, dests)

    assert len(results) == 3
    assert results[0].distance_source == DISTANCE_SOURCE_OSRM
    assert results[0].distance_m == 850
    assert results[0].duration_s == 190.4

    # Null cell transparently falls back to Haversine while siblings keep OSRM results.
    assert results[1].distance_source == DISTANCE_SOURCE_HAVERSINE
    assert results[1].distance_m == haversine_meters(*origin, *dests[1])
    assert results[1].duration_s is None

    assert results[2].distance_source == DISTANCE_SOURCE_OSRM
    assert results[2].distance_m == 4121
    assert results[2].duration_s == 560.9

    assert "114.183800,22.280000;114.182200,22.278300;114.165300,22.277300;114.158000,22.285500" in seen_urls[0]
    assert "sources=0&destinations=1;2;3&annotations=distance,duration" in seen_urls[0]


def test_table_empty_destinations_makes_no_call() -> None:
    called = False

    def opener(_req, _timeout):
        nonlocal called
        called = True
        raise AssertionError("Should not call HTTP for empty destinations")

    client = OsrmClient(_settings(), opener=opener)
    assert client.table((22.28, 114.18), []) == []
    assert called is False


def test_token_ttl_cache_and_invalidation_on_401() -> None:
    clock = _FakeClock(100.0)
    token_calls = 0

    def provider(audience: str) -> str:
        nonlocal token_calls
        assert audience == "https://osrm-hk.run.app"
        token_calls += 1
        return f"tok-{token_calls}"

    responses: list[Any] = [
        _FakeHttpResponse(json.dumps({"code": "Ok", "routes": [{"distance": 1000, "duration": 100}]})),
        _FakeHttpResponse(json.dumps({"code": "Ok", "routes": [{"distance": 1000, "duration": 100}]})),
        urllib.error.HTTPError("https://osrm-hk.run.app", 401, "Unauthorized", {}, io.BytesIO(b"")),
        _FakeHttpResponse(json.dumps({"code": "Ok", "routes": [{"distance": 1100, "duration": 110}]})),
        _FakeHttpResponse(json.dumps({"code": "Ok", "routes": [{"distance": 1200, "duration": 120}]})),
    ]
    seen_auth: list[str | None] = []

    def opener(req, _timeout):
        seen_auth.append(req.get_header("Authorization"))
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client = OsrmClient(
        _settings(osrm_token_cache_ttl_seconds=300),
        opener=opener,
        token_provider=provider,
        clock=clock,
    )
    assert client.route((22.28, 114.15), (22.29, 114.16)).distance_source == DISTANCE_SOURCE_OSRM
    clock.advance(100.0)
    assert client.route((22.28, 114.15), (22.29, 114.16)).distance_source == DISTANCE_SOURCE_OSRM
    assert token_calls == 1

    # 401 falls back to Haversine and invalidates cache.
    failed = client.route((22.28, 114.15), (22.29, 114.16))
    assert failed.distance_source == DISTANCE_SOURCE_HAVERSINE

    # Next call refreshes token immediately.
    recovered = client.route((22.28, 114.15), (22.29, 114.16))
    assert recovered.distance_source == DISTANCE_SOURCE_OSRM
    assert recovered.distance_m == 1100
    assert token_calls == 2

    # Advance past TTL -> refreshes again.
    clock.advance(301.0)
    after_ttl = client.route((22.28, 114.15), (22.29, 114.16))
    assert after_ttl.distance_m == 1200
    assert token_calls == 3
    assert seen_auth == [
        "Bearer tok-1",
        "Bearer tok-1",
        "Bearer tok-1",
        "Bearer tok-2",
        "Bearer tok-3",
    ]


def test_gcp_metadata_server_identity_token_fetch() -> None:
    seen_reqs: list[tuple[str, dict[str, str], float]] = []

    def opener(req, timeout):
        seen_reqs.append((req.full_url, dict(req.header_items()), timeout))
        if "metadata.google.internal" in req.full_url:
            return _FakeHttpResponse("meta-jwt-token\n")
        return _FakeHttpResponse(json.dumps({"code": "Ok", "routes": [{"distance": 4500, "duration": 480}]}))

    client = OsrmClient(_settings(osrm_timeout_seconds=2.5), opener=opener)
    est = client.route((22.2855, 114.1580), (22.2950, 114.1688))
    assert est.distance_source == DISTANCE_SOURCE_OSRM
    assert len(seen_reqs) == 2

    meta_url, meta_headers, meta_timeout = seen_reqs[0]
    assert "metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity" in meta_url
    assert "audience=https%3A%2F%2Fosrm-hk.run.app" in meta_url
    assert meta_headers.get("Metadata-flavor") == "Google"
    assert meta_timeout == 1.0

    _osrm_url, osrm_headers, _osrm_timeout = seen_reqs[1]
    assert osrm_headers.get("Authorization") == "Bearer meta-jwt-token"


@pytest.mark.parametrize(
    "settings_override,opener_exc_or_body",
    [
        ({"osrm_enabled": False}, AssertionError("must not call HTTP")),
        ({"osrm_base_url": ""}, AssertionError("must not call HTTP")),
        ({}, TimeoutError("timed out")),
        ({}, urllib.error.HTTPError("https://osrm-hk.run.app", 503, "Unavailable", {}, io.BytesIO(b""))),
        ({}, urllib.error.HTTPError("https://osrm-hk.run.app", 500, "Internal Error", {}, io.BytesIO(b""))),
        ({}, urllib.error.URLError("dns failure")),
        ({}, "{not valid json"),
        ({}, json.dumps({"code": "NoRoute", "routes": []})),
        ({}, json.dumps({"code": "Ok", "routes": [{"distance": float("nan"), "duration": 100}]})),
        ({}, json.dumps({"code": "Ok", "routes": [{"distance": -10, "duration": 100}]})),
    ],
)
def test_route_graceful_fallback_to_haversine(settings_override, opener_exc_or_body) -> None:
    def opener(_req, _timeout):
        if isinstance(opener_exc_or_body, Exception):
            raise opener_exc_or_body
        return _FakeHttpResponse(opener_exc_or_body)

    origin = (22.2855, 114.1580)
    dest = (22.2950, 114.1688)
    client = OsrmClient(_settings(**settings_override), opener=opener, token_provider=lambda _a: "t")
    est = client.route(origin, dest)

    assert est.distance_source == DISTANCE_SOURCE_HAVERSINE
    assert est.distance_m == haversine_meters(*origin, *dest)
    assert est.duration_s is None


def test_recommendation_service_osrm_reranks_and_falls_back(tmp_path: Path) -> None:
    empty_catalog_path = tmp_path / "poi.json"
    empty_catalog_path.write_text("[]", encoding="utf-8")
    catalog = PoiCatalog(str(empty_catalog_path))
    now = datetime.now(UTC).isoformat()
    dest_lat, dest_lng = 22.2800, 114.1838
    # CP_NEAR is closer by straight line (~150m), CP_FAR is farther (~450m),
    # but OSRM driving route says CP_NEAR requires a 1200m one-way loop while CP_FAR is 480m.
    region = RegionSnapshot(
        region_id="HK",
        source_snapshot_ts=now,
        processed_at=now,
        source_status="ok",
        carparks=[
            CarparkSnapshot(
                carpark_id="CP_NEAR",
                name="近直線但兜路",
                type="INDOOR",
                lat=22.2813,
                lng=114.1838,
                vacancies=10,
            ),
            CarparkSnapshot(
                carpark_id="CP_FAR",
                name="遠直線但順路",
                type="INDOOR",
                lat=22.2840,
                lng=114.1838,
                vacancies=10,
            ),
        ],
    )

    def ok_opener(_req, _timeout):
        return _FakeHttpResponse(
            json.dumps(
                {
                    "code": "Ok",
                    "distances": [[1200.0, 480.0]],
                    "durations": [[310.0, 110.0]],
                }
            )
        )

    settings = _settings(random_jitter_max_points=0)
    osrm = OsrmClient(settings, opener=ok_opener, token_provider=lambda _a: "tok")
    svc = RecommendationService(
        settings,
        catalog,
        _FakeSnapshots([region]),
        _FakeRepository(),
        jitter=lambda: 0.0,
        osrm_client=osrm,
    )
    req = RecommendRequest(
        session_id="sess-osrm",
        origin_lat=22.27,
        origin_lng=114.18,
        dest_lat=dest_lat,
        dest_lng=dest_lng,
    )
    resp = asyncio.run(svc.recommend(req))

    assert resp["distance_source"] == DISTANCE_SOURCE_OSRM
    assert [c["carpark_id"] for c in resp["cards"]] == ["CP_FAR", "CP_NEAR"]
    assert resp["cards"][0]["distance_meters"] == 480
    assert resp["cards"][0]["duration_seconds"] == 110
    assert resp["cards"][0]["distance_source"] == DISTANCE_SOURCE_OSRM
    assert resp["cards"][1]["distance_meters"] == 1200

    # Timeout falls back seamlessly to Haversine ordering.
    def timeout_opener(_req, _timeout):
        raise TimeoutError("cold start timeout")

    fallback_svc = RecommendationService(
        settings,
        catalog,
        _FakeSnapshots([region]),
        _FakeRepository(),
        jitter=lambda: 0.0,
        osrm_client=OsrmClient(settings, opener=timeout_opener, token_provider=lambda _a: "tok"),
    )
    fallback_resp = asyncio.run(fallback_svc.recommend(req))
    assert fallback_resp["distance_source"] == DISTANCE_SOURCE_HAVERSINE
    assert [c["carpark_id"] for c in fallback_resp["cards"]] == ["CP_NEAR", "CP_FAR"]
    assert fallback_resp["cards"][0]["distance_source"] == DISTANCE_SOURCE_HAVERSINE
    assert "duration_seconds" not in fallback_resp["cards"][0]


def test_utility_lookup_osrm_reranks_and_falls_back(tmp_path: Path) -> None:
    toilets = [
        {
            "id": "T_NEAR",
            "name_tc": "直線近公廁",
            "address_tc": "A",
            "lat": 22.2810,
            "lng": 114.1838,
        },
        {
            "id": "T_FAR",
            "name_tc": "順路公廁",
            "address_tc": "B",
            "lat": 22.2830,
            "lng": 114.1838,
        },
    ]
    (tmp_path / "public_toilets.json").write_text(json.dumps(toilets, ensure_ascii=False), encoding="utf-8")

    def ok_opener(_req, _timeout):
        return _FakeHttpResponse(
            json.dumps(
                {
                    "code": "Ok",
                    "distances": [[900.0, 420.0]],
                    "durations": [[210.0, 95.0]],
                }
            )
        )

    settings = _settings(utility_assets_dir=str(tmp_path))
    svc = UtilityLookupService(
        settings,
        osrm_client=OsrmClient(settings, opener=ok_opener, token_provider=lambda _a: "tok"),
    )
    hit = svc.find_nearest_toilet(22.2800, 114.1838)
    assert hit is not None
    assert hit["id"] == "T_FAR"
    assert hit["distance_m"] == 420
    assert hit["duration_s"] == 95
    assert hit["distance_source"] == DISTANCE_SOURCE_OSRM

    # Disabled OSRM uses Haversine and picks T_NEAR.
    disabled_settings = _settings(utility_assets_dir=str(tmp_path), osrm_enabled=False)
    disabled_svc = UtilityLookupService(disabled_settings)
    fallback_hit = disabled_svc.find_nearest_toilet(22.2800, 114.1838)
    assert fallback_hit is not None
    assert fallback_hit["id"] == "T_NEAR"
    assert fallback_hit["distance_source"] == DISTANCE_SOURCE_HAVERSINE
    assert "duration_s" not in fallback_hit
