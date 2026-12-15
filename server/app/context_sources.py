"""Phase 1a standalone open-data context source fetchers and parsers.

Implements Method B three-state envelopes (``OK`` / ``STALE`` / ``UNAVAILABLE``)
and pure offline-testable parsers for the four Phase 1 public context sources
specified in ``docs/CONTEXT_AND_TAGS_SPEC.md`` (§2-§3):

1. ``hk_holidays`` — GovHK / 1823 Hong Kong public holidays JSON.
2. ``hko_weather`` — HKO ``rhrread`` and ``warnsum`` JSON.
3. ``td_special_traffic`` — Transport Department Special Traffic News v2 XML.
4. ``epd_ev_chargers`` — EPD static public EV charging station list (no live vacancies).

This module is standalone and performs no writes to GCS, Firestore, or BigQuery.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from enum import StrEnum
from typing import Any, Callable, Generic, TypeVar
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

HKT = ZoneInfo("Asia/Hong_Kong")

SOURCE_HK_HOLIDAYS = "hk_holidays"
SOURCE_HKO_WEATHER = "hko_weather"
SOURCE_TD_SPECIAL_TRAFFIC = "td_special_traffic"
SOURCE_EPD_EV_CHARGERS = "epd_ev_chargers"

HK_HOLIDAYS_URL = os.environ.get(
    "HK_HOLIDAYS_URL",
    "https://www.1823.gov.hk/common/ical/tc.json",
)
HKO_RHRREAD_URL = os.environ.get(
    "HKO_RHRREAD_URL",
    "https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=rhrread&lang=tc",
)
HKO_WARNSUM_URL = os.environ.get(
    "HKO_WARNSUM_URL",
    "https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType=warnsum&lang=tc",
)
TD_SPECIAL_TRAFFIC_URL = os.environ.get(
    "TD_SPECIAL_TRAFFIC_URL",
    "https://www.td.gov.hk/tc/special_news/trafficnews.xml",
)
EPD_EV_CHARGERS_URL = os.environ.get(
    "EPD_EV_CHARGERS_URL",
    "https://www.epd.gov.hk/epd/tc_chi/environmentinhk/air/prob_solutions/files/ev_charging_stations.json",
)

HK_HOLIDAYS_TTL_SECONDS = 86400
HKO_WEATHER_TTL_SECONDS = 4500
TD_SPECIAL_TRAFFIC_TTL_SECONDS = 900
EPD_EV_CHARGERS_TTL_SECONDS = 7 * 86400

DEFAULT_FETCH_TIMEOUT_SECONDS = 8.0
DEFAULT_FETCH_MAX_ATTEMPTS = 2
DEFAULT_FETCH_BACKOFF_SECONDS = 1.0
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

logger = logging.getLogger(__name__)

# HK bounding box (lat_min, lat_max, lng_min, lng_max)
HK_BBOX = (22.153, 22.563, 113.835, 114.441)

_ENDED_STATUS_TOKENS = (
    "完結",
    "已完結",
    "已清除",
    "已取消",
    "重開",
    "恢復正常",
    "ended",
    "closed",
    "cleared",
    "cancelled",
    "canceled",
    "resolved",
    "inactive",
    "reopened",
)
_ENDED_CURRENT_CODES = frozenset({"3", "4"})
_ALLOWED_TD_ROOT_TAGS = frozenset({"body", "stn", "messages", "trafficnews", "list"})

_ZH_DATETIME_RE = re.compile(
    r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})\s+(上午|下午)\s*(\d{1,2}):(\d{2})(?::(\d{2}))?$"
)
_EN_AMPM_DATETIME_RE = re.compile(
    r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(AM|PM)$",
    re.IGNORECASE,
)
_PLAIN_DATETIME_RE = re.compile(
    r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})(?:[T\s](\d{1,2}):(\d{2})(?::(\d{2}))?)?$"
)


def _is_tz_aware(dt: datetime) -> bool:
    return dt.tzinfo is not None and dt.utcoffset() is not None


def _require_tz_aware(dt: datetime, label: str = "now") -> datetime:
    if not _is_tz_aware(dt):
        raise ValueError(f"{label} must be timezone-aware")
    return dt


# --------------------------------------------------------------------------- Method B Envelope


class ContextSourceStatus(StrEnum):
    """Explicit three-state status for external context sources (Method B)."""

    OK = "OK"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"


TPayload = TypeVar("TPayload")


class ContextSourceEnvelope(BaseModel, Generic[TPayload]):
    """Method B three-state envelope wrapping every external context source."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, max_length=64)
    status: ContextSourceStatus
    observed_at: datetime | None = None
    expires_at: datetime | None = None
    payload: TPayload | None = None

    @model_validator(mode="after")
    def validate_three_state_invariants(self) -> "ContextSourceEnvelope[TPayload]":
        if self.observed_at is not None and not _is_tz_aware(self.observed_at):
            raise ValueError("observed_at must include a timezone")
        if self.expires_at is not None and not _is_tz_aware(self.expires_at):
            raise ValueError("expires_at must include a timezone")

        if self.status == ContextSourceStatus.UNAVAILABLE:
            if self.payload is not None:
                raise ValueError("UNAVAILABLE envelope must have payload=None")
            return self

        if self.payload is None:
            raise ValueError(f"{self.status} envelope requires a non-null payload")
        if self.observed_at is None or self.expires_at is None:
            raise ValueError(f"{self.status} envelope requires observed_at and expires_at")
        if self.expires_at < self.observed_at:
            raise ValueError("expires_at must not precede observed_at")
        return self


