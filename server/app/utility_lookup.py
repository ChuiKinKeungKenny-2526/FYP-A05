"""In-memory lookup for HK public utility static datasets and on-demand HA A&E wait times."""

from __future__ import annotations

import json
import logging
import math
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .config import Settings
from .osrm_client import DISTANCE_SOURCE_HAVERSINE, OsrmClient, RouteEstimate
from .voice_intent_schema import VoiceIntent

logger = logging.getLogger(__name__)

DEFAULT_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_EARTH_RADIUS_METERS = 6_371_000
_DATASET_FILES = {
    "toilets": "public_toilets.json",
    "aeds": "aed_locations.json",
    "ev_chargers": "ev_chargers.json",
    "petrol": "petrol_stations.json",
    "lpg": "lpg_stations.json",
    "gpa_carparks": "gpa_carparks.json",
    "ha_hospitals": "ha_ae_hospitals.json",
}
_TOILET_PETROL_PAIR_MAX_METERS = 500
_AED_STREET_LEVEL_BAND_METERS = 150


def haversine_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    start_lat, start_lng = math.radians(lat1), math.radians(lng1)
    end_lat, end_lng = math.radians(lat2), math.radians(lng2)
    delta_lat = end_lat - start_lat
    delta_lng = end_lng - start_lng
    value = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(start_lat) * math.cos(end_lat) * math.sin(delta_lng / 2) ** 2
    )
    clamped = min(1.0, max(0.0, value))
    return round(_EARTH_RADIUS_METERS * 2 * math.atan2(math.sqrt(clamped), math.sqrt(1 - clamped)))


def _resolve_assets_dir(configured_dir: str) -> Path:
    path = Path(configured_dir)
    if path.is_absolute():
        return path
    candidates = (
        Path(__file__).resolve().parents[1] / path,  # server/<configured_dir>
        Path(__file__).resolve().parents[2] / path,  # <repo_root>/<configured_dir>
        Path.cwd() / path,
    )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[1]


def _normalize_hospital_name(value: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKC", value).casefold() if ch.isalnum()
    )


def _default_ha_fetcher(url: str, timeout_seconds: float, headers: dict[str, str]) -> Any:
    request = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        return json.loads(response.read().decode("utf-8"))


def _has_valid_coords(record: dict[str, Any]) -> bool:
    lat = record.get("lat")
    lng = record.get("lng")
    return isinstance(lat, (int, float)) and isinstance(lng, (int, float))


