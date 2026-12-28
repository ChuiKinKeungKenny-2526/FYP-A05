"""Offline unit tests for tools/datasets/build_utility_datasets.py."""

from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_utility_datasets as mod  # noqa: E402


def _csv_bytes(headers: list[str], rows: list[list[str]], bom: bool = False) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    encoding = "utf-8-sig" if bom else "utf-8"
    return buf.getvalue().encode(encoding)


def _json_bytes(obj: object) -> bytes:
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


# ------------------------------------------------------------------ Fixtures
def _sample_ev_geojson() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.2084116, 22.2922754]},
                "properties": {
                    "OBJECTID": 1,
                    "LOCATION_TC": "北角政府合署",
                    "ADDRESS_TC": "北角渣華道333號",
                    "NAME_OF_DISTRICT_COUNCIL_DISTRICT_TC": "東區",
                    "STANDARD_BS1363_no": "2",
                    "MEDIUM_IEC62196_no": "29",
                    "MEDIUM_SAEJ1772_no": "-",
                    "QUICK_CHAdeMO_no": "1",
                    "QUICK_CCS_DC_COMBO_no": "0",
                    "FAST_CCS_DC_COMBO_no": "3",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.9, 22.29]},  # OOB
                "properties": {"OBJECTID": 2, "LOCATION_TC": "Out of HK"},
            },
        ],
    }


def _sample_petrol_geojson() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                # WGS84 [lng, lat] in geometry; HK1980 northing/easting in properties.
                "geometry": {"type": "Point", "coordinates": [114.14626751, 22.33745838]},
                "properties": {
                    "OBJECTID": 1,
                    "address": "Shell Tung Chau Street Petrol Filling Station, 493 Castle Peak Road, Kowloon",
                    "region": "K",
                    "northing": 822044,
                    "easting": 833115,
                },
            },
            {
                "type": "Feature",
                # ~250m north of station 1
                "geometry": {"type": "Point", "coordinates": [114.14627, 22.33970]},
                "properties": {
                    "OBJECTID": 2,
                    "address": "Esso Test Station, Castle Peak Road",
                    "region": "K",
                    "northing": 822300,
                    "easting": 833115,
                },
            },
            {
                "type": "Feature",
                "geometry": None,
                "properties": {
                    "OBJECTID": 3,
                    "address": "Bad Geom Station",
                    "region": "HK",
                    "northing": 815000,
                    "easting": 835000,
                },
            },
        ],
    }


def _sample_fehd_geojson() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.1465, 22.3385]},
                "properties": {
                    "OBJECTID": 10,
                    "NAME_TC": "測試街公廁",
                    "ADDRESS_TC": "測試街1號",
                    "SEARCH01_TC": "深水埗區",
                    "SEARCH02_EN": "PUBLIC TOILETS",
                    "SEARCH02_TC": "公廁",
                    "NSEARCH04_TC": "24 小時",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.14652, 22.33851]},
                "properties": {
                    "OBJECTID": 11,
                    "NAME_TC": "測試街公廁",
                    "ADDRESS_TC": "測試街1號",
                    "SEARCH01_TC": "深水埗區",
                    "SEARCH02_EN": "ACCESSIBLE UNISEX TOILETS",
                    "SEARCH02_TC": "暢通易達洗手間",
                    "NSEARCH04_TC": "24 小時",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.14653, 22.33852]},
                "properties": {
                    "OBJECTID": 12,
                    "NAME_TC": "測試街公廁",
                    "ADDRESS_TC": "測試街1號",
                    "SEARCH01_TC": "深水埗區",
                    "SEARCH02_EN": "UNIVERSAL TOILETS",
                    "SEARCH02_TC": "通用洗手間",
                    "NSEARCH04_TC": "24 小時",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.155, 22.35]},
                "properties": {
                    "OBJECTID": 13,
                    "NAME_TC": "獨立暢通公廁",
                    "ADDRESS_TC": "某道2號",
                    "SEARCH01_TC": "深水埗區",
                    "SEARCH02_EN": "ACCESSIBLE UNISEX TOILETS",
                    "SEARCH02_TC": "暢通易達洗手間",
                    "NSEARCH04_TC": "",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.155, 22.35]},
                "properties": {
                    "OBJECTID": 14,
                    "NAME_TC": "某街垃圾站",
                    "ADDRESS_TC": "某道3號",
                    "SEARCH01_TC": "深水埗區",
                    "SEARCH02_EN": "PUBLIC REFUSE COLLECTION POINTS",
                    "SEARCH02_TC": "公眾垃圾收集站",
                },
            },
        ],
    }