def unavailable_envelope(source_id: str) -> ContextSourceEnvelope[None]:
    """Return a clean UNAVAILABLE envelope without fabricating timestamps or payload."""
    return ContextSourceEnvelope(
        source_id=source_id,
        status=ContextSourceStatus.UNAVAILABLE,
        observed_at=None,
        expires_at=None,
        payload=None,
    )


def resolve_status(envelope: ContextSourceEnvelope[Any], now: datetime) -> ContextSourceStatus:
    """Pure function determining Method B status at ``now`` without mutating timestamps."""
    _require_tz_aware(now, "now")
    if (
        envelope.status == ContextSourceStatus.UNAVAILABLE
        or envelope.payload is None
        or envelope.expires_at is None
    ):
        return ContextSourceStatus.UNAVAILABLE
    if now >= envelope.expires_at:
        return ContextSourceStatus.STALE
    return ContextSourceStatus.OK


def evaluate_envelope(
    envelope: ContextSourceEnvelope[TPayload],
    now: datetime,
) -> ContextSourceEnvelope[TPayload]:
    """Return a copy of ``envelope`` with status evaluated at ``now``."""
    return envelope.model_copy(update={"status": resolve_status(envelope, now)})


# --------------------------------------------------------------------------- Injectable Fetcher


class FetchError(RuntimeError):
    """Raised by HTTP fetchers on transport, timeout, or retry-exhausted errors."""


@dataclass(frozen=True)
class FetchResult:
    """Minimal HTTP response container for injectable source fetching."""

    status: int
    body: bytes = b""
    etag: str | None = None
    last_modified: datetime | None = None


Fetcher = Callable[[str], FetchResult]


def _parse_http_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(UTC) if _is_tz_aware(parsed) else parsed.replace(tzinfo=UTC)


def http_fetch(
    url: str,
    *,
    accept: str = "*/*",
    timeout: float = DEFAULT_FETCH_TIMEOUT_SECONDS,
    attempts: int = DEFAULT_FETCH_MAX_ATTEMPTS,
    backoff: float = DEFAULT_FETCH_BACKOFF_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> FetchResult:
    """Fetch ``url`` via stdlib urllib with bounded retries on transient errors."""
    headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": accept,
    }
    last_error: Exception | None = None
    total_attempts = max(1, attempts)
    for attempt in range(total_attempts):
        if attempt:
            sleep(backoff)
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return FetchResult(
                    status=int(getattr(response, "status", 200) or 200),
                    body=response.read(),
                    etag=response.headers.get("ETag"),
                    last_modified=_parse_http_date(response.headers.get("Last-Modified")),
                )
        except urllib.error.HTTPError as error:
            last_error = error
            if 400 <= error.code < 500 and error.code not in (408, 429):
                break
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last_error = error
    raise FetchError(f"GET {url} failed: {last_error}")


def _decode_json_value(raw: bytes | str | dict[str, Any] | list[Any]) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, bytes):
        text = raw.decode("utf-8-sig")
    elif isinstance(raw, str):
        text = raw.lstrip("\ufeff")
    else:
        raise TypeError("unsupported JSON input type")
    return json.loads(text)


# --------------------------------------------------------------------------- 1. HK Public Holidays


class HkHolidaysPayload(BaseModel):
    """Normalized Hong Kong public holidays payload."""

    model_config = ConfigDict(extra="forbid")

    dates: list[str] = Field(default_factory=list)
    summaries: dict[str, str] = Field(default_factory=dict)

    def is_holiday(self, date_hkt: date | datetime | str) -> bool:
        """Return whether ``date_hkt`` is in the normalized holiday set."""
        iso_date = _normalize_hkt_date(date_hkt)
        return iso_date in self.dates


