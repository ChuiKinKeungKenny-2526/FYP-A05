#!/usr/bin/env python3
"""Build Hong Kong P0-P2 public utility static datasets into assets/utility/.

Pure Python 3.11+ standard library only. TLS verification is always enabled.
Outputs compact UTF-8 JSON (separators=(',', ':')) with WGS84 coordinates
validated inside Hong Kong bounds and rounded to 5 decimal places.

Usage:
  python3 tools/datasets/build_utility_datasets.py --output-dir assets/utility --strict
"""

from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import io
import json
import math
import os
import re
import ssl
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

SCHEMA_VERSION = 1
USER_AGENT = (
    "FYP-A05-HK-Utility-DatasetBuilder/1.0 "
    "(+https://github.com/ChuiKinKeungKenny-2526/FYP-A05)"
)

HK_LAT_MIN = 22.10
HK_LAT_MAX = 22.60
HK_LNG_MIN = 113.80
HK_LNG_MAX = 114.50

EARTH_RADIUS_M = 6371008.8
PETROL_PAIR_RADIUS_M = 500.0
FEHD_MERGE_RADIUS_M = 150.0
EXPECTED_HA_AE_COUNT = 18

URLS: dict[str, str] = {
    "ev_chargers": (
        "https://portal.csdi.gov.hk/server/services/common/"
        "epd_rcd_1631080339740_69941/MapServer/WFSServer"
        "?service=wfs&version=2.0.0&request=GetFeature"
        "&typeNames=csdi:geotagging&outputFormat=geojson"
    ),
    "fehd_facilities": (
        "https://portal.csdi.gov.hk/server/services/common/"
        "fehd_rcd_1629969687926_30590/MapServer/WFSServer"
        "?service=wfs&version=2.0.0&request=GetFeature"
        "&typeNames=csdi:FEHD_FACI&outputFormat=geojson"
    ),
    "afcd_toilets": (
        "https://portal.csdi.gov.hk/server/services/common/"
        "afcd_rcd_1635136427551_29173/MapServer/WFSServer"
        "?service=wfs&version=2.0.0&request=GetFeature"
        "&typeNames=csdi:Toilets_Toilets_Ext_GDB&outputFormat=geojson"
    ),
    "petrol_stations": (
        "https://portal.csdi.gov.hk/server/services/common/"
        "hkfsd_rcd_1729647881784_66175/MapServer/WFSServer"
        "?service=wfs&version=2.0.0&request=GetFeature"
        "&typeNames=csdi:PetrolFillingStation&outputFormat=geojson"
    ),
    "lpg_stations": (
        "https://www.emsd.gov.hk/filemanager/en/content_268/"
        "dataset/lpg_filling_station.csv"
    ),
    "gpa_csdi": (
        "https://portal.csdi.gov.hk/server/services/common/"
        "gpa_rcd_1633339555031_86884/MapServer/WFSServer"
        "?service=wfs&version=2.0.0&request=GetFeature"
        "&typeNames=csdi:geotagging&outputFormat=geojson"
    ),
    "gpa_csv": "https://www.gpa.gov.hk/doc/psi/ds/psi-t-cp_TC.csv",
    "aed_csv": "https://es.hkfsd.gov.hk/aed_api/export_aed.php?lang=TC",
    "ha_hospitals": "https://www.ha.org.hk/opendata/facility-hosp.json",
    "ha_ae_csdi": (
        "https://portal.csdi.gov.hk/server/services/common/"
        "fhb_rcd_1636947932221_94410/MapServer/WFSServer"
        "?service=wfs&version=2.0.0&request=GetFeature"
        "&typeNames=csdi:geotagging&outputFormat=geojson"
    ),
}

EV_PLUG_FIELDS: list[tuple[str, str, str]] = [
    ("standard", "STANDARD_BS1363_no", "BS1363"),
    ("medium", "MEDIUM_CCS_DC_COMBO_no", "CCS_DC_COMBO"),
    ("medium", "MEDIUM_IEC62196_no", "IEC62196"),
    ("medium", "MEDIUM_SAEJ1772_no", "SAEJ1772"),
    ("medium", "MEDIUM_GB_T20234_2_AC__no", "GB_T20234_2_AC"),
    ("medium", "MEDIUM_OTHERS_no", "OTHERS"),
    ("quick", "QUICK_CHAdeMO_no", "CHAdeMO"),
    ("quick", "QUICK_CCS_DC_COMBO_no", "CCS_DC_COMBO"),
    ("quick", "QUICK_IEC62196_no", "IEC62196"),
    ("quick", "QUICK_GB_T20234_3_DC__no", "GB_T20234_3_DC"),
    ("quick", "QUICK_OTHERS_no", "OTHERS"),
    ("fast", "FAST_CHAdeMO_no", "CHAdeMO"),
    ("fast", "FAST_CCS_DC_COMBO_no", "CCS_DC_COMBO"),
    ("fast", "FAST_GB_T20234_3_DC__no", "GB_T20234_3_DC"),
    ("fast", "FAST_OTHERS_no", "OTHERS"),
]