class UtilityLookupService:
    """Caches the 7 static utility JSON datasets and fetches HA A&E wait times on demand."""

    def __init__(
        self,
        settings: Settings,
        *,
        ha_fetcher: Callable[[str, float, dict[str, str]], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        osrm_client: OsrmClient | None = None,
    ) -> None:
        self._settings = settings
        self._ha_fetcher = ha_fetcher if ha_fetcher is not None else _default_ha_fetcher
        self._clock = clock
        self._osrm_client = osrm_client if osrm_client is not None else OsrmClient(settings)
        self._assets_dir = _resolve_assets_dir(settings.utility_assets_dir)

        self._datasets: dict[str, list[dict[str, Any]]] = {
            key: self._load_json_list(filename) for key, filename in _DATASET_FILES.items()
        }

        self._ha_cache_payload: dict[str, dict[str, Any]] | None = None
        self._ha_cache_fetched_at: float | None = None

    @property
    def assets_dir(self) -> Path:
        return self._assets_dir

    def dataset_counts(self) -> dict[str, int]:
        return {key: len(records) for key, records in self._datasets.items()}

    def _load_json_list(self, filename: str) -> list[dict[str, Any]]:
        path = self._assets_dir / filename
        if not path.is_file():
            logger.warning("Utility dataset file missing: %s", path)
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            logger.warning("Failed to load utility dataset %s: %s", path, error)
            return []
        if not isinstance(data, list):
            logger.warning("Utility dataset %s is not a JSON list", path)
            return []
        return [item for item in data if isinstance(item, dict) and _has_valid_coords(item)]

    def _rank_shortlist(
        self,
        key: str,
        lat: float,
        lng: float,
        *,
        shortlist_size: int = 5,
    ) -> list[tuple[dict[str, Any], RouteEstimate]]:
        records = self._datasets.get(key, ())
        if not records:
            return []
        ranked = [
            (haversine_meters(lat, lng, float(r["lat"]), float(r["lng"])), r)
            for r in records
        ]
        ranked.sort(key=lambda pair: pair[0])
        shortlist = ranked[:shortlist_size]
        if self._osrm_client.is_enabled:
            estimates = self._osrm_client.table(
                (lat, lng),
                [(float(r["lat"]), float(r["lng"])) for _, r in shortlist],
            )
            return [(r, est) for (_, r), est in zip(shortlist, estimates, strict=True)]
        return [
            (
                r,
                RouteEstimate(
                    distance_m=dist,
                    duration_s=None,
                    distance_source=DISTANCE_SOURCE_HAVERSINE,
                ),
            )
            for dist, r in shortlist
        ]

    @staticmethod
    def _apply_route_metadata(result: dict[str, Any], estimate: RouteEstimate) -> dict[str, Any]:
        result["distance_m"] = estimate.distance_m
        result["distance_source"] = estimate.distance_source
        if estimate.duration_s is not None:
            result["duration_s"] = round(estimate.duration_s)
        return result

    def _nearest_record(
        self,
        key: str,
        lat: float,
        lng: float,
    ) -> tuple[dict[str, Any], RouteEstimate] | None:
        shortlist = self._rank_shortlist(key, lat, lng, shortlist_size=5)
        if not shortlist:
            return None
        return min(shortlist, key=lambda pair: pair[1].distance_m)

    def find_nearest_toilet(self, lat: float, lng: float) -> dict[str, Any] | None:
        hit = self._nearest_record("toilets", lat, lng)
        if hit is None:
            return None
        record, estimate = hit
        result: dict[str, Any] = {
            "kind": "toilet",
            "id": record.get("id"),
            "name": record.get("name_tc") or record.get("name") or "",
            "address": record.get("address_tc") or "",
            "district": record.get("district"),
            "lat": float(record["lat"]),
            "lng": float(record["lng"]),
            "accessible": record.get("accessible"),
            "universal": record.get("universal"),
            "toilet_type": record.get("toilet_type"),
            "opening_hours_tc": record.get("opening_hours_tc"),
            "source": record.get("source"),
        }
        self._apply_route_metadata(result, estimate)
        petrol_name = record.get("nearest_petrol_name")
        petrol_m = record.get("nearest_petrol_m")
        if (
            petrol_name
            and isinstance(petrol_m, (int, float))
            and petrol_m <= _TOILET_PETROL_PAIR_MAX_METERS
        ):
            result["nearest_petrol_id"] = record.get("nearest_petrol_id")
            result["nearest_petrol_name"] = petrol_name
            result["nearest_petrol_m"] = int(round(petrol_m))
        return result

    def find_nearest_aed(
        self,
        lat: float,
        lng: float,
        *,
        street_level_band_m: int = _AED_STREET_LEVEL_BAND_METERS,
    ) -> dict[str, Any] | None:
        shortlist = self._rank_shortlist("aeds", lat, lng, shortlist_size=8)
        if not shortlist:
            return None

        min_dist = min(est.distance_m for _, est in shortlist)

        # Prefer street_level=True AEDs within the same distance band for quick driver access.
        band_street = [
            (r, est)
            for r, est in shortlist
            if est.distance_m <= min_dist + street_level_band_m and r.get("street_level") is True
        ]
        if band_street:
            record, estimate = min(band_street, key=lambda pair: pair[1].distance_m)
        else:
            record, estimate = min(shortlist, key=lambda pair: pair[1].distance_m)

        return self._apply_route_metadata(
            {
                "kind": "aed",
                "id": record.get("id"),
                "name": record.get("name_tc") or "",
                "address": record.get("address_tc") or "",
                "detail_location": record.get("detail_location") or "",
                "street_level": bool(record.get("street_level")),
                "service_hours": record.get("service_hours"),
                "lat": float(record["lat"]),
                "lng": float(record["lng"]),
            },
            estimate,
        )

    def find_nearest_ev_charger(self, lat: float, lng: float) -> dict[str, Any] | None:
        hit = self._nearest_record("ev_chargers", lat, lng)
        if hit is None:
            return None
        record, estimate = hit
        return self._apply_route_metadata(
            {
                "kind": "ev_charger",
                "id": record.get("id"),
                "name": record.get("name_tc") or "",
                "address": record.get("address_tc") or "",
                "district": record.get("district"),
                "lat": float(record["lat"]),
                "lng": float(record["lng"]),
                "speeds": record.get("speeds") or {},
                "plugs": record.get("plugs") or [],
                "total": record.get("total"),
            },
            estimate,
        )

    def find_nearest_petrol(self, lat: float, lng: float) -> dict[str, Any] | None:
        hit = self._nearest_record("petrol", lat, lng)
        if hit is None:
            return None
        record, estimate = hit
        return self._apply_route_metadata(
            {
                "kind": "petrol",
                "id": record.get("id"),
                "name": record.get("name") or record.get("name_tc") or "",
                "address": record.get("address") or "",
                "brand": record.get("brand"),
                "region": record.get("region"),
                "lat": float(record["lat"]),
                "lng": float(record["lng"]),
            },
            estimate,
        )

    def find_nearest_lpg(self, lat: float, lng: float) -> dict[str, Any] | None:
        hit = self._nearest_record("lpg", lat, lng)
        if hit is None:
            return None
        record, estimate = hit
        return self._apply_route_metadata(
            {
                "kind": "lpg",
                "id": record.get("id"),
                "name": record.get("name_tc") or "",
                "district": record.get("district"),
                "company_tc": record.get("company_tc"),
                "company_en": record.get("company_en"),
                "dedicated_site": bool(record.get("dedicated_site")),
                "lat": float(record["lat"]),
                "lng": float(record["lng"]),
            },
            estimate,
        )

    def find_nearest_gpa_carpark(self, lat: float, lng: float) -> dict[str, Any] | None:
        hit = self._nearest_record("gpa_carparks", lat, lng)
        if hit is None:
            return None
        record, estimate = hit
        return self._apply_route_metadata(
            {
                "kind": "gpa_carpark",
                "id": record.get("id"),
                "name": record.get("name_tc") or "",
                "address": record.get("address_tc") or "",
                "district": record.get("district"),
                "height_limit_m": record.get("height_limit_m"),
                "height_limit_note": record.get("height_limit_note"),
                "is_24h": bool(record.get("is_24h")),
                "night_open": bool(record.get("night_open")),
                "weekend_open": bool(record.get("weekend_open")),
                "opening_hours_tc": record.get("opening_hours_tc"),
                "lat": float(record["lat"]),
                "lng": float(record["lng"]),
            },
            estimate,
        )

    def _get_ha_ae_wait_times(self) -> tuple[dict[str, dict[str, Any]] | None, str | None]:
        now = self._clock()
        ttl = self._settings.ha_ae_cache_ttl_seconds
        if (
            self._ha_cache_payload is not None
            and self._ha_cache_fetched_at is not None
            and (now - self._ha_cache_fetched_at) < ttl
        ):
            return self._ha_cache_payload, None

        headers = {
            "User-Agent": DEFAULT_BROWSER_USER_AGENT,
            "Accept": "application/json",
        }
        try:
            payload = self._ha_fetcher(
                self._settings.ha_ae_wait_time_url,
                self._settings.ha_ae_fetch_timeout_seconds,
                headers,
            )
        except urllib.error.HTTPError as error:
            logger.warning("HA A&E API returned HTTP %s", error.code)
            return None, f"http_{error.code}"
        except TimeoutError:
            logger.warning("HA A&E API timed out")
            return None, "timeout"
        except urllib.error.URLError as error:
            reason = "timeout" if isinstance(error.reason, TimeoutError) else "network_error"
            logger.warning("HA A&E API URL error: %s", error.reason)
            return None, reason
        except (OSError, ValueError) as error:
            logger.warning("HA A&E API fetch/parse failed: %s", error)
            return None, "upstream_error"

        parsed = _index_ha_wait_times(payload)
        if parsed is None:
            return None, "invalid_payload"

        # Cache only successful fetches so transient errors can recover immediately.
        self._ha_cache_payload = parsed
        self._ha_cache_fetched_at = now
        return parsed, None

    def find_nearest_ae_hospital(self, lat: float, lng: float) -> dict[str, Any] | None:
        hit = self._nearest_record("ha_hospitals", lat, lng)
        if hit is None:
            return None
        record, estimate = hit

        name_tc = record.get("name_tc") or ""
        name_en = record.get("name_en") or ""
        result: dict[str, Any] = {
            "kind": "ae_hospital",
            "id": record.get("id"),
            "code": record.get("code"),
            "name": name_tc,
            "name_en": name_en,
            "address": record.get("address_tc") or "",
            "district": record.get("district"),
            "cluster_tc": record.get("cluster_tc"),
            "lat": float(record["lat"]),
            "lng": float(record["lng"]),
            "wait_time_status": "unavailable",
            "wait_time_summary": None,
            "wait_time_details": None,
            "wait_time_updated_at": None,
            "wait_time_error": None,
        }
        self._apply_route_metadata(result, estimate)

        wait_map, error_code = self._get_ha_ae_wait_times()
        if wait_map is None:
            result["wait_time_error"] = error_code or "unavailable"
            return result

        entry = None
        for candidate_name in (name_tc, name_en):
            if candidate_name:
                key = _normalize_hospital_name(candidate_name)
                if key in wait_map:
                    entry = wait_map[key]
                    break
        if entry is None:
            result["wait_time_error"] = "hospital_not_in_feed"
            return result

        summary = entry.get("t45p50") or entry.get("topWait") or entry.get("t3p50")
        if summary:
            result["wait_time_status"] = "ok"
            result["wait_time_summary"] = str(summary)
        else:
            result["wait_time_error"] = "missing_wait_value"

        details = {
            key: entry[key]
            for key in ("t1wt", "manageT1case", "t2wt", "manageT2case", "t3p50", "t3p95", "t45p50", "t45p95", "topWait")
            if key in entry and entry[key] is not None
        }
        result["wait_time_details"] = details or None
        result["wait_time_updated_at"] = entry.get("updateTime") or entry.get("topUpdateTime")
        return result

    def lookup_for_intent(self, intent: VoiceIntent, lat: float, lng: float) -> dict[str, Any] | None:
        if intent == VoiceIntent.FIND_TOILET:
            return self.find_nearest_toilet(lat, lng)
        if intent == VoiceIntent.FIND_AED:
            return self.find_nearest_aed(lat, lng)
        if intent == VoiceIntent.FIND_EV_CHARGER:
            return self.find_nearest_ev_charger(lat, lng)
        if intent == VoiceIntent.FIND_PETROL:
            return self.find_nearest_petrol(lat, lng)
        if intent == VoiceIntent.FIND_LPG:
            return self.find_nearest_lpg(lat, lng)
        if intent == VoiceIntent.FIND_AE_HOSPITAL:
            return self.find_nearest_ae_hospital(lat, lng)
        return None


def _index_ha_wait_times(payload: Any) -> dict[str, dict[str, Any]] | None:
    if not isinstance(payload, dict):
        return None
    rows = payload.get("waitTime")
    if not isinstance(rows, list):
        return None
    top_update_time = payload.get("updateTime")
    indexed: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        hosp_name = row.get("hospName")
        if not isinstance(hosp_name, str) or not hosp_name.strip():
            continue
        entry = dict(row)
        if top_update_time and "updateTime" not in entry:
            entry["topUpdateTime"] = top_update_time
        indexed[_normalize_hospital_name(hosp_name)] = entry
    return indexed