def _sample_afcd_geojson() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.1435091, 22.3848321]},
                "properties": {
                    "OBJECTID": 1,
                    "FAC_ID": "SM/TF/001",
                    "FACILITY_NAME_TC": "廁所 (城門茶水亭)",
                    "COUNTRY_PARK_TC": "城門郊野公園",
                    "TYPE_TC": "沖水式廁所",
                    "BARRIER_FREE_FAC": "Y",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.1438, 22.3852]},
                "properties": {
                    "OBJECTID": 2,
                    "FAC_ID": "SM/TF/002",
                    "FACILITY_NAME_TC": "旱廁樣本",
                    "COUNTRY_PARK_TC": "城門郊野公園",
                    "TYPE_TC": "旱廁",
                    "BARRIER_FREE_FAC": "N",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.1440, 22.3855]},
                "properties": {
                    "OBJECTID": 3,
                    "FAC_ID": "SM/TF/003",
                    "FACILITY_NAME_TC": "流動廁所樣本",
                    "COUNTRY_PARK_TC": "城門郊野公園",
                    "TYPE_TC": "流動廁所",
                    "BARRIER_FREE_FAC": "N",
                },
            },
        ],
    }


def _sample_lpg_csv() -> bytes:
    headers = [
        "District (English)",
        "District (Traditional Chinese)",
        "Sequence No.",
        "Company (English)",
        "Company (Traditional Chinese)",
        "Location (English)",
        "Location (Traditional Chinese)",
        "Telephone No.",
        "Dedicated Site (English)",
        "Dedicated Site (Traditional Chinese)",
        "Latitude",
        "Longitude",
    ]
    rows = [
        [
            "Hong Kong Island",
            "香港島",
            "1",
            "Shell",
            "蜆殼",
            "Pokfulam\u00a0Road",
            "薄扶林道\u00a0(近摩星嶺道)",
            "2495 2585",
            "",
            "",
            "22.275049",
            "114.13",
        ],
        [
            "Hong Kong Island",
            "香港島",
            "2",
            "Sinopec",
            "中國石化",
            "Fung Yip Street",
            "柴灣豐業街",
            "2505 3059",
            "Yes",
            "是",
            "22.267146",
            "114.2451",
        ],
    ]
    return _csv_bytes(headers, rows, bom=True)


def _sample_gpa_pair() -> tuple[dict, list[dict[str, str]]]:
    gj = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.208, 22.292]},
                "properties": {
                    "OBJECTID": 1,
                    "tc_property_name": "北角政府合署地下及地庫",
                    "tc_property_address": "北角渣華道333號",
                    "tc_district": "東區",
                    "tc_opening_hours": "fallback",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.26, 22.307]},
                "properties": {
                    "OBJECTID": 2,
                    "tc_property_name": "將軍澳政府合署公眾停車場",
                    "tc_property_address": "將軍澳",
                    "tc_district": "西貢區",
                    "tc_opening_hours": "24小時",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [114.03, 22.444]},
                "properties": {
                    "OBJECTID": 3,
                    "tc_property_name": "元朗民政事務處大廈地下",
                    "tc_property_address": "元朗",
                    "tc_district": "\uf963區",  # CJK compatibility U+F963 -> 北區
                    "tc_opening_hours": "星期一至五(公眾假期除外)夜泊",
                },
            },
        ],
    }
    csv_rows = [
        {
            "停車場名稱": "北角政府合署",
            "區域": "東區",
            "停車場地址": "北角渣華道333號",
            "高度限制(米)": "1.7",
            "開放時間": "星期一至五(公眾假期除外)\n夜泊\n(晚上七時至翌日早上七時)\n\n星期六、日及公眾假期\n24小時",
        },
        {
            "停車場名稱": "將軍澳政府合署公眾停車場",
            "區域": "西貢區",
            "停車場地址": "將軍澳某道",
            "高度限制(米)": "自動泊車系統 (B/F): 2\n傳統車位 (B/F): 2.4\nG/F to 3/F: 4.7",
            "開放時間": "24小時",
        },
        {
            "停車場名稱": "元朗民政事務處大廈",
            "區域": "\uf963區",
            "停車場地址": "元朗青山公路",
            "高度限制(米)": "不適用(露天)",
            "開放時間": "星期一至五(公眾假期除外)夜泊",
        },
    ]
    return gj, csv_rows


