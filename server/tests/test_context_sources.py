"""Offline unit tests for Phase 1a open-data context source parsers and envelopes."""

from __future__ import annotations

import json
import unittest
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

from pydantic import ValidationError

from app.context_sources import (
    HKO_WEATHER_TTL_SECONDS,
    HKT,
    SOURCE_EPD_EV_CHARGERS,
    SOURCE_HK_HOLIDAYS,
    SOURCE_HKO_WEATHER,
    SOURCE_TD_SPECIAL_TRAFFIC,
    TD_SPECIAL_TRAFFIC_URL,
    ContextSourceEnvelope,
    ContextSourceStatus,
    EpdEvChargersPayload,
    EvChargerStation,
    FetchError,
    FetchResult,
    HkHolidaysPayload,
    evaluate_envelope,
    fetch_epd_ev_chargers,
    fetch_hk_holidays,
    fetch_hko_weather,
    fetch_td_special_traffic,
    http_fetch,
    is_holiday,
    parse_epd_ev_chargers,
    parse_hk_holidays,
    parse_hko_weather,
    parse_td_special_traffic,
    resolve_status,
    unavailable_envelope,
)

NOW_HKT = datetime(2026, 12, 15, 11, 30, 0, tzinfo=HKT)

HK_HOLIDAYS_1823_FIXTURE = json.dumps(
    {
        "vcalendar": [
            {
                "vevent": [
                    {
                        "dtstart": ["20261225", {"value": "DATE"}],
                        "dtend": ["20261226", {"value": "DATE"}],
                        "summary": "聖誕節",
                    },
                    {
                        "dtstart": ["20260101", {"value": "DATE"}],
                        "summary": "一月一日",
                    },
                    {
                        "dtstart": "2026-12-26",
                        "summary": "聖誕節後第一個周日",
                    },
                ]
            }
        ]
    },
    ensure_ascii=False,
).encode("utf-8")

HKO_RHRREAD_RAIN_FIXTURE = json.dumps(
    {
        "updateTime": "2026-12-15T11:20:00+08:00",
        "rainfall": {
            "data": [
                {"unit": "mm", "place": "中西區", "max": 0, "main": "FALSE"},
                {"unit": "mm", "place": "沙田", "max": 12.5, "main": "FALSE"},
                {"unit": "mm", "place": "大埔", "max": 4, "main": "FALSE"},
            ],
            "startTime": "2026-12-15T09:45:00+08:00",
            "endTime": "2026-12-15T10:45:00+08:00",
        },
    },
    ensure_ascii=False,
).encode("utf-8")

HKO_RHRREAD_DRY_FIXTURE = json.dumps(
    {
        "updateTime": "2026-12-15T11:25:00+08:00",
        "rainfall": {
            "data": [
                {"unit": "mm", "place": "中西區", "max": 0, "main": "FALSE"},
                {"unit": "mm", "place": "油尖旺", "max": 0, "main": "FALSE"},
            ]
        },
    },
    ensure_ascii=False,
).encode("utf-8")

HKO_WARNSUM_ACTIVE_FIXTURE = json.dumps(
    {
        "WRAIN": {
            "name": "黃色暴雨警告信號",
            "code": "WRAINY",
            "actionCode": "ISSUE",
            "issueTime": "2026-12-15T10:50:00+08:00",
            "updateTime": "2026-12-15T11:00:00+08:00",
        },
        "WTCSGNL": {
            "name": "一號戒備信號",
            "code": "WTCSGNL",
            "actionCode": "REISSUE",
            "issueTime": "2026-12-15T08:00:00+08:00",
            "updateTime": "2026-12-15T11:00:00+08:00",
        },
        "WFIRE": {
            "name": "黃色火災危險警告",
            "code": "WFIREY",
            "actionCode": "CANCEL",
            "issueTime": "2026-12-14T06:00:00+08:00",
            "updateTime": "2026-12-15T06:00:00+08:00",
        },
    },
    ensure_ascii=False,
).encode("utf-8")

