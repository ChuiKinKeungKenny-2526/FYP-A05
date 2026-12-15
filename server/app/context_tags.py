"""Phase 2a context_tags data contract and Layer 3 live tag helpers.

Implements ``docs/CONTEXT_AND_TAGS_SPEC.md`` (§5-§6):
- Layer 1 core ``IssueTagCode`` enum (9 codes) with 2-5 CJK character labels
  and default severities.
- Unified 3-layer ``ContextTag`` schema (``STATIC`` / ``CONDITIONAL`` / ``LIVE``).
- Layer 3 live tag wrappers:
  - ``build_suspected_blocked_tag`` (from ``carpark_pain_points`` crowd fields)
  - ``build_nearby_incident_tag`` (from Method B ``td_special_traffic`` envelope)
  - ``compute_traffic_adjustment`` (per-carpark adjustment capped at ``-15``)

This module is standalone and performs no network, Firestore, GCS, or BigQuery I/O.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .context_sources import (
    ContextSourceEnvelope,
    ContextSourceStatus,
    TdSpecialTrafficPayload,
    resolve_status,
)

MAX_TRIP_REPORT_ISSUE_TAGS = 3

LIVE_TAG_NEARBY_INCIDENT = "NEARBY_INCIDENT"
LIVE_TAG_NEARBY_JAM = "NEARBY_JAM"
LIVE_TAG_SUSPECTED_BLOCKED = "SUSPECTED_BLOCKED"

TRAFFIC_ADJUSTMENT_NEARBY_INCIDENT = -10
TRAFFIC_ADJUSTMENT_NEARBY_JAM = -5
TRAFFIC_ADJUSTMENT_CAP = -15

TRAFFIC_ADJUSTMENT_BY_CODE: dict[str, int] = {
    LIVE_TAG_NEARBY_INCIDENT: TRAFFIC_ADJUSTMENT_NEARBY_INCIDENT,
    LIVE_TAG_NEARBY_JAM: TRAFFIC_ADJUSTMENT_NEARBY_JAM,
}

LABEL_CJK_RE = re.compile(r"^[\u3400-\u4dbf\u4e00-\u9fff]{2,5}$")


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


class IssueTagCode(StrEnum):
    """Layer 1 core issue tags shared between TripReportFeedback and context_tags."""

    NARROW_ENTRANCE = "NARROW_ENTRANCE"
    STEEP_OR_NARROW_RAMP = "STEEP_OR_NARROW_RAMP"
    LOW_HEIGHT_LIMIT = "LOW_HEIGHT_LIMIT"
    HARD_TO_FIND_ENTRANCE = "HARD_TO_FIND_ENTRANCE"
    TIGHT_BAYS = "TIGHT_BAYS"
    EXIT_QUEUE_SLOW = "EXIT_QUEUE_SLOW"
    PAYMENT_FRICTION = "PAYMENT_FRICTION"
    SUSPECTED_OCCUPIED = "SUSPECTED_OCCUPIED"
    POOR_SIGNAL_INDOOR = "POOR_SIGNAL_INDOOR"


class TagLayer(StrEnum):
    """Three-layer tag taxonomy defined in CONTEXT_AND_TAGS_SPEC.md §6."""

    STATIC = "STATIC"
    CONDITIONAL = "CONDITIONAL"
    LIVE = "LIVE"


class TagPriority(StrEnum):
    """Display priority tier (P0 highest)."""

    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class TagSeverity(StrEnum):
    """Semantic severity for UI styling and driver alerting."""

    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    INFO = "INFO"
    POSITIVE = "POSITIVE"


@dataclass(frozen=True)
class IssueTagMetadata:
    """Display label (2-5 CJK chars) and default severity for an IssueTagCode."""

    label: str
    severity: TagSeverity


ISSUE_TAG_METADATA: dict[IssueTagCode, IssueTagMetadata] = {
    IssueTagCode.NARROW_ENTRANCE: IssueTagMetadata(label="入口偏窄", severity=TagSeverity.WARNING),
    IssueTagCode.STEEP_OR_NARROW_RAMP: IssueTagMetadata(label="斜路窄彎", severity=TagSeverity.WARNING),
    IssueTagCode.LOW_HEIGHT_LIMIT: IssueTagMetadata(label="限高較低", severity=TagSeverity.WARNING),
    IssueTagCode.HARD_TO_FIND_ENTRANCE: IssueTagMetadata(label="入口難搵", severity=TagSeverity.INFO),
    IssueTagCode.TIGHT_BAYS: IssueTagMetadata(label="車位偏窄", severity=TagSeverity.INFO),
    IssueTagCode.EXIT_QUEUE_SLOW: IssueTagMetadata(label="出閘易塞", severity=TagSeverity.INFO),
    IssueTagCode.PAYMENT_FRICTION: IssueTagMetadata(label="繳費不便", severity=TagSeverity.INFO),
    IssueTagCode.SUSPECTED_OCCUPIED: IssueTagMetadata(label="疑似霸位", severity=TagSeverity.WARNING),
    IssueTagCode.POOR_SIGNAL_INDOOR: IssueTagMetadata(label="場內無訊號", severity=TagSeverity.INFO),
}


class ContextTag(BaseModel):
    """Unified 3-layer context tag schema (CONTEXT_AND_TAGS_SPEC.md §6.1)."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=64, pattern=r"^[A-Z][A-Z0-9_]*$")
    label: str = Field(min_length=2, max_length=5)
    layer: TagLayer
    priority: TagPriority
    severity: TagSeverity
    active_when: list[str] = Field(default_factory=list)
    detail: str = Field(min_length=1, max_length=300)
    observed_at: datetime
    expires_at: datetime

    @field_validator("label")
    @classmethod
    def validate_cjk_label(cls, value: str) -> str:
        if not LABEL_CJK_RE.fullmatch(value):
            raise ValueError("label must contain 2 to 5 CJK characters")
        return value

    @model_validator(mode="after")
    def validate_timestamps(self) -> "ContextTag":
        _require_tz_aware(self.observed_at, "observed_at")
        _require_tz_aware(self.expires_at, "expires_at")
        if self.expires_at < self.observed_at:
            raise ValueError("expires_at must not precede observed_at")
        return self

    def is_active(self, now: datetime) -> bool:
        """Return whether this tag is active (not expired) at ``now``."""
        _require_tz_aware(now, "now")
        return now < self.expires_at


