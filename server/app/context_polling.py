"""Phase 1b 2-state adaptive polling evaluator and ``context_history`` cold writer.

Implements:
1. 2-state adaptive polling state machine (``NORMAL`` vs ``BOOST``) with
   20-minute hysteresis cooldown and per-source due checks
   (``docs/CONTEXT_AND_TAGS_SPEC.md`` §4).
2. Immutable NDJSON cold-path slot writer under ``history/context/`` aligned
   with ``app.history.slot_for`` and Method B unknown-not-zero semantics
   (``docs/CONTEXT_AND_TAGS_SPEC.md`` §7.2).

This module is standalone and performs no network or GCS I/O unless an
explicit writer/store is invoked.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .context_sources import (
    HKT,
    SOURCE_EPD_EV_CHARGERS,
    SOURCE_HK_HOLIDAYS,
    SOURCE_HKO_WEATHER,
    SOURCE_TD_SPECIAL_TRAFFIC,
    ContextSourceEnvelope,
    ContextSourceStatus,
    HkHolidaysPayload,
    HkoWeatherPayload,
    TdSpecialTrafficPayload,
    is_holiday as check_is_holiday,
    resolve_status,
)
from .history import Slot, slot_for
from .ingest.td_carpark import GcsObjectStore, ObjectStore, PreconditionFailed

CONTEXT_HISTORY_PREFIX = "history/context"
CONTEXT_HISTORY_WRITE_ATTEMPTS = 3

DEFAULT_NORMAL_INTERVALS_SECONDS: dict[str, int] = {
    SOURCE_HKO_WEATHER: 900,         # 15 minutes
    SOURCE_TD_SPECIAL_TRAFFIC: 600,  # 10 minutes
    SOURCE_HK_HOLIDAYS: 86400,       # 24 hours
    SOURCE_EPD_EV_CHARGERS: 604800,  # 7 days
}

DEFAULT_BOOST_INTERVALS_SECONDS: dict[str, int] = {
    SOURCE_HKO_WEATHER: 240,         # 4 minutes
    SOURCE_TD_SPECIAL_TRAFFIC: 150,  # 2.5 minutes
    SOURCE_HK_HOLIDAYS: 86400,       # 24 hours
    SOURCE_EPD_EV_CHARGERS: 604800,  # 7 days
}

DEFAULT_ACTIVE_QUERY_BOOST_THRESHOLD = 5
DEFAULT_BOOST_COOLDOWN_SECONDS = 1200  # 20 minutes

TRIGGER_WEATHER_WARNING = "HKO_ACTIVE_WARNING"
TRIGGER_NEW_TRAFFIC_INCIDENT = "TD_NEW_INCIDENT"
TRIGGER_ACTIVE_QUERIES = "ACTIVE_QUERY_SURGE"

WriteObjectFn = Callable[[str, bytes, int], Any]


def _is_tz_aware(dt: datetime) -> bool:
    return dt.tzinfo is not None and dt.utcoffset() is not None


def _require_tz_aware(dt: datetime, label: str = "now") -> datetime:
    if not _is_tz_aware(dt):
        raise ValueError(f"{label} must be timezone-aware")
    return dt


# --------------------------------------------------------------------------- 1. 2-State Adaptive Polling


class PollingMode(StrEnum):
    """Two-state adaptive polling mode (Normal vs Boost)."""

    NORMAL = "NORMAL"
    BOOST = "BOOST"


@dataclass(frozen=True)
class PollingConfig:
    """Centralized polling intervals and Boost trigger/cooldown thresholds."""

    normal_intervals_seconds: Mapping[str, int] = field(
        default_factory=lambda: dict(DEFAULT_NORMAL_INTERVALS_SECONDS)
    )
    boost_intervals_seconds: Mapping[str, int] = field(
        default_factory=lambda: dict(DEFAULT_BOOST_INTERVALS_SECONDS)
    )
    active_query_boost_threshold: int = DEFAULT_ACTIVE_QUERY_BOOST_THRESHOLD
    boost_cooldown_seconds: int = DEFAULT_BOOST_COOLDOWN_SECONDS

    def __post_init__(self) -> None:
        if self.active_query_boost_threshold < 1:
            raise ValueError("active_query_boost_threshold must be >= 1")
        if self.boost_cooldown_seconds < 0:
            raise ValueError("boost_cooldown_seconds must be >= 0")
        for mapping_name, intervals in (
            ("normal_intervals_seconds", self.normal_intervals_seconds),
            ("boost_intervals_seconds", self.boost_intervals_seconds),
        ):
            for source_id, seconds in intervals.items():
                if seconds <= 0:
                    raise ValueError(f"{mapping_name}[{source_id!r}] must be > 0")

    def interval_for(self, mode: PollingMode, source_id: str) -> int:
        """Return the configured polling interval in seconds for ``(mode, source_id)``."""
        intervals = (
            self.boost_intervals_seconds
            if mode == PollingMode.BOOST
            else self.normal_intervals_seconds
        )
        if source_id not in intervals:
            raise KeyError(f"Unknown source_id {source_id!r} for polling mode {mode.value}")
        return intervals[source_id]


class PollingState(BaseModel):
    """Persistent state for the 2-state adaptive polling gate."""

    model_config = ConfigDict(extra="forbid")

    mode: PollingMode = PollingMode.NORMAL
    last_boost_trigger_at: datetime | None = None
    last_checked_at: dict[str, datetime] = Field(default_factory=dict)
    last_incident_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_aware_timestamps(self) -> "PollingState":
        if self.last_boost_trigger_at is not None and not _is_tz_aware(self.last_boost_trigger_at):
            raise ValueError("last_boost_trigger_at must be timezone-aware")
        for source_id, checked_at in self.last_checked_at.items():
            if not _is_tz_aware(checked_at):
                raise ValueError(f"last_checked_at[{source_id!r}] must be timezone-aware")
        return self


def _normalize_str_codes(values: Sequence[str] | None) -> list[str]:
    if not values:
        return []
    return sorted({item.strip() for item in values if isinstance(item, str) and item.strip()})


def evaluate_polling_mode(
    state: PollingState,
    *,
    now: datetime,
    active_warnings: Sequence[str] | None = None,
    current_incident_ids: Sequence[str] | None = None,
    recent_query_count_5m: int = 0,
    config: PollingConfig | None = None,
) -> tuple[PollingState, list[str]]:
    """Evaluate 2-state ``NORMAL``/``BOOST`` transitions with hysteresis cooldown.

    ``current_incident_ids=None`` indicates the traffic source is ``STALE`` or
    ``UNAVAILABLE``; in that case the existing ``last_incident_ids`` baseline is
    preserved without triggering or wiping history.
    """
    _require_tz_aware(now, "now")
    if recent_query_count_5m < 0:
        raise ValueError("recent_query_count_5m must be >= 0")

    cfg = config or PollingConfig()
    reasons: list[str] = []

    if _normalize_str_codes(active_warnings):
        reasons.append(TRIGGER_WEATHER_WARNING)

    if current_incident_ids is None:
        next_incident_ids = list(state.last_incident_ids)
    else:
        next_incident_ids = _normalize_str_codes(current_incident_ids)
        previous_set = set(state.last_incident_ids)
        if any(incident_id not in previous_set for incident_id in next_incident_ids):
            reasons.append(TRIGGER_NEW_TRAFFIC_INCIDENT)

    if recent_query_count_5m >= cfg.active_query_boost_threshold:
        reasons.append(TRIGGER_ACTIVE_QUERIES)

    if reasons:
        next_mode = PollingMode.BOOST
        next_trigger_at: datetime | None = now
    elif state.mode == PollingMode.BOOST:
        if (
            state.last_boost_trigger_at is not None
            and (now - state.last_boost_trigger_at).total_seconds() < cfg.boost_cooldown_seconds
        ):
            next_mode = PollingMode.BOOST
        else:
            next_mode = PollingMode.NORMAL
        next_trigger_at = state.last_boost_trigger_at
    else:
        next_mode = PollingMode.NORMAL
        next_trigger_at = state.last_boost_trigger_at

    next_state = state.model_copy(
        update={
            "mode": next_mode,
            "last_boost_trigger_at": next_trigger_at,
            "last_incident_ids": next_incident_ids,
        }
    )
    return next_state, reasons


def due_sources(
    state: PollingState,
    *,
    now: datetime,
    source_ids: Sequence[str] | None = None,
    config: PollingConfig | None = None,
) -> list[str]:
    """Return ordered source IDs whose elapsed time since last check meets the mode interval."""
    _require_tz_aware(now, "now")
    cfg = config or PollingConfig()
    candidates = (
        list(source_ids)
        if source_ids is not None
        else list(
            cfg.boost_intervals_seconds.keys()
            if state.mode == PollingMode.BOOST
            else cfg.normal_intervals_seconds.keys()
        )
    )

    due: list[str] = []
    seen: set[str] = set()
    for source_id in candidates:
        if source_id in seen:
            continue
        seen.add(source_id)
        interval = cfg.interval_for(state.mode, source_id)
        last_checked = state.last_checked_at.get(source_id)
        if last_checked is None or (now - last_checked).total_seconds() >= interval:
            due.append(source_id)
    return due


def mark_sources_checked(
    state: PollingState,
    *,
    checked_at: datetime,
    source_ids: Sequence[str],
) -> PollingState:
    """Return a copy of ``state`` with ``last_checked_at`` updated for ``source_ids``."""
    _require_tz_aware(checked_at, "checked_at")
    updated = dict(state.last_checked_at)
    for source_id in source_ids:
        updated[source_id] = checked_at
    return state.model_copy(update={"last_checked_at": updated})


# --------------------------------------------------------------------------- 2. context_history Cold Writer


def context_history_object_name(slot: Slot, *, prefix: str = CONTEXT_HISTORY_PREFIX) -> str:
    """Return the immutable slot object path ``history/context/dt=YYYYMMDD/hour=HH/slot=HHMM.ndjson``."""
    return f"{prefix}/dt={slot.start:%Y%m%d}/hour={slot.start:%H}/slot={slot.key}.ndjson"


class ContextHistoryRecord(BaseModel):
    """Single-line NDJSON snapshot for ``context_history`` joined on ``(snapshot_date, slot_start)``."""

    model_config = ConfigDict(extra="forbid")

    snapshot_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    slot_start: str = Field(min_length=1)
    slot_interval_minutes: int = Field(gt=0)
    captured_at: str = Field(min_length=1)

    is_holiday: bool | None = None
    hk_holidays_status: ContextSourceStatus

    is_raining: bool | None = None
    active_warnings: list[str] = Field(default_factory=list)
    max_rainfall_mm: float | None = Field(default=None, ge=0.0)
    hko_weather_status: ContextSourceStatus

    active_incident_count: int | None = Field(default=None, ge=0)
    active_incident_ids: list[str] = Field(default_factory=list)
    td_special_traffic_status: ContextSourceStatus

    polling_mode: PollingMode

    @model_validator(mode="after")
    def validate_unknown_is_null(self) -> "ContextHistoryRecord":
        if self.hk_holidays_status != ContextSourceStatus.OK and self.is_holiday is not None:
            raise ValueError("is_holiday must be None when hk_holidays_status is not OK")
        if self.hko_weather_status != ContextSourceStatus.OK and (
            self.is_raining is not None
            or self.max_rainfall_mm is not None
            or self.active_warnings
        ):
            raise ValueError("weather fields must be None/empty when hko_weather_status is not OK")
        if self.td_special_traffic_status != ContextSourceStatus.OK and (
            self.active_incident_count is not None or self.active_incident_ids
        ):
            raise ValueError(
                "traffic incident fields must be None/empty when td_special_traffic_status is not OK"
            )
        return self


def build_context_history_record(
    *,
    now: datetime,
    polling_mode: PollingMode | str,
    hk_holidays: ContextSourceEnvelope[HkHolidaysPayload] | ContextSourceEnvelope[None] | None = None,
    hko_weather: ContextSourceEnvelope[HkoWeatherPayload] | ContextSourceEnvelope[None] | None = None,
    td_special_traffic: ContextSourceEnvelope[TdSpecialTrafficPayload] | ContextSourceEnvelope[None] | None = None,
    slot: Slot | None = None,
) -> ContextHistoryRecord:
    """Build a ``ContextHistoryRecord`` enforcing Method B unknown-not-zero rules."""
    _require_tz_aware(now, "now")
    resolved_slot = slot if slot is not None else slot_for(now)
    mode = polling_mode if isinstance(polling_mode, PollingMode) else PollingMode(polling_mode)

    if hk_holidays is None:
        hk_status = ContextSourceStatus.UNAVAILABLE
        holiday_flag: bool | None = None
    else:
        hk_status = resolve_status(hk_holidays, now)
        holiday_flag = (
            check_is_holiday(hk_holidays, resolved_slot.start, now=now)
            if hk_status == ContextSourceStatus.OK and hk_holidays.payload is not None
            else None
        )

    if hko_weather is None:
        hko_status = ContextSourceStatus.UNAVAILABLE
        is_raining_val: bool | None = None
        warnings_val: list[str] = []
        max_rainfall_val: float | None = None
    else:
        hko_status = resolve_status(hko_weather, now)
        if hko_status == ContextSourceStatus.OK and hko_weather.payload is not None:
            is_raining_val = hko_weather.payload.is_raining
            warnings_val = list(hko_weather.payload.active_warnings)
            max_rainfall_val = hko_weather.payload.max_rainfall_mm
        else:
            is_raining_val = None
            warnings_val = []
            max_rainfall_val = None

    if td_special_traffic is None:
        td_status = ContextSourceStatus.UNAVAILABLE
        incident_count_val: int | None = None
        incident_ids_val: list[str] = []
    else:
        td_status = resolve_status(td_special_traffic, now)
        if td_status == ContextSourceStatus.OK and td_special_traffic.payload is not None:
            incident_ids_val = [inc.msg_id for inc in td_special_traffic.payload.incidents]
            incident_count_val = td_special_traffic.payload.incident_count
        else:
            incident_count_val = None
            incident_ids_val = []

    return ContextHistoryRecord(
        snapshot_date=f"{resolved_slot.start.astimezone(HKT):%Y-%m-%d}",
        slot_start=resolved_slot.start.astimezone(HKT).isoformat(),
        slot_interval_minutes=resolved_slot.interval_minutes,
        captured_at=now.astimezone(UTC).isoformat(),
        is_holiday=holiday_flag,
        hk_holidays_status=hk_status,
        is_raining=is_raining_val,
        active_warnings=warnings_val,
        max_rainfall_mm=max_rainfall_val,
        hko_weather_status=hko_status,
        active_incident_count=incident_count_val,
        active_incident_ids=incident_ids_val,
        td_special_traffic_status=td_status,
        polling_mode=mode,
    )


def serialize_context_history_ndjson(record: ContextHistoryRecord) -> bytes:
    """Serialize a ``ContextHistoryRecord`` as a single UTF-8 NDJSON line."""
    line = json.dumps(
        record.model_dump(mode="json"),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return f"{line}\n".encode("utf-8")


def gcs_write_object(bucket_name: str) -> WriteObjectFn:
    """Return a production ``write_object`` callback backed by ``GcsObjectStore``."""
    return GcsObjectStore(bucket_name).write


def _is_precondition_failed(error: Exception) -> bool:
    if isinstance(error, PreconditionFailed):
        return True
    if type(error).__name__ == "PreconditionFailed":
        return True
    return getattr(error, "code", None) == 412 or getattr(error, "status_code", None) == 412


@dataclass(frozen=True)
class ContextHistoryWriteResult:
    """Outcome of attempting an immutable ``ifGenerationMatch=0`` slot write."""

    outcome: str  # written | exists | failed:<ExcType>
    object_name: str
    slot: Slot
    record: ContextHistoryRecord
    attempts: int = 1


def write_context_history_slot(
    *,
    now: datetime,
    polling_mode: PollingMode | str = PollingMode.NORMAL,
    hk_holidays: ContextSourceEnvelope[HkHolidaysPayload] | ContextSourceEnvelope[None] | None = None,
    hko_weather: ContextSourceEnvelope[HkoWeatherPayload] | ContextSourceEnvelope[None] | None = None,
    td_special_traffic: ContextSourceEnvelope[TdSpecialTrafficPayload] | ContextSourceEnvelope[None] | None = None,
    record: ContextHistoryRecord | None = None,
    write_object: WriteObjectFn | None = None,
    store: ObjectStore | None = None,
    prefix: str = CONTEXT_HISTORY_PREFIX,
    max_attempts: int = CONTEXT_HISTORY_WRITE_ATTEMPTS,
) -> ContextHistoryWriteResult:
    """Write one immutable NDJSON slot under ``history/context/`` with ``ifGenerationMatch=0``."""
    _require_tz_aware(now, "now")
    writer = write_object if write_object is not None else (store.write if store is not None else None)
    if writer is None:
        raise ValueError("either write_object or store must be provided")

    resolved_slot = slot_for(now)
    object_name = context_history_object_name(resolved_slot, prefix=prefix)
    resolved_record = (
        record
        if record is not None
        else build_context_history_record(
            now=now,
            polling_mode=polling_mode,
            hk_holidays=hk_holidays,
            hko_weather=hko_weather,
            td_special_traffic=td_special_traffic,
            slot=resolved_slot,
        )
    )
    body = serialize_context_history_ndjson(resolved_record)

    total_attempts = max(1, max_attempts)
    last_error: Exception | None = None
    for attempt in range(total_attempts):
        try:
            writer(object_name, body, 0)
            return ContextHistoryWriteResult(
                outcome="written",
                object_name=object_name,
                slot=resolved_slot,
                record=resolved_record,
                attempts=attempt + 1,
            )
        except Exception as error:  # noqa: BLE001
            if _is_precondition_failed(error):
                return ContextHistoryWriteResult(
                    outcome="exists",
                    object_name=object_name,
                    slot=resolved_slot,
                    record=resolved_record,
                    attempts=attempt + 1,
                )
            last_error = error

    assert last_error is not None
    return ContextHistoryWriteResult(
        outcome=f"failed:{type(last_error).__name__}",
        object_name=object_name,
        slot=resolved_slot,
        record=resolved_record,
        attempts=total_attempts,
    )
