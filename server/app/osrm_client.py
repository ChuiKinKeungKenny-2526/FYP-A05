"""Client for self-hosted Hong Kong OSRM on private Cloud Run with Haversine fallback.

Uses Python stdlib only. Never blocks recommendation or utility lookups when OSRM is
disabled, cold-starting, unreachable, or returns malformed responses.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Literal, Sequence

from .config import Settings

logger = logging.getLogger(__name__)

DISTANCE_SOURCE_OSRM = "osrm"
DISTANCE_SOURCE_HAVERSINE = "haversine"

_EARTH_RADIUS_METERS = 6_371_000.0
_METADATA_IDENTITY_URL = (
    "http://metadata.google.internal/computeMetadata/v1/instance/"
    "service-accounts/default/identity"
)

TokenProvider = Callable[[str], str]
UrlOpener = Callable[[urllib.request.Request, float], Any]


@dataclass(frozen=True)
class RouteEstimate:
    distance_m: int
    duration_s: float | None
    distance_source: Literal["osrm", "haversine"]


def haversine_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    start_lat, start_lng = math.radians(lat1), math.radians(lng1)
    end_lat, end_lng = math.radians(lat2), math.radians(lng2)
    delta_lat = end_lat - start_lat
    delta_lng = end_lng - start_lng
    value = (
        math.sin(delta_lat / 2.0) ** 2
        + math.cos(start_lat) * math.cos(end_lat) * math.sin(delta_lng / 2.0) ** 2
    )
    clamped = min(1.0, max(0.0, value))
    return round(_EARTH_RADIUS_METERS * 2.0 * math.atan2(math.sqrt(clamped), math.sqrt(1.0 - clamped)))


def format_osrm_coord(lat: float, lng: float) -> str:
    """Format (lat, lng) into OSRM's required lng,lat string order."""
    return f"{lng:.6f},{lat:.6f}"


def _is_valid_non_negative_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value) and value >= 0.0


def _default_opener(request: urllib.request.Request, timeout_seconds: float):
    return urllib.request.urlopen(request, timeout=timeout_seconds)


