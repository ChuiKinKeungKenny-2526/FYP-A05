"""Dynamic 4-layer scoring parameter governance, context overlays, and Canary routing.

Provides:
- ``ScoringWeights`` with hard safety bounds (``PARAM_BOUNDS``) covering the 13
  backend scoring parameters and 3 mobile-synced detour/unknown-vacancy thresholds.
- ``ContextOverlayRule`` for bounded localized delta adjustments matching
  ``district`` / ``grid_id``, ``time_window`` (HKT ``HH:MM-HH:MM``),
  ``weather_tag``, and ``perk_mode``.
- ``ScoringConfigDocument`` with ``active_version`` / ``active_weights``,
  ``overlays``, optional Canary rollout (0–50%), audit metadata, and rollback
  ``history``.
- Deterministic SHA-256 Canary routing in ``resolve_effective_config()`` without
  ever mutating global ``Settings``.
- ``ScoringConfigStore`` backed by Firestore single document
  ``system_config/scoring_config`` with a 60s in-memory TTL cache and fail-safe
  fallback to ``Settings`` defaults.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import logging
import math
import re
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Literal, Protocol
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .config import Settings

logger = logging.getLogger(__name__)

HKT = ZoneInfo("Asia/Hong_Kong")

SCORING_CONFIG_COLLECTION = "system_config"
SCORING_CONFIG_DOCUMENT_ID = "scoring_config"
DEFAULT_CACHE_TTL_SECONDS = 60.0
MAX_HISTORY_ENTRIES = 20

_TIME_WINDOW_RE = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")
_VERSION_NUM_RE = re.compile(r"^v(\d+)$")

# Hard safety bounds (min, max) for every governed parameter.
PARAM_BOUNDS: dict[str, tuple[float, float]] = {
    "w_dist": (10.0, 100.0),
    "d_max_meters": (300.0, 5000.0),
    "w_vac": (10.0, 100.0),
    "vacancy_score_denominator": (3.0, 60.0),
    "perk_bonus_points": (0.0, 40.0),
    "perks_verified_threshold": (0.5, 1.0),
    "pain_general_penalty_points": (0.0, 60.0),
    "chronic_blocked_penalty_points": (0.0, 100.0),
    "crowd_report_single_penalty": (0.0, 100.0),
    "random_jitter_max_points": (0.0, 15.0),
    "scarcity_bonus_points": (0.0, 60.0),
    "stale_tier1_minutes": (5.0, 60.0),
    "stale_tier2_minutes": (10.0, 120.0),
    "detour_threshold_seconds": (30.0, 900.0),
    "detour_penalty_per_minute": (0.0, 30.0),
    "vacancy_unknown_threshold_seconds": (60.0, 1800.0),
}

# Per-overlay delta bounds (min_delta, max_delta) to prevent extreme localized swings.
OVERLAY_DELTA_BOUNDS: dict[str, tuple[float, float]] = {
    "w_dist": (-30.0, 30.0),
    "d_max_meters": (-1000.0, 1000.0),
    "w_vac": (-30.0, 30.0),
    "vacancy_score_denominator": (-15.0, 15.0),
    "perk_bonus_points": (-20.0, 20.0),
    "perks_verified_threshold": (-0.3, 0.3),
    "pain_general_penalty_points": (-25.0, 25.0),
    "chronic_blocked_penalty_points": (-40.0, 40.0),
    "crowd_report_single_penalty": (-40.0, 40.0),
    "random_jitter_max_points": (-5.0, 5.0),
    "scarcity_bonus_points": (-25.0, 25.0),
    "stale_tier1_minutes": (-15.0, 15.0),
    "stale_tier2_minutes": (-30.0, 30.0),
    "detour_threshold_seconds": (-180.0, 180.0),
    "detour_penalty_per_minute": (-10.0, 10.0),
    "vacancy_unknown_threshold_seconds": (-300.0, 300.0),
}

_BACKEND_WEIGHT_FIELDS: tuple[str, ...] = (
    "w_dist",
    "d_max_meters",
    "w_vac",
    "vacancy_score_denominator",
    "perk_bonus_points",
    "perks_verified_threshold",
    "pain_general_penalty_points",
    "chronic_blocked_penalty_points",
    "crowd_report_single_penalty",
    "random_jitter_max_points",
    "scarcity_bonus_points",
    "stale_tier1_minutes",
    "stale_tier2_minutes",
)


class ScoringConfigValidationError(ValueError):
    """Raised when a scoring config update or rollback violates governance rules."""


class ScoringConfigVersionNotFoundError(KeyError):
    """Raised when a requested rollback target_version does not exist in history."""


def serialized_param_bounds() -> dict[str, dict[str, float]]:
    """Return JSON-serializable min/max bounds for all governed parameters."""
    return {
        name: {"min": lo, "max": hi}
        for name, (lo, hi) in PARAM_BOUNDS.items()
    }


def serialized_overlay_delta_bounds() -> dict[str, dict[str, float]]:
    """Return JSON-serializable min/max delta bounds for context overlay rules."""
    return {
        name: {"min": lo, "max": hi}
        for name, (lo, hi) in OVERLAY_DELTA_BOUNDS.items()
    }


def _parse_time_window(value: str) -> tuple[int, int]:
    match = _TIME_WINDOW_RE.fullmatch(value.strip())
    if not match:
        raise ValueError("time_window must be formatted as 'HH:MM-HH:MM'")
    start_h, start_m, end_h, end_m = (int(part) for part in match.groups())
    if not (0 <= start_h <= 23 and 0 <= start_m <= 59):
        raise ValueError("time_window start time must be a valid 24-hour clock value")
    if not (0 <= end_h <= 23 and 0 <= end_m <= 59):
        raise ValueError("time_window end time must be a valid 24-hour clock value")
    start_total = start_h * 60 + start_m
    end_total = end_h * 60 + end_m
    return start_total, end_total


def _in_time_window(window: str, moment: datetime) -> bool:
    start_total, end_total = _parse_time_window(window)
    local = moment.astimezone(HKT)
    current = local.hour * 60 + local.minute
    if start_total == end_total:
        return True
    if start_total < end_total:
        return start_total <= current < end_total
    # Overnight window (e.g. 22:00-06:00).
    return current >= start_total or current < end_total


def _norm_token(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped.casefold() if stripped else None


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(value)))


class ScoringWeights(BaseModel):
    """Governed scoring weights and mobile-synced thresholds with hard bounds."""

    model_config = ConfigDict(extra="forbid")

    w_dist: float = 50.0
    d_max_meters: float = 1500.0
    w_vac: float = 40.0
    vacancy_score_denominator: float = 15.0
    perk_bonus_points: float = 15.0
    perks_verified_threshold: float = 0.8
    pain_general_penalty_points: float = 20.0
    chronic_blocked_penalty_points: float = 40.0
    crowd_report_single_penalty: float = 45.0
    random_jitter_max_points: float = 5.0
    scarcity_bonus_points: float = 30.0
    stale_tier1_minutes: float = 15.0
    stale_tier2_minutes: float = 25.0
    # Mobile-synced thresholds.
    detour_threshold_seconds: float = 180.0
    detour_penalty_per_minute: float = 5.0
    vacancy_unknown_threshold_seconds: float = 450.0

    @model_validator(mode="after")
    def validate_bounds_and_order(self) -> "ScoringWeights":
        for name, (lo, hi) in PARAM_BOUNDS.items():
            value = float(getattr(self, name))
            if not math.isfinite(value):
                raise ValueError(f"{name} must be a finite number")
            if value < lo or value > hi:
                raise ValueError(f"{name}={value} is outside allowed bounds [{lo}, {hi}]")
        if self.stale_tier2_minutes < self.stale_tier1_minutes:
            raise ValueError("stale_tier2_minutes must be >= stale_tier1_minutes")
        return self

    @classmethod
    def from_settings(cls, settings: Settings) -> "ScoringWeights":
        values = {
            name: float(getattr(settings, name))
            for name in _BACKEND_WEIGHT_FIELDS
        }
        return cls(**values)

    def to_effective_settings(self, base_settings: Settings) -> Settings:
        """Return a shallow copy of ``base_settings`` with effective scoring weights.

        Never mutates ``base_settings`` in place.
        """
        updates = {
            name: float(getattr(self, name))
            for name in _BACKEND_WEIGHT_FIELDS
        }
        return base_settings.model_copy(update=updates)


class ScoringContext(BaseModel):
    """Per-request context used for matching localized overlay rules."""

    model_config = ConfigDict(extra="forbid")

    district: str | None = None
    grid_id: str | None = None
    weather_tag: str | None = None
    perk_mode: str | None = None
    now: datetime | None = None


def _coerce_context(context: ScoringContext | Mapping[str, Any] | None) -> ScoringContext:
    if context is None:
        return ScoringContext()
    if isinstance(context, ScoringContext):
        return context
    return ScoringContext.model_validate(dict(context))


class ContextOverlayRule(BaseModel):
    """Localized, bounded delta adjustment applied on top of base weights."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    description: str = Field(default="", max_length=200)
    enabled: bool = True
    district: str | None = Field(default=None, min_length=1, max_length=64)
    grid_id: str | None = Field(default=None, min_length=1, max_length=128)
    time_window: str | None = None
    weather_tag: str | None = Field(default=None, min_length=1, max_length=64)
    perk_mode: str | None = Field(default=None, min_length=1, max_length=64)
    deltas: dict[str, float]

    @field_validator("time_window")
    @classmethod
    def validate_time_window(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        _parse_time_window(stripped)
        return stripped

    @model_validator(mode="after")
    def validate_matchers_and_deltas(self) -> "ContextOverlayRule":
        if not any(
            selector is not None
            for selector in (
                self.district,
                self.grid_id,
                self.time_window,
                self.weather_tag,
                self.perk_mode,
            )
        ):
            raise ValueError("ContextOverlayRule must specify at least one matcher")
        if not self.deltas:
            raise ValueError("ContextOverlayRule.deltas must not be empty")
        for key, raw_delta in self.deltas.items():
            if key not in PARAM_BOUNDS:
                raise ValueError(f"Unknown parameter in overlay deltas: {key!r}")
            delta = float(raw_delta)
            if not math.isfinite(delta):
                raise ValueError(f"Overlay delta for {key!r} must be finite")
            lo, hi = OVERLAY_DELTA_BOUNDS[key]
            if delta < lo or delta > hi:
                raise ValueError(
                    f"Overlay delta {key}={delta} is outside allowed delta bounds [{lo}, {hi}]"
                )
        return self

    def matches(self, context: ScoringContext) -> bool:
        if not self.enabled:
            return False
        if self.district is not None and _norm_token(self.district) != _norm_token(context.district):
            return False
        if self.grid_id is not None and _norm_token(self.grid_id) != _norm_token(context.grid_id):
            return False
        if self.weather_tag is not None and _norm_token(self.weather_tag) != _norm_token(context.weather_tag):
            return False
        if self.perk_mode is not None and _norm_token(self.perk_mode) != _norm_token(context.perk_mode):
            return False
        if self.time_window is not None:
            moment = context.now if context.now is not None else datetime.now(HKT)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=UTC)
            if not _in_time_window(self.time_window, moment):
                return False
        return True