def _sample_aed_csv() -> bytes:
    headers = [
        "AED Name",
        "AED Address",
        "Detailed location of the AED installed",
        "Location Google Map coordinate: latitude",
        "Location Google Map coordinate: longitude",
        "Whether the AED can be used by anyone",
        "Ground level categories",
        "Service Hour Remark",
    ]
    rows = [
        ["乙樓宇", "某路2號", "2樓大堂", "22.301", "114.181", "Yes", "Non-street level", ""],
        ["甲消防局", "康莊道1號", "正門入口外", "22.3003503", "114.1800602", "Yes", "Street level", "24小時"],
        ["私人場地", "私路9號", "保安室", "22.302", "114.182", "No", "Street level", ""],
        ["越界點", "海外", "大堂", "23.900", "114.180", "Yes", "Street level", ""],
        ["空座標", "某街", "入口", "", "114.180", "Yes", "Street level", ""],
    ]
    return _csv_bytes(headers, rows)


def _sample_ha_data() -> tuple[list[dict], dict]:
    hospitals = list(mod.HA_HOSPITAL_DISTRICT_MAP.keys())
    hosp_list = []
    csdi_features = []
    for idx, name_tc in enumerate(hospitals, start=1):
        code = f"H{idx:02d}"
        lat = round(22.25 + idx * 0.01, 5)
        lng = round(114.05 + idx * 0.01, 5)
        hosp_list.append(
            {
                "institution_tc": name_tc,
                "institution_eng": f"Hospital {idx}",
                "with_AE_service_eng": "Yes",
                "cluster_tc": "測試聯網",
                "address_tc": f"測試道{idx}號",
                "latitude": lat,
                "longitude": lng,
            }
        )
        csdi_features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lng, lat]},
                "properties": {
                    "hospName_TC": name_tc,
                    "JSON_TC": f"https://www.ha.org.hk/aedwt/index.html?Lang=chib5&AEHospital={code}",
                },
            }
        )
    # Non-A&E hospital should be excluded.
    hosp_list.append(
        {
            "institution_tc": "非急症醫院",
            "institution_eng": "Non-AE Hospital",
            "with_AE_service_eng": "No",
            "cluster_tc": "測試聯網",
            "address_tc": "非急症道1號",
            "latitude": 22.30,
            "longitude": 114.15,
        }
    )
    return hosp_list, {"type": "FeatureCollection", "features": csdi_features}


# ------------------------------------------------------------------ Tests
def test_hk_wgs84_bounds_and_rounding():
    assert mod.validate_hk_coord(22.2922756, 114.2084114) == (22.29228, 114.20841)
    assert mod.validate_hk_coord(22.10, 113.80) == (22.1, 113.8)
    assert mod.validate_hk_coord(22.60, 114.50) == (22.6, 114.5)

    for bad_lat, bad_lng in [
        (22.09, 114.15),
        (22.61, 114.15),
        (22.30, 113.79),
        (22.30, 114.51),
        (822044, 833115),  # HK1980
        (None, 114.15),
        (float("nan"), 114.15),
        (float("inf"), 114.15),
        ("abc", "def"),
    ]:
        assert mod.validate_hk_coord(bad_lat, bad_lng) is None


def test_petrol_stations_uses_geometry_wgs84_not_hk1980():
    records, dropped = mod.parse_petrol_stations(_sample_petrol_geojson())
    assert dropped == 1
    assert len(records) == 2

    first = records[0]
    assert first["id"] == "petrol:1"
    assert first["lat"] == 22.33746
    assert first["lng"] == 114.14627
    assert first["name"] == "Shell Tung Chau Street Petrol Filling Station"
    assert first["brand"] == "Shell"
    assert "northing" not in first
    assert "easting" not in first


