"""Phase 3 J3 nightly deterministic statistics and context insights synthesizer.

Implements ``docs/CONTEXT_AND_TAGS_SPEC.md`` (§6.2–§6.3 & §7.4) with 100%
deterministic Python statistics—zero Gemini/LLM calls, zero network/BigQuery/
Firestore/GCS I/O:

1. Layer 1 ``EMERGING`` semi-open candidate pool promotion (>= 3 independent
   trips in 30 days) and auto-fade (>= 60 days without new reports).
2. ``CHRONIC`` long-term pain evaluation over 7 / 14 / 30 day rolling windows
   of de-identified ``report_tags_history`` rows, distinguishing chronic
   patterns from single-day transient bursts.
3. Layer 2 ``CONDITIONAL`` tag derivation (``HOLIDAY_FULL_FAST``,
   ``RAINY_FULL_FAST``, ``PEAK_FULL_FAST``) from joined occupancy and context
   summaries, enforcing Method B ``OK``-only and unknown-not-zero guards.
4. Daily per-carpark bundle synthesis (``synthesize_daily_carpark_insights``)
   marking ``needs_summary=True`` only when new reports arrived on ``run_date``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .context_bq import ReportSourceType, ReportTagHistoryRecord
from .context_sources import HKT, ContextSourceStatus
from .context_tags import (
    ISSUE_TAG_METADATA,
    LABEL_CJK_RE,
    ContextTag,
    IssueTagCode,
    TagLayer,
    TagPriority,
    TagSeverity,
)
from .scoring_records import PainLevel, PainRecord

# --------------------------------------------------------------------------- Constants

WINDOW_7D_DAYS = 7
WINDOW_14D_DAYS = 14
WINDOW_30D_DAYS = 30

EMERGING_PROMOTE_WINDOW_DAYS = 30
EMERGING_PROMOTE_MIN_INDEPENDENT_TRIPS = 3
EMERGING_FADE_INACTIVITY_DAYS = 60
EMERGING_ACTIVE_TAG_TTL_DAYS = 30

CHRONIC_14D_MIN_DISTINCT_DAYS = 3
CHRONIC_30D_MIN_INDEPENDENT_REPORTS = 5
CHRONIC_30D_MIN_DISTINCT_DAYS = 2
CHRONIC_PAIN_TTL_DAYS = 30
GENERAL_PAIN_TTL_DAYS = 7
CHRONIC_PAIN_SOURCE = "j3_context_insights"
CHRONIC_CROWD_REPORT_TYPES = frozenset({"SUSPECTED_BLOCKED", "SUSPECTED_OCCUPIED"})

CONDITIONAL_MIN_CONDITION_SAMPLES = 12
CONDITIONAL_MIN_BASELINE_SAMPLES = 24
CONDITIONAL_MIN_FULL_RATE = 0.50
CONDITIONAL_MIN_RATE_DELTA = 0.15
CONDITIONAL_LOW_VACANCY_THRESHOLD = 3
CONDITIONAL_TAG_TTL_HOURS = 25

CONDITIONAL_TAG_HOLIDAY_FULL_FAST = "HOLIDAY_FULL_FAST"
CONDITIONAL_TAG_RAINY_FULL_FAST = "RAINY_FULL_FAST"
CONDITIONAL_TAG_PEAK_FULL_FAST = "PEAK_FULL_FAST"

CONDITION_HOLIDAY = "HOLIDAY"
CONDITION_RAINING = "RAINING"
CONDITION_PEAK = "PEAK"

_FLOAT_EPS = 1e-9

_PRIORITY_RANK: dict[TagPriority, int] = {
    TagPriority.P0: 0,
    TagPriority.P1: 1,
    TagPriority.P2: 2,
    TagPriority.P3: 3,
}

_LAYER_RANK: dict[TagLayer, int] = {
    TagLayer.LIVE: 0,
    TagLayer.CONDITIONAL: 1,
    TagLayer.STATIC: 2,
}


# --------------------------------------------------------------------------- Helpers


def _is_tz_aware(dt: datetime) -> bool:
    return dt.tzinfo is not None and dt.utcoffset() is not None


def _require_tz_aware(dt: datetime, label: str = "now") -> datetime:
    if not _is_tz_aware(dt):
        raise ValueError(f"{label} must be timezone-aware")
    return dt


def _parse_aware_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if _is_tz_aware(value) else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        return parsed if _is_tz_aware(parsed) else None
    return None


def _resolve_emerging_label(
    code: str,
    explicit_label: str | None,
    previous_state: EmergingCandidateState | None,
) -> str:
    candidate = explicit_label.strip() if isinstance(explicit_label, str) and explicit_label.strip() else None
    if candidate is None and previous_state is not None and previous_state.code == code:
        candidate = previous_state.label
    if candidate is None:
        try:
            candidate = ISSUE_TAG_METADATA[IssueTagCode(code)].label
        except (ValueError, KeyError) as exc:
            raise ValueError(
                f"label is required for non-core emerging tag code {code!r}"
            ) from exc
    if not LABEL_CJK_RE.fullmatch(candidate):
        raise ValueError("label must contain 2 to 5 CJK characters")
    return candidate


def _dedupe_reports_for_carpark(
    carpark_id: str,
    reports: Sequence[ReportTagHistoryRecord],
    *,
    now: datetime,
) -> dict[str, tuple[ReportTagHistoryRecord, datetime]]:
    """Keep one entry per ``record_key`` for ``carpark_id`` at or before ``now``."""
    deduped: dict[str, tuple[ReportTagHistoryRecord, datetime]] = {}
    for record in reports:
        if record.carpark_id != carpark_id:
            continue
        if record.record_key in deduped:
            continue
        event_dt = _parse_aware_datetime(record.event_ts)
        if event_dt is None or event_dt > now:
            continue
        deduped[record.record_key] = (record, event_dt)
    return deduped


# --------------------------------------------------------------------------- 1. EMERGING Pool


class EmergingStatus(StrEnum):
    """Lifecycle states for a Layer 1 semi-open ``EMERGING`` candidate."""

    CANDIDATE = "CANDIDATE"
    ACTIVE = "ACTIVE"
    FADED = "FADED"


class EmergingCandidateState(BaseModel):
    """Persistent state for one ``(carpark_id, code)`` candidate tag."""

    model_config = ConfigDict(extra="forbid")

    carpark_id: str = Field(min_length=1)
    code: str = Field(min_length=1, max_length=64, pattern=r"^[A-Z][A-Z0-9_]*$")
    label: str = Field(min_length=2, max_length=5)
    status: EmergingStatus
    independent_trip_count_30d: int = Field(ge=0)
    last_reported_at: datetime | None = None
    upgraded_at: datetime | None = None
    expires_at: datetime | None = None

    @field_validator("label")
    @classmethod
    def validate_cjk_label(cls, value: str) -> str:
        if not LABEL_CJK_RE.fullmatch(value):
            raise ValueError("label must contain 2 to 5 CJK characters")
        return value

    @model_validator(mode="after")
    def validate_timestamps(self) -> "EmergingCandidateState":
        if self.last_reported_at is not None:
            _require_tz_aware(self.last_reported_at, "last_reported_at")
        if self.upgraded_at is not None:
            _require_tz_aware(self.upgraded_at, "upgraded_at")
        if self.expires_at is not None:
            _require_tz_aware(self.expires_at, "expires_at")
        return self


def evaluate_emerging_candidate(
    *,
    carpark_id: str,
    code: str,
    label: str | None = None,
    reports: Sequence[ReportTagHistoryRecord],
    now: datetime,
    previous_state: EmergingCandidateState | None = None,
    promote_window_days: int = EMERGING_PROMOTE_WINDOW_DAYS,
    promote_min_trips: int = EMERGING_PROMOTE_MIN_INDEPENDENT_TRIPS,
    fade_inactivity_days: int = EMERGING_FADE_INACTIVITY_DAYS,
    active_ttl_days: int = EMERGING_ACTIVE_TAG_TTL_DAYS,
) -> EmergingCandidateState:
    """Evaluate Layer 1 ``EMERGING`` promotion and 60-day fade deterministically."""
    _require_tz_aware(now, "now")
    clean_carpark = carpark_id.strip()
    if not clean_carpark:
        raise ValueError("carpark_id must be non-empty")
    clean_code = code.strip()
    if not clean_code:
        raise ValueError("code must be non-empty")
    if promote_window_days < 1 or promote_min_trips < 1 or fade_inactivity_days < 1 or active_ttl_days < 1:
        raise ValueError("window, threshold, and TTL days must be >= 1")

    resolved_label = _resolve_emerging_label(clean_code, label, previous_state)

    matching_by_key: dict[str, datetime] = {}
    for record in reports:
        if record.carpark_id != clean_carpark:
            continue
        if record.source_type != ReportSourceType.TRIP_REPORT:
            continue
        if clean_code not in record.issue_tags:
            continue
        if record.record_key in matching_by_key:
            continue
        event_dt = _parse_aware_datetime(record.event_ts)
        if event_dt is None or event_dt > now:
            continue
        matching_by_key[record.record_key] = event_dt

    window_start = now - timedelta(days=promote_window_days)
    independent_trip_count_30d = sum(
        1 for event_dt in matching_by_key.values() if window_start <= event_dt <= now
    )

    last_candidates = list(matching_by_key.values())
    if (
        previous_state is not None
        and previous_state.carpark_id == clean_carpark
        and previous_state.code == clean_code
        and previous_state.last_reported_at is not None
        and previous_state.last_reported_at <= now
    ):
        last_candidates.append(previous_state.last_reported_at)
    last_reported_at = max(last_candidates) if last_candidates else None

    prev_matches = (
        previous_state is not None
        and previous_state.carpark_id == clean_carpark
        and previous_state.code == clean_code
    )

    if independent_trip_count_30d >= promote_min_trips:
        status = EmergingStatus.ACTIVE
        upgraded_at = (
            previous_state.upgraded_at
            if prev_matches and previous_state.status == EmergingStatus.ACTIVE and previous_state.upgraded_at is not None
            else now
        )
        expires_at: datetime | None = now + timedelta(days=active_ttl_days)
    elif last_reported_at is not None and (now - last_reported_at) >= timedelta(days=fade_inactivity_days):
        status = EmergingStatus.FADED
        upgraded_at = previous_state.upgraded_at if prev_matches else None
        expires_at = None
    elif prev_matches and previous_state.status == EmergingStatus.ACTIVE and last_reported_at is not None:
        status = EmergingStatus.ACTIVE
        upgraded_at = previous_state.upgraded_at
        expires_at = min(
            now + timedelta(days=active_ttl_days),
            last_reported_at + timedelta(days=fade_inactivity_days),
        )
    elif prev_matches and previous_state.status == EmergingStatus.FADED and independent_trip_count_30d == 0:
        status = EmergingStatus.FADED
        upgraded_at = previous_state.upgraded_at
        expires_at = None
    else:
        status = EmergingStatus.CANDIDATE
        upgraded_at = None
        expires_at = None

    return EmergingCandidateState(
        carpark_id=clean_carpark,
        code=clean_code,
        label=resolved_label,
        status=status,
        independent_trip_count_30d=independent_trip_count_30d,
        last_reported_at=last_reported_at,
        upgraded_at=upgraded_at,
        expires_at=expires_at,
    )


def emerging_state_to_context_tag(
    state: EmergingCandidateState,
    *,
    now: datetime,
) -> ContextTag | None:
    """Convert an ``ACTIVE``, non-expired ``EmergingCandidateState`` into a Layer 1 ``ContextTag``."""
    _require_tz_aware(now, "now")
    if state.status != EmergingStatus.ACTIVE or state.expires_at is None:
        return None
    if now >= state.expires_at:
        return None

    try:
        severity = ISSUE_TAG_METADATA[IssueTagCode(state.code)].severity
    except (ValueError, KeyError):
        severity = TagSeverity.INFO

    if state.independent_trip_count_30d > 0:
        detail = (
            f"近 {EMERGING_PROMOTE_WINDOW_DAYS} 日累積 {state.independent_trip_count_30d} "
            f"程獨立行程回報「{state.label}」，入場前請留意。"
        )
    else:
        detail = f"近期有司機回報「{state.label}」，入場前請留意。"

    return ContextTag(
        code=state.code,
        label=state.label,
        layer=TagLayer.STATIC,
        priority=TagPriority.P2,
        severity=severity,
        active_when=[],
        detail=detail,
        observed_at=now,
        expires_at=state.expires_at,
    )


# --------------------------------------------------------------------------- 2. CHRONIC Pain


class ChronicPainEvaluation(BaseModel):
    """Deterministic 7 / 14 / 30 day rolling pain evaluation for one carpark."""

    model_config = ConfigDict(extra="forbid")

    carpark_id: str = Field(min_length=1)
    is_chronic: bool
    level: PainLevel | None = None
    reports_7d: int = Field(ge=0)
    reports_14d: int = Field(ge=0)
    reports_30d: int = Field(ge=0)
    distinct_days_7d: int = Field(ge=0)
    distinct_days_14d: int = Field(ge=0)
    distinct_days_30d: int = Field(ge=0)
    source: str = Field(default=CHRONIC_PAIN_SOURCE, min_length=1, max_length=64)
    provenance: str = Field(min_length=1, max_length=500)
    observed_at: datetime
    expires_at: datetime | None = None
    pain_record: PainRecord | None = None
    context_tag: ContextTag | None = None

    @model_validator(mode="after")
    def validate_timestamps(self) -> "ChronicPainEvaluation":
        _require_tz_aware(self.observed_at, "observed_at")
        if self.expires_at is not None:
            _require_tz_aware(self.expires_at, "expires_at")
        return self


def _is_qualifying_pain_report(record: ReportTagHistoryRecord) -> bool:
    if record.source_type == ReportSourceType.CROWD_REPORT:
        crowd_type = (record.crowd_report_type or "").strip().upper()
        return crowd_type in CHRONIC_CROWD_REPORT_TYPES
    return (
        record.rating_tag == "BAD"
        or IssueTagCode.SUSPECTED_OCCUPIED.value in record.issue_tags
    )


def evaluate_chronic_pain(
    *,
    carpark_id: str,
    reports: Sequence[ReportTagHistoryRecord],
    now: datetime,
    chronic_14d_min_distinct_days: int = CHRONIC_14D_MIN_DISTINCT_DAYS,
    chronic_30d_min_reports: int = CHRONIC_30D_MIN_INDEPENDENT_REPORTS,
    chronic_30d_min_distinct_days: int = CHRONIC_30D_MIN_DISTINCT_DAYS,
    chronic_ttl_days: int = CHRONIC_PAIN_TTL_DAYS,
    general_ttl_days: int = GENERAL_PAIN_TTL_DAYS,
    source: str = CHRONIC_PAIN_SOURCE,
) -> ChronicPainEvaluation:
    """Evaluate 7 / 14 / 30 day rolling ``CHRONIC`` vs transient ``GENERAL`` pain."""
    _require_tz_aware(now, "now")
    clean_carpark = carpark_id.strip()
    if not clean_carpark:
        raise ValueError("carpark_id must be non-empty")

    cutoff_7d = now - timedelta(days=WINDOW_7D_DAYS)
    cutoff_14d = now - timedelta(days=WINDOW_14D_DAYS)
    cutoff_30d = now - timedelta(days=WINDOW_30D_DAYS)

    deduped = _dedupe_reports_for_carpark(clean_carpark, reports, now=now)

    events_7d: list[date] = []
    events_14d: list[date] = []
    events_30d: list[date] = []

    for record, event_dt in deduped.values():
        if event_dt < cutoff_30d:
            continue
        if not _is_qualifying_pain_report(record):
            continue
        hkt_day = event_dt.astimezone(HKT).date()
        events_30d.append(hkt_day)
        if event_dt >= cutoff_14d:
            events_14d.append(hkt_day)
        if event_dt >= cutoff_7d:
            events_7d.append(hkt_day)

    reports_7d = len(events_7d)
    reports_14d = len(events_14d)
    reports_30d = len(events_30d)
    distinct_days_7d = len(set(events_7d))
    distinct_days_14d = len(set(events_14d))
    distinct_days_30d = len(set(events_30d))

    is_chronic = (
        distinct_days_14d >= chronic_14d_min_distinct_days
        or (
            reports_30d >= chronic_30d_min_reports
            and distinct_days_30d >= chronic_30d_min_distinct_days
        )
    )

    provenance = (
        f"report_tags_history:carpark={clean_carpark};"
        f"7d={reports_7d}/{distinct_days_7d}d;"
        f"14d={reports_14d}/{distinct_days_14d}d;"
        f"30d={reports_30d}/{distinct_days_30d}d;"
        f"as_of={now.astimezone(HKT):%Y-%m-%d}"
    )

    if is_chronic:
        level: PainLevel | None = PainLevel.CHRONIC
        expires_at: datetime | None = now + timedelta(days=chronic_ttl_days)
        pain_record: PainRecord | None = PainRecord(
            level=PainLevel.CHRONIC,
            source=source,
            provenance=provenance,
            observed_at=now,
            expires_at=expires_at,
        )
        occ_meta = ISSUE_TAG_METADATA[IssueTagCode.SUSPECTED_OCCUPIED]
        context_tag: ContextTag | None = ContextTag(
            code=IssueTagCode.SUSPECTED_OCCUPIED.value,
            label=occ_meta.label,
            layer=TagLayer.STATIC,
            priority=TagPriority.P1,
            severity=occ_meta.severity,
            active_when=[],
            detail=(
                f"過去 {WINDOW_30D_DAYS} 日累積 {reports_30d} 次（跨 {distinct_days_30d} 日）"
                "疑似霸位或負面回報，屬長期痛點。"
            ),
            observed_at=now,
            expires_at=expires_at,
        )
    elif reports_30d > 0:
        level = PainLevel.GENERAL
        expires_at = now + timedelta(days=general_ttl_days)
        pain_record = PainRecord(
            level=PainLevel.GENERAL,
            source=source,
            provenance=provenance,
            observed_at=now,
            expires_at=expires_at,
        )
        context_tag = None
    else:
        level = None
        expires_at = None
        pain_record = None
        context_tag = None

    return ChronicPainEvaluation(
        carpark_id=clean_carpark,
        is_chronic=is_chronic,
        level=level,
        reports_7d=reports_7d,
        reports_14d=reports_14d,
        reports_30d=reports_30d,
        distinct_days_7d=distinct_days_7d,
        distinct_days_14d=distinct_days_14d,
        distinct_days_30d=distinct_days_30d,
        source=source,
        provenance=provenance,
        observed_at=now,
        expires_at=expires_at,
        pain_record=pain_record,
        context_tag=context_tag,
    )


# --------------------------------------------------------------------------- 3. CONDITIONAL Tags


class OccupancyContextSample(BaseModel):
    """Joined ``grid_occupancy_history`` + ``context_history`` sample row."""

    model_config = ConfigDict(extra="forbid")

    carpark_id: str = Field(min_length=1)
    slot_start: datetime
    vacant_count: int | None = Field(default=None, ge=0)
    vacancy_status: str = "COUNT"
    is_open: bool = True
    source_status: str = "ok"
    is_holiday: bool | None = None
    hk_holidays_status: ContextSourceStatus = ContextSourceStatus.OK
    is_raining: bool | None = None
    hko_weather_status: ContextSourceStatus = ContextSourceStatus.OK
    is_peak: bool | None = None

    @model_validator(mode="after")
    def validate_slot_start(self) -> "OccupancyContextSample":
        _require_tz_aware(self.slot_start, "slot_start")
        return self


class ConditionBucketStats(BaseModel):
    """Aggregated low-vacancy/full statistics for a single condition bucket."""

    model_config = ConfigDict(extra="forbid")

    sample_count: int = Field(default=0, ge=0)
    low_vacancy_count: int | None = Field(default=None, ge=0)
    low_vacancy_rate: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def normalize_counts_and_rate(self) -> "ConditionBucketStats":
        if self.sample_count == 0:
            if self.low_vacancy_count not in (None, 0):
                raise ValueError("low_vacancy_count must be 0 or None when sample_count == 0")
            if self.low_vacancy_rate is not None:
                raise ValueError("low_vacancy_rate must be None when sample_count == 0")
            self.low_vacancy_count = 0
            return self

        if self.low_vacancy_count is None and self.low_vacancy_rate is None:
            raise ValueError("low_vacancy_count or low_vacancy_rate is required when sample_count > 0")

        if self.low_vacancy_count is not None:
            if self.low_vacancy_count > self.sample_count:
                raise ValueError("low_vacancy_count cannot exceed sample_count")
            if self.low_vacancy_rate is None:
                self.low_vacancy_rate = self.low_vacancy_count / self.sample_count
        else:
            assert self.low_vacancy_rate is not None
            self.low_vacancy_count = round(self.low_vacancy_rate * self.sample_count)
        return self


class CarparkConditionalSummary(BaseModel):
    """Paired condition vs baseline occupancy stats for one carpark."""

    model_config = ConfigDict(extra="forbid")

    carpark_id: str = Field(min_length=1)
    holiday: ConditionBucketStats | None = None
    weekday: ConditionBucketStats | None = None
    raining: ConditionBucketStats | None = None
    dry: ConditionBucketStats | None = None
    peak: ConditionBucketStats | None = None
    off_peak: ConditionBucketStats | None = None
    unknown_holiday_samples: int = Field(default=0, ge=0)
    unknown_weather_samples: int = Field(default=0, ge=0)


def _bucket_from_counts(total: int, low: int) -> ConditionBucketStats:
    return ConditionBucketStats(sample_count=total, low_vacancy_count=low)


def summarize_occupancy_context_samples(
    carpark_id: str,
    samples: Sequence[OccupancyContextSample],
    *,
    low_vacancy_threshold: int = CONDITIONAL_LOW_VACANCY_THRESHOLD,
) -> CarparkConditionalSummary:
    """Aggregate joined occupancy-context samples, skipping unknown/non-OK rows."""
    clean_carpark = carpark_id.strip()
    if not clean_carpark:
        raise ValueError("carpark_id must be non-empty")

    holiday_total = holiday_low = 0
    weekday_total = weekday_low = 0
    raining_total = raining_low = 0
    dry_total = dry_low = 0
    peak_total = peak_low = 0
    off_peak_total = off_peak_low = 0
    unknown_holiday_samples = 0
    unknown_weather_samples = 0

    for sample in samples:
        if sample.carpark_id != clean_carpark:
            continue
        if (
            sample.vacancy_status != "COUNT"
            or sample.vacant_count is None
            or not sample.is_open
            or sample.source_status.strip().lower() != "ok"
        ):
            continue

        is_low = 1 if sample.vacant_count <= low_vacancy_threshold else 0

        if sample.hk_holidays_status == ContextSourceStatus.OK and sample.is_holiday is not None:
            if sample.is_holiday:
                holiday_total += 1
                holiday_low += is_low
            else:
                weekday_total += 1
                weekday_low += is_low
        else:
            unknown_holiday_samples += 1

        if sample.hko_weather_status == ContextSourceStatus.OK and sample.is_raining is not None:
            if sample.is_raining:
                raining_total += 1
                raining_low += is_low
            else:
                dry_total += 1
                dry_low += is_low
        else:
            unknown_weather_samples += 1

        if sample.is_peak is not None:
            if sample.is_peak:
                peak_total += 1
                peak_low += is_low
            else:
                off_peak_total += 1
                off_peak_low += is_low

    return CarparkConditionalSummary(
        carpark_id=clean_carpark,
        holiday=_bucket_from_counts(holiday_total, holiday_low),
        weekday=_bucket_from_counts(weekday_total, weekday_low),
        raining=_bucket_from_counts(raining_total, raining_low),
        dry=_bucket_from_counts(dry_total, dry_low),
        peak=_bucket_from_counts(peak_total, peak_low),
        off_peak=_bucket_from_counts(off_peak_total, off_peak_low),
        unknown_holiday_samples=unknown_holiday_samples,
        unknown_weather_samples=unknown_weather_samples,
    )


def _passes_conditional_rule(
    cond: ConditionBucketStats | None,
    base: ConditionBucketStats | None,
    *,
    min_condition_samples: int,
    min_baseline_samples: int,
    min_full_rate: float,
    min_rate_delta: float,
) -> bool:
    if cond is None or base is None:
        return False
    if cond.sample_count < min_condition_samples or base.sample_count < min_baseline_samples:
        return False
    if cond.low_vacancy_rate is None or base.low_vacancy_rate is None:
        return False
    if cond.low_vacancy_rate + _FLOAT_EPS < min_full_rate:
        return False
    if (cond.low_vacancy_rate - base.low_vacancy_rate) + _FLOAT_EPS < min_rate_delta:
        return False
    return True


def derive_conditional_tags(
    *,
    carpark_id: str,
    now: datetime,
    summary: CarparkConditionalSummary | None = None,
    samples: Sequence[OccupancyContextSample] | None = None,
    min_condition_samples: int = CONDITIONAL_MIN_CONDITION_SAMPLES,
    min_baseline_samples: int = CONDITIONAL_MIN_BASELINE_SAMPLES,
    min_full_rate: float = CONDITIONAL_MIN_FULL_RATE,
    min_rate_delta: float = CONDITIONAL_MIN_RATE_DELTA,
    low_vacancy_threshold: int = CONDITIONAL_LOW_VACANCY_THRESHOLD,
    ttl_hours: int = CONDITIONAL_TAG_TTL_HOURS,
) -> list[ContextTag]:
    """Derive Layer 2 ``CONDITIONAL`` tags when condition rates significantly exceed baseline."""
    _require_tz_aware(now, "now")
    clean_carpark = carpark_id.strip()
    if not clean_carpark:
        raise ValueError("carpark_id must be non-empty")
    if summary is not None and samples is not None:
        raise ValueError("Pass either summary or samples, not both")
    if summary is None and samples is None:
        return []

    if summary is not None:
        if summary.carpark_id != clean_carpark:
            raise ValueError("summary.carpark_id must match carpark_id")
        resolved = summary
    else:
        assert samples is not None
        resolved = summarize_occupancy_context_samples(
            clean_carpark,
            samples,
            low_vacancy_threshold=low_vacancy_threshold,
        )

    expires_at = now + timedelta(hours=ttl_hours)
    rules: list[tuple[ConditionBucketStats | None, ConditionBucketStats | None, str, str, str, str]] = [
        (
            resolved.holiday,
            resolved.weekday,
            CONDITIONAL_TAG_HOLIDAY_FULL_FAST,
            "假日易爆滿",
            CONDITION_HOLIDAY,
            "公眾假期",
        ),
        (
            resolved.raining,
            resolved.dry,
            CONDITIONAL_TAG_RAINY_FULL_FAST,
            "雨天易爆滿",
            CONDITION_RAINING,
            "雨天時段",
        ),
        (
            resolved.peak,
            resolved.off_peak,
            CONDITIONAL_TAG_PEAK_FULL_FAST,
            "繁忙易爆滿",
            CONDITION_PEAK,
            "繁忙時段",
        ),
    ]

    tags: list[ContextTag] = []
    for cond_bucket, base_bucket, code, label, flag, zh_cond in rules:
        if not _passes_conditional_rule(
            cond_bucket,
            base_bucket,
            min_condition_samples=min_condition_samples,
            min_baseline_samples=min_baseline_samples,
            min_full_rate=min_full_rate,
            min_rate_delta=min_rate_delta,
        ):
            continue
        assert cond_bucket is not None and base_bucket is not None
        assert cond_bucket.low_vacancy_rate is not None and base_bucket.low_vacancy_rate is not None
        cond_pct = round(cond_bucket.low_vacancy_rate * 100)
        base_pct = round(base_bucket.low_vacancy_rate * 100)
        tags.append(
            ContextTag(
                code=code,
                label=label,
                layer=TagLayer.CONDITIONAL,
                priority=TagPriority.P1,
                severity=TagSeverity.WARNING,
                active_when=[flag],
                detail=(
                    f"近 {WINDOW_30D_DAYS} 日{zh_cond}低空位率達 {cond_pct}%"
                    f"（對照時段 {base_pct}%），建議預備後備場。"
                ),
                observed_at=now,
                expires_at=expires_at,
            )
        )
    return tags


# --------------------------------------------------------------------------- 4. Daily Orchestrator


class CarparkInsightStats(BaseModel):
    """Deterministic statistical summary for one carpark's nightly J3 run."""

    model_config = ConfigDict(extra="forbid")

    trip_reports_today: int = Field(ge=0)
    crowd_reports_today: int = Field(ge=0)
    total_reports_7d: int = Field(ge=0)
    total_reports_14d: int = Field(ge=0)
    total_reports_30d: int = Field(ge=0)
    pain_reports_7d: int = Field(ge=0)
    pain_reports_14d: int = Field(ge=0)
    pain_reports_30d: int = Field(ge=0)
    pain_distinct_days_14d: int = Field(ge=0)
    pain_distinct_days_30d: int = Field(ge=0)
    active_emerging_count: int = Field(ge=0)
    candidate_emerging_count: int = Field(ge=0)
    faded_emerging_count: int = Field(ge=0)
    conditional_summary: CarparkConditionalSummary | None = None


