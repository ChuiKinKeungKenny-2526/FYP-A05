#!/usr/bin/env python3
"""Hong Kong Golden Route Sanity Test Suite for OSRM endpoints.

Validates any OSRM HTTP endpoint (local container or authenticated Cloud Run)
against 4 Hong Kong ground-truth driving checks before/after deployment.
Uses Python stdlib only. Exits 0 iff all checks pass.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Sequence

_EARTH_RADIUS_METERS = 6_371_000.0

# Ground-truth Hong Kong coordinates (lat, lng).
CENTRAL_IFC = (22.2855, 114.1580)
TST_HARBOUR_CITY = (22.2950, 114.1688)

CWB_TIMES_SQUARE = (22.2783, 114.1822)
CWB_HYSAN_PLACE = (22.2800, 114.1838)

SHATIN_NEW_TOWN_PLAZA = (22.3814, 114.1883)
MONG_KOK_LANGHAM_PLACE = (22.3186, 114.1686)

TABLE_ORIGIN_CWB = CWB_HYSAN_PLACE
TABLE_DESTINATIONS: tuple[tuple[str, tuple[float, float]], ...] = (
    ("Times Square", CWB_TIMES_SQUARE),
    ("Pacific Place Admiralty", (22.2773, 114.1653)),
    ("Central IFC", CENTRAL_IFC),
    ("Wan Chai HKCEC", (22.2833, 114.1731)),
    ("Taikoo Shing Cityplaza", (22.2864, 114.2178)),
)

# Thresholds
CROSS_HARBOUR_MIN_RATIO = 2.5
CROSS_HARBOUR_MIN_M = 4000.0
CROSS_HARBOUR_MAX_M = 9500.0

ONE_WAY_MIN_M = 300.0
ONE_WAY_MAX_M = 3500.0

HIGHWAY_MIN_M = 8000.0
HIGHWAY_MAX_M = 16500.0
HIGHWAY_MIN_DURATION_S = 420.0
HIGHWAY_MAX_DURATION_S = 1800.0

DEFAULT_TIMEOUT_S = 10.0
DEFAULT_TABLE_LATENCY_BUDGET_MS = 3000.0

Fetcher = Callable[[str, dict[str, str], float], tuple[int, dict[str, Any] | None, float, str | None]]


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    haversine_m: float | None
    osrm_distance_m: float | None
    ratio: float | None
    duration_s: float | None
    latency_ms: float
    detail: str


def format_osrm_coord(lat: float, lng: float) -> str:
    """Format a (lat, lng) coordinate pair in OSRM's required lng,lat order."""
    return f"{lng:.6f},{lat:.6f}"


def haversine_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    start_lat, start_lng = math.radians(lat1), math.radians(lng1)
    end_lat, end_lng = math.radians(lat2), math.radians(lng2)
    delta_lat = end_lat - start_lat
    delta_lng = end_lng - start_lng
    value = (
        math.sin(delta_lat / 2.0) ** 2
        + math.cos(start_lat) * math.cos(end_lat) * math.sin(delta_lng / 2.0) ** 2
    )
    clamped = min(1.0, max(0.0, value))
    return _EARTH_RADIUS_METERS * 2.0 * math.atan2(math.sqrt(clamped), math.sqrt(1.0 - clamped))


def _is_positive_finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value) and value > 0.0