def test_ev_chargers_parsing():
    records, dropped = mod.parse_ev_chargers(_sample_ev_geojson())
    assert dropped == 1
    assert len(records) == 1
    rec = records[0]
    assert rec["id"] == "ev:1"
    assert rec["name_tc"] == "北角政府合署"
    assert rec["district"] == "東區"
    assert rec["lat"] == 22.29228
    assert rec["lng"] == 114.20841
    assert rec["speeds"] == {"standard": 2, "medium": 29, "quick": 1, "fast": 3}
    assert rec["plugs"] == ["BS1363", "CCS_DC_COMBO", "CHAdeMO", "IEC62196"]
    assert rec["total"] == 35


def test_emsd_lpg_csv_parsing():
    rows = mod._decode_csv_rows(_sample_lpg_csv(), "lpg_stations", "fixture://lpg")
    records, dropped = mod.parse_lpg_stations(rows)
    assert dropped == 0
    assert len(records) == 2
    assert records[0]["id"] == "lpg:1"
    assert records[0]["name_tc"] == "薄扶林道 (近摩星嶺道)"
    assert records[0]["company_tc"] == "蜆殼"
    assert records[0]["dedicated_site"] is False
    assert records[0]["lat"] == 22.27505
    assert records[0]["lng"] == 114.13
    assert records[1]["dedicated_site"] is True


def test_gpa_carparks_join_height_and_opening_flags():
    assert mod.parse_height_limit("1.7") == (1.7, None)
    assert mod.parse_height_limit("1.60 - 2.27") == (1.6, "1.60 - 2.27")
    assert mod.parse_height_limit("2.4 to 3.5") == (2.4, "2.4 to 3.5")
    assert mod.parse_height_limit("不適用(露天)") == (None, "露天")
    assert mod.parse_height_limit(
        "自動泊車系統 (B/F): 2\n傳統車位 (B/F): 2.4\nG/F to 3/F: 4.7"
    ) == (2.0, "自動泊車系統 (B/F): 2; 傳統車位 (B/F): 2.4; G/F to 3/F: 4.7")
    assert mod.parse_height_limit("地下: 3.6\n上層: 2.4") == (2.4, "地下: 3.6; 上層: 2.4")

    gj, csv_rows = _sample_gpa_pair()
    records, dropped = mod.parse_gpa_carparks(gj, csv_rows, strict=True)
    assert dropped == 0
    assert len(records) == 3

    by_id = {r["id"]: r for r in records}
    assert by_id["gpa:1"]["height_limit_m"] == 1.7
    assert "height_limit_note" not in by_id["gpa:1"]
    assert by_id["gpa:1"]["is_24h"] is False
    assert by_id["gpa:1"]["night_open"] is True
    assert by_id["gpa:1"]["weekend_open"] is True

    assert by_id["gpa:2"]["height_limit_m"] == 2.0
    assert by_id["gpa:2"]["is_24h"] is True
    assert by_id["gpa:2"]["night_open"] is True
    assert by_id["gpa:2"]["weekend_open"] is True

    assert by_id["gpa:3"]["district"] == "北區"
    assert by_id["gpa:3"]["height_limit_m"] is None
    assert by_id["gpa:3"]["height_limit_note"] == "露天"
    assert by_id["gpa:3"]["night_open"] is True


def test_care_aed_public_and_street_level_filter():
    rows = mod._decode_csv_rows(_sample_aed_csv(), "aed_csv", "fixture://aed")
    records, dropped = mod.parse_aed_locations(rows)
    assert dropped == 2  # OOB + blank coord
    assert len(records) == 2
    assert records[0]["street_level"] is True
    assert records[0]["name_tc"] == "甲消防局"
    assert records[0]["detail_location"] == "正門入口外"
    assert records[0]["service_hours"] == "24小時"
    assert records[1]["street_level"] is False
    assert records[1]["name_tc"] == "乙樓宇"