TD_SPECIAL_TRAFFIC_XML_FIXTURE = """<?xml version="1.0" encoding="utf-8"?>
<body xmlns="http://data.one.gov.hk/td">
  <message>
    <msgID>286732</msgID>
    <Headline>紅磡海底隧道往香港方向交通意外</Headline>
    <ChinText>因交通意外，紅磡海底隧道往香港方向近收費廣場的部份行車線現已封閉。現時上址交通繁忙。</ChinText>
    <ReferenceDate>2026/12/15 上午11:10:05</ReferenceDate>
    <IncidentStatus>最新消息</IncidentStatus>
    <CurrentStatus>2</CurrentStatus>
  </message>
  <message>
    <msgID>286730</msgID>
    <Headline>獅子山隧道往九龍方向快線封閉</Headline>
    <ChinText>較早前因壞車而封閉的獅子山隧道往九龍方向快線現已重開。</ChinText>
    <ReferenceDate>2026/12/15 上午10:05:00</ReferenceDate>
    <IncidentStatus>已完結</IncidentStatus>
    <CurrentStatus>3</CurrentStatus>
  </message>
  <message>
    <msgID>286731</msgID>
    <Headline>公主道往紅隧方向擠塞</Headline>
    <ChinText>因車多關係，公主道往紅隧方向交通擠塞。</ChinText>
    <ReferenceDate>2026/12/15 下午12:05:00</ReferenceDate>
    <IncidentStatus>ACTIVE</IncidentStatus>
    <CurrentStatus>1</CurrentStatus>
  </message>
  <message>
    <msgID>286729</msgID>
    <Headline>大老山隧道事故已清除</Headline>
    <ChinText>事故已清除。</ChinText>
    <ReferenceDate>2026-12-15T09:30:00+08:00</ReferenceDate>
    <IncidentStatus>Cleared</IncidentStatus>
    <CurrentStatus>1</CurrentStatus>
  </message>
</body>
""".encode("utf-8")

TD_SPECIAL_TRAFFIC_V2_XML_FIXTURE = """<?xml version="1.0" encoding="utf-8"?>
<list>
  <message>
    <ID>425600</ID>
    <INCIDENT_NUMBER>INC-20261215-001</INCIDENT_NUMBER>
    <INCIDENT_HEADING_EN>Traffic Accident on Cross-Harbour Tunnel</INCIDENT_HEADING_EN>
    <INCIDENT_HEADING_CN>紅磡海底隧道往香港方向交通意外</INCIDENT_HEADING_CN>
    <INCIDENT_DETAIL_CN>部份行車線現已封閉。</INCIDENT_DETAIL_CN>
    <CONTENT_EN>Some lanes of Cross-Harbour Tunnel (Hong Kong bound) are closed due to traffic accident.</CONTENT_EN>
    <CONTENT_CN>因交通意外，紅磡海底隧道往香港方向的部份行車線現已封閉。駕駛人士請考慮改用其他道路。</CONTENT_CN>
    <ANNOUNCEMENT_DATE>2026-12-15T18:12:00</ANNOUNCEMENT_DATE>
    <INCIDENT_STATUS_EN>NEW</INCIDENT_STATUS_EN>
    <INCIDENT_STATUS_CN>最新消息</INCIDENT_STATUS_CN>
  </message>
  <message>
    <ID>425599</ID>
    <INCIDENT_NUMBER>INC-20261215-000</INCIDENT_NUMBER>
    <INCIDENT_HEADING_CN>東區走廊慢線重開</INCIDENT_HEADING_CN>
    <CONTENT_CN>較早前因壞車而封閉的東區走廊往柴灣方向慢線現已重開。</CONTENT_CN>
    <ANNOUNCEMENT_DATE>2026-12-15T17:40:00</ANNOUNCEMENT_DATE>
    <INCIDENT_STATUS_EN>CLOSED</INCIDENT_STATUS_EN>
    <INCIDENT_STATUS_CN>已完結</INCIDENT_STATUS_CN>
  </message>
  <message>
    <ID>425601</ID>
    <INCIDENT_HEADING_EN>Congestion on Princess Margaret Road</INCIDENT_HEADING_EN>
    <INCIDENT_DETAIL_EN>Traffic is busy on Princess Margaret Road towards Cross-Harbour Tunnel.</INCIDENT_DETAIL_EN>
    <ANNOUNCEMENT_DATE>2026-12-15T18:10:00</ANNOUNCEMENT_DATE>
    <INCIDENT_STATUS_EN>UPDATE</INCIDENT_STATUS_EN>
  </message>
</list>
""".encode("utf-8")

