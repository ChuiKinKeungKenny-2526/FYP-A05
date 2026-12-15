"""Phase 1c standalone context polling worker and CLI entrypoint.

Orchestrates one adaptive polling cycle over the four Phase 1 public context
sources (``hk_holidays``, ``hko_weather``, ``td_special_traffic``,
``epd_ev_chargers``) using Method B three-state envelopes and immutable
``history/context/`` cold slots.

Defaults to ``--dry-run`` (zero GCS writes). All network fetchers and storage
reads/writes support dependency injection for 100% offline unit testing.
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .context_polling import (
    CONTEXT_HISTORY_PREFIX,
    ContextHistoryRecord,
    PollingConfig,
    PollingMode,
    PollingState,
    WriteObjectFn,
    build_context_history_record,
    context_history_object_name,
    due_sources,
    evaluate_polling_mode,
    mark_sources_checked,
    write_context_history_slot,
)
from .context_sources import (
    HKT,
    SOURCE_EPD_EV_CHARGERS,
    SOURCE_HK_HOLIDAYS,
    SOURCE_HKO_WEATHER,
    SOURCE_TD_SPECIAL_TRAFFIC,
    ContextSourceEnvelope,
    ContextSourceStatus,
    EpdEvChargersPayload,
    Fetcher,
    HkHolidaysPayload,
    HkoWeatherPayload,
    TdSpecialTrafficPayload,
    evaluate_envelope,
    fetch_epd_ev_chargers,
    fetch_hk_holidays,
    fetch_hko_weather,
    fetch_td_special_traffic,
    http_fetch,
)
from .history import slot_for
from .ingest.td_carpark import GcsObjectStore, ObjectStore

CONTEXT_POLLING_STATE_OBJECT = "state/context_polling_state.json"
CONTEXT_LATEST_OBJECT = "state/context_latest.json"

CONTEXT_SOURCE_IDS: tuple[str, ...] = (
    SOURCE_HKO_WEATHER,
    SOURCE_TD_SPECIAL_TRAFFIC,
    SOURCE_HK_HOLIDAYS,
    SOURCE_EPD_EV_CHARGERS,
)

SourceFetcher = Callable[[datetime], Any]

_ENVELOPE_MODELS: dict[str, type[ContextSourceEnvelope[Any]]] = {
    SOURCE_HK_HOLIDAYS: ContextSourceEnvelope[HkHolidaysPayload],
    SOURCE_HKO_WEATHER: ContextSourceEnvelope[HkoWeatherPayload],
    SOURCE_TD_SPECIAL_TRAFFIC: ContextSourceEnvelope[TdSpecialTrafficPayload],
    SOURCE_EPD_EV_CHARGERS: ContextSourceEnvelope[EpdEvChargersPayload],
}


def _is_tz_aware(dt: datetime) -> bool:
    return dt.tzinfo is not None and dt.utcoffset() is not None


def _require_tz_aware(dt: datetime, label: str = "now") -> datetime:
    if not _is_tz_aware(dt):
        raise ValueError(f"{label} must be timezone-aware")
    return dt


def _typed_unavailable(source_id: str) -> ContextSourceEnvelope[Any]:
    model_cls = _ENVELOPE_MODELS[source_id]
    return model_cls(
        source_id=source_id,
        status=ContextSourceStatus.UNAVAILABLE,
        observed_at=None,
        expires_at=None,
        payload=None,
    )


def _dump_model_bytes(model: BaseModel) -> bytes:
    return (
        json.dumps(
            model.model_dump(mode="json"),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")


# --------------------------------------------------------------------------- Models


class ContextSourcesSnapshot(BaseModel):
    """Container holding Method B envelopes for all four Phase 1 context sources."""

    model_config = ConfigDict(extra="forbid")

    hk_holidays: ContextSourceEnvelope[HkHolidaysPayload] = Field(
        default_factory=lambda: _typed_unavailable(SOURCE_HK_HOLIDAYS)
    )
    hko_weather: ContextSourceEnvelope[HkoWeatherPayload] = Field(
        default_factory=lambda: _typed_unavailable(SOURCE_HKO_WEATHER)
    )
    td_special_traffic: ContextSourceEnvelope[TdSpecialTrafficPayload] = Field(
        default_factory=lambda: _typed_unavailable(SOURCE_TD_SPECIAL_TRAFFIC)
    )
    epd_ev_chargers: ContextSourceEnvelope[EpdEvChargersPayload] = Field(
        default_factory=lambda: _typed_unavailable(SOURCE_EPD_EV_CHARGERS)
    )

    @model_validator(mode="after")
    def validate_source_ids(self) -> "ContextSourcesSnapshot":
        for source_id in CONTEXT_SOURCE_IDS:
            envelope = self.get(source_id)
            if envelope.source_id != source_id:
                raise ValueError(
                    f"context_sources.{source_id} has mismatched source_id={envelope.source_id!r}"
                )
        return self

    def get(self, source_id: str) -> ContextSourceEnvelope[Any]:
        """Return the envelope corresponding to ``source_id``."""
        if source_id not in _ENVELOPE_MODELS:
            raise KeyError(f"Unknown context source_id: {source_id!r}")
        return getattr(self, source_id)


class ContextLatestSnapshot(BaseModel):
    """Hot snapshot persisted at ``state/context_latest.json``."""

    model_config = ConfigDict(extra="forbid")

    updated_at: datetime
    polling_mode: PollingMode
    context_sources: ContextSourcesSnapshot = Field(default_factory=ContextSourcesSnapshot)

    @model_validator(mode="after")
    def validate_updated_at(self) -> "ContextLatestSnapshot":
        _require_tz_aware(self.updated_at, "updated_at")
        return self


@dataclass(frozen=True)
class ContextWorkerRunResult:
    """Structured result for one context worker execution (dry-run or execute)."""

    dry_run: bool
    now: datetime
    due_sources: list[str]
    fetched_sources: list[str]
    failed_sources: list[str]
    source_statuses: dict[str, ContextSourceStatus]
    previous_mode: PollingMode
    next_mode: PollingMode
    trigger_reasons: list[str]
    history_object_name: str
    history_write_outcome: str | None
    state_written: bool
    latest_written: bool
    state: PollingState
    latest_snapshot: ContextLatestSnapshot
    history_record: ContextHistoryRecord
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        """Return a JSON-serializable summary of this worker run."""
        return {
            "dry_run": self.dry_run,
            "now": self.now.astimezone(HKT).isoformat(),
            "due_sources": list(self.due_sources),
            "fetched_sources": list(self.fetched_sources),
            "failed_sources": list(self.failed_sources),
            "source_statuses": {k: v.value for k, v in self.source_statuses.items()},
            "previous_mode": self.previous_mode.value,
            "next_mode": self.next_mode.value,
            "trigger_reasons": list(self.trigger_reasons),
            "history_object_name": self.history_object_name,
            "history_write_outcome": self.history_write_outcome,
            "state_written": self.state_written,
            "latest_written": self.latest_written,
            "warnings": list(self.warnings),
        }


# --------------------------------------------------------------------------- Helpers


def _build_default_fetchers(http_fetcher: Fetcher) -> dict[str, SourceFetcher]:
    return {
        SOURCE_HK_HOLIDAYS: lambda current: fetch_hk_holidays(fetcher=http_fetcher, now=current),
        SOURCE_HKO_WEATHER: lambda current: fetch_hko_weather(fetcher=http_fetcher, now=current),
        SOURCE_TD_SPECIAL_TRAFFIC: lambda current: fetch_td_special_traffic(
            fetcher=http_fetcher, now=current
        ),
        SOURCE_EPD_EV_CHARGERS: lambda current: fetch_epd_ev_chargers(
            fetcher=http_fetcher, now=current
        ),
    }


def _validate_and_evaluate_envelope(
    source_id: str,
    raw: Any,
    now: datetime,
) -> tuple[ContextSourceEnvelope[Any], bool]:
    """Normalize an envelope to its typed model and re-evaluate Method B status at ``now``.

    Returns ``(envelope, is_valid_and_available)``. Corrupt/invalid inputs or
    ``UNAVAILABLE`` envelopes return ``(_typed_unavailable(source_id), False)``.
    """
    if not isinstance(raw, ContextSourceEnvelope) or raw.source_id != source_id:
        return _typed_unavailable(source_id), False

    model_cls = _ENVELOPE_MODELS[source_id]
    try:
        validated = model_cls.model_validate(raw.model_dump())
    except (ValidationError, ValueError, TypeError):
        return _typed_unavailable(source_id), False

    evaluated = evaluate_envelope(validated, now)
    if evaluated.status == ContextSourceStatus.UNAVAILABLE:
        return _typed_unavailable(source_id), False
    return evaluated, True


def _load_polling_state(
    *,
    store: ObjectStore | None,
    read_state: Callable[[], PollingState | None] | None,
    state_object_name: str,
    warnings: list[str],
) -> tuple[PollingState, int]:
    if read_state is not None:
        loaded = read_state()
        if loaded is None:
            return PollingState(), 0
        if not isinstance(loaded, PollingState):
            warnings.append("read_state callback returned invalid object; using empty PollingState")
            return PollingState(), 0
        return loaded, 0

    if store is None:
        return PollingState(), 0

    raw, gen = store.read(state_object_name)
    if raw is None:
        return PollingState(), 0
    try:
        data = json.loads(raw.decode("utf-8-sig"))
        return PollingState.model_validate(data), gen
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError, ValueError) as exc:
        warnings.append(f"invalid polling state in {state_object_name} ({type(exc).__name__}); resetting")
        return PollingState(), gen


def _load_latest_snapshot(
    *,
    store: ObjectStore | None,
    read_latest: Callable[[], ContextLatestSnapshot | None] | None,
    latest_object_name: str,
    warnings: list[str],
) -> tuple[ContextLatestSnapshot | None, int]:
    if read_latest is not None:
        loaded = read_latest()
        if loaded is None:
            return None, 0
        if not isinstance(loaded, ContextLatestSnapshot):
            warnings.append("read_latest callback returned invalid object; ignoring")
            return None, 0
        return loaded, 0

    if store is None:
        return None, 0

    raw, gen = store.read(latest_object_name)
    if raw is None:
        return None, 0
    try:
        data = json.loads(raw.decode("utf-8-sig"))
        return ContextLatestSnapshot.model_validate(data), gen
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError, ValueError) as exc:
        warnings.append(f"invalid latest snapshot in {latest_object_name} ({type(exc).__name__}); ignoring")
        return None, gen


# --------------------------------------------------------------------------- Main Orchestrator


def run_context_worker_once(
    *,
    now: datetime | None = None,
    execute: bool = False,
    recent_query_count_5m: int = 0,
    config: PollingConfig | None = None,
    store: ObjectStore | None = None,
    http_fetcher: Fetcher = http_fetch,
    source_fetchers: Mapping[str, SourceFetcher] | None = None,
    read_state: Callable[[], PollingState | None] | None = None,
    write_state: Callable[[PollingState], Any] | None = None,
    read_latest: Callable[[], ContextLatestSnapshot | None] | None = None,
    write_latest: Callable[[ContextLatestSnapshot], Any] | None = None,
    write_history_object: WriteObjectFn | None = None,
    state_object_name: str = CONTEXT_POLLING_STATE_OBJECT,
    latest_object_name: str = CONTEXT_LATEST_OBJECT,
    history_prefix: str = CONTEXT_HISTORY_PREFIX,
) -> ContextWorkerRunResult:
    """Run one adaptive context polling cycle.

    Defaults to ``execute=False`` (dry-run), performing no GCS or state writes.
    When ``execute=True``, requires either ``store`` or all three explicit write
    callbacks (``write_history_object``, ``write_latest``, ``write_state``).
    """
    current = _require_tz_aware(now, "now") if now is not None else datetime.now(HKT)
    if recent_query_count_5m < 0:
        raise ValueError("recent_query_count_5m must be >= 0")

    if execute and store is None and (
        write_state is None or write_latest is None or write_history_object is None
    ):
        raise ValueError(
            "execute=True requires store or all of write_state, write_latest, and write_history_object"
        )

    warnings: list[str] = []
    state, state_gen = _load_polling_state(
        store=store,
        read_state=read_state,
        state_object_name=state_object_name,
        warnings=warnings,
    )
    existing_latest, latest_gen = _load_latest_snapshot(
        store=store,
        read_latest=read_latest,
        latest_object_name=latest_object_name,
        warnings=warnings,
    )

    due = due_sources(state, now=current, config=config)
    due_set = set(due)

    fetchers = _build_default_fetchers(http_fetcher)
    if source_fetchers:
        fetchers.update(source_fetchers)

    envelopes: dict[str, ContextSourceEnvelope[Any]] = {}
    fetched_sources: list[str] = []
    failed_sources: list[str] = []

    for source_id in CONTEXT_SOURCE_IDS:
        if source_id in due_set:
            fetched_sources.append(source_id)
            try:
                raw_envelope = fetchers[source_id](current)
            except Exception as exc:  # noqa: BLE001 - one failing source must not abort others
                warnings.append(f"{source_id} fetch failed ({type(exc).__name__})")
                envelopes[source_id] = _typed_unavailable(source_id)
                failed_sources.append(source_id)
                continue

            envelope, valid = _validate_and_evaluate_envelope(source_id, raw_envelope, current)
            envelopes[source_id] = envelope
            if not valid:
                failed_sources.append(source_id)
        else:
            existing_env = (
                existing_latest.context_sources.get(source_id)
                if existing_latest is not None
                else _typed_unavailable(source_id)
            )
            evaluated, _ = _validate_and_evaluate_envelope(source_id, existing_env, current)
            envelopes[source_id] = evaluated

    checked_state = mark_sources_checked(state, checked_at=current, source_ids=due)

    weather_env = envelopes[SOURCE_HKO_WEATHER]
    active_warnings = (
        weather_env.payload.active_warnings
        if weather_env.status == ContextSourceStatus.OK and weather_env.payload is not None
        else None
    )

    traffic_env = envelopes[SOURCE_TD_SPECIAL_TRAFFIC]
    # Non-OK traffic source passes None to preserve last_incident_ids baseline.
    current_incident_ids = (
        [inc.msg_id for inc in traffic_env.payload.incidents]
        if traffic_env.status == ContextSourceStatus.OK and traffic_env.payload is not None
        else None
    )

    next_state, trigger_reasons = evaluate_polling_mode(
        checked_state,
        now=current,
        active_warnings=active_warnings,
        current_incident_ids=current_incident_ids,
        recent_query_count_5m=recent_query_count_5m,
        config=config,
    )

    slot = slot_for(current)
    history_obj = context_history_object_name(slot, prefix=history_prefix)
    history_record = build_context_history_record(
        now=current,
        polling_mode=next_state.mode,
        hk_holidays=envelopes[SOURCE_HK_HOLIDAYS],
        hko_weather=envelopes[SOURCE_HKO_WEATHER],
        td_special_traffic=envelopes[SOURCE_TD_SPECIAL_TRAFFIC],
        slot=slot,
    )
    latest_snapshot = ContextLatestSnapshot(
        updated_at=current.astimezone(HKT),
        polling_mode=next_state.mode,
        context_sources=ContextSourcesSnapshot(
            hk_holidays=envelopes[SOURCE_HK_HOLIDAYS],
            hko_weather=envelopes[SOURCE_HKO_WEATHER],
            td_special_traffic=envelopes[SOURCE_TD_SPECIAL_TRAFFIC],
            epd_ev_chargers=envelopes[SOURCE_EPD_EV_CHARGERS],
        ),
    )

    history_write_outcome: str | None = None
    latest_written = False
    state_written = False

    if execute:
        history_result = write_context_history_slot(
            now=current,
            polling_mode=next_state.mode,
            record=history_record,
            write_object=write_history_object,
            store=store,
            prefix=history_prefix,
        )
        history_write_outcome = history_result.outcome

        if write_latest is not None:
            write_latest(latest_snapshot)
        else:
            assert store is not None
            store.write(latest_object_name, _dump_model_bytes(latest_snapshot), latest_gen)
        latest_written = True

        if write_state is not None:
            write_state(next_state)
        else:
            assert store is not None
            store.write(state_object_name, _dump_model_bytes(next_state), state_gen)
        state_written = True

    return ContextWorkerRunResult(
        dry_run=not execute,
        now=current,
        due_sources=due,
        fetched_sources=fetched_sources,
        failed_sources=failed_sources,
        source_statuses={sid: envelopes[sid].status for sid in CONTEXT_SOURCE_IDS},
        previous_mode=state.mode,
        next_mode=next_state.mode,
        trigger_reasons=trigger_reasons,
        history_object_name=history_obj,
        history_write_outcome=history_write_outcome,
        state_written=state_written,
        latest_written=latest_written,
        state=next_state,
        latest_snapshot=latest_snapshot,
        history_record=history_record,
        warnings=warnings,
    )


# --------------------------------------------------------------------------- CLI


def main(
    argv: list[str] | None = None,
    *,
    now: datetime | None = None,
    store: ObjectStore | None = None,
    http_fetcher: Fetcher = http_fetch,
    source_fetchers: Mapping[str, SourceFetcher] | None = None,
) -> int:
    """CLI entrypoint for running one Phase 1c context polling cycle."""
    parser = argparse.ArgumentParser(prog="python -m app.context_worker")
    parser.add_argument(
        "--bucket",
        default=os.environ.get("GCS_STATE_BUCKET", ""),
        help="GCS bucket storing context state and cold history (defaults to GCS_STATE_BUCKET)",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--execute",
        action="store_true",
        help="Persist state, latest snapshot, and immutable context_history slot to GCS",
    )
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Evaluate due sources and transitions without writing to GCS (default)",
    )
    parser.add_argument(
        "--recent-queries",
        type=int,
        default=0,
        help="Active parking queries observed in the last 5 minutes (default: 0)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured execution summary as JSON",
    )

    args = parser.parse_args(argv)

    if args.recent_queries < 0:
        print(json.dumps({"severity": "ERROR", "message": "--recent-queries must be >= 0"}))
        return 2

    if args.execute and store is None and not args.bucket:
        print(
            json.dumps(
                {
                    "severity": "ERROR",
                    "message": "GCS_STATE_BUCKET or --bucket is required with --execute",
                }
            )
        )
        return 2

    resolved_store = store if store is not None else (GcsObjectStore(args.bucket) if args.bucket else None)
    result = run_context_worker_once(
        now=now,
        execute=args.execute,
        recent_query_count_5m=args.recent_queries,
        store=resolved_store,
        http_fetcher=http_fetcher,
        source_fetchers=source_fetchers,
    )

    if args.json:
        print(json.dumps(result.summary(), ensure_ascii=False))
    else:
        statuses = ", ".join(f"{k}={v.value}" for k, v in result.source_statuses.items())
        print(
            f"context_worker mode={result.next_mode.value} dry_run={result.dry_run} "
            f"due={result.due_sources} triggers={result.trigger_reasons} "
            f"history={result.history_object_name} ({result.history_write_outcome or 'skipped'}) "
            f"statuses=[{statuses}]"
        )

    if args.execute and result.history_write_outcome and result.history_write_outcome.startswith("failed:"):
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