def test_public_toilets_merge_and_500m_petrol_pairing():
    petrol, _ = mod.parse_petrol_stations(_sample_petrol_geojson())
    merged, dropped, paired = mod.build_public_toilets(
        _sample_fehd_geojson(), _sample_afcd_geojson(), petrol
    )
    assert dropped == 0
    assert len(merged) == 5  # 2 FEHD (deduped) + 3 AFCD
    assert paired == 1

    by_id = {r["id"]: r for r in merged}
    deduped = by_id["fehd:10"]
    assert deduped["accessible"] is True
    assert deduped["universal"] is True
    assert deduped["toilet_type"] == "沖水"
    assert deduped["nearest_petrol_id"] == "petrol:1"
    assert deduped["nearest_petrol_m"] < 500

    standalone = by_id["fehd:13"]
    assert standalone["accessible"] is True
    assert standalone["universal"] is False
    assert "nearest_petrol_id" not in standalone

    assert by_id["afcd:SM/TF/001"]["accessible"] is True
    assert by_id["afcd:SM/TF/001"]["toilet_type"] == "沖水"
    assert by_id["afcd:SM/TF/002"]["toilet_type"] == "旱廁"
    assert by_id["afcd:SM/TF/003"]["toilet_type"] == "流動"


def test_ha_ae_hospitals_parsing_and_strict_count():
    hosp_list, csdi_gj = _sample_ha_data()
    records, dropped = mod.parse_ha_ae_hospitals(hosp_list, csdi_gj, strict=True)
    assert dropped == 0
    assert len(records) == 18
    assert records[0]["code"] == "H01"
    assert records[0]["district"] == "東區"

    with pytest.raises(mod.DatasetBuildError, match="expected 18"):
        mod.parse_ha_ae_hospitals(hosp_list[:5], csdi_gj, strict=True)

    def failing_fetcher(url: str) -> bytes:
        raise mod.DatasetBuildError(f"boom: {url}")

    with pytest.raises(mod.DatasetBuildError, match="ev_chargers"):
        mod.build_all_datasets(failing_fetcher, strict=True)


def test_manifest_hash_idempotency(tmp_path: Path):
    gpa_gj, gpa_csv_rows = _sample_gpa_pair()
    gpa_csv_bytes = _csv_bytes(
        list(gpa_csv_rows[0].keys()),
        [[r[k] for k in gpa_csv_rows[0].keys()] for r in gpa_csv_rows],
    )
    ha_list, ha_csdi = _sample_ha_data()
    ev_gj = _sample_ev_geojson()

    blobs = {
        mod.URLS["ev_chargers"]: _json_bytes(ev_gj),
        mod.URLS["petrol_stations"]: _json_bytes(_sample_petrol_geojson()),
        mod.URLS["fehd_facilities"]: _json_bytes(_sample_fehd_geojson()),
        mod.URLS["afcd_toilets"]: _json_bytes(_sample_afcd_geojson()),
        mod.URLS["lpg_stations"]: _sample_lpg_csv(),
        mod.URLS["gpa_csdi"]: _json_bytes(gpa_gj),
        mod.URLS["gpa_csv"]: gpa_csv_bytes,
        mod.URLS["aed_csv"]: _sample_aed_csv(),
        mod.URLS["ha_hospitals"]: _json_bytes(ha_list),
        mod.URLS["ha_ae_csdi"]: _json_bytes(ha_csdi),
    }

    m1 = mod.run_pipeline(
        output_dir=tmp_path,
        strict=True,
        now_utc="2026-12-29T00:00:00Z",
        fetcher=lambda u: blobs[u],
    )
    manifest_path = tmp_path / "manifest.json"
    raw_m1 = manifest_path.read_bytes()
    assert m1["updated_at_utc"] == "2026-12-29T00:00:00Z"

    # Second run with identical upstream data MUST preserve updated_at_utc and exact bytes.
    m2 = mod.run_pipeline(
        output_dir=tmp_path,
        strict=True,
        now_utc="2027-01-01T00:00:00Z",
        fetcher=lambda u: blobs[u],
    )
    assert m2["updated_at_utc"] == "2026-12-29T00:00:00Z"
    assert manifest_path.read_bytes() == raw_m1

    # Third run with one modified record MUST update hash and updated_at_utc.
    ev_gj["features"][0]["properties"]["MEDIUM_IEC62196_no"] = "30"
    blobs[mod.URLS["ev_chargers"]] = _json_bytes(ev_gj)
    m3 = mod.run_pipeline(
        output_dir=tmp_path,
        strict=True,
        now_utc="2027-01-01T00:00:00Z",
        fetcher=lambda u: blobs[u],
    )
    assert m3["updated_at_utc"] == "2027-01-01T00:00:00Z"
    assert (
        m3["datasets"]["ev_chargers.json"]["sha256"]
        != m1["datasets"]["ev_chargers.json"]["sha256"]
    )