def _normalize_date_str(value: str) -> str:
    cleaned = value.strip()
    if re.fullmatch(r"\d{8}", cleaned):
        cleaned = f"{cleaned[:4]}-{cleaned[4:6]}-{cleaned[6:8]}"
    elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
        pass
    else:
        raise ValueError(f"invalid holiday date string: {value!r}")
    return date.fromisoformat(cleaned).isoformat()


def _normalize_hkt_date(value: date | datetime | str) -> str:
    if isinstance(value, datetime):
        _require_tz_aware(value, "date_hkt")
        return value.astimezone(HKT).date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return _normalize_date_str(value)
    raise TypeError("date_hkt must be date, timezone-aware datetime, or ISO date string")


def is_holiday(
    source: ContextSourceEnvelope[HkHolidaysPayload] | HkHolidaysPayload,
    date_hkt: date | datetime | str,
    *,
    now: datetime | None = None,
) -> bool | None:
    """Check whether ``date_hkt`` is a public holiday.

    When given a ``ContextSourceEnvelope``, returns ``None`` if the envelope is
    ``STALE`` or ``UNAVAILABLE`` (unknown is never treated as ``False``).
    """
    if isinstance(source, HkHolidaysPayload):
        return source.is_holiday(date_hkt)
    effective_status = resolve_status(source, now) if now is not None else source.status
    if effective_status != ContextSourceStatus.OK or source.payload is None:
        return None
    return source.payload.is_holiday(date_hkt)


def _lower_keys(mapping: dict[str, Any]) -> dict[str, Any]:
    return {str(k).lower(): v for k, v in mapping.items()}


def _extract_dtstart(dtstart: Any) -> str:
    if isinstance(dtstart, list):
        if not dtstart or not isinstance(dtstart[0], str):
            raise ValueError("invalid dtstart array")
        return _normalize_date_str(dtstart[0])
    if isinstance(dtstart, str):
        return _normalize_date_str(dtstart)
    raise ValueError("invalid dtstart value")


def _extract_holidays_from_list(items: list[Any]) -> tuple[set[str], dict[str, str]]:
    dates: set[str] = set()
    summaries: dict[str, str] = {}
    for item in items:
        if isinstance(item, str):
            iso_date = _normalize_date_str(item)
            dates.add(iso_date)
        elif isinstance(item, dict):
            lowered = _lower_keys(item)
            raw_date = lowered.get("date") if "date" in lowered else lowered.get("dtstart")
            if raw_date is None:
                raise ValueError("holiday item missing date/dtstart")
            iso_date = _extract_dtstart(raw_date)
            dates.add(iso_date)
            summary = lowered.get("summary") or lowered.get("name") or ""
            if isinstance(summary, str) and summary.strip():
                summaries[iso_date] = summary.strip()
        else:
            raise ValueError("invalid holiday entry")
    return dates, summaries


def parse_hk_holidays(
    raw: bytes | str | dict[str, Any] | list[Any],
    *,
    now: datetime,
    observed_at: datetime | None = None,
    ttl_seconds: int = HK_HOLIDAYS_TTL_SECONDS,
) -> ContextSourceEnvelope[HkHolidaysPayload]:
    """Parse GovHK / 1823 public holiday JSON or date list into a Method B envelope."""
    _require_tz_aware(now, "now")
    if observed_at is not None:
        _require_tz_aware(observed_at, "observed_at")
    try:
        data = _decode_json_value(raw)
        dates: set[str] = set()
        summaries: dict[str, str] = {}

        if isinstance(data, list):
            dates, summaries = _extract_holidays_from_list(data)
        elif isinstance(data, dict):
            lowered = _lower_keys(data)
            if "vcalendar" in lowered:
                calendars = lowered["vcalendar"]
                if not isinstance(calendars, list) or not calendars:
                    raise ValueError("vcalendar must be a non-empty list")
                for cal in calendars:
                    if not isinstance(cal, dict):
                        raise ValueError("vcalendar item must be a dict")
                    cal_lower = _lower_keys(cal)
                    if "vevent" not in cal_lower or not isinstance(cal_lower["vevent"], list):
                        raise ValueError("vcalendar entry missing vevent list")
                    for event in cal_lower["vevent"]:
                        if not isinstance(event, dict):
                            raise ValueError("vevent entry must be a dict")
                        ev_lower = _lower_keys(event)
                        if "dtstart" not in ev_lower:
                            raise ValueError("vevent entry missing dtstart")
                        iso_date = _extract_dtstart(ev_lower["dtstart"])
                        dates.add(iso_date)
                        summary = ev_lower.get("summary")
                        if isinstance(summary, str) and summary.strip():
                            summaries[iso_date] = summary.strip()
            elif "holidays" in lowered or "dates" in lowered:
                key = "holidays" if "holidays" in lowered else "dates"
                entries = lowered[key]
                if not isinstance(entries, list):
                    raise ValueError(f"{key} must be a list")
                dates, summaries = _extract_holidays_from_list(entries)
            else:
                raise ValueError("unrecognized hk_holidays JSON object")
        else:
            raise ValueError("hk_holidays payload must be JSON object or list")

        obs = (observed_at or now).astimezone(HKT)
        exp = max(obs, now.astimezone(HKT)) + timedelta(seconds=ttl_seconds)
        payload = HkHolidaysPayload(dates=sorted(dates), summaries=dict(sorted(summaries.items())))
        envelope = ContextSourceEnvelope(
            source_id=SOURCE_HK_HOLIDAYS,
            status=ContextSourceStatus.OK,
            observed_at=obs,
            expires_at=exp,
            payload=payload,
        )
        return evaluate_envelope(envelope, now)
    except (ValueError, TypeError, json.JSONDecodeError, UnicodeDecodeError):
        return unavailable_envelope(SOURCE_HK_HOLIDAYS)