def fetch_gcloud_identity_token(audience: str) -> str:
    """Fetch a Cloud Run IAM Identity Token using gcloud CLI."""
    commands = (
        ["gcloud", "auth", "print-identity-token", f"--audiences={audience}"],
        ["gcloud", "auth", "print-identity-token"],
    )
    last_error = "unknown gcloud error"
    for cmd in commands:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
                timeout=15,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("gcloud CLI not found in PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("gcloud auth print-identity-token timed out") from exc
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
        stderr = (proc.stderr or "").strip()
        last_error = stderr or f"gcloud exited with code {proc.returncode}"
    raise RuntimeError(f"Failed to obtain gcloud identity token: {last_error}")


def default_fetcher(
    url: str,
    headers: dict[str, str],
    timeout_s: float,
) -> tuple[int, dict[str, Any] | None, float, str | None]:
    """Perform an HTTP GET returning (status_code, json_payload, latency_ms, error)."""
    request = urllib.request.Request(url, headers=headers, method="GET")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            status = getattr(response, "status", response.getcode())
            raw = response.read()
            latency_ms = (time.perf_counter() - started) * 1000.0
    except urllib.error.HTTPError as exc:
        latency_ms = (time.perf_counter() - started) * 1000.0
        return exc.code, None, latency_ms, f"HTTP {exc.code}: {exc.reason}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        latency_ms = (time.perf_counter() - started) * 1000.0
        return 0, None, latency_ms, f"request error: {exc}"

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return status, None, latency_ms, f"invalid JSON: {exc}"
    if not isinstance(payload, dict):
        return status, None, latency_ms, "JSON response is not an object"
    return status, payload, latency_ms, None


def _build_route_url(base_url: str, origin: tuple[float, float], dest: tuple[float, float]) -> str:
    o_str = format_osrm_coord(origin[0], origin[1])
    d_str = format_osrm_coord(dest[0], dest[1])
    return f"{base_url}/route/v1/driving/{o_str};{d_str}?overview=false"


def _build_table_url(
    base_url: str,
    origin: tuple[float, float],
    destinations: Sequence[tuple[float, float]],
) -> str:
    coords = [format_osrm_coord(origin[0], origin[1])] + [
        format_osrm_coord(lat, lng) for lat, lng in destinations
    ]
    dest_indices = ";".join(str(idx) for idx in range(1, len(destinations) + 1))
    return (
        f"{base_url}/table/v1/driving/{';'.join(coords)}"
        f"?sources=0&destinations={dest_indices}&annotations=distance,duration"
    )


def _extract_route(
    payload: dict[str, Any] | None,
    status: int,
    error: str | None,
) -> tuple[float | None, float | None, str | None]:
    if error is not None:
        return None, None, error
    if status != 200:
        return None, None, f"unexpected HTTP status {status}"
    if payload is None or payload.get("code") != "Ok":
        code = payload.get("code") if isinstance(payload, dict) else None
        return None, None, f"OSRM code={code!r} (expected 'Ok')"
    routes = payload.get("routes")
    if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
        return None, None, "missing routes[0]"
    dist = routes[0].get("distance")
    dur = routes[0].get("duration")
    if not _is_positive_finite(dist):
        return None, None, f"invalid distance={dist!r}"
    if not _is_positive_finite(dur):
        return None, None, f"invalid duration={dur!r}"
    return float(dist), float(dur), None


def run_checks(
    base_url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    table_latency_budget_ms: float = DEFAULT_TABLE_LATENCY_BUDGET_MS,
    fetcher: Fetcher = default_fetcher,
) -> list[CheckResult]:
    base = base_url.rstrip("/")
    req_headers = dict(headers) if headers else {}
    results: list[CheckResult] = []

    # 1. Cross-harbour tunnel check (Central IFC -> TST Harbour City)
    hav1 = haversine_meters(*CENTRAL_IFC, *TST_HARBOUR_CITY)
    status1, payload1, lat1, err1 = fetcher(
        _build_route_url(base, CENTRAL_IFC, TST_HARBOUR_CITY), req_headers, timeout_s
    )
    dist1, dur1, parse_err1 = _extract_route(payload1, status1, err1)
    if parse_err1 is not None or dist1 is None or dur1 is None:
        results.append(
            CheckResult("Cross-harbour tunnel", False, hav1, None, None, None, lat1, parse_err1 or "error")
        )
    else:
        ratio1 = dist1 / hav1 if hav1 > 0 else math.inf
        issues = []
        if ratio1 <= CROSS_HARBOUR_MIN_RATIO:
            issues.append(f"ratio {ratio1:.2f}x <= {CROSS_HARBOUR_MIN_RATIO:.1f}x")
        if not (CROSS_HARBOUR_MIN_M <= dist1 <= CROSS_HARBOUR_MAX_M):
            issues.append(f"distance {dist1:.0f}m outside [{CROSS_HARBOUR_MIN_M:.0f}, {CROSS_HARBOUR_MAX_M:.0f}]m")
        results.append(
            CheckResult(
                "Cross-harbour tunnel",
                not issues,
                hav1,
                dist1,
                ratio1,
                dur1,
                lat1,
                "; ".join(issues) if issues else "OK (uses tunnel)",
            )
        )

    # 2. One-way street routing check (CWB Times Square -> Hysan Place)
    hav2 = haversine_meters(*CWB_TIMES_SQUARE, *CWB_HYSAN_PLACE)
    status2, payload2, lat2, err2 = fetcher(
        _build_route_url(base, CWB_TIMES_SQUARE, CWB_HYSAN_PLACE), req_headers, timeout_s
    )
    dist2, dur2, parse_err2 = _extract_route(payload2, status2, err2)
    if parse_err2 is not None or dist2 is None or dur2 is None:
        results.append(
            CheckResult("One-way street routing", False, hav2, None, None, None, lat2, parse_err2 or "error")
        )
    else:
        ratio2 = dist2 / hav2 if hav2 > 0 else math.inf
        issues = []
        if dist2 <= hav2:
            issues.append(f"distance {dist2:.0f}m <= haversine {hav2:.0f}m")
        if not (ONE_WAY_MIN_M <= dist2 <= ONE_WAY_MAX_M):
            issues.append(f"distance {dist2:.0f}m outside [{ONE_WAY_MIN_M:.0f}, {ONE_WAY_MAX_M:.0f}]m")
        results.append(
            CheckResult(
                "One-way street routing",
                not issues,
                hav2,
                dist2,
                ratio2,
                dur2,
                lat2,
                "; ".join(issues) if issues else "OK (respects one-way)",
            )
        )

    # 3. Cross-district highway check (Sha Tin New Town Plaza -> Mong Kok Langham Place)
    hav3 = haversine_meters(*SHATIN_NEW_TOWN_PLAZA, *MONG_KOK_LANGHAM_PLACE)
    status3, payload3, lat3, err3 = fetcher(
        _build_route_url(base, SHATIN_NEW_TOWN_PLAZA, MONG_KOK_LANGHAM_PLACE), req_headers, timeout_s
    )
    dist3, dur3, parse_err3 = _extract_route(payload3, status3, err3)
    if parse_err3 is not None or dist3 is None or dur3 is None:
        results.append(
            CheckResult("Cross-district highway", False, hav3, None, None, None, lat3, parse_err3 or "error")
        )
    else:
        ratio3 = dist3 / hav3 if hav3 > 0 else math.inf
        issues = []
        if not (HIGHWAY_MIN_M <= dist3 <= HIGHWAY_MAX_M):
            issues.append(f"distance {dist3:.0f}m outside [{HIGHWAY_MIN_M:.0f}, {HIGHWAY_MAX_M:.0f}]m")
        if not (HIGHWAY_MIN_DURATION_S <= dur3 <= HIGHWAY_MAX_DURATION_S):
            issues.append(
                f"duration {dur3:.0f}s outside [{HIGHWAY_MIN_DURATION_S:.0f}, {HIGHWAY_MAX_DURATION_S:.0f}]s"
            )
        results.append(
            CheckResult(
                "Cross-district highway",
                not issues,
                hav3,
                dist3,
                ratio3,
                dur3,
                lat3,
                "; ".join(issues) if issues else "OK",
            )
        )

    # 4. 1-to-N /table batch matrix check (CWB -> 5 HK landmarks/carparks)
    dest_coords = [coord for _, coord in TABLE_DESTINATIONS]
    hav4_avg = sum(haversine_meters(*TABLE_ORIGIN_CWB, *coord) for coord in dest_coords) / len(dest_coords)
    status4, payload4, lat4, err4 = fetcher(
        _build_table_url(base, TABLE_ORIGIN_CWB, dest_coords), req_headers, timeout_s
    )
    expected_n = len(dest_coords)
    if err4 is not None:
        results.append(CheckResult("1-to-5 /table matrix", False, hav4_avg, None, None, None, lat4, err4))
    elif status4 != 200:
        results.append(
            CheckResult("1-to-5 /table matrix", False, hav4_avg, None, None, None, lat4, f"HTTP {status4}")
        )
    elif payload4 is None or payload4.get("code") != "Ok":
        code = payload4.get("code") if isinstance(payload4, dict) else None
        results.append(
            CheckResult(
                "1-to-5 /table matrix",
                False,
                hav4_avg,
                None,
                None,
                None,
                lat4,
                f"OSRM code={code!r} (expected 'Ok')",
            )
        )
    else:
        distances = payload4.get("distances")
        durations = payload4.get("durations")
        issues = []
        avg_dist: float | None = None
        avg_dur: float | None = None
        ratio4: float | None = None

        if (
            not isinstance(distances, list)
            or not distances
            or not isinstance(distances[0], list)
            or len(distances[0]) != expected_n
        ):
            issues.append(f"distances[0] must have length {expected_n}")
        else:
            row_d = distances[0]
            if not all(_is_positive_finite(v) for v in row_d):
                issues.append(f"invalid distance entry in {row_d!r}")
            else:
                avg_dist = sum(float(v) for v in row_d) / expected_n
                ratio4 = avg_dist / hav4_avg if hav4_avg > 0 else math.inf

        if (
            not isinstance(durations, list)
            or not durations
            or not isinstance(durations[0], list)
            or len(durations[0]) != expected_n
        ):
            issues.append(f"durations[0] must have length {expected_n}")
        else:
            row_t = durations[0]
            if not all(_is_positive_finite(v) for v in row_t):
                issues.append(f"invalid duration entry in {row_t!r}")
            else:
                avg_dur = sum(float(v) for v in row_t) / expected_n

        if lat4 > table_latency_budget_ms:
            issues.append(f"latency {lat4:.0f}ms > budget {table_latency_budget_ms:.0f}ms")

        results.append(
            CheckResult(
                "1-to-5 /table matrix",
                not issues,
                hav4_avg,
                avg_dist,
                ratio4,
                avg_dur,
                lat4,
                "; ".join(issues) if issues else "OK (5/5 valid; avg shown)",
            )
        )

    return results


def _fmt_km(meters: float | None) -> str:
    return "-" if meters is None else f"{meters / 1000.0:.2f} km"


def _fmt_ratio(ratio: float | None) -> str:
    return "-" if ratio is None else f"{ratio:.2f}x"


def _fmt_duration(seconds: float | None) -> str:
    return "-" if seconds is None else f"{seconds:.0f} s"


def format_report(results: Sequence[CheckResult]) -> str:
    headers = ("Check", "Status", "Haversine", "OSRM", "Ratio", "Duration", "Latency", "Detail")
    rows = [
        (
            r.name,
            "PASS" if r.passed else "FAIL",
            _fmt_km(r.haversine_m),
            _fmt_km(r.osrm_distance_m),
            _fmt_ratio(r.ratio),
            _fmt_duration(r.duration_s),
            f"{r.latency_ms:.0f} ms",
            r.detail,
        )
        for r in results
    ]
    widths = [len(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            widths[idx] = max(widths[idx], len(cell))

    def render(cols: Sequence[str]) -> str:
        return " | ".join(col.ljust(widths[i]) for i, col in enumerate(cols))

    sep = "-+-".join("-" * w for w in widths)
    lines = [render(headers), sep]
    lines.extend(render(row) for row in rows)
    passed_count = sum(1 for r in results if r.passed)
    lines.append("")
    lines.append(f"Summary: {passed_count}/{len(results)} Hong Kong golden route checks passed.")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate an OSRM endpoint against 4 Hong Kong golden route sanity checks."
    )
    parser.add_argument("--url", required=True, help="Base OSRM URL (e.g. http://127.0.0.1:8080)")
    parser.add_argument("--bearer-token", default=None, help="Explicit Authorization Bearer token")
    parser.add_argument(
        "--use-gcloud-token",
        action="store_true",
        help="Obtain an IAM Identity Token via `gcloud auth print-identity-token`",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_S,
        help=f"Per-request timeout in seconds (default: {DEFAULT_TIMEOUT_S})",
    )
    parser.add_argument(
        "--table-latency-budget-ms",
        type=float,
        default=DEFAULT_TABLE_LATENCY_BUDGET_MS,
        help=f"Maximum allowed latency for /table check in ms (default: {DEFAULT_TABLE_LATENCY_BUDGET_MS})",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    fetcher: Fetcher = default_fetcher,
    gcloud_token_provider: Callable[[str], str] = fetch_gcloud_identity_token,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.bearer_token and args.use_gcloud_token:
        print("Error: --bearer-token and --use-gcloud-token cannot be used together.", file=sys.stderr)
        return 2

    base_url = args.url.strip().rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        print(f"Error: invalid --url {args.url!r}; must start with http:// or https://", file=sys.stderr)
        return 2

    headers: dict[str, str] = {}
    if args.bearer_token:
        headers["Authorization"] = f"Bearer {args.bearer_token.strip()}"
    elif args.use_gcloud_token:
        try:
            token = gcloud_token_provider(base_url)
        except RuntimeError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        headers["Authorization"] = f"Bearer {token}"

    results = run_checks(
        base_url,
        headers=headers,
        timeout_s=args.timeout,
        table_latency_budget_ms=args.table_latency_budget_ms,
        fetcher=fetcher,
    )
    print(format_report(results))
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