PETROL_BRANDS: list[tuple[str, str]] = [
    ("petrochina", "PetroChina"),
    ("sinopec", "Sinopec"),
    ("caltex", "Caltex"),
    ("shell", "Shell"),
    ("feoso", "Feoso"),
    ("mobil", "Mobil"),
    ("esso", "Esso"),
    ("bp", "BP"),
]

FEHD_PUBLIC_TOILET_EN = "PUBLIC TOILETS"
FEHD_ACCESSIBLE_EN = "ACCESSIBLE UNISEX TOILETS"
FEHD_UNIVERSAL_EN = "UNIVERSAL TOILETS"
FEHD_PUBLIC_TOILET_TC = "公廁"
FEHD_ACCESSIBLE_TC = "暢通易達洗手間"
FEHD_UNIVERSAL_TC = "通用洗手間"

AFCD_TYPE_MAP: dict[str, str] = {
    "沖水式廁所": "沖水",
    "旱廁": "旱廁",
    "流動廁所": "流動",
}

HA_HOSPITAL_DISTRICT_MAP: dict[str, str] = {
    "東區尤德夫人那打素醫院": "東區",
    "律敦治醫院": "灣仔區",
    "長洲醫院": "離島區",
    "瑪麗醫院": "南區",
    "廣華醫院": "油尖旺區",
    "伊利沙伯醫院": "油尖旺區",
    "將軍澳醫院": "西貢區",
    "基督教聯合醫院": "觀塘區",
    "明愛醫院": "深水埗區",
    "北大嶼山醫院": "離島區",
    "瑪嘉烈醫院": "葵青區",
    "仁濟醫院": "荃灣區",
    "雅麗氏何妙齡那打素醫院": "大埔區",
    "北區醫院": "北區",
    "威爾斯親王醫院": "沙田區",
    "博愛醫院": "元朗區",
    "天水圍醫院": "元朗區",
    "屯門醫院": "屯門區",
}

_FLOOR_TOKEN_RE = re.compile(r"\b(?:[0-9]+|B|G|LG|UG)/F\b", re.IGNORECASE)
_PLAIN_HEIGHT_RE = re.compile(r"^\d+(?:\.\d+)?$")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


class DatasetBuildError(RuntimeError):
    """Raised when fetching, parsing, or validating a dataset fails."""


@dataclass(frozen=True)
class BuiltDataset:
    filename: str
    records: list[dict[str, Any]]
    source_url: str
    extra_source_urls: tuple[str, ...] = ()
    dropped: int = 0


def clean_text(value: Any) -> str:
    """Apply NFKC normalization and collapse internal whitespace."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    return re.sub(r"\s+", " ", text).strip()


def validate_hk_coord(lat: Any, lng: Any) -> tuple[float, float] | None:
    """Validate WGS84 coordinates fall within Hong Kong bounds and round to 5 dp."""
    try:
        lat_f = float(lat)
        lng_f = float(lng)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat_f) and math.isfinite(lng_f)):
        return None
    if not (HK_LAT_MIN <= lat_f <= HK_LAT_MAX and HK_LNG_MIN <= lng_f <= HK_LNG_MAX):
        return None
    return (round(lat_f, 5), round(lng_f, 5))


def extract_geojson_point(feature: dict[str, Any]) -> tuple[float, float] | None:
    """Extract and validate WGS84 (lat, lng) from a GeoJSON Point/MultiPoint geometry."""
    geom = feature.get("geometry")
    if not isinstance(geom, dict):
        return None
    gtype = geom.get("type")
    coords = geom.get("coordinates")
    if gtype == "Point" and isinstance(coords, (list, tuple)) and len(coords) >= 2:
        lng, lat = coords[0], coords[1]
        return validate_hk_coord(lat, lng)
    if (
        gtype == "MultiPoint"
        and isinstance(coords, list)
        and coords
        and isinstance(coords[0], (list, tuple))
        and len(coords[0]) >= 2
    ):
        lng, lat = coords[0][0], coords[0][1]
        return validate_hk_coord(lat, lng)
    return None


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in metres between two WGS84 coordinates."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = (
        math.sin(dp / 2.0) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    )
    a = min(1.0, max(0.0, a))
    return 2.0 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def compact_json_bytes(obj: Any) -> bytes:
    """Serialize JSON compactly in UTF-8 without ASCII escaping."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_nonneg_int(value: Any) -> int:
    text = clean_text(value)
    if not text or text == "-":
        return 0
    try:
        num = int(float(text))
    except ValueError:
        return 0
    return num if num > 0 else 0


def _id_sort_key(item: dict[str, Any]) -> tuple[str, int, str]:
    raw_id = str(item.get("id", ""))
    prefix, _, tail = raw_id.partition(":")
    try:
        return (prefix, int(tail), raw_id)
    except ValueError:
        return (prefix, sys.maxsize, raw_id)


def fetch_bytes(url: str, timeout: float = 45.0, retries: int = 3) -> bytes:
    """Fetch raw bytes from URL with explicit User-Agent, TLS verification, and retries."""
    ctx = ssl.create_default_context()
    last_exc: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if status >= 400:
                    raise urllib.error.HTTPError(
                        url, status, f"HTTP {status}", resp.headers, None
                    )
                return resp.read()
        except urllib.error.HTTPError as exc:
            last_exc = exc
            retryable = exc.code == 429 or 500 <= exc.code < 600
            if not retryable or attempt + 1 >= retries:
                break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt + 1 >= retries:
                break
        time.sleep(2**attempt)
    raise DatasetBuildError(f"Failed to fetch {url}: {last_exc!r}")