def fetch_hk_holidays(
    fetcher: Fetcher = http_fetch,
    *,
    url: str = HK_HOLIDAYS_URL,
    now: datetime | None = None,
    ttl_seconds: int = HK_HOLIDAYS_TTL_SECONDS,
) -> ContextSourceEnvelope[HkHolidaysPayload] | ContextSourceEnvelope[None]:
    """Fetch and parse HK public holidays safely; failures yield UNAVAILABLE."""
    current = _require_tz_aware(now, "now") if now is not None else datetime.now(HKT)
    try:
        result = fetcher(url)
        if result.status != 200:
            return unavailable_envelope(SOURCE_HK_HOLIDAYS)
        return parse_hk_holidays(
            result.body,
            now=current,
            observed_at=result.last_modified,
            ttl_seconds=ttl_seconds,
        )
    except Exception:
        return unavailable_envelope(SOURCE_HK_HOLIDAYS)


# --------------------------------------------------------------------------- 2. HKO Weather


class HkoWeatherPayload(BaseModel):
    """Normalized Hong Kong Observatory current weather and warnings payload."""

    model_config = ConfigDict(extra="forbid")

    is_raining: bool
    active_warnings: list[str] = Field(default_factory=list)
    max_rainfall_mm: float | None = Field(default=None, ge=0.0)


def _is_valid_non_negative_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and float(value) >= 0.0
    )


def parse_hko_weather(
    rhrread_raw: bytes | str | dict[str, Any],
    warnsum_raw: bytes | str | dict[str, Any],
    *,
    now: datetime,
    ttl_seconds: int = HKO_WEATHER_TTL_SECONDS,
) -> ContextSourceEnvelope[HkoWeatherPayload]:
    """Parse HKO ``rhrread`` and ``warnsum`` JSON into a Method B envelope."""
    _require_tz_aware(now, "now")
    try:
        rhrread = _decode_json_value(rhrread_raw)
        warnsum = _decode_json_value(warnsum_raw)
        if not isinstance(rhrread, dict) or not isinstance(warnsum, dict):
            raise ValueError("rhrread and warnsum must be JSON objects")

        raw_update_time = rhrread.get("updateTime")
        if not isinstance(raw_update_time, str) or not raw_update_time.strip():
            raise ValueError("rhrread missing updateTime")
        observed_at = datetime.fromisoformat(raw_update_time.strip())
        if not _is_tz_aware(observed_at):
            raise ValueError("rhrread updateTime must include a timezone")

        rainfall = rhrread.get("rainfall")
        if not isinstance(rainfall, dict) or not isinstance(rainfall.get("data"), list):
            raise ValueError("rhrread missing rainfall.data list")

        rainfall_values: list[float] = []
        for entry in rainfall["data"]:
            if not isinstance(entry, dict):
                raise ValueError("rainfall.data item must be a dict")
            if "max" in entry and entry["max"] is not None:
                if not _is_valid_non_negative_number(entry["max"]):
                    raise ValueError("invalid rainfall max value")
                rainfall_values.append(float(entry["max"]))

        max_rainfall_mm = max(rainfall_values) if rainfall_values else None

        active_warning_codes: set[str] = set()
        for key, entry in warnsum.items():
            if not isinstance(entry, dict):
                raise ValueError("warnsum entry must be a dict")
            action_code = str(entry.get("actionCode") or "").strip().upper()
            if action_code == "CANCEL":
                continue
            code = str(entry.get("code") or key).strip().upper()
            if not code:
                raise ValueError("warnsum entry missing warning code")
            active_warning_codes.add(code)

        active_warnings = sorted(active_warning_codes)
        is_raining = (
            max_rainfall_mm is not None and max_rainfall_mm > 0.0
        ) or any(code.startswith("WRAIN") for code in active_warnings)

        expires_at = observed_at + timedelta(seconds=ttl_seconds)
        payload = HkoWeatherPayload(
            is_raining=is_raining,
            active_warnings=active_warnings,
            max_rainfall_mm=max_rainfall_mm,
        )
        envelope = ContextSourceEnvelope(
            source_id=SOURCE_HKO_WEATHER,
            status=ContextSourceStatus.OK,
            observed_at=observed_at,
            expires_at=expires_at,
            payload=payload,
        )
        return evaluate_envelope(envelope, now)
    except (ValueError, TypeError, json.JSONDecodeError, UnicodeDecodeError):
        return unavailable_envelope(SOURCE_HKO_WEATHER)