def build_suspected_blocked_tag(
    pain_doc: Mapping[str, Any] | None,
    *,
    now: datetime,
) -> ContextTag | None:
    """Wrap active crowd-report fields on ``carpark_pain_points`` into ``SUSPECTED_BLOCKED``."""
    _require_tz_aware(now, "now")
    if not isinstance(pain_doc, Mapping):
        return None

    expires_at = _parse_aware_datetime(pain_doc.get("crowd_window_expires_at"))
    observed_at = _parse_aware_datetime(pain_doc.get("updated_at"))
    if expires_at is None or observed_at is None:
        return None
    if expires_at < observed_at or now >= expires_at:
        return None

    if pain_doc.get("crowd_warning") is False:
        return None

    sources = pain_doc.get("recent_independent_report_sources")
    if not isinstance(sources, int) or isinstance(sources, bool) or sources < 1:
        return None

    severity = TagSeverity.CRITICAL if sources >= 2 else TagSeverity.WARNING
    if sources >= 2:
        detail = f"過去 1 小時內有 {sources} 個獨立來源回報疑似受阻，請留意現場或考慮備選。"
    else:
        detail = "近期有司機回報疑似霸位或通道受阻，入場前請留意現場情況。"

    return ContextTag(
        code=LIVE_TAG_SUSPECTED_BLOCKED,
        label="疑似受阻",
        layer=TagLayer.LIVE,
        priority=TagPriority.P0,
        severity=severity,
        active_when=[],
        detail=detail,
        observed_at=observed_at,
        expires_at=expires_at,
    )


def build_nearby_incident_tag(
    incident_envelope: ContextSourceEnvelope[Any] | None,
    *,
    now: datetime,
    matched_headline: str | None = None,
) -> ContextTag | None:
    """Wrap a Method B ``td_special_traffic`` envelope into ``NEARBY_INCIDENT``.

    Enforces Method B semantics: ``STALE`` and ``UNAVAILABLE`` always return ``None``,
    and ``OK`` with zero active incidents also returns ``None``.
    """
    _require_tz_aware(now, "now")
    if incident_envelope is None:
        return None

    status = resolve_status(incident_envelope, now)
    if status != ContextSourceStatus.OK or incident_envelope.status != ContextSourceStatus.OK:
        return None

    observed_at = incident_envelope.observed_at
    expires_at = incident_envelope.expires_at
    payload = incident_envelope.payload
    if observed_at is None or expires_at is None or payload is None:
        return None

    fallback_headline = ""
    if isinstance(payload, TdSpecialTrafficPayload):
        if payload.incident_count <= 0 and not payload.incidents:
            return None
        if payload.incidents:
            fallback_headline = payload.incidents[0].headline.strip()
    elif isinstance(payload, Mapping):
        incidents = payload.get("incidents")
        incident_count = payload.get("incident_count")
        has_incidents = isinstance(incidents, list) and len(incidents) > 0
        has_count = (
            isinstance(incident_count, int)
            and not isinstance(incident_count, bool)
            and incident_count > 0
        )
        if not has_incidents and not has_count:
            return None
        if has_incidents and isinstance(incidents[0], Mapping):
            raw_headline = incidents[0].get("headline")
            if isinstance(raw_headline, str):
                fallback_headline = raw_headline.strip()
    else:
        return None

    headline = (matched_headline.strip() if isinstance(matched_headline, str) else "") or fallback_headline
    if headline:
        detail = f"鄰近路段特別交通消息：{headline}"[:300]
    else:
        detail = "鄰近路段剛錄得特別交通消息，入場前請留意改道或車龍。"

    return ContextTag(
        code=LIVE_TAG_NEARBY_INCIDENT,
        label="附近有意外",
        layer=TagLayer.LIVE,
        priority=TagPriority.P0,
        severity=TagSeverity.CRITICAL,
        active_when=[],
        detail=detail,
        observed_at=observed_at,
        expires_at=expires_at,
    )


def compute_traffic_adjustment(tags: Sequence[ContextTag], *, now: datetime) -> int:
    """Compute per-carpark live traffic score adjustment, capped at ``-15``."""
    _require_tz_aware(now, "now")
    total = 0
    for tag in tags:
        if tag.layer != TagLayer.LIVE or not tag.is_active(now):
            continue
        total += TRAFFIC_ADJUSTMENT_BY_CODE.get(tag.code, 0)
    return max(total, TRAFFIC_ADJUSTMENT_CAP)