class ScoringConfigHistoryEntry(BaseModel):
    """Immutable snapshot of a previous active scoring configuration."""

    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1, max_length=64)
    weights: ScoringWeights
    overlays: list[ContextOverlayRule] = Field(default_factory=list)
    updated_at: datetime
    updated_by: str = Field(min_length=1, max_length=128)
    change_reason: str = Field(default="", max_length=300)


class ScoringConfigDocument(BaseModel):
    """Firestore ``system_config/scoring_config`` governance document."""

    model_config = ConfigDict(extra="forbid")

    active_version: str = Field(default="v1", min_length=1, max_length=64)
    active_weights: ScoringWeights = Field(default_factory=ScoringWeights)
    overlays: list[ContextOverlayRule] = Field(default_factory=list)
    canary_version: str | None = Field(default=None, min_length=1, max_length=64)
    canary_weights: ScoringWeights | None = None
    canary_rollout_pct: int = Field(default=0, ge=0, le=50)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_by: str = Field(default="system_default", min_length=1, max_length=128)
    change_reason: str = Field(default="initial_default", max_length=300)
    history: list[ScoringConfigHistoryEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_overlays_and_canary(self) -> "ScoringConfigDocument":
        seen_ids: set[str] = set()
        for rule in self.overlays:
            if rule.rule_id in seen_ids:
                raise ValueError(f"Duplicate overlay rule_id: {rule.rule_id!r}")
            seen_ids.add(rule.rule_id)
        if self.canary_rollout_pct > 0:
            if self.canary_weights is None:
                raise ValueError("canary_weights is required when canary_rollout_pct > 0")
            if not self.canary_version:
                raise ValueError("canary_version is required when canary_rollout_pct > 0")
        return self

    @classmethod
    def from_settings(cls, settings: Settings) -> "ScoringConfigDocument":
        return cls(active_weights=ScoringWeights.from_settings(settings))


class EffectiveScoringConfig(BaseModel):
    """Resolved per-request scoring config after Canary routing and overlay stacking."""

    model_config = ConfigDict(extra="forbid")

    config_version: str
    experiment_arm: Literal["active", "canary"]
    weights: ScoringWeights
    applied_overlays: list[str] = Field(default_factory=list)


class ScoringConfigUpdateRequest(BaseModel):
    """Admin update payload for ``PUT /v1/admin/scoring/config``."""

    model_config = ConfigDict(extra="forbid")

    active_weights: ScoringWeights | None = None
    overlays: list[ContextOverlayRule] | None = None
    canary_version: str | None = Field(default=None, min_length=1, max_length=64)
    canary_weights: ScoringWeights | None = None
    canary_rollout_pct: int | None = Field(default=None, ge=0, le=50)
    updated_by: str = Field(default="admin", min_length=1, max_length=128)
    change_reason: str = Field(default="manual_update", min_length=1, max_length=300)

    @model_validator(mode="after")
    def require_at_least_one_change(self) -> "ScoringConfigUpdateRequest":
        if (
            self.active_weights is None
            and self.overlays is None
            and self.canary_version is None
            and self.canary_weights is None
            and self.canary_rollout_pct is None
        ):
            raise ValueError("Provide at least one scoring config field to update")
        return self


class ScoringConfigRollbackRequest(BaseModel):
    """Admin rollback payload for ``POST /v1/admin/scoring/rollback``."""

    model_config = ConfigDict(extra="forbid")

    target_version: str | None = Field(default=None, min_length=1, max_length=64)
    disable_canary_only: bool = False
    updated_by: str = Field(default="admin", min_length=1, max_length=128)
    change_reason: str = Field(default="manual_rollback", min_length=1, max_length=300)


def is_canary_session(
    session_id: str | None,
    canary_version: str | None,
    canary_rollout_pct: int,
) -> bool:
    """Deterministic SHA-256 bucket assignment for Canary routing."""
    if not session_id or not canary_version or canary_rollout_pct <= 0:
        return False
    digest = hashlib.sha256(f"{session_id}:{canary_version}".encode("utf-8")).digest()
    bucket = int.from_bytes(digest, "big") % 100
    return bucket < canary_rollout_pct


def resolve_effective_config(
    session_id: str | None,
    context: ScoringContext | Mapping[str, Any] | None = None,
    *,
    config: ScoringConfigDocument | None = None,
) -> EffectiveScoringConfig:
    """Resolve effective scoring weights deterministically without mutating inputs."""
    doc = config if config is not None else ScoringConfigDocument()
    ctx = _coerce_context(context)

    use_canary = (
        doc.canary_weights is not None
        and doc.canary_version is not None
        and is_canary_session(session_id, doc.canary_version, doc.canary_rollout_pct)
    )
    if use_canary:
        experiment_arm: Literal["active", "canary"] = "canary"
        config_version = doc.canary_version  # type: ignore[assignment]
        raw_weights = doc.canary_weights.model_dump()  # type: ignore[union-attr]
    else:
        experiment_arm = "active"
        config_version = doc.active_version
        raw_weights = doc.active_weights.model_dump()

    applied_overlays: list[str] = []
    accumulated: dict[str, float] = {}
    for rule in doc.overlays:
        if rule.matches(ctx):
            applied_overlays.append(rule.rule_id)
            for key, delta in rule.deltas.items():
                accumulated[key] = accumulated.get(key, 0.0) + float(delta)

    for key, total_delta in accumulated.items():
        lo, hi = PARAM_BOUNDS[key]
        raw_weights[key] = _clamp(raw_weights[key] + total_delta, lo, hi)

    # Maintain stale_tier2_minutes >= stale_tier1_minutes after clamping.
    if raw_weights["stale_tier2_minutes"] < raw_weights["stale_tier1_minutes"]:
        lo2, hi2 = PARAM_BOUNDS["stale_tier2_minutes"]
        raw_weights["stale_tier2_minutes"] = _clamp(raw_weights["stale_tier1_minutes"], lo2, hi2)
        if raw_weights["stale_tier1_minutes"] > raw_weights["stale_tier2_minutes"]:
            raw_weights["stale_tier1_minutes"] = raw_weights["stale_tier2_minutes"]

    return EffectiveScoringConfig(
        config_version=config_version,
        experiment_arm=experiment_arm,
        weights=ScoringWeights(**raw_weights),
        applied_overlays=applied_overlays,
    )


def _next_version(doc: ScoringConfigDocument) -> str:
    max_num = 0
    for ver in [doc.active_version, *(entry.version for entry in doc.history)]:
        match = _VERSION_NUM_RE.fullmatch(ver.strip())
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"v{max_num + 1}"


class ScoringConfigBackend(Protocol):
    async def get_document(self) -> dict[str, Any] | None: ...

    async def set_document(self, data: dict[str, Any]) -> None: ...


class InMemoryScoringConfigBackend:
    """Thread/async-safe in-memory backend for tests and local execution."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self._data: dict[str, Any] | None = copy.deepcopy(initial) if initial is not None else None

    async def get_document(self) -> dict[str, Any] | None:
        return copy.deepcopy(self._data) if self._data is not None else None

    async def set_document(self, data: dict[str, Any]) -> None:
        self._data = copy.deepcopy(data)


class RepositoryScoringConfigBackend:
    """Adapter delegating to ``FirestoreRepository`` config read/write methods."""

    def __init__(self, repository: Any) -> None:
        self._repository = repository

    async def get_document(self) -> dict[str, Any] | None:
        return await self._repository.get_scoring_config()

    async def set_document(self, data: dict[str, Any]) -> None:
        await self._repository.set_scoring_config(data)


class ScoringConfigStore:
    """TTL-cached reader/writer for ``system_config/scoring_config`` with safe fallback."""

    def __init__(
        self,
        settings: Settings,
        backend: ScoringConfigBackend | None = None,
        *,
        ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
        monotonic_clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._settings = settings
        self._backend = backend if backend is not None else InMemoryScoringConfigBackend()
        self._ttl_seconds = ttl_seconds
        self._monotonic = monotonic_clock
        self._wall_clock = wall_clock
        self._cached_doc: ScoringConfigDocument | None = None
        self._cache_expires_at: float = float("-inf")
        self._write_lock = asyncio.Lock()

    def _default_document(self) -> ScoringConfigDocument:
        return ScoringConfigDocument.from_settings(self._settings)

    def _set_cache(self, doc: ScoringConfigDocument) -> None:
        self._cached_doc = doc
        self._cache_expires_at = self._monotonic() + self._ttl_seconds

    def invalidate_cache(self) -> None:
        self._cache_expires_at = float("-inf")

    async def get_config(self, *, force_refresh: bool = False) -> ScoringConfigDocument:
        now_mono = self._monotonic()
        if not force_refresh and self._cached_doc is not None and now_mono < self._cache_expires_at:
            return self._cached_doc
        try:
            raw = await self._backend.get_document()
        except Exception as error:  # noqa: BLE001 - fail-safe fallback required
            logger.warning(
                "scoring_config read failed; falling back to %s: %s",
                "cached" if self._cached_doc is not None else "settings_default",
                error,
            )
            return self._cached_doc if self._cached_doc is not None else self._default_document()
        if raw is None:
            default_doc = self._default_document()
            self._set_cache(default_doc)
            return default_doc
        try:
            doc = ScoringConfigDocument.model_validate(raw)
        except Exception as error:  # noqa: BLE001 - corrupt doc must never crash recommend path
            logger.warning(
                "scoring_config document invalid; falling back to %s: %s",
                "cached" if self._cached_doc is not None else "settings_default",
                error,
            )
            return self._cached_doc if self._cached_doc is not None else self._default_document()
        self._set_cache(doc)
        return doc

    async def resolve_effective_config(
        self,
        session_id: str | None = None,
        context: ScoringContext | Mapping[str, Any] | None = None,
    ) -> EffectiveScoringConfig:
        doc = await self.get_config()
        return resolve_effective_config(session_id, context, config=doc)

    async def update_config(self, update: ScoringConfigUpdateRequest) -> ScoringConfigDocument:
        async with self._write_lock:
            current = await self.get_config(force_refresh=True)
            now = self._wall_clock()
            next_ver = _next_version(current)

            snapshot = ScoringConfigHistoryEntry(
                version=current.active_version,
                weights=current.active_weights,
                overlays=current.overlays,
                updated_at=current.updated_at,
                updated_by=current.updated_by,
                change_reason=current.change_reason,
            )
            new_history = [*current.history, snapshot][-MAX_HISTORY_ENTRIES:]

            new_active_weights = (
                update.active_weights if update.active_weights is not None else current.active_weights
            )
            new_overlays = update.overlays if update.overlays is not None else current.overlays
            new_canary_weights = (
                update.canary_weights if update.canary_weights is not None else current.canary_weights
            )
            new_canary_rollout_pct = (
                update.canary_rollout_pct
                if update.canary_rollout_pct is not None
                else current.canary_rollout_pct
            )
            new_canary_version = (
                update.canary_version if update.canary_version is not None else current.canary_version
            )
            if new_canary_rollout_pct > 0 and new_canary_weights is None:
                raise ScoringConfigValidationError(
                    "canary_weights must be provided when canary_rollout_pct > 0"
                )
            if new_canary_rollout_pct > 0 and not new_canary_version:
                new_canary_version = f"{next_ver}-canary"

            try:
                new_doc = ScoringConfigDocument(
                    active_version=next_ver,
                    active_weights=new_active_weights,
                    overlays=new_overlays,
                    canary_version=new_canary_version,
                    canary_weights=new_canary_weights,
                    canary_rollout_pct=new_canary_rollout_pct,
                    updated_at=now,
                    updated_by=update.updated_by,
                    change_reason=update.change_reason,
                    history=new_history,
                )
            except Exception as error:
                raise ScoringConfigValidationError(str(error)) from error

            await self._backend.set_document(new_doc.model_dump(mode="json"))
            self._set_cache(new_doc)
            return new_doc

    async def rollback(self, request: ScoringConfigRollbackRequest) -> ScoringConfigDocument:
        async with self._write_lock:
            current = await self.get_config(force_refresh=True)
            now = self._wall_clock()

            if request.disable_canary_only:
                new_doc = current.model_copy(
                    update={
                        "canary_rollout_pct": 0,
                        "canary_version": None,
                        "canary_weights": None,
                        "updated_at": now,
                        "updated_by": request.updated_by,
                        "change_reason": request.change_reason,
                    }
                )
            elif request.target_version is not None:
                target = next(
                    (
                        entry
                        for entry in reversed(current.history)
                        if entry.version == request.target_version
                    ),
                    None,
                )
                if target is None:
                    raise ScoringConfigVersionNotFoundError(
                        f"Version {request.target_version!r} not found in scoring config history"
                    )
                snapshot = ScoringConfigHistoryEntry(
                    version=current.active_version,
                    weights=current.active_weights,
                    overlays=current.overlays,
                    updated_at=current.updated_at,
                    updated_by=current.updated_by,
                    change_reason=current.change_reason,
                )
                new_history = [*current.history, snapshot][-MAX_HISTORY_ENTRIES:]
                new_doc = current.model_copy(
                    update={
                        "active_version": target.version,
                        "active_weights": target.weights,
                        "overlays": target.overlays,
                        "canary_rollout_pct": 0,
                        "canary_version": None,
                        "canary_weights": None,
                        "updated_at": now,
                        "updated_by": request.updated_by,
                        "change_reason": request.change_reason,
                        "history": new_history,
                    }
                )
            elif current.history:
                target = current.history[-1]
                snapshot = ScoringConfigHistoryEntry(
                    version=current.active_version,
                    weights=current.active_weights,
                    overlays=current.overlays,
                    updated_at=current.updated_at,
                    updated_by=current.updated_by,
                    change_reason=current.change_reason,
                )
                new_history = [*current.history, snapshot][-MAX_HISTORY_ENTRIES:]
                new_doc = current.model_copy(
                    update={
                        "active_version": target.version,
                        "active_weights": target.weights,
                        "overlays": target.overlays,
                        "canary_rollout_pct": 0,
                        "canary_version": None,
                        "canary_weights": None,
                        "updated_at": now,
                        "updated_by": request.updated_by,
                        "change_reason": request.change_reason,
                        "history": new_history,
                    }
                )
            elif current.canary_rollout_pct > 0:
                new_doc = current.model_copy(
                    update={
                        "canary_rollout_pct": 0,
                        "canary_version": None,
                        "canary_weights": None,
                        "updated_at": now,
                        "updated_by": request.updated_by,
                        "change_reason": request.change_reason,
                    }
                )
            else:
                raise ScoringConfigValidationError("No previous version in history to roll back to")

            await self._backend.set_document(new_doc.model_dump(mode="json"))
            self._set_cache(new_doc)
            return new_doc