def fetch_hko_weather(
    fetcher: Fetcher = http_fetch,
    *,
    rhrread_url: str = HKO_RHRREAD_URL,
    warnsum_url: str = HKO_WARNSUM_URL,
    now: datetime | None = None,
    ttl_seconds: int = HKO_WEATHER_TTL_SECONDS,
) -> ContextSourceEnvelope[HkoWeatherPayload] | ContextSourceEnvelope[None]:
    """Fetch and parse HKO ``rhrread`` + ``warnsum`` safely; failures yield UNAVAILABLE."""
    current = _require_tz_aware(now, "now") if now is not None else datetime.now(HKT)
    try:
        rhrread_res = fetcher(rhrread_url)
        warnsum_res = fetcher(warnsum_url)
        if rhrread_res.status != 200 or warnsum_res.status != 200:
            return unavailable_envelope(SOURCE_HKO_WEATHER)
        return parse_hko_weather(
            rhrread_res.body,
            warnsum_res.body,
            now=current,
            ttl_seconds=ttl_seconds,
        )
    except Exception:
        return unavailable_envelope(SOURCE_HKO_WEATHER)


# --------------------------------------------------------------------------- 3. TD Special Traffic News v2


class TdTrafficIncident(BaseModel):
    """Normalized active incident from TD Special Traffic News v2 XML."""

    model_config = ConfigDict(extra="forbid")

    msg_id: str = Field(min_length=1)
    headline: str
    text: str
    reference_date: datetime | None = None
    status: str


class TdSpecialTrafficPayload(BaseModel):
    """Normalized TD Special Traffic News v2 payload."""

    model_config = ConfigDict(extra="forbid")

    incidents: list[TdTrafficIncident] = Field(default_factory=list)
    incident_count: int = Field(default=0, ge=0)


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _child_text(element: ET.Element, *names: str) -> str:
    by_tag: dict[str, str] = {}
    for child in element:
        tag = _local_tag(child.tag).lower()
        if tag in by_tag:
            continue
        text = (child.text or "").strip()
        if text:
            by_tag[tag] = text
    for name in names:
        text = by_tag.get(name.lower())
        if text:
            return text
    return ""


def _parse_td_reference_date(raw: str) -> datetime | None:
    text = raw.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
        return parsed if _is_tz_aware(parsed) else parsed.replace(tzinfo=HKT)
    except ValueError:
        pass

    match = _ZH_DATETIME_RE.match(text)
    if match:
        year, month, day, period, hour, minute, second = match.groups()
        hr = int(hour)
        if period == "下午" and hr < 12:
            hr += 12
        elif period == "上午" and hr == 12:
            hr = 0
        return datetime(
            int(year), int(month), int(day), hr, int(minute), int(second or 0), tzinfo=HKT
        )

    match = _EN_AMPM_DATETIME_RE.match(text)
    if match:
        year, month, day, hour, minute, second, period = match.groups()
        hr = int(hour)
        if period.upper() == "PM" and hr < 12:
            hr += 12
        elif period.upper() == "AM" and hr == 12:
            hr = 0
        return datetime(
            int(year), int(month), int(day), hr, int(minute), int(second or 0), tzinfo=HKT
        )

    match = _PLAIN_DATETIME_RE.match(text)
    if match:
        year, month, day, hour, minute, second = match.groups()
        return datetime(
            int(year),
            int(month),
            int(day),
            int(hour or 0),
            int(minute or 0),
            int(second or 0),
            tzinfo=HKT,
        )
    return None