def _decode_json(raw: bytes, label: str, url: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except Exception as exc:
        raise DatasetBuildError(f"Invalid JSON for {label} ({url}): {exc}") from exc


def _decode_csv_rows(raw: bytes, label: str, url: str) -> list[dict[str, str]]:
    try:
        text = raw.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        return list(reader)
    except Exception as exc:
        raise DatasetBuildError(f"Invalid CSV for {label} ({url}): {exc}") from exc


# ------------------------------------------------------------------ 1. EV chargers
def parse_ev_chargers(geojson: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    features = geojson.get("features")
    if not isinstance(features, list):
        raise DatasetBuildError("ev_chargers GeoJSON missing 'features' list")

    records: list[dict[str, Any]] = []
    dropped = 0
    for feat in features:
        coord = extract_geojson_point(feat)
        if coord is None:
            dropped += 1
            continue
        lat, lng = coord
        props = feat.get("properties") or {}
        oid = props.get("OBJECTID")
        if oid is None:
            gml_id = clean_text(props.get("GmlID"))
            oid = gml_id.split(".")[-1] if gml_id else f"{lat:.5f}_{lng:.5f}"

        speeds: dict[str, int] = {}
        plugs: set[str] = set()
        total = 0
        for speed, field, plug_name in EV_PLUG_FIELDS:
            count = parse_nonneg_int(props.get(field))
            if count > 0:
                speeds[speed] = speeds.get(speed, 0) + count
                plugs.add(plug_name)
                total += count

        records.append(
            {
                "id": f"ev:{oid}",
                "name_tc": clean_text(props.get("LOCATION_TC")),
                "address_tc": clean_text(props.get("ADDRESS_TC")),
                "district": clean_text(props.get("NAME_OF_DISTRICT_COUNCIL_DISTRICT_TC")),
                "lat": lat,
                "lng": lng,
                "speeds": speeds,
                "plugs": sorted(plugs),
                "total": total,
            }
        )

    records.sort(key=_id_sort_key)
    return records, dropped


# ------------------------------------------------------------------ 2. Petrol stations
def infer_petrol_brand(address: str) -> str | None:
    lower = address.lower()
    for needle, label in PETROL_BRANDS:
        if re.search(rf"\b{re.escape(needle)}\b", lower):
            return label
    return None


def parse_petrol_stations(geojson: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """Parse FSD Licensed Petrol Filling Stations using geometry WGS84 ONLY."""
    features = geojson.get("features")
    if not isinstance(features, list):
        raise DatasetBuildError("petrol_stations GeoJSON missing 'features' list")

    records: list[dict[str, Any]] = []
    dropped = 0
    for feat in features:
        # MUST read WGS84 [lng, lat] from geometry.coordinates, NOT HK1980 northing/easting.
        coord = extract_geojson_point(feat)
        if coord is None:
            dropped += 1
            continue
        lat, lng = coord
        props = feat.get("properties") or {}
        oid = props.get("OBJECTID")
        if oid is None:
            gml_id = clean_text(props.get("GmlID"))
            oid = gml_id.split(".")[-1] if gml_id else f"{lat:.5f}_{lng:.5f}"

        address = clean_text(props.get("address"))
        name = clean_text(address.split(",", 1)[0]) if "," in address else address
        rec: dict[str, Any] = {
            "id": f"petrol:{oid}",
            "name": name,
            "address": address,
            "region": clean_text(props.get("region")),
            "lat": lat,
            "lng": lng,
        }
        brand = infer_petrol_brand(address)
        if brand:
            rec["brand"] = brand
        records.append(rec)

    records.sort(key=_id_sort_key)
    return records, dropped


# ------------------------------------------------------------------ 3. Public toilets
def _fehd_category_flags(props: dict[str, Any]) -> tuple[bool, bool, bool]:
    cat_en = clean_text(props.get("SEARCH02_EN")).upper()
    cat_tc = clean_text(props.get("SEARCH02_TC"))
    is_public = cat_en == FEHD_PUBLIC_TOILET_EN or cat_tc == FEHD_PUBLIC_TOILET_TC
    is_accessible = cat_en == FEHD_ACCESSIBLE_EN or cat_tc == FEHD_ACCESSIBLE_TC
    is_universal = cat_en == FEHD_UNIVERSAL_EN or cat_tc == FEHD_UNIVERSAL_TC
    return is_public, is_accessible, is_universal


def parse_fehd_toilets(geojson: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    features = geojson.get("features")
    if not isinstance(features, list):
        raise DatasetBuildError("fehd_facilities GeoJSON missing 'features' list")

    by_name: dict[str, list[dict[str, Any]]] = {}
    dropped = 0
    for feat in features:
        props = feat.get("properties") or {}
        is_pub, is_acc, is_uni = _fehd_category_flags(props)
        if not (is_pub or is_acc or is_uni):
            continue
        coord = extract_geojson_point(feat)
        if coord is None:
            dropped += 1
            continue
        lat, lng = coord
        name_tc = clean_text(props.get("NAME_TC"))
        district = clean_text(props.get("SEARCH01_TC"))
        entry = {
            "oid": props.get("OBJECTID"),
            "name_tc": name_tc,
            "address_tc": clean_text(props.get("ADDRESS_TC")),
            "district": district,
            "lat": lat,
            "lng": lng,
            "opening_hours_tc": clean_text(props.get("NSEARCH04_TC")),
            "is_public": is_pub,
            "is_accessible": is_acc,
            "is_universal": is_uni,
        }
        by_name.setdefault(name_tc, []).append(entry)

    records: list[dict[str, Any]] = []
    for name_tc, entries in by_name.items():
        # Cluster entries with same NAME_TC if district matches or within 150 m.
        clusters: list[list[dict[str, Any]]] = []
        for entry in entries:
            placed = False
            for cluster in clusters:
                if any(
                    (
                        entry["district"]
                        and member["district"]
                        and entry["district"] == member["district"]
                    )
                    or haversine_m(
                        entry["lat"], entry["lng"], member["lat"], member["lng"]
                    )
                    <= FEHD_MERGE_RADIUS_M
                    for member in cluster
                ):
                    cluster.append(entry)
                    placed = True
                    break
            if not placed:
                clusters.append([entry])

        for cluster in clusters:
            # Prefer PUBLIC TOILETS entry as canonical base record.
            cluster.sort(key=lambda e: (not e["is_public"], str(e["oid"])))
            base = cluster[0]
            oid = base["oid"] if base["oid"] is not None else f"{base['lat']:.5f}_{base['lng']:.5f}"
            accessible = any(e["is_accessible"] for e in cluster)
            universal = any(e["is_universal"] for e in cluster)
            opening_hours = next(
                (e["opening_hours_tc"] for e in cluster if e["opening_hours_tc"]), ""
            )
            toilet_type = "旱廁" if "旱廁" in name_tc else "沖水"
            rec: dict[str, Any] = {
                "id": f"fehd:{oid}",
                "source": "fehd",
                "name_tc": name_tc,
                "address_tc": base["address_tc"],
                "district": base["district"],
                "lat": base["lat"],
                "lng": base["lng"],
                "accessible": accessible,
                "universal": universal,
                "toilet_type": toilet_type,
            }
            if opening_hours:
                rec["opening_hours_tc"] = opening_hours
            records.append(rec)

    records.sort(key=_id_sort_key)
    return records, dropped


def parse_afcd_toilets(geojson: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    features = geojson.get("features")
    if not isinstance(features, list):
        raise DatasetBuildError("afcd_toilets GeoJSON missing 'features' list")

    records: list[dict[str, Any]] = []
    dropped = 0
    for feat in features:
        coord = extract_geojson_point(feat)
        if coord is None:
            dropped += 1
            continue
        lat, lng = coord
        props = feat.get("properties") or {}
        fac_id = clean_text(props.get("FAC_ID"))
        oid = props.get("OBJECTID")
        rid = fac_id or (str(oid) if oid is not None else f"{lat:.5f}_{lng:.5f}")
        raw_type = clean_text(props.get("TYPE_TC"))
        toilet_type = AFCD_TYPE_MAP.get(raw_type, raw_type)
        accessible = clean_text(props.get("BARRIER_FREE_FAC")).upper() == "Y"
        records.append(
            {
                "id": f"afcd:{rid}",
                "source": "afcd",
                "name_tc": clean_text(props.get("FACILITY_NAME_TC")),
                "address_tc": clean_text(props.get("COUNTRY_PARK_TC")),
                "lat": lat,
                "lng": lng,
                "accessible": accessible,
                "universal": False,
                "toilet_type": toilet_type,
            }
        )

    records.sort(key=_id_sort_key)
    return records, dropped


def pair_toilets_with_petrol(
    toilets: list[dict[str, Any]],
    petrol_stations: list[dict[str, Any]],
    radius_m: float = PETROL_PAIR_RADIUS_M,
) -> int:
    """Annotate each toilet with nearest petrol station within radius_m (in-place)."""
    paired = 0
    for toilet in toilets:
        t_lat = toilet["lat"]
        t_lng = toilet["lng"]
        best_station: dict[str, Any] | None = None
        best_dist = float("inf")
        for station in petrol_stations:
            dist = haversine_m(t_lat, t_lng, station["lat"], station["lng"])
            if dist < best_dist:
                best_dist = dist
                best_station = station
        if best_station is not None and best_dist <= radius_m:
            toilet["nearest_petrol_id"] = best_station["id"]
            toilet["nearest_petrol_name"] = best_station["name"]
            toilet["nearest_petrol_m"] = int(round(best_dist))
            paired += 1
    return paired


def build_public_toilets(
    fehd_geojson: dict[str, Any],
    afcd_geojson: dict[str, Any],
    petrol_stations: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int, int]:
    fehd_rows, fehd_dropped = parse_fehd_toilets(fehd_geojson)
    afcd_rows, afcd_dropped = parse_afcd_toilets(afcd_geojson)
    merged = fehd_rows + afcd_rows
    paired = pair_toilets_with_petrol(merged, petrol_stations)
    merged.sort(key=lambda r: (r["source"], _id_sort_key(r)))
    return merged, fehd_dropped + afcd_dropped, paired


# ------------------------------------------------------------------ 4. LPG stations
def parse_lpg_stations(rows: list[dict[str, str]]) -> tuple[list[dict[str, Any]], int]:
    records: list[dict[str, Any]] = []
    dropped = 0
    for idx, row in enumerate(rows, start=1):
        coord = validate_hk_coord(row.get("Latitude"), row.get("Longitude"))
        if coord is None:
            dropped += 1
            continue
        lat, lng = coord
        seq = clean_text(row.get("Sequence No.")) or str(idx)
        dedicated = (
            clean_text(row.get("Dedicated Site (English)")).lower() == "yes"
            or clean_text(row.get("Dedicated Site (Traditional Chinese)")) == "是"
        )
        records.append(
            {
                "id": f"lpg:{seq}",
                "name_tc": clean_text(row.get("Location (Traditional Chinese)")),
                "district": clean_text(row.get("District (Traditional Chinese)")),
                "company_tc": clean_text(row.get("Company (Traditional Chinese)")),
                "company_en": clean_text(row.get("Company (English)")),
                "dedicated_site": dedicated,
                "lat": lat,
                "lng": lng,
            }
        )

    records.sort(key=_id_sort_key)
    return records, dropped


# ------------------------------------------------------------------ 5. GPA carparks
def _normalize_join_key(name: str) -> str:
    return re.sub(r"\s+", "", clean_text(name))


def _clean_multiline_note(raw: str | None) -> str:
    if not raw:
        return ""
    lines = [clean_text(line) for line in str(raw).splitlines()]
    return "; ".join(line for line in lines if line)


def parse_height_limit(raw: str | None) -> tuple[float | None, str | None]:
    """Parse GPA height restriction string into (min_height_m, optional_note)."""
    note_raw = _clean_multiline_note(raw)
    if not note_raw:
        return None, None
    if "不適用" in note_raw:
        return None, "露天" if "露天" in note_raw else note_raw

    stripped = _FLOOR_TOKEN_RE.sub("", note_raw)
    vals: list[float] = []
    for match in _NUMBER_RE.findall(stripped):
        try:
            v = float(match)
        except ValueError:
            continue
        if 1.0 <= v <= 10.0:
            vals.append(v)

    if not vals:
        if "露天" in note_raw:
            return None, "露天"
        return None, note_raw

    min_h = round(min(vals), 2)
    if _PLAIN_HEIGHT_RE.match(note_raw):
        return min_h, None
    return min_h, note_raw


def parse_opening_flags(raw: str | None) -> dict[str, Any]:
    opening_hours_tc = clean_text(raw)
    is_24h = (
        "24小時" in opening_hours_tc
        and "夜泊" not in opening_hours_tc
        and "非辦公時間" not in opening_hours_tc
    )
    night_open = is_24h or any(
        token in opening_hours_tc for token in ("夜泊", "非辦公時間", "晚上")
    )
    weekend_open = is_24h or any(
        token in opening_hours_tc for token in ("星期六", "星期日", "公眾假期")
    )
    return {
        "is_24h": is_24h,
        "night_open": night_open,
        "weekend_open": weekend_open,
        "opening_hours_tc": opening_hours_tc,
    }


def _match_gpa_csv_row(
    prop_name: str, csv_rows: list[tuple[str, dict[str, str]]]
) -> dict[str, str] | None:
    target = _normalize_join_key(prop_name)
    if not target:
        return None
    for csv_key, row in csv_rows:
        if csv_key == target:
            return row
    candidates = [
        (len(csv_key), row)
        for csv_key, row in csv_rows
        if csv_key and (target.startswith(csv_key) or csv_key in target)
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


def parse_gpa_carparks(
    geojson: dict[str, Any],
    csv_rows: list[dict[str, str]],
    strict: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    features = geojson.get("features")
    if not isinstance(features, list):
        raise DatasetBuildError("gpa_carparks GeoJSON missing 'features' list")

    indexed_csv = [
        (_normalize_join_key(r.get("停車場名稱", "")), r) for r in csv_rows
    ]
    records: list[dict[str, Any]] = []
    dropped = 0
    unmatched: list[str] = []

    for feat in features:
        coord = extract_geojson_point(feat)
        if coord is None:
            dropped += 1
            continue
        lat, lng = coord
        props = feat.get("properties") or {}
        oid = props.get("OBJECTID")
        if oid is None:
            gml_id = clean_text(props.get("GmlID"))
            oid = gml_id.split(".")[-1] if gml_id else f"{lat:.5f}_{lng:.5f}"

        prop_name = clean_text(props.get("tc_property_name"))
        prop_addr = clean_text(props.get("tc_property_address"))
        district = clean_text(props.get("tc_district"))

        csv_row = _match_gpa_csv_row(prop_name, indexed_csv)
        if csv_row is None:
            unmatched.append(prop_name)
            csv_name = ""
            csv_addr = ""
            height_raw = None
            opening_raw = props.get("tc_opening_hours")
        else:
            csv_name = clean_text(csv_row.get("停車場名稱"))
            csv_addr = clean_text(csv_row.get("停車場地址"))
            height_raw = csv_row.get("高度限制(米)")
            opening_raw = csv_row.get("開放時間") or props.get("tc_opening_hours")

        height_m, height_note = parse_height_limit(height_raw)
        opening = parse_opening_flags(opening_raw)
        rec: dict[str, Any] = {
            "id": f"gpa:{oid}",
            "name_tc": csv_name or prop_name,
            "address_tc": csv_addr or prop_addr,
            "district": district,
            "lat": lat,
            "lng": lng,
            "height_limit_m": height_m,
            "is_24h": opening["is_24h"],
            "night_open": opening["night_open"],
            "weekend_open": opening["weekend_open"],
            "opening_hours_tc": opening["opening_hours_tc"],
        }
        if height_note is not None:
            rec["height_limit_note"] = height_note
        records.append(rec)

    if strict and unmatched:
        raise DatasetBuildError(
            f"gpa_carparks failed to match CSV metadata for: {unmatched}"
        )

    records.sort(key=_id_sort_key)
    return records, dropped


# ------------------------------------------------------------------ 6. CARE AED
def parse_aed_locations(rows: list[dict[str, str]]) -> tuple[list[dict[str, Any]], int]:
    seen: set[tuple[str, str, str, float, float]] = set()
    records: list[dict[str, Any]] = []
    dropped = 0
    for row in rows:
        anyone = clean_text(row.get("Whether the AED can be used by anyone")).lower()
        if anyone != "yes":
            continue
        coord = validate_hk_coord(
            row.get("Location Google Map coordinate: latitude"),
            row.get("Location Google Map coordinate: longitude"),
        )
        if coord is None:
            dropped += 1
            continue
        lat, lng = coord
        name_tc = clean_text(row.get("AED Name"))
        address_tc = clean_text(row.get("AED Address"))
        detail_location = clean_text(row.get("Detailed location of the AED installed"))
        key = (name_tc, address_tc, detail_location, lat, lng)
        if key in seen:
            continue
        seen.add(key)

        street_level = (
            clean_text(row.get("Ground level categories")).lower() == "street level"
        )
        digest = hashlib.sha1(
            f"{name_tc}|{address_tc}|{detail_location}|{lat:.5f}|{lng:.5f}".encode(
                "utf-8"
            )
        ).hexdigest()[:10]
        rec: dict[str, Any] = {
            "id": f"aed:{digest}",
            "name_tc": name_tc,
            "address_tc": address_tc,
            "detail_location": detail_location,
            "lat": lat,
            "lng": lng,
            "street_level": street_level,
        }
        service_hours = clean_text(row.get("Service Hour Remark"))
        if service_hours:
            rec["service_hours"] = service_hours
        records.append(rec)

    records.sort(
        key=lambda r: (
            not r["street_level"],
            r["name_tc"],
            r["address_tc"],
            r["detail_location"],
            r["id"],
        )
    )
    return records, dropped


# ------------------------------------------------------------------ 7. HA A&E Hospitals
def _extract_ha_code(json_url: str) -> str:
    parsed = urllib.parse.urlparse(json_url)
    params = urllib.parse.parse_qs(parsed.query)
    codes = params.get("AEHospital") or []
    return clean_text(codes[0]).upper() if codes else ""


def parse_ha_ae_hospitals(
    hosp_list: list[dict[str, Any]],
    csdi_ae_geojson: dict[str, Any],
    strict: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    if not isinstance(hosp_list, list):
        raise DatasetBuildError("ha_ae_hospitals facility-hosp.json must be a list")
    csdi_features = csdi_ae_geojson.get("features")
    if not isinstance(csdi_features, list):
        raise DatasetBuildError("ha_ae_hospitals CSDI GeoJSON missing 'features' list")

    code_by_name_tc: dict[str, str] = {}
    for feat in csdi_features:
        props = feat.get("properties") or {}
        name_tc = clean_text(props.get("hospName_TC"))
        code = _extract_ha_code(str(props.get("JSON_TC") or ""))
        if name_tc and code:
            code_by_name_tc[name_tc] = code

    records: list[dict[str, Any]] = []
    dropped = 0
    for item in hosp_list:
        if clean_text(item.get("with_AE_service_eng")).lower() != "yes":
            continue
        coord = validate_hk_coord(item.get("latitude"), item.get("longitude"))
        if coord is None:
            dropped += 1
            continue
        lat, lng = coord
        name_tc = clean_text(item.get("institution_tc"))
        name_en = clean_text(item.get("institution_eng"))
        cluster_tc = clean_text(item.get("cluster_tc"))
        address_tc = clean_text(item.get("address_tc"))
        code = code_by_name_tc.get(name_tc)
        if not code:
            if strict:
                raise DatasetBuildError(
                    f"ha_ae_hospitals missing CSDI AEHospital code for '{name_tc}'"
                )
            code = hashlib.sha1(name_en.encode("utf-8")).hexdigest()[:6].upper()
        district = HA_HOSPITAL_DISTRICT_MAP.get(name_tc, cluster_tc)
        records.append(
            {
                "id": f"ha:{code}",
                "code": code,
                "name_tc": name_tc,
                "name_en": name_en,
                "district": district,
                "cluster_tc": cluster_tc,
                "address_tc": address_tc,
                "lat": lat,
                "lng": lng,
            }
        )

    if strict and len(records) != EXPECTED_HA_AE_COUNT:
        raise DatasetBuildError(
            f"ha_ae_hospitals expected {EXPECTED_HA_AE_COUNT} A&E hospitals, got {len(records)}"
        )

    records.sort(key=lambda r: (r["code"], r["id"]))
    return records, dropped


# ------------------------------------------------------------------ Manifest & IO
def build_manifest(
    datasets_meta: dict[str, dict[str, Any]],
    existing_manifest: dict[str, Any] | None,
    now_utc: str,
) -> dict[str, Any]:
    """Build manifest.json preserving updated_at_utc when all dataset hashes match."""
    updated_at = now_utc
    if (
        isinstance(existing_manifest, dict)
        and existing_manifest.get("schema_version") == SCHEMA_VERSION
        and existing_manifest.get("datasets") == datasets_meta
        and isinstance(existing_manifest.get("updated_at_utc"), str)
        and existing_manifest["updated_at_utc"]
    ):
        updated_at = existing_manifest["updated_at_utc"]
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at_utc": updated_at,
        "datasets": datasets_meta,
    }


def _write_if_changed(path: Path, data: bytes) -> bool:
    if path.exists():
        try:
            if path.read_bytes() == data:
                return False
        except OSError:
            pass
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return True


def _utc_now_iso() -> str:
    return (
        datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )


def build_all_datasets(
    fetcher: Callable[[str], bytes],
    strict: bool = True,
) -> tuple[list[BuiltDataset], int]:
    """Fetch, parse, and cross-link all 7 datasets in memory before writing."""
    errors: list[str] = []

    def _safe_step(name: str, url_hint: str, fn: Callable[[], BuiltDataset]) -> BuiltDataset | None:
        try:
            ds = fn()
            if strict and not ds.records:
                raise DatasetBuildError(f"{name} produced 0 records ({url_hint})")
            return ds
        except Exception as exc:
            msg = f"[{name}] {exc} (source: {url_hint})"
            if strict:
                raise DatasetBuildError(msg) from exc
            errors.append(msg)
            print(f"WARNING: {msg}", file=sys.stderr)
            return None

    results: list[BuiltDataset] = []
    paired_count = 0

    def _build_ev() -> BuiltDataset:
        raw = fetcher(URLS["ev_chargers"])
        recs, dropped = parse_ev_chargers(_decode_json(raw, "ev_chargers", URLS["ev_chargers"]))
        return BuiltDataset("ev_chargers.json", recs, URLS["ev_chargers"], dropped=dropped)

    def _build_petrol() -> BuiltDataset:
        raw = fetcher(URLS["petrol_stations"])
        recs, dropped = parse_petrol_stations(
            _decode_json(raw, "petrol_stations", URLS["petrol_stations"])
        )
        return BuiltDataset(
            "petrol_stations.json", recs, URLS["petrol_stations"], dropped=dropped
        )

    ev_ds = _safe_step("ev_chargers", URLS["ev_chargers"], _build_ev)
    if ev_ds:
        results.append(ev_ds)

    petrol_ds = _safe_step("petrol_stations", URLS["petrol_stations"], _build_petrol)
    petrol_records = petrol_ds.records if petrol_ds else []
    if petrol_ds:
        results.append(petrol_ds)

    def _build_toilets() -> BuiltDataset:
        nonlocal paired_count
        fehd_raw = fetcher(URLS["fehd_facilities"])
        afcd_raw = fetcher(URLS["afcd_toilets"])
        recs, dropped, paired = build_public_toilets(
            _decode_json(fehd_raw, "fehd_facilities", URLS["fehd_facilities"]),
            _decode_json(afcd_raw, "afcd_toilets", URLS["afcd_toilets"]),
            petrol_records,
        )
        paired_count = paired
        return BuiltDataset(
            "public_toilets.json",
            recs,
            URLS["fehd_facilities"],
            extra_source_urls=(URLS["afcd_toilets"],),
            dropped=dropped,
        )

    toilets_ds = _safe_step(
        "public_toilets",
        f"{URLS['fehd_facilities']} + {URLS['afcd_toilets']}",
        _build_toilets,
    )
    if toilets_ds:
        results.append(toilets_ds)

    def _build_lpg() -> BuiltDataset:
        raw = fetcher(URLS["lpg_stations"])
        recs, dropped = parse_lpg_stations(
            _decode_csv_rows(raw, "lpg_stations", URLS["lpg_stations"])
        )
        return BuiltDataset("lpg_stations.json", recs, URLS["lpg_stations"], dropped=dropped)

    lpg_ds = _safe_step("lpg_stations", URLS["lpg_stations"], _build_lpg)
    if lpg_ds:
        results.append(lpg_ds)

    def _build_gpa() -> BuiltDataset:
        gj_raw = fetcher(URLS["gpa_csdi"])
        csv_raw = fetcher(URLS["gpa_csv"])
        recs, dropped = parse_gpa_carparks(
            _decode_json(gj_raw, "gpa_csdi", URLS["gpa_csdi"]),
            _decode_csv_rows(csv_raw, "gpa_csv", URLS["gpa_csv"]),
            strict=strict,
        )
        return BuiltDataset(
            "gpa_carparks.json",
            recs,
            URLS["gpa_csdi"],
            extra_source_urls=(URLS["gpa_csv"],),
            dropped=dropped,
        )

    gpa_ds = _safe_step(
        "gpa_carparks", f"{URLS['gpa_csdi']} + {URLS['gpa_csv']}", _build_gpa
    )
    if gpa_ds:
        results.append(gpa_ds)

    def _build_aed() -> BuiltDataset:
        raw = fetcher(URLS["aed_csv"])
        recs, dropped = parse_aed_locations(
            _decode_csv_rows(raw, "aed_csv", URLS["aed_csv"])
        )
        return BuiltDataset("aed_locations.json", recs, URLS["aed_csv"], dropped=dropped)

    aed_ds = _safe_step("aed_locations", URLS["aed_csv"], _build_aed)
    if aed_ds:
        results.append(aed_ds)

    def _build_ha() -> BuiltDataset:
        hosp_raw = fetcher(URLS["ha_hospitals"])
        csdi_raw = fetcher(URLS["ha_ae_csdi"])
        recs, dropped = parse_ha_ae_hospitals(
            _decode_json(hosp_raw, "ha_hospitals", URLS["ha_hospitals"]),
            _decode_json(csdi_raw, "ha_ae_csdi", URLS["ha_ae_csdi"]),
            strict=strict,
        )
        return BuiltDataset(
            "ha_ae_hospitals.json",
            recs,
            URLS["ha_hospitals"],
            extra_source_urls=(URLS["ha_ae_csdi"],),
            dropped=dropped,
        )

    ha_ds = _safe_step(
        "ha_ae_hospitals", f"{URLS['ha_hospitals']} + {URLS['ha_ae_csdi']}", _build_ha
    )
    if ha_ds:
        results.append(ha_ds)

    if not results and errors:
        raise DatasetBuildError("All datasets failed to build.")
    return results, paired_count


def run_pipeline(
    output_dir: Path,
    strict: bool = True,
    now_utc: str | None = None,
    fetcher: Callable[[str], bytes] | None = None,
) -> dict[str, Any]:
    """Execute full build and write outputs + manifest.json atomically."""
    fetch_fn = fetcher or fetch_bytes
    datasets, paired_toilets = build_all_datasets(fetch_fn, strict=strict)

    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "manifest.json"
    existing_manifest: dict[str, Any] | None = None
    if manifest_path.exists():
        try:
            existing_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing_manifest = None

    encoded_files: list[tuple[BuiltDataset, bytes, str]] = []
    datasets_meta: dict[str, dict[str, Any]] = {}
    for ds in sorted(datasets, key=lambda d: d.filename):
        data = compact_json_bytes(ds.records)
        digest = sha256_hex(data)
        meta: dict[str, Any] = {
            "count": len(ds.records),
            "sha256": digest,
            "bytes": len(data),
            "source_url": ds.source_url,
        }
        if ds.extra_source_urls:
            meta["extra_source_urls"] = list(ds.extra_source_urls)
        datasets_meta[ds.filename] = meta
        encoded_files.append((ds, data, digest))

    timestamp = now_utc or _utc_now_iso()
    manifest = build_manifest(datasets_meta, existing_manifest, timestamp)
    manifest_bytes = compact_json_bytes(manifest)

    for ds, data, _digest in encoded_files:
        _write_if_changed(output_dir / ds.filename, data)
    manifest_changed = _write_if_changed(manifest_path, manifest_bytes)

    total_bytes = sum(len(data) for _, data, _ in encoded_files) + len(manifest_bytes)
    print(f"=== HK Public Utility Datasets ({manifest['updated_at_utc']}) ===")
    print(f"{'file':<24} {'count':>7} {'bytes':>10} {'dropped':>8}  sha256")
    for ds, data, digest in encoded_files:
        print(
            f"{ds.filename:<24} {len(ds.records):>7} {len(data):>10} {ds.dropped:>8}  {digest[:12]}"
        )
    print(f"{'manifest.json':<24} {'-':>7} {len(manifest_bytes):>10} {'-':>8}  {sha256_hex(manifest_bytes)[:12]}")
    print(f"Total bytes: {total_bytes} ({total_bytes / 1024:.1f} KiB)")
    print(f"Toilets paired with petrol station (<= {int(PETROL_PAIR_RADIUS_M)}m): {paired_toilets}")
    print(f"Manifest updated: {'yes' if manifest_changed else 'no (hashes unchanged)'}")
    return manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="Build Hong Kong P0-P2 public utility static JSON datasets."
    )
    ap.add_argument(
        "--output-dir",
        default="assets/utility",
        help="Output directory for dataset JSON files and manifest.json.",
    )
    ap.add_argument(
        "--strict",
        action="store_true",
        help="Fail closed if any dataset fetch, parse, join, or count check fails.",
    )
    ap.add_argument(
        "--now-utc",
        default=None,
        help="Override UTC timestamp (YYYY-MM-DDTHH:MM:SSZ) for manifest.json.",
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        run_pipeline(
            output_dir=Path(args.output_dir),
            strict=args.strict,
            now_utc=args.now_utc,
        )
    except DatasetBuildError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