class CarparkInsightBundle(BaseModel):
    """Nightly J3 output bundle for one carpark (ready for next-day serving / optional batch summary)."""

    model_config = ConfigDict(extra="forbid")

    carpark_id: str = Field(min_length=1)
    run_date: date
    generated_at: datetime
    static_tags: list[ContextTag] = Field(default_factory=list)
    conditional_tags: list[ContextTag] = Field(default_factory=list)
    emerging_states: list[EmergingCandidateState] = Field(default_factory=list)
    chronic_pain: ChronicPainEvaluation
    stats: CarparkInsightStats
    needs_summary: bool

    @model_validator(mode="after")
    def validate_generated_at(self) -> "CarparkInsightBundle":
        _require_tz_aware(self.generated_at, "generated_at")
        return self

    @property
    def context_tags(self) -> list[ContextTag]:
        """Combined Layer 1 + Layer 2 tags ordered by priority, layer, and code."""
        combined = [*self.static_tags, *self.conditional_tags]
        return sorted(
            combined,
            key=lambda tag: (_PRIORITY_RANK[tag.priority], _LAYER_RANK[tag.layer], tag.code),
        )


def _merge_static_tags(tags: Sequence[ContextTag], *, now: datetime) -> list[ContextTag]:
    by_code: dict[str, ContextTag] = {}
    for tag in tags:
        if tag.layer != TagLayer.STATIC or not tag.is_active(now):
            continue
        existing = by_code.get(tag.code)
        if existing is None or _PRIORITY_RANK[tag.priority] < _PRIORITY_RANK[existing.priority]:
            by_code[tag.code] = tag
    return sorted(by_code.values(), key=lambda tag: (_PRIORITY_RANK[tag.priority], tag.code))