def _is_ended_incident(incident_status: str, current_status: str) -> bool:
    if current_status.strip() in _ENDED_CURRENT_CODES:
        return True
    for raw_status in (incident_status, current_status):
        lowered = raw_status.strip().lower()
        if not lowered:
            continue
        if any(token in lowered for token in _ENDED_STATUS_TOKENS):
            return True
    return False


def parse_td_special_traffic(
    raw: bytes | str,
    *,
    now: datetime,
    observed_at: datetime | None = None,
    ttl_seconds: int = TD_SPECIAL_TRAFFIC_TTL_SECONDS,
) -> ContextSourceEnvelope[TdSpecialTrafficPayload]:
    """Parse TD Special Traffic News v2 XML into a Method B envelope."""
    _require_tz_aware(now, "now")
    if observed_at is not None:
        _require_tz_aware(observed_at, "observed_at")
    try:
        if isinstance(raw, bytes):
            xml_text = raw.decode("utf-8-sig")
        elif isinstance(raw, str):
            xml_text = raw.lstrip("\ufeff")
        else:
            raise TypeError("td_special_traffic raw input must be bytes or str")

        if not xml_text.strip():
            raise ValueError("empty XML payload")

        root = ET.fromstring(xml_text)
        if _local_tag(root.tag).lower() not in _ALLOWED_TD_ROOT_TAGS:
            raise ValueError(f"unexpected XML root tag: {root.tag}")

        incidents: list[TdTrafficIncident] = []
        for elem in root.iter():
            if _local_tag(elem.tag).lower() != "message":
                continue
            msg_id = _child_text(elem, "msgID", "msg_id", "INCIDENT_NUMBER", "ID")
            if not msg_id:
                raise ValueError("message missing msgID")

            raw_headline = _child_text(
                elem,
                "Headline",
                "headline",
                "INCIDENT_HEADING_CN",
                "INCIDENT_HEADING_EN",
            )
            chin_text = _child_text(elem, "ChinText", "chintext", "CONTENT_CN", "INCIDENT_DETAIL_CN")
            eng_text = _child_text(elem, "EngText", "engtext", "CONTENT_EN", "INCIDENT_DETAIL_EN")
            text = chin_text or eng_text or raw_headline
            headline = raw_headline or text
            if not headline or not text:
                raise ValueError(f"message {msg_id} missing headline/text")

            incident_status = _child_text(
                elem,
                "IncidentStatus",
                "INCIDENT_STATUS_EN",
                "INCIDENT_STATUS_CN",
            )
            current_status = _child_text(elem, "CurrentStatus", "INCIDENT_STATUS_CN")
            if _is_ended_incident(incident_status, current_status):
                continue

            raw_ref_date = _child_text(elem, "ReferenceDate", "ANNOUNCEMENT_DATE")
            reference_date = _parse_td_reference_date(raw_ref_date) if raw_ref_date else None
            status_value = incident_status or current_status or "ACTIVE"

            incidents.append(
                TdTrafficIncident(
                    msg_id=msg_id,
                    headline=headline,
                    text=text,
                    reference_date=reference_date,
                    status=status_value,
                )
            )

        obs = (observed_at or now).astimezone(HKT)
        exp = obs + timedelta(seconds=ttl_seconds)
        payload = TdSpecialTrafficPayload(
            incidents=incidents,
            incident_count=len(incidents),
        )
        envelope = ContextSourceEnvelope(
            source_id=SOURCE_TD_SPECIAL_TRAFFIC,
            status=ContextSourceStatus.OK,
            observed_at=obs,
            expires_at=exp,
            payload=payload,
        )
        return evaluate_envelope(envelope, now)
    except (ET.ParseError, UnicodeDecodeError, ValueError, TypeError):
        return unavailable_envelope(SOURCE_TD_SPECIAL_TRAFFIC)


def fetch_td_special_traffic(
    fetcher: Fetcher = http_fetch,
    *,
    url: str = TD_SPECIAL_TRAFFIC_URL,
    now: datetime | None = None,
    ttl_seconds: int = TD_SPECIAL_TRAFFIC_TTL_SECONDS,
) -> ContextSourceEnvelope[TdSpecialTrafficPayload] | ContextSourceEnvelope[None]:
    """Fetch and parse TD Special Traffic News v2 XML safely."""
    current = _require_tz_aware(now, "now") if now is not None else datetime.now(HKT)
    try:
        result = fetcher(url)
        if result.status != 200:
            logger.warning(
                "td_special_traffic fetch returned non-200 status=%s; returning UNAVAILABLE",
                result.status,
            )
            return unavailable_envelope(SOURCE_TD_SPECIAL_TRAFFIC)
        return parse_td_special_traffic(
            result.body,
            now=current,
            observed_at=result.last_modified,
            ttl_seconds=ttl_seconds,
        )
    except Exception as exc:
        logger.warning(
            "td_special_traffic fetch failed with %s; returning UNAVAILABLE",
            type(exc).__name__,
        )
        return unavailable_envelope(SOURCE_TD_SPECIAL_TRAFFIC)