EPD_EV_CHARGERS_FIXTURE = json.dumps(
    {
        "stations": [
            {
                "id": "EPD-001",
                "name_tc": "林士街多層停車場",
                "address_tc": "香港中環林士街2號",
                "district_tc": "中西區",
                "lat": 22.2869,
                "lng": 114.1528,
                "standard": 2,
                "medium": 10,
                "quick": 4,
                "available_chargers": 99,  # Must never leak into static schema
            },
            {
                "id": "EPD-002",
                "name": "City Hall Car Park",
                "address": "1 Edinburgh Place, Central",
                "district": "Central & Western",
                "latitude": 22.2825,
                "longitude": 114.1618,
                "標準BS1363 數目": "0",
                "中速IEC62196 數目": "6",
                "快速CCS DC COMBO 數目": "0",
            },
        ]
    },
    ensure_ascii=False,
).encode("utf-8")


class MethodBEnvelopeTests(unittest.TestCase):
    def test_resolve_status_and_expiry_boundaries(self) -> None:
        obs = NOW_HKT - timedelta(minutes=10)
        exp = NOW_HKT + timedelta(minutes=5)
        env = ContextSourceEnvelope(
            source_id=SOURCE_HKO_WEATHER,
            status=ContextSourceStatus.OK,
            observed_at=obs,
            expires_at=exp,
            payload={"ok": True},
        )
        self.assertEqual(resolve_status(env, exp - timedelta(seconds=1)), ContextSourceStatus.OK)
        self.assertEqual(resolve_status(env, exp), ContextSourceStatus.STALE)
        self.assertEqual(resolve_status(env, exp + timedelta(seconds=1)), ContextSourceStatus.STALE)

        evaluated = evaluate_envelope(env, exp)
        self.assertEqual(evaluated.status, ContextSourceStatus.STALE)
        self.assertEqual(evaluated.observed_at, obs)
        self.assertEqual(evaluated.expires_at, exp)

    def test_unavailable_invariants_and_naive_now_rejected(self) -> None:
        unavail = unavailable_envelope(SOURCE_HK_HOLIDAYS)
        self.assertEqual(unavail.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(unavail.observed_at)
        self.assertIsNone(unavail.expires_at)
        self.assertIsNone(unavail.payload)
        self.assertEqual(resolve_status(unavail, NOW_HKT), ContextSourceStatus.UNAVAILABLE)

        with self.assertRaises(ValidationError):
            ContextSourceEnvelope(
                source_id=SOURCE_HK_HOLIDAYS,
                status=ContextSourceStatus.UNAVAILABLE,
                payload={"should": "fail"},
            )
        with self.assertRaises(ValueError):
            resolve_status(unavail, datetime(2026, 12, 15, 11, 30))


class HttpFetchTests(unittest.TestCase):
    def test_http_fetch_sends_browser_compatible_user_agent(self) -> None:
        captured_requests: list[object] = []

        class FakeResponse:
            status = 200
            headers: dict[str, str] = {}

            def __enter__(self) -> "FakeResponse":
                return self

            def __exit__(self, *_args: object) -> None:
                return None

            def read(self) -> bytes:
                return b"ok"

        def fake_urlopen(request: object, timeout: float = 0.0) -> FakeResponse:
            captured_requests.append(request)
            return FakeResponse()

        with patch("app.context_sources.urllib.request.urlopen", side_effect=fake_urlopen):
            result = http_fetch("https://example.invalid/feed")

        self.assertEqual(result.status, 200)
        self.assertEqual(result.body, b"ok")
        self.assertEqual(len(captured_requests), 1)
        req = captured_requests[0]
        headers = {k.lower(): v for k, v in req.header_items()}  # type: ignore[attr-defined]
        self.assertIn("user-agent", headers)
        self.assertIn("Mozilla/5.0", headers["user-agent"])


class HkHolidaysTests(unittest.TestCase):
    def test_parse_1823_vcalendar_json_and_is_holiday(self) -> None:
        env = parse_hk_holidays(HK_HOLIDAYS_1823_FIXTURE, now=NOW_HKT)
        self.assertEqual(env.source_id, SOURCE_HK_HOLIDAYS)
        self.assertEqual(env.status, ContextSourceStatus.OK)
        self.assertIsNotNone(env.payload)
        assert env.payload is not None
        self.assertEqual(env.payload.dates, ["2026-01-01", "2026-12-25", "2026-12-26"])
        self.assertEqual(env.payload.summaries["2026-12-25"], "聖誕節")

        self.assertTrue(env.payload.is_holiday(date(2026, 12, 25)))
        self.assertTrue(env.payload.is_holiday("20260101"))
        self.assertFalse(env.payload.is_holiday("2026-12-15"))
        # 2026-12-24 16:00 UTC == 2026-12-25 00:00 HKT
        self.assertTrue(is_holiday(env, datetime(2026, 12, 24, 16, 0, tzinfo=UTC), now=NOW_HKT))
        self.assertFalse(is_holiday(env, datetime(2026, 12, 24, 15, 59, tzinfo=UTC), now=NOW_HKT))

    def test_parse_plain_list_and_empty_vs_invalid(self) -> None:
        env_list = parse_hk_holidays(["2026-05-01", "20260525"], now=NOW_HKT)
        self.assertEqual(env_list.status, ContextSourceStatus.OK)
        assert env_list.payload is not None
        self.assertEqual(env_list.payload.dates, ["2026-05-01", "2026-05-25"])

        empty_ok = parse_hk_holidays({"vcalendar": [{"vevent": []}]}, now=NOW_HKT)
        self.assertEqual(empty_ok.status, ContextSourceStatus.OK)
        assert empty_ok.payload is not None
        self.assertEqual(empty_ok.payload.dates, [])
        self.assertFalse(is_holiday(empty_ok, "2026-12-25", now=NOW_HKT))

        bad_obj = parse_hk_holidays("{}", now=NOW_HKT)
        self.assertEqual(bad_obj.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(bad_obj.payload)
        self.assertIsNone(is_holiday(bad_obj, "2026-12-25"))

        bad_json = parse_hk_holidays(b"{not-json", now=NOW_HKT)
        self.assertEqual(bad_json.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(bad_json.payload)

        # Stale holiday envelope must return None (unknown != False)
        stale_now = env_list.expires_at  # type: ignore[operator]
        self.assertIsNotNone(stale_now)
        assert stale_now is not None
        self.assertIsNone(is_holiday(env_list, "2026-05-01", now=stale_now))

    def test_fetch_hk_holidays_injectable(self) -> None:
        env = fetch_hk_holidays(
            lambda _url: FetchResult(status=200, body=HK_HOLIDAYS_1823_FIXTURE),
            now=NOW_HKT,
        )
        self.assertEqual(env.status, ContextSourceStatus.OK)

        def fail_fetch(_url: str) -> FetchResult:
            raise FetchError("timeout")

        unavail = fetch_hk_holidays(fail_fetch, now=NOW_HKT)
        self.assertEqual(unavail.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(unavail.payload)

        http_err = fetch_hk_holidays(lambda _url: FetchResult(status=503, body=b""), now=NOW_HKT)
        self.assertEqual(http_err.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(http_err.payload)


class HkoWeatherTests(unittest.TestCase):
    def test_parse_raining_with_active_and_cancelled_warnings(self) -> None:
        env = parse_hko_weather(
            HKO_RHRREAD_RAIN_FIXTURE,
            HKO_WARNSUM_ACTIVE_FIXTURE,
            now=NOW_HKT,
            ttl_seconds=900,
        )
        self.assertEqual(env.source_id, SOURCE_HKO_WEATHER)
        self.assertEqual(env.status, ContextSourceStatus.OK)
        self.assertEqual(env.observed_at, datetime.fromisoformat("2026-12-15T11:20:00+08:00"))
        self.assertEqual(env.expires_at, datetime.fromisoformat("2026-12-15T11:35:00+08:00"))
        assert env.payload is not None
        self.assertTrue(env.payload.is_raining)
        self.assertEqual(env.payload.active_warnings, ["WRAINY", "WTCSGNL"])
        self.assertEqual(env.payload.max_rainfall_mm, 12.5)

    def test_parse_dry_and_no_warnings_distinguished_from_unavailable(self) -> None:
        env = parse_hko_weather(HKO_RHRREAD_DRY_FIXTURE, "{}", now=NOW_HKT)
        self.assertEqual(env.status, ContextSourceStatus.OK)
        assert env.payload is not None
        self.assertFalse(env.payload.is_raining)
        self.assertEqual(env.payload.active_warnings, [])
        self.assertEqual(env.payload.max_rainfall_mm, 0.0)

        # Rainstorm warning active even with 0 mm reading still counts as raining
        rain_warn = json.dumps({"WRAIN": {"code": "WRAINR", "actionCode": "ISSUE"}})
        env_warn = parse_hko_weather(HKO_RHRREAD_DRY_FIXTURE, rain_warn, now=NOW_HKT)
        self.assertEqual(env_warn.status, ContextSourceStatus.OK)
        assert env_warn.payload is not None
        self.assertTrue(env_warn.payload.is_raining)
        self.assertEqual(env_warn.payload.active_warnings, ["WRAINR"])

    def test_stale_upstream_update_time_and_malformed_inputs(self) -> None:
        # updateTime is 11:20 + ttl 900s => expires at 11:35; at 11:35 it becomes STALE
        stale_env = parse_hko_weather(
            HKO_RHRREAD_RAIN_FIXTURE,
            "{}",
            now=datetime.fromisoformat("2026-12-15T11:35:00+08:00"),
            ttl_seconds=900,
        )
        self.assertEqual(stale_env.status, ContextSourceStatus.STALE)
        self.assertEqual(stale_env.observed_at, datetime.fromisoformat("2026-12-15T11:20:00+08:00"))

        fresh_env = parse_hko_weather(
            HKO_RHRREAD_RAIN_FIXTURE,
            "{}",
            now=datetime.fromisoformat("2026-12-15T11:34:59+08:00"),
            ttl_seconds=900,
        )
        self.assertEqual(fresh_env.status, ContextSourceStatus.OK)

        missing_update_time = json.dumps({"rainfall": {"data": []}})
        bad_env = parse_hko_weather(missing_update_time, "{}", now=NOW_HKT)
        self.assertEqual(bad_env.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(bad_env.payload)
        self.assertIsNone(bad_env.observed_at)

        missing_rainfall = json.dumps({"updateTime": "2026-12-15T11:25:00+08:00"})
        bad_rainfall = parse_hko_weather(missing_rainfall, "{}", now=NOW_HKT)
        self.assertEqual(bad_rainfall.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(bad_rainfall.payload)

        bad_warnsum = parse_hko_weather(HKO_RHRREAD_DRY_FIXTURE, b"[]", now=NOW_HKT)
        self.assertEqual(bad_warnsum.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(bad_warnsum.payload)

    def test_fetch_hko_weather_partial_failure_returns_unavailable(self) -> None:
        def partial_fail(url: str) -> FetchResult:
            if "rhrread" in url:
                return FetchResult(status=200, body=HKO_RHRREAD_DRY_FIXTURE)
            raise FetchError("warnsum timeout")

        env = fetch_hko_weather(partial_fail, now=NOW_HKT)
        self.assertEqual(env.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(env.payload)

    def test_default_ttl_covers_hourly_update_cycle(self) -> None:
        self.assertEqual(HKO_WEATHER_TTL_SECONDS, 4500)

        env = parse_hko_weather(
            HKO_RHRREAD_RAIN_FIXTURE,
            "{}",
            now=datetime.fromisoformat("2026-12-15T12:25:00+08:00"),
        )
        self.assertEqual(env.status, ContextSourceStatus.OK)
        self.assertEqual(env.observed_at, datetime.fromisoformat("2026-12-15T11:20:00+08:00"))
        self.assertEqual(env.expires_at, datetime.fromisoformat("2026-12-15T12:35:00+08:00"))
        self.assertEqual(
            resolve_status(env, datetime.fromisoformat("2026-12-15T12:34:59+08:00")),
            ContextSourceStatus.OK,
        )
        self.assertEqual(
            resolve_status(env, datetime.fromisoformat("2026-12-15T12:35:00+08:00")),
            ContextSourceStatus.STALE,
        )


class TdSpecialTrafficTests(unittest.TestCase):
    def test_parse_active_and_filter_ended_incidents(self) -> None:
        env = parse_td_special_traffic(
            TD_SPECIAL_TRAFFIC_XML_FIXTURE,
            now=NOW_HKT,
            observed_at=NOW_HKT - timedelta(minutes=2),
        )
        self.assertEqual(env.source_id, SOURCE_TD_SPECIAL_TRAFFIC)
        self.assertEqual(env.status, ContextSourceStatus.OK)
        assert env.payload is not None
        self.assertEqual(env.payload.incident_count, 2)
        self.assertEqual([i.msg_id for i in env.payload.incidents], ["286732", "286731"])

        first = env.payload.incidents[0]
        self.assertEqual(first.headline, "紅磡海底隧道往香港方向交通意外")
        self.assertIn("部份行車線現已封閉", first.text)
        self.assertEqual(first.reference_date, datetime(2026, 12, 15, 11, 10, 5, tzinfo=HKT))
        self.assertEqual(first.status, "最新消息")

        second = env.payload.incidents[1]
        self.assertEqual(second.reference_date, datetime(2026, 12, 15, 12, 5, 0, tzinfo=HKT))
        self.assertEqual(second.status, "ACTIVE")

    def test_empty_valid_xml_vs_broken_xml_and_expiry(self) -> None:
        empty_xml = b'<?xml version="1.0" encoding="utf-8"?><body xmlns="http://data.one.gov.hk/td"></body>'
        empty_env = parse_td_special_traffic(empty_xml, now=NOW_HKT)
        self.assertEqual(empty_env.status, ContextSourceStatus.OK)
        assert empty_env.payload is not None
        self.assertEqual(empty_env.payload.incidents, [])
        self.assertEqual(empty_env.payload.incident_count, 0)

        stale_env = parse_td_special_traffic(
            empty_xml,
            now=NOW_HKT,
            observed_at=NOW_HKT - timedelta(minutes=15),
            ttl_seconds=900,
        )
        self.assertEqual(stale_env.status, ContextSourceStatus.STALE)

        broken_xml = b"<body xmlns='http://data.one.gov.hk/td'><message><msgID>1</msgID>"
        self.assertEqual(parse_td_special_traffic(broken_xml, now=NOW_HKT).status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(parse_td_special_traffic(broken_xml, now=NOW_HKT).payload)

        html_err = b"<html><body>502 Bad Gateway</body></html>"
        self.assertEqual(parse_td_special_traffic(html_err, now=NOW_HKT).status, ContextSourceStatus.UNAVAILABLE)

        missing_id = b"<body><message><Headline>Test</Headline></message></body>"
        self.assertEqual(parse_td_special_traffic(missing_id, now=NOW_HKT).status, ContextSourceStatus.UNAVAILABLE)

    def test_fetch_td_special_traffic_error_safe(self) -> None:
        with self.assertLogs("app.context_sources", level="WARNING") as non_200_logs:
            env = fetch_td_special_traffic(
                lambda _url: FetchResult(status=500, body=b"secret_raw_body_should_not_log"),
                now=NOW_HKT,
            )
        self.assertEqual(env.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(env.payload)
        non_200_output = "\n".join(non_200_logs.output)
        self.assertIn("500", non_200_output)
        self.assertNotIn("secret_raw_body_should_not_log", non_200_output)

        def fail_fetch(_url: str) -> FetchResult:
            raise FetchError("timeout")

        with self.assertLogs("app.context_sources", level="WARNING") as exc_logs:
            exc_env = fetch_td_special_traffic(fail_fetch, now=NOW_HKT)
        self.assertEqual(exc_env.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(exc_env.payload)
        self.assertIn("FetchError", "\n".join(exc_logs.output))

    def test_default_url_points_to_official_td_xml(self) -> None:
        expected_url = "https://www.td.gov.hk/tc/special_news/trafficnews.xml"
        self.assertEqual(TD_SPECIAL_TRAFFIC_URL, expected_url)

        seen_urls: list[str] = []

        def fake_fetch(url: str) -> FetchResult:
            seen_urls.append(url)
            return FetchResult(status=200, body=TD_SPECIAL_TRAFFIC_XML_FIXTURE)

        env = fetch_td_special_traffic(fake_fetch, now=NOW_HKT)
        self.assertEqual(seen_urls, [expected_url])
        self.assertEqual(env.status, ContextSourceStatus.OK)

    def test_parse_td_v2_list_xml_tags(self) -> None:
        v2_now = datetime(2026, 12, 15, 18, 15, 0, tzinfo=HKT)
        env = parse_td_special_traffic(TD_SPECIAL_TRAFFIC_V2_XML_FIXTURE, now=v2_now)
        self.assertEqual(env.source_id, SOURCE_TD_SPECIAL_TRAFFIC)
        self.assertEqual(env.status, ContextSourceStatus.OK)
        assert env.payload is not None
        self.assertEqual(env.payload.incident_count, 2)

        first, second = env.payload.incidents
        self.assertEqual(first.msg_id, "INC-20261215-001")
        self.assertEqual(first.headline, "紅磡海底隧道往香港方向交通意外")
        self.assertIn("駕駛人士請考慮改用其他道路", first.text)
        self.assertEqual(first.reference_date, datetime(2026, 12, 15, 18, 12, 0, tzinfo=HKT))
        self.assertEqual(first.status, "NEW")

        self.assertEqual(second.msg_id, "425601")
        self.assertEqual(second.headline, "Congestion on Princess Margaret Road")
        self.assertEqual(
            second.text,
            "Traffic is busy on Princess Margaret Road towards Cross-Harbour Tunnel.",
        )
        self.assertEqual(second.reference_date, datetime(2026, 12, 15, 18, 10, 0, tzinfo=HKT))
        self.assertEqual(second.status, "UPDATE")


class EpdEvChargersTests(unittest.TestCase):
    def test_parse_static_ev_stations_no_live_vacancies(self) -> None:
        env = parse_epd_ev_chargers(EPD_EV_CHARGERS_FIXTURE, now=NOW_HKT)
        self.assertEqual(env.source_id, SOURCE_EPD_EV_CHARGERS)
        self.assertEqual(env.status, ContextSourceStatus.OK)
        assert env.payload is not None
        self.assertEqual(env.payload.station_count, 2)

        s1, s2 = env.payload.stations
        self.assertEqual(s1.station_id, "EPD-001")
        self.assertEqual(s1.name, "林士街多層停車場")
        self.assertEqual(s1.district, "中西區")
        self.assertEqual((s1.standard_count, s1.medium_count, s1.quick_count), (2, 10, 4))
        self.assertEqual(s1.total_chargers, 16)
        self.assertTrue(s1.has_ev_charger)
        self.assertTrue(s1.has_quick_charger)

        self.assertEqual(s2.name, "City Hall Car Park")
        self.assertEqual((s2.standard_count, s2.medium_count, s2.quick_count), (0, 6, 0))
        self.assertEqual(s2.total_chargers, 6)
        self.assertTrue(s2.has_ev_charger)
        self.assertFalse(s2.has_quick_charger)

        forbidden_live_fields = {"vacancies", "available", "free_slots", "available_chargers"}
        self.assertTrue(forbidden_live_fields.isdisjoint(EvChargerStation.model_fields.keys()))
        self.assertTrue(forbidden_live_fields.isdisjoint(s1.model_dump().keys()))

    def test_parse_geojson_empty_invalid_and_expiry(self) -> None:
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [114.172, 22.301]},
                    "properties": {"name": "TST EV Hub", "quick_count": 2},
                }
            ],
        }
        geo_env = parse_epd_ev_chargers(geojson, now=NOW_HKT)
        self.assertEqual(geo_env.status, ContextSourceStatus.OK)
        assert geo_env.payload is not None
        self.assertEqual(geo_env.payload.stations[0].lat, 22.301)
        self.assertEqual(geo_env.payload.stations[0].lng, 114.172)

        empty_ok = parse_epd_ev_chargers({"stations": []}, now=NOW_HKT)
        self.assertEqual(empty_ok.status, ContextSourceStatus.OK)
        assert empty_ok.payload is not None
        self.assertEqual(empty_ok.payload.station_count, 0)

        assert empty_ok.expires_at is not None
        self.assertEqual(resolve_status(empty_ok, empty_ok.expires_at - timedelta(seconds=1)), ContextSourceStatus.OK)
        self.assertEqual(resolve_status(empty_ok, empty_ok.expires_at), ContextSourceStatus.STALE)

        for bad in (
            b"{broken",
            {},
            [{"lat": 22.3, "lng": 114.1}],  # missing name
            [{"name": "Bad Count", "quick": "abc"}],
            [{"name": "Out of HK", "lat": 0.0, "lng": 0.0}],
        ):
            env = parse_epd_ev_chargers(bad, now=NOW_HKT)
            self.assertEqual(env.status, ContextSourceStatus.UNAVAILABLE)
            self.assertIsNone(env.payload)

        unavail = fetch_epd_ev_chargers(lambda _url: (_ for _ in ()).throw(FetchError("down")), now=NOW_HKT)
        self.assertEqual(unavail.status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(unavail.payload)


if __name__ == "__main__":
    unittest.main()