def synthesize_daily_carpark_insights(
    *,
    run_date: date,
    now: datetime,
    report_records: Sequence[ReportTagHistoryRecord] = (),
    occupancy_samples: Sequence[OccupancyContextSample] = (),
    conditional_summaries: Mapping[str, CarparkConditionalSummary] | None = None,
    previous_emerging_states: Sequence[EmergingCandidateState] = (),
    base_static_tags: Mapping[str, Sequence[ContextTag]] | None = None,
    custom_emerging_labels: Mapping[str, str] | None = None,
    carpark_ids: Iterable[str] | None = None,
) -> dict[str, CarparkInsightBundle]:
    """Run deterministic nightly J3 aggregation across all relevant carparks.

    ``needs_summary`` is set to ``True`` strictly when at least one new
    ``TRIP_REPORT`` or ``CROWD_REPORT`` arrived for that carpark on ``run_date``
    (HKT). No Gemini/LLM calls are made here.
    """
    _require_tz_aware(now, "now")

    all_carparks: set[str] = set()
    if carpark_ids is not None:
        for cid in carpark_ids:
            cleaned = cid.strip()
            if cleaned:
                all_carparks.add(cleaned)

    reports_by_carpark: dict[str, list[ReportTagHistoryRecord]] = {}
    for record in report_records:
        all_carparks.add(record.carpark_id)
        reports_by_carpark.setdefault(record.carpark_id, []).append(record)

    samples_by_carpark: dict[str, list[OccupancyContextSample]] = {}
    for sample in occupancy_samples:
        all_carparks.add(sample.carpark_id)
        samples_by_carpark.setdefault(sample.carpark_id, []).append(sample)

    if conditional_summaries:
        all_carparks.update(conditional_summaries.keys())

    prev_emerging_by_carpark: dict[str, dict[str, EmergingCandidateState]] = {}
    for prev in previous_emerging_states:
        all_carparks.add(prev.carpark_id)
        prev_emerging_by_carpark.setdefault(prev.carpark_id, {})[prev.code] = prev

    if base_static_tags:
        all_carparks.update(base_static_tags.keys())

    cutoff_7d = now - timedelta(days=WINDOW_7D_DAYS)
    cutoff_14d = now - timedelta(days=WINDOW_14D_DAYS)
    cutoff_30d = now - timedelta(days=WINDOW_30D_DAYS)

    bundles: dict[str, CarparkInsightBundle] = {}
    for cid in sorted(all_carparks):
        carpark_reports_raw = reports_by_carpark.get(cid, [])
        deduped_map = _dedupe_reports_for_carpark(cid, carpark_reports_raw, now=now)
        deduped_reports = [record for record, _ in deduped_map.values()]

        trip_reports_today = 0
        crowd_reports_today = 0
        total_reports_7d = 0
        total_reports_14d = 0
        total_reports_30d = 0

        emerging_codes: set[str] = set(prev_emerging_by_carpark.get(cid, {}).keys())

        for record, event_dt in deduped_map.values():
            if event_dt.astimezone(HKT).date() == run_date:
                if record.source_type == ReportSourceType.TRIP_REPORT:
                    trip_reports_today += 1
                else:
                    crowd_reports_today += 1
            if event_dt >= cutoff_30d:
                total_reports_30d += 1
            if event_dt >= cutoff_14d:
                total_reports_14d += 1
            if event_dt >= cutoff_7d:
                total_reports_7d += 1
            if record.source_type == ReportSourceType.TRIP_REPORT:
                emerging_codes.update(record.issue_tags)

        chronic_pain = evaluate_chronic_pain(
            carpark_id=cid,
            reports=deduped_reports,
            now=now,
        )

        prev_for_cid = prev_emerging_by_carpark.get(cid, {})
        emerging_states: list[EmergingCandidateState] = []
        emerging_tags: list[ContextTag] = []
        active_emerging_count = 0
        candidate_emerging_count = 0
        faded_emerging_count = 0

        for code in sorted(emerging_codes):
            explicit_label = custom_emerging_labels.get(code) if custom_emerging_labels else None
            state = evaluate_emerging_candidate(
                carpark_id=cid,
                code=code,
                label=explicit_label,
                reports=deduped_reports,
                now=now,
                previous_state=prev_for_cid.get(code),
            )
            emerging_states.append(state)
            if state.status == EmergingStatus.ACTIVE:
                active_emerging_count += 1
                tag = emerging_state_to_context_tag(state, now=now)
                if tag is not None:
                    emerging_tags.append(tag)
            elif state.status == EmergingStatus.CANDIDATE:
                candidate_emerging_count += 1
            else:
                faded_emerging_count += 1

        if conditional_summaries and cid in conditional_summaries:
            cond_summary: CarparkConditionalSummary | None = conditional_summaries[cid]
            conditional_tags = derive_conditional_tags(
                carpark_id=cid,
                now=now,
                summary=cond_summary,
            )
        elif cid in samples_by_carpark:
            cond_summary = summarize_occupancy_context_samples(cid, samples_by_carpark[cid])
            conditional_tags = derive_conditional_tags(
                carpark_id=cid,
                now=now,
                summary=cond_summary,
            )
        else:
            cond_summary = None
            conditional_tags = []

        raw_static_tags: list[ContextTag] = []
        if base_static_tags and cid in base_static_tags:
            raw_static_tags.extend(base_static_tags[cid])
        if chronic_pain.context_tag is not None:
            raw_static_tags.append(chronic_pain.context_tag)
        raw_static_tags.extend(emerging_tags)

        static_tags = _merge_static_tags(raw_static_tags, now=now)
        needs_summary = (trip_reports_today + crowd_reports_today) > 0

        stats = CarparkInsightStats(
            trip_reports_today=trip_reports_today,
            crowd_reports_today=crowd_reports_today,
            total_reports_7d=total_reports_7d,
            total_reports_14d=total_reports_14d,
            total_reports_30d=total_reports_30d,
            pain_reports_7d=chronic_pain.reports_7d,
            pain_reports_14d=chronic_pain.reports_14d,
            pain_reports_30d=chronic_pain.reports_30d,
            pain_distinct_days_14d=chronic_pain.distinct_days_14d,
            pain_distinct_days_30d=chronic_pain.distinct_days_30d,
            active_emerging_count=active_emerging_count,
            candidate_emerging_count=candidate_emerging_count,
            faded_emerging_count=faded_emerging_count,
            conditional_summary=cond_summary,
        )

        bundles[cid] = CarparkInsightBundle(
            carpark_id=cid,
            run_date=run_date,
            generated_at=now,
            static_tags=static_tags,
            conditional_tags=conditional_tags,
            emerging_states=emerging_states,
            chronic_pain=chronic_pain,
            stats=stats,
            needs_summary=needs_summary,
        )

    return bundles