# --------------------------------------------------------------------------- 4. EPD EV Chargers (Static)


class EvChargerStation(BaseModel):
    """Static EV charger facility attributes (never fabricates live availability)."""

    model_config = ConfigDict(extra="forbid")

    station_id: str | None = None
    name: str = Field(min_length=1)
    address: str = ""
    district: str = ""
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    standard_count: int = Field(default=0, ge=0)
    medium_count: int = Field(default=0, ge=0)
    quick_count: int = Field(default=0, ge=0)
    total_chargers: int = Field(default=0, ge=0)
    has_ev_charger: bool
    has_quick_charger: bool


class EpdEvChargersPayload(BaseModel):
    """Normalized EPD static EV charger station list payload."""

    model_config = ConfigDict(extra="forbid")

    stations: list[EvChargerStation] = Field(default_factory=list)
    station_count: int = Field(default=0, ge=0)


_STANDARD_COUNT_KEYS = (
    "standard_count",
    "standard",
    "std_count",
    "標準bs1363 數目",
    "標準數目",
)
_MEDIUM_COUNT_KEYS = (
    "medium_count",
    "medium",
    "med_count",
    "中速iec62196 數目",
    "中速saej1772 數目",
    "中速其他數目",
    "中速數目",
)
_QUICK_COUNT_KEYS = (
    "quick_count",
    "quick",
    "fast_count",
    "fast",
    "快速ccs dc combo 數目",
    "快速chademo 數目",
    "快速gb/t20234.3（直流）數目",
    "快速其他數目",
    "快速數目",
)
_TOTAL_COUNT_KEYS = ("total_chargers", "total", "total_count", "總數")