class OsrmClient:
    """Thin OSRM HTTP client with Cloud Run IAM ID token caching and Haversine fallback."""

    def __init__(
        self,
        settings: Settings,
        *,
        opener: UrlOpener | None = None,
        token_provider: TokenProvider | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._base_url = settings.osrm_base_url.strip().rstrip("/")
        self._opener: UrlOpener = opener if opener is not None else _default_opener
        self._token_provider = token_provider
        self._clock = clock
        self._token_lock = threading.Lock()
        self._cached_token: str | None = None
        self._token_expires_at: float = 0.0

    @property
    def is_enabled(self) -> bool:
        return bool(self._settings.osrm_enabled and self._base_url)

    def _haversine_estimate(
        self,
        origin: tuple[float, float],
        destination: tuple[float, float],
    ) -> RouteEstimate:
        return RouteEstimate(
            distance_m=haversine_meters(origin[0], origin[1], destination[0], destination[1]),
            duration_s=None,
            distance_source=DISTANCE_SOURCE_HAVERSINE,
        )

    def _invalidate_token(self) -> None:
        with self._token_lock:
            self._cached_token = None
            self._token_expires_at = 0.0

    def _fetch_metadata_identity_token(self, audience: str) -> str:
        encoded_aud = urllib.parse.quote(audience, safe="")
        url = f"{_METADATA_IDENTITY_URL}?audience={encoded_aud}&format=full"
        request = urllib.request.Request(
            url,
            headers={"Metadata-Flavor": "Google"},
            method="GET",
        )
        timeout = min(1.0, self._settings.osrm_timeout_seconds)
        with self._opener(request, timeout) as response:
            token = response.read().decode("utf-8").strip()
        if not token:
            raise ValueError("GCP metadata server returned an empty identity token")
        return token

    def _get_auth_token(self) -> str | None:
        if self._token_provider is None and (
            not self._settings.osrm_use_gcp_metadata_token
            or not self._base_url.startswith("https://")
        ):
            return None

        now = self._clock()
        with self._token_lock:
            if self._cached_token is not None and now < self._token_expires_at:
                return self._cached_token

        try:
            if self._token_provider is not None:
                token = self._token_provider(self._base_url).strip()
            else:
                token = self._fetch_metadata_identity_token(self._base_url)
        except Exception as error:
            logger.warning("Failed to fetch Cloud Run identity token for OSRM: %s", error)
            return None

        if not token:
            return None

        with self._token_lock:
            self._cached_token = token
            self._token_expires_at = self._clock() + self._settings.osrm_token_cache_ttl_seconds
        return token

    def _request_json(self, path_and_query: str) -> dict[str, Any]:
        url = f"{self._base_url}{path_and_query}"
        headers = {"Accept": "application/json"}
        token = self._get_auth_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with self._opener(request, self._settings.osrm_timeout_seconds) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                self._invalidate_token()
            raise

        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("OSRM response must be a JSON object")
        return payload

    def route(
        self,
        origin: tuple[float, float],
        destination: tuple[float, float],
    ) -> RouteEstimate:
        if not self.is_enabled:
            return self._haversine_estimate(origin, destination)

        o_coord = format_osrm_coord(origin[0], origin[1])
        d_coord = format_osrm_coord(destination[0], destination[1])
        path = f"/route/v1/driving/{o_coord};{d_coord}?overview=false"

        try:
            payload = self._request_json(path)
        except Exception as error:
            logger.warning("OSRM /route failed; falling back to Haversine: %s", error)
            return self._haversine_estimate(origin, destination)

        if payload.get("code") != "Ok":
            logger.warning("OSRM /route returned code=%r; falling back to Haversine", payload.get("code"))
            return self._haversine_estimate(origin, destination)

        routes = payload.get("routes")
        if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
            logger.warning("OSRM /route missing routes[0]; falling back to Haversine")
            return self._haversine_estimate(origin, destination)

        dist = routes[0].get("distance")
        dur = routes[0].get("duration")
        if not _is_valid_non_negative_number(dist) or not _is_valid_non_negative_number(dur):
            logger.warning("OSRM /route returned invalid distance/duration (%r, %r)", dist, dur)
            return self._haversine_estimate(origin, destination)

        return RouteEstimate(
            distance_m=round(float(dist)),
            duration_s=round(float(dur), 1),
            distance_source=DISTANCE_SOURCE_OSRM,
        )

    def table(
        self,
        origin: tuple[float, float],
        destinations: Sequence[tuple[float, float]],
    ) -> list[RouteEstimate]:
        if not destinations:
            return []
        if not self.is_enabled:
            return [self._haversine_estimate(origin, dest) for dest in destinations]

        coords = [format_osrm_coord(origin[0], origin[1])] + [
            format_osrm_coord(lat, lng) for lat, lng in destinations
        ]
        dest_indices = ";".join(str(idx) for idx in range(1, len(destinations) + 1))
        path = (
            f"/table/v1/driving/{';'.join(coords)}"
            f"?sources=0&destinations={dest_indices}&annotations=distance,duration"
        )

        try:
            payload = self._request_json(path)
        except Exception as error:
            logger.warning("OSRM /table failed; falling back to Haversine: %s", error)
            return [self._haversine_estimate(origin, dest) for dest in destinations]

        if payload.get("code") != "Ok":
            logger.warning("OSRM /table returned code=%r; falling back to Haversine", payload.get("code"))
            return [self._haversine_estimate(origin, dest) for dest in destinations]

        distances = payload.get("distances")
        durations = payload.get("durations")
        expected_n = len(destinations)
        if (
            not isinstance(distances, list)
            or not distances
            or not isinstance(distances[0], list)
            or len(distances[0]) != expected_n
            or not isinstance(durations, list)
            or not durations
            or not isinstance(durations[0], list)
            or len(durations[0]) != expected_n
        ):
            logger.warning("OSRM /table returned malformed matrix; falling back to Haversine")
            return [self._haversine_estimate(origin, dest) for dest in destinations]

        results: list[RouteEstimate] = []
        for dest, dist, dur in zip(destinations, distances[0], durations[0], strict=True):
            if _is_valid_non_negative_number(dist) and _is_valid_non_negative_number(dur):
                results.append(
                    RouteEstimate(
                        distance_m=round(float(dist)),
                        duration_s=round(float(dur), 1),
                        distance_source=DISTANCE_SOURCE_OSRM,
                    )
                )
            else:
                results.append(self._haversine_estimate(origin, dest))
        return results

    async def route_async(
        self,
        origin: tuple[float, float],
        destination: tuple[float, float],
    ) -> RouteEstimate:
        return await asyncio.to_thread(self.route, origin, destination)

    async def table_async(
        self,
        origin: tuple[float, float],
        destinations: Sequence[tuple[float, float]],
    ) -> list[RouteEstimate]:
        return await asyncio.to_thread(self.table, origin, destinations)