def _first_non_empty_str(lowered: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = lowered.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
    return ""


def _parse_non_negative_int(value: Any, field_name: str) -> int:
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer, not bool")
    if isinstance(value, int):
        if value < 0:
            raise ValueError(f"{field_name} must be non-negative")
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer() or value < 0:
            raise ValueError(f"{field_name} must be a non-negative integer")
        return int(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return 0
        parsed = int(stripped)
        if parsed < 0:
            raise ValueError(f"{field_name} must be non-negative")
        return parsed
    raise ValueError(f"{field_name} has invalid type")


def _sum_matching_counts(lowered: dict[str, Any], keys: tuple[str, ...], group: str) -> tuple[int, bool]:
    total = 0
    found = False
    for key in keys:
        if key in lowered and lowered[key] is not None and lowered[key] != "":
            found = True
            total += _parse_non_negative_int(lowered[key], f"{group}:{key}")
    return total, found


def _parse_coord(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be numeric")
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str) and value.strip():
        num = float(value.strip())
    else:
        raise ValueError(f"invalid {name}")
    if not math.isfinite(num):
        raise ValueError(f"{name} must be finite")
    return num


def _extract_ev_station(item: Any) -> EvChargerStation:
    if not isinstance(item, dict):
        raise ValueError("station entry must be a dict")

    geo_lat: float | None = None
    geo_lng: float | None = None
    if "properties" in item and isinstance(item["properties"], dict):
        props = dict(item["properties"])
        geometry = item.get("geometry")
        if isinstance(geometry, dict):
            coords = geometry.get("coordinates")
            if isinstance(coords, (list, tuple)) and len(coords) >= 2:
                geo_lng = _parse_coord(coords[0], "lng")
                geo_lat = _parse_coord(coords[1], "lat")
    else:
        props = item

    lowered = _lower_keys(props)
    name = _first_non_empty_str(
        lowered,
        ("name_tc", "location_tc", "name", "location", "name_en", "location_en", "地點", "名稱"),
    )
    if not name:
        raise ValueError("EV station missing name/location")

    station_id = _first_non_empty_str(lowered, ("station_id", "id", "no", "編號")) or None
    address = _first_non_empty_str(
        lowered,
        ("address_tc", "address", "address_en", "地址"),
    )
    district = _first_non_empty_str(
        lowered,
        (
            "district_tc",
            "district",
            "district_en",
            "name of district council district",
            "地區",
        ),
    )

    raw_lat = next((lowered[k] for k in ("lat", "latitude") if k in lowered and lowered[k] not in (None, "")), None)
    raw_lng = next((lowered[k] for k in ("lng", "lon", "longitude") if k in lowered and lowered[k] not in (None, "")), None)

    lat: float | None = geo_lat
    lng: float | None = geo_lng
    if raw_lat is not None or raw_lng is not None:
        if raw_lat is None or raw_lng is None:
            raise ValueError("lat and lng must be provided together")
        lat = _parse_coord(raw_lat, "lat")
        lng = _parse_coord(raw_lng, "lng")

    if (lat is None) != (lng is None):
        raise ValueError("incomplete coordinates")
    if lat is not None and lng is not None:
        if not (HK_BBOX[0] <= lat <= HK_BBOX[1] and HK_BBOX[2] <= lng <= HK_BBOX[3]):
            raise ValueError("coordinates outside Hong Kong bounding box")

    standard_count, has_std = _sum_matching_counts(lowered, _STANDARD_COUNT_KEYS, "standard")
    medium_count, has_med = _sum_matching_counts(lowered, _MEDIUM_COUNT_KEYS, "medium")
    quick_count, has_quick = _sum_matching_counts(lowered, _QUICK_COUNT_KEYS, "quick")

    if has_std or has_med or has_quick:
        total_chargers = standard_count + medium_count + quick_count
    else:
        total_chargers, _ = _sum_matching_counts(lowered, _TOTAL_COUNT_KEYS, "total")

    return EvChargerStation(
        station_id=station_id,
        name=name,
        address=address,
        district=district,
        lat=lat,
        lng=lng,
        standard_count=standard_count,
        medium_count=medium_count,
        quick_count=quick_count,
        total_chargers=total_chargers,
        has_ev_charger=total_chargers > 0,
        has_quick_charger=quick_count > 0,
    )


def parse_epd_ev_chargers(
    raw: bytes | str | dict[str, Any] | list[Any],
    *,
    now: datetime,
    observed_at: datetime | None = None,
    ttl_seconds: int = EPD_EV_CHARGERS_TTL_SECONDS,
) -> ContextSourceEnvelope[EpdEvChargersPayload]:
    """Parse EPD quarterly static EV charger list into a Method B envelope."""
    _require_tz_aware(now, "now")
    if observed_at is not None:
        _require_tz_aware(observed_at, "observed_at")
    try:
        data = _decode_json_value(raw)
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            lowered = _lower_keys(data)
            list_key = next(
                (k for k in ("stations", "records", "data", "ev_chargers", "features") if k in lowered),
                None,
            )
            if list_key is None or not isinstance(lowered[list_key], list):
                raise ValueError("epd_ev_chargers JSON object missing station list")
            items = lowered[list_key]
        else:
            raise ValueError("epd_ev_chargers payload must be JSON list or object")

        stations = [_extract_ev_station(item) for item in items]
        obs = (observed_at or now).astimezone(HKT)
        exp = max(obs, now.astimezone(HKT)) + timedelta(seconds=ttl_seconds)
        payload = EpdEvChargersPayload(stations=stations, station_count=len(stations))
        envelope = ContextSourceEnvelope(
            source_id=SOURCE_EPD_EV_CHARGERS,
            status=ContextSourceStatus.OK,
            observed_at=obs,
            expires_at=exp,
            payload=payload,
        )
        return evaluate_envelope(envelope, now)
    except (ValueError, TypeError, json.JSONDecodeError, UnicodeDecodeError):
        return unavailable_envelope(SOURCE_EPD_EV_CHARGERS)


def fetch_epd_ev_chargers(
    fetcher: Fetcher = http_fetch,
    *,
    url: str = EPD_EV_CHARGERS_URL,
    now: datetime | None = None,
    ttl_seconds: int = EPD_EV_CHARGERS_TTL_SECONDS,
) -> ContextSourceEnvelope[EpdEvChargersPayload] | ContextSourceEnvelope[None]:
    """Fetch and parse EPD static EV charger list safely; failures yield UNAVAILABLE."""
    current = _require_tz_aware(now, "now") if now is not None else datetime.now(HKT)
    try:
        result = fetcher(url)
        if result.status != 200:
            return unavailable_envelope(SOURCE_EPD_EV_CHARGERS)
        return parse_epd_ev_chargers(
            result.body,
            now=current,
            observed_at=result.last_modified,
            ttl_seconds=ttl_seconds,
        )
    except Exception:
        return unavailable_envelope(SOURCE_EPD_EV_CHARGERS)
