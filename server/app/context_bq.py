"""Phase 2b BigQuery J2 loader for ``context_history`` and de-identified ``report_tags_history``.

Default is PLAN ONLY (no BigQuery call, no write). ``execute=True`` (or CLI ``--execute``)
is required to submit staging load or insert-only ``MERGE`` jobs.

Security & privacy boundaries:
1. ``report_tags_history`` strictly drops ``perk_notes`` plaintext, IP / IP hashes,
   and plaintext ``session_id`` / ``report_id``; deduplication uses an irreversible
   salted SHA-256 ``record_key``.
2. All target-table writes use immutable-per-batch staging tables + insert-only ``MERGE``
   (never ``UPDATE``, ``DELETE``, or ``TRUNCATE`` on target tables).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .context_polling import CONTEXT_HISTORY_PREFIX, ContextHistoryRecord  # noqa: F401
from .history_bq import (
    HKT,
    MAX_ATTEMPTS,  # noqa: F401
    STAGING_EXPIRATION_HOURS,
    _run_step,
    load_ndjson,  # noqa: F401
)

CONTEXT_HISTORY_TABLE = "context_history"
REPORT_TAGS_HISTORY_TABLE = "report_tags_history"

CONTEXT_HISTORY_KEY = ("snapshot_date", "slot_start")
REPORT_TAGS_HISTORY_KEY = ("record_key",)

_VALID_RATING_TAGS = frozenset({"GOOD", "OK", "BAD"})
_VALID_PERK_STATUS_TAGS = frozenset({"VALID", "INVALID", "NONE"})

# (name, BigQuery type, mode, description)
CONTEXT_HISTORY_FIELDS: list[tuple[str, str, str, str]] = [
    ("snapshot_date", "DATE", "REQUIRED", "HKT date of the sampling slot (partition column)"),
    ("slot_start", "TIMESTAMP", "REQUIRED", "Start timestamp of the sampling slot"),
    ("slot_interval_minutes", "INT64", "REQUIRED", "Sampling slot interval length in minutes"),
    ("captured_at", "TIMESTAMP", "REQUIRED", "UTC timestamp when the context snapshot was captured"),
    ("is_holiday", "BOOL", "NULLABLE", "HK public holiday flag; NULL when hk_holidays_status != OK"),
    ("hk_holidays_status", "STRING", "REQUIRED", "Method B source status for hk_holidays (OK/STALE/UNAVAILABLE)"),
    ("is_raining", "BOOL", "NULLABLE", "HKO rain flag; NULL when hko_weather_status != OK"),
    ("active_warnings", "STRING", "REPEATED", "Active HKO weather warning codes; empty when unavailable"),
    ("max_rainfall_mm", "FLOAT64", "NULLABLE", "Maximum regional rainfall mm; NULL when hko_weather_status != OK"),
    ("hko_weather_status", "STRING", "REQUIRED", "Method B source status for hko_weather (OK/STALE/UNAVAILABLE)"),
    ("active_incident_count", "INT64", "NULLABLE", "TD special traffic incident count; NULL when status != OK"),
    ("active_incident_ids", "STRING", "REPEATED", "TD special traffic incident message IDs"),
    ("td_special_traffic_status", "STRING", "REQUIRED", "Method B source status for td_special_traffic"),
    ("polling_mode", "STRING", "REQUIRED", "Adaptive polling mode at capture time (NORMAL/BOOST)"),
]

REPORT_TAGS_HISTORY_FIELDS: list[tuple[str, str, str, str]] = [
    ("snapshot_date", "DATE", "REQUIRED", "HKT date of the report event (partition column)"),
    ("event_ts", "TIMESTAMP", "REQUIRED", "UTC timestamp when the report was submitted or created"),
    ("carpark_id", "STRING", "REQUIRED", "Carpark identifier"),
    ("source_type", "STRING", "REQUIRED", "Report origin (TRIP_REPORT or CROWD_REPORT)"),
    ("record_key", "STRING", "REQUIRED", "Irreversible salted SHA-256 deduplication key"),
    ("rating_tag", "STRING", "NULLABLE", "Trip report overall rating tag (GOOD/OK/BAD)"),
    ("perk_status_tag", "STRING", "NULLABLE", "Trip report perk status tag (VALID/INVALID/NONE)"),
    ("issue_tags", "STRING", "REPEATED", "Structured Layer-1 issue tag codes from trip report"),
    ("crowd_report_type", "STRING", "NULLABLE", "Structured crowd report type"),
    ("independent_source_count", "INT64", "NULLABLE", "Deduplicated independent crowd report source count"),
]


class ReportSourceType(StrEnum):
    """Source classification for de-identified ``report_tags_history`` rows."""

    TRIP_REPORT = "TRIP_REPORT"
    CROWD_REPORT = "CROWD_REPORT"


class ContextBigQueryClient(Protocol):
    """Minimal BigQuery client protocol exercised by Phase 2b J2 loaders."""

    def get_job_state(self, job_id: str) -> str | None: ...

    def load_staging(
        self,
        *,
        job_id: str,
        uris: list[str],
        table: str,
        schema: list[dict[str, str]],
    ) -> str: ...

    def load_staging_rows(
        self,
        *,
        job_id: str,
        rows: list[dict[str, Any]],
        table: str,
        schema: list[dict[str, str]],
    ) -> str: ...

    def run_script(self, *, job_id: str, sql: str) -> str: ...


class GoogleContextBigQueryClient:  # pragma: no cover - real GCP client, never exercised in offline tests
    """Production BigQuery client implementation using ``google.cloud.bigquery``."""

    def __init__(self, project: str, location: str) -> None:
        from google.cloud import bigquery

        self._bq = bigquery
        self._location = location
        self._client = bigquery.Client(project=project)

    def get_job_state(self, job_id: str) -> str | None:
        from google.api_core.exceptions import NotFound

        try:
            job = self._client.get_job(job_id, location=self._location)
        except NotFound:
            return None
        if job.state != "DONE":
            return "RUNNING"
        return "FAILED" if job.error_result else "DONE"

    def _wait(self, job: Any, job_id: str) -> str:
        try:
            job.result()
        except Exception:  # noqa: BLE001 - state is read back below
            pass
        return self.get_job_state(job_id) or "RUNNING"

    def _ensure_staging_table(self, table: str, schema: list[dict[str, str]]) -> Any:
        bq = self._bq
        bq_schema = [
            bq.SchemaField(f["name"], f["type"], mode=f["mode"], description=f["description"])
            for f in schema
        ]
        table_obj = bq.Table(table, schema=bq_schema)
        table_obj.expires = datetime.now(UTC) + timedelta(hours=STAGING_EXPIRATION_HOURS)
        self._client.create_table(table_obj, exists_ok=True)
        return bq_schema

    def load_staging(
        self,
        *,
        job_id: str,
        uris: list[str],
        table: str,
        schema: list[dict[str, str]],
    ) -> str:
        from google.api_core.exceptions import Conflict

        bq = self._bq
        bq_schema = self._ensure_staging_table(table, schema)
        config = bq.LoadJobConfig(
            source_format=bq.SourceFormat.NEWLINE_DELIMITED_JSON,
            write_disposition=bq.WriteDisposition.WRITE_TRUNCATE,
            schema=bq_schema,
            ignore_unknown_values=False,
        )
        try:
            job = self._client.load_table_from_uri(
                uris,
                table,
                job_id=job_id,
                job_config=config,
                location=self._location,
            )
        except Conflict:
            return self.get_job_state(job_id) or "RUNNING"
        return self._wait(job, job_id)

    def load_staging_rows(
        self,
        *,
        job_id: str,
        rows: list[dict[str, Any]],
        table: str,
        schema: list[dict[str, str]],
    ) -> str:
        from google.api_core.exceptions import Conflict

        bq = self._bq
        bq_schema = self._ensure_staging_table(table, schema)
        config = bq.LoadJobConfig(
            write_disposition=bq.WriteDisposition.WRITE_TRUNCATE,
            schema=bq_schema,
            ignore_unknown_values=False,
        )
        try:
            job = self._client.load_table_from_json(
                rows,
                table,
                job_id=job_id,
                job_config=config,
                location=self._location,
            )
        except Conflict:
            return self.get_job_state(job_id) or "RUNNING"
        return self._wait(job, job_id)

    def run_script(self, *, job_id: str, sql: str) -> str:
        from google.api_core.exceptions import Conflict

        try:
            job = self._client.query(sql, job_id=job_id, location=self._location)
        except Conflict:
            return self.get_job_state(job_id) or "RUNNING"
        return self._wait(job, job_id)


# --------------------------------------------------------------------------- Schema & SQL


def _to_bq_schema(fields: Sequence[tuple[str, str, str, str]]) -> list[dict[str, str]]:
    return [
        {"name": name, "type": bq_type, "mode": mode, "description": desc}
        for name, bq_type, mode, desc in fields
    ]


def context_history_bq_schema() -> list[dict[str, str]]:
    """Return the BigQuery JSON schema definition for ``context_history``."""
    return _to_bq_schema(CONTEXT_HISTORY_FIELDS)


def report_tags_history_bq_schema() -> list[dict[str, str]]:
    """Return the BigQuery JSON schema definition for ``report_tags_history``."""
    return _to_bq_schema(REPORT_TAGS_HISTORY_FIELDS)


def _clean_ref(identifier: str, label: str) -> str:
    cleaned = identifier.strip().strip("`").strip()
    if not cleaned:
        raise ValueError(f"{label} must be a non-empty BigQuery identifier")
    return cleaned


def _format_ddl_columns(fields: Sequence[tuple[str, str, str, str]]) -> str:
    lines: list[str] = []
    for name, bq_type, mode, desc in fields:
        desc_literal = json.dumps(desc, ensure_ascii=False)
        if mode == "REPEATED":
            col_type = f"ARRAY<{bq_type}>"
            nullability = ""
        elif mode == "REQUIRED":
            col_type = bq_type
            nullability = " NOT NULL"
        elif mode == "NULLABLE":
            col_type = bq_type
            nullability = ""
        else:
            raise ValueError(f"Unsupported BigQuery field mode: {mode!r}")
        lines.append(f"{name} {col_type}{nullability} OPTIONS(description={desc_literal})")
    return ",\n  ".join(lines)


def context_history_create_table_sql(
    dataset_ref: str,
    *,
    table: str = CONTEXT_HISTORY_TABLE,
) -> str:
    """Return BigQuery ``CREATE TABLE IF NOT EXISTS`` DDL for ``context_history``."""
    clean_dataset = _clean_ref(dataset_ref, "dataset_ref")
    clean_table = _clean_ref(table, "table")
    cols = _format_ddl_columns(CONTEXT_HISTORY_FIELDS)
    return (
        f"CREATE TABLE IF NOT EXISTS `{clean_dataset}.{clean_table}` (\n"
        f"  {cols}\n"
        ")\n"
        "PARTITION BY snapshot_date\n"
        "CLUSTER BY polling_mode, hko_weather_status"
    )


def report_tags_history_create_table_sql(
    dataset_ref: str,
    *,
    table: str = REPORT_TAGS_HISTORY_TABLE,
) -> str:
    """Return BigQuery ``CREATE TABLE IF NOT EXISTS`` DDL for ``report_tags_history``."""
    clean_dataset = _clean_ref(dataset_ref, "dataset_ref")
    clean_table = _clean_ref(table, "table")
    cols = _format_ddl_columns(REPORT_TAGS_HISTORY_FIELDS)
    return (
        f"CREATE TABLE IF NOT EXISTS `{clean_dataset}.{clean_table}` (\n"
        f"  {cols}\n"
        ")\n"
        "PARTITION BY snapshot_date\n"
        "CLUSTER BY carpark_id, source_type"
    )


def context_history_merge_sql(
    staging_table: str,
    target_table: str,
    *,
    day: date | None = None,
) -> str:
    """Return an insert-only BigQuery ``MERGE`` statement keyed by ``(snapshot_date, slot_start)``."""
    clean_staging = _clean_ref(staging_table, "staging_table")
    clean_target = _clean_ref(target_table, "target_table")
    day_filter = f"WHERE snapshot_date = DATE '{day:%Y-%m-%d}'\n  " if day is not None else ""
    target_partition_guard = (
        f"T.snapshot_date = DATE '{day:%Y-%m-%d}' AND " if day is not None else ""
    )
    return (
        f"MERGE `{clean_target}` T\n"
        "USING (\n"
        f"  SELECT * FROM `{clean_staging}`\n"
        f"  {day_filter}QUALIFY ROW_NUMBER() OVER (PARTITION BY snapshot_date, slot_start ORDER BY captured_at ASC) = 1\n"
        ") S\n"
        f"ON {target_partition_guard}T.snapshot_date = S.snapshot_date AND T.slot_start = S.slot_start\n"
        "WHEN NOT MATCHED THEN INSERT ROW"
    )


def report_tags_history_merge_sql(
    staging_table: str,
    target_table: str,
    *,
    day: date | None = None,
) -> str:
    """Return an insert-only BigQuery ``MERGE`` statement keyed by ``record_key``."""
    clean_staging = _clean_ref(staging_table, "staging_table")
    clean_target = _clean_ref(target_table, "target_table")
    day_filter = f"WHERE snapshot_date = DATE '{day:%Y-%m-%d}'\n  " if day is not None else ""
    return (
        f"MERGE `{clean_target}` T\n"
        "USING (\n"
        f"  SELECT * FROM `{clean_staging}`\n"
        f"  {day_filter}QUALIFY ROW_NUMBER() OVER (PARTITION BY record_key ORDER BY event_ts ASC) = 1\n"
        ") S\n"
        "ON T.record_key = S.record_key\n"
        "WHEN NOT MATCHED THEN INSERT ROW"
    )


# --------------------------------------------------------------------------- De-identified Extraction


def _is_tz_aware(dt: datetime) -> bool:
    return dt.tzinfo is not None and dt.utcoffset() is not None


def _parse_event_datetime(value: Any) -> datetime | None:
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
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value) or value <= 0:
            return None
        try:
            return datetime.fromtimestamp(value, UTC)
        except (OSError, OverflowError, ValueError):
            return None
    return None


def _clean_non_empty_str(value: Any) -> str | None:
    if isinstance(value, StrEnum):
        text = str(value.value).strip()
        return text or None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    return None


class ReportTagHistoryRecord(BaseModel):
    """De-identified row schema for ``report_tags_history``."""

    model_config = ConfigDict(extra="forbid")

    snapshot_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    event_ts: str = Field(min_length=1)
    carpark_id: str = Field(min_length=1)
    source_type: ReportSourceType
    record_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    rating_tag: str | None = None
    perk_status_tag: str | None = None
    issue_tags: list[str] = Field(default_factory=list)
    crowd_report_type: str | None = None
    independent_source_count: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_by_source_type(self) -> "ReportTagHistoryRecord":
        if self.source_type == ReportSourceType.TRIP_REPORT:
            if self.rating_tag not in _VALID_RATING_TAGS:
                raise ValueError("TRIP_REPORT requires rating_tag in GOOD/OK/BAD")
            if self.perk_status_tag not in _VALID_PERK_STATUS_TAGS:
                raise ValueError("TRIP_REPORT requires perk_status_tag in VALID/INVALID/NONE")
            if self.crowd_report_type is not None:
                raise ValueError("TRIP_REPORT must have crowd_report_type=None")
            if self.independent_source_count is not None:
                raise ValueError("TRIP_REPORT must have independent_source_count=None")
        else:
            if not (isinstance(self.crowd_report_type, str) and self.crowd_report_type.strip()):
                raise ValueError("CROWD_REPORT requires non-empty crowd_report_type")
            if self.rating_tag is not None or self.perk_status_tag is not None:
                raise ValueError("CROWD_REPORT must have rating_tag=None and perk_status_tag=None")
            if self.issue_tags:
                raise ValueError("CROWD_REPORT must have empty issue_tags")
        return self


def build_report_record_key(
    *,
    hash_salt: str,
    source_type: ReportSourceType | str,
    doc_id: str,
) -> str:
    """Compute an irreversible salted SHA-256 deduplication key for ``report_tags_history``."""
    if not isinstance(hash_salt, str) or not hash_salt.strip():
        raise ValueError("hash_salt must be a non-empty string")
    if not isinstance(doc_id, str) or not doc_id.strip():
        raise ValueError("doc_id must be a non-empty string")
    normalized_source = (
        source_type if isinstance(source_type, ReportSourceType) else ReportSourceType(source_type)
    )
    payload = f"{hash_salt.strip()}\x00{normalized_source.value}\x00{doc_id.strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def extract_trip_report_tag_record(
    session_doc: Mapping[str, Any] | None,
    *,
    session_id: str,
    hash_salt: str,
) -> ReportTagHistoryRecord | None:
    """Extract a de-identified ``ReportTagHistoryRecord`` from an ``active_sessions`` doc.

    Explicitly drops ``perk_notes``, IP / IP hashes, and plaintext ``session_id``.
    Returns ``None`` when no valid submitted ``trip_report`` is present.
    """
    if not isinstance(hash_salt, str) or not hash_salt.strip():
        raise ValueError("hash_salt must be a non-empty string")
    if not isinstance(session_id, str) or not session_id.strip():
        raise ValueError("session_id must be a non-empty string")
    if not isinstance(session_doc, Mapping):
        return None

    trip_report = session_doc.get("trip_report")
    if not isinstance(trip_report, Mapping):
        return None

    feedback_raw = trip_report.get("feedback")
    feedback = feedback_raw if isinstance(feedback_raw, Mapping) else trip_report

    rating_tag = _clean_non_empty_str(feedback.get("rating_tag"))
    perk_status_tag = _clean_non_empty_str(feedback.get("perk_status_tag"))
    if rating_tag not in _VALID_RATING_TAGS or perk_status_tag not in _VALID_PERK_STATUS_TAGS:
        return None

    carpark_id = (
        _clean_non_empty_str(session_doc.get("target_carpark_id"))
        or _clean_non_empty_str(session_doc.get("carpark_id"))
        or _clean_non_empty_str(trip_report.get("carpark_id"))
    )
    if carpark_id is None:
        return None

    event_dt = _parse_event_datetime(trip_report.get("submitted_at"))
    if event_dt is None:
        event_dt = _parse_event_datetime(trip_report.get("trip_timestamp"))
    if event_dt is None:
        return None

    raw_issue_tags = feedback.get("issue_tags")
    issue_tags: list[str] = []
    if raw_issue_tags is not None:
        if not isinstance(raw_issue_tags, Sequence) or isinstance(raw_issue_tags, (str, bytes)):
            return None
        seen_tags: set[str] = set()
        for item in raw_issue_tags:
            cleaned = _clean_non_empty_str(item)
            if cleaned is not None and cleaned not in seen_tags:
                seen_tags.add(cleaned)
                issue_tags.append(cleaned)

    record_key = build_report_record_key(
        hash_salt=hash_salt,
        source_type=ReportSourceType.TRIP_REPORT,
        doc_id=session_id,
    )
    return ReportTagHistoryRecord(
        snapshot_date=f"{event_dt.astimezone(HKT):%Y-%m-%d}",
        event_ts=event_dt.astimezone(UTC).isoformat(),
        carpark_id=carpark_id,
        source_type=ReportSourceType.TRIP_REPORT,
        record_key=record_key,
        rating_tag=rating_tag,
        perk_status_tag=perk_status_tag,
        issue_tags=issue_tags,
        crowd_report_type=None,
        independent_source_count=None,
    )


def extract_crowd_report_tag_record(
    carpark_id: str,
    report_doc: Mapping[str, Any] | None,
    *,
    report_id: str,
    independent_source_count: int | None = None,
    hash_salt: str,
) -> ReportTagHistoryRecord | None:
    """Extract a de-identified ``ReportTagHistoryRecord`` from a crowd report doc.

    Explicitly drops ``source_ip_hash``, ``client_ip``, ``ip_bucket``, and plaintext
    ``session_id`` / ``report_id`` (note Firestore ``report_id`` embeds ``session_id``).
    """
    if not isinstance(hash_salt, str) or not hash_salt.strip():
        raise ValueError("hash_salt must be a non-empty string")
    if not isinstance(report_id, str) or not report_id.strip():
        raise ValueError("report_id must be a non-empty string")
    if independent_source_count is not None and (
        isinstance(independent_source_count, bool)
        or not isinstance(independent_source_count, int)
        or independent_source_count < 0
    ):
        raise ValueError("independent_source_count must be a non-negative integer")

    clean_carpark = _clean_non_empty_str(carpark_id)
    if clean_carpark is None or not isinstance(report_doc, Mapping):
        return None

    report_type = _clean_non_empty_str(report_doc.get("report_type"))
    if report_type is None:
        return None

    event_dt = _parse_event_datetime(report_doc.get("created_at"))
    if event_dt is None:
        event_dt = _parse_event_datetime(report_doc.get("client_timestamp"))
    if event_dt is None:
        return None

    resolved_count = independent_source_count
    if resolved_count is None:
        doc_count = report_doc.get("independent_source_count")
        if isinstance(doc_count, int) and not isinstance(doc_count, bool) and doc_count >= 0:
            resolved_count = doc_count

    record_key = build_report_record_key(
        hash_salt=hash_salt,
        source_type=ReportSourceType.CROWD_REPORT,
        doc_id=f"{clean_carpark}/{report_id.strip()}",
    )
    return ReportTagHistoryRecord(
        snapshot_date=f"{event_dt.astimezone(HKT):%Y-%m-%d}",
        event_ts=event_dt.astimezone(UTC).isoformat(),
        carpark_id=clean_carpark,
        source_type=ReportSourceType.CROWD_REPORT,
        record_key=record_key,
        rating_tag=None,
        perk_status_tag=None,
        issue_tags=[],
        crowd_report_type=report_type,
        independent_source_count=resolved_count,
    )


# --------------------------------------------------------------------------- Plan & Load


@dataclass(frozen=True)
class ContextHistoryLoadPlan:
    day: date
    table: str
    staging: str
    uris: list[str]
    fingerprint: str
    create_table_sql: str
    merge_sql: str
    problems: list[str] = field(default_factory=list)

    @property
    def job_base(self) -> str:
        return f"{self.table.rsplit('.', 1)[1]}_{self.day:%Y%m%d}_{self.fingerprint}"


@dataclass(frozen=True)
class ReportTagsLoadPlan:
    run_date: date
    table: str
    staging: str
    records: list[ReportTagHistoryRecord]
    fingerprint: str
    create_table_sql: str
    merge_sql: str
    problems: list[str] = field(default_factory=list)

    @property
    def record_count(self) -> int:
        return len(self.records)

    @property
    def job_base(self) -> str:
        return f"{self.table.rsplit('.', 1)[1]}_{self.run_date:%Y%m%d}_{self.fingerprint}"


@dataclass(frozen=True)
class LoadExecutionResult:
    mode: str  # "plan_only" | "execute"
    outcome: str  # "planned" | "loaded" | "in_progress" | "failed" | "nothing_to_load"
    plan: ContextHistoryLoadPlan | ReportTagsLoadPlan
    row_count: int | None = None


def plan_context_history_load(
    *,
    store: Any,
    bucket: str,
    project: str,
    dataset: str,
    day: date,
    prefix: str = CONTEXT_HISTORY_PREFIX,
    table: str = CONTEXT_HISTORY_TABLE,
) -> ContextHistoryLoadPlan:
    """Build a deterministic load plan for one HKT day of ``context_history`` NDJSON files."""
    clean_project = _clean_ref(project, "project")
    clean_dataset = _clean_ref(dataset, "dataset")
    clean_table = _clean_ref(table, "table")
    clean_bucket = bucket.removeprefix("gs://").strip("/")
    if not clean_bucket:
        raise ValueError("bucket must be non-empty")

    object_prefix = f"{prefix.strip('/')}/dt={day:%Y%m%d}/"
    objects = sorted(obj for obj in store.list(object_prefix) if obj[0].endswith(".ndjson"))
    digest = hashlib.sha256(
        "\n".join(f"{name}@{gen}" for name, gen in objects).encode("utf-8")
    ).hexdigest()[:12]
    dataset_ref = f"{clean_project}.{clean_dataset}"
    target_table = f"{dataset_ref}.{clean_table}"
    staging_table = f"{dataset_ref}.stg_{clean_table}_{day:%Y%m%d}_{digest}"
    uris = [f"gs://{clean_bucket}/{name}" for name, _ in objects]
    problems = [] if objects else ["no context_history objects for this HKT date"]

    return ContextHistoryLoadPlan(
        day=day,
        table=target_table,
        staging=staging_table,
        uris=uris,
        fingerprint=digest,
        create_table_sql=context_history_create_table_sql(dataset_ref, table=clean_table),
        merge_sql=context_history_merge_sql(staging_table, target_table, day=day),
        problems=problems,
    )


def _ensure_target_table(
    client: ContextBigQueryClient,
    *,
    job_base: str,
    ddl_sql: str,
) -> str:
    return _run_step(
        client,
        f"ddl_{job_base}",
        lambda job_id: client.run_script(job_id=job_id, sql=ddl_sql),
    )


def plan_or_load_context_history(
    *,
    store: Any,
    bucket: str,
    project: str,
    dataset: str,
    day: date,
    client: ContextBigQueryClient | None = None,
    execute: bool = False,
    ensure_target_table: bool = True,
    prefix: str = CONTEXT_HISTORY_PREFIX,
    table: str = CONTEXT_HISTORY_TABLE,
) -> LoadExecutionResult:
    """Plan (default) or execute a ``context_history`` load using staging + insert-only MERGE."""
    plan = plan_context_history_load(
        store=store,
        bucket=bucket,
        project=project,
        dataset=dataset,
        day=day,
        prefix=prefix,
        table=table,
    )
    if not execute:
        return LoadExecutionResult(mode="plan_only", outcome="planned", plan=plan)
    if plan.problems:
        return LoadExecutionResult(mode="execute", outcome="nothing_to_load", plan=plan, row_count=0)
    if client is None:
        raise ValueError("client is required when execute=True")

    if ensure_target_table:
        ddl_state = _ensure_target_table(client, job_base=plan.job_base, ddl_sql=plan.create_table_sql)
        if ddl_state != "DONE":
            return LoadExecutionResult(
                mode="execute",
                outcome="in_progress" if ddl_state == "RUNNING" else "failed",
                plan=plan,
            )

    staged = _run_step(
        client,
        f"stg_{plan.job_base}",
        lambda job_id: client.load_staging(
            job_id=job_id,
            uris=plan.uris,
            table=plan.staging,
            schema=context_history_bq_schema(),
        ),
    )
    if staged != "DONE":
        return LoadExecutionResult(
            mode="execute",
            outcome="in_progress" if staged == "RUNNING" else "failed",
            plan=plan,
        )

    merged = _run_step(
        client,
        f"merge_{plan.job_base}",
        lambda job_id: client.run_script(job_id=job_id, sql=plan.merge_sql),
    )
    outcome = {"DONE": "loaded", "RUNNING": "in_progress"}.get(merged, "failed")
    return LoadExecutionResult(mode="execute", outcome=outcome, plan=plan)


def plan_report_tags_history_load(
    *,
    records: Iterable[ReportTagHistoryRecord],
    project: str,
    dataset: str,
    run_date: date,
    table: str = REPORT_TAGS_HISTORY_TABLE,
) -> ReportTagsLoadPlan:
    """Build a deterministic load plan for de-identified ``report_tags_history`` records."""
    clean_project = _clean_ref(project, "project")
    clean_dataset = _clean_ref(dataset, "dataset")
    clean_table = _clean_ref(table, "table")

    deduped: dict[str, ReportTagHistoryRecord] = {}
    for record in records:
        if record.record_key not in deduped:
            deduped[record.record_key] = record

    ordered_records = list(deduped.values())
    digest = hashlib.sha256("\n".join(sorted(deduped)).encode("utf-8")).hexdigest()[:12]
    dataset_ref = f"{clean_project}.{clean_dataset}"
    target_table = f"{dataset_ref}.{clean_table}"
    staging_table = f"{dataset_ref}.stg_{clean_table}_{run_date:%Y%m%d}_{digest}"
    problems = [] if ordered_records else ["no report_tags_history records to load"]

    return ReportTagsLoadPlan(
        run_date=run_date,
        table=target_table,
        staging=staging_table,
        records=ordered_records,
        fingerprint=digest,
        create_table_sql=report_tags_history_create_table_sql(dataset_ref, table=clean_table),
        merge_sql=report_tags_history_merge_sql(staging_table, target_table),
        problems=problems,
    )


def plan_or_load_report_tags_history(
    *,
    records: Iterable[ReportTagHistoryRecord],
    project: str,
    dataset: str,
    run_date: date,
    client: ContextBigQueryClient | None = None,
    execute: bool = False,
    ensure_target_table: bool = True,
    table: str = REPORT_TAGS_HISTORY_TABLE,
) -> LoadExecutionResult:
    """Plan (default) or execute a ``report_tags_history`` load using staging + insert-only MERGE."""
    plan = plan_report_tags_history_load(
        records=records,
        project=project,
        dataset=dataset,
        run_date=run_date,
        table=table,
    )
    if not execute:
        return LoadExecutionResult(
            mode="plan_only",
            outcome="planned",
            plan=plan,
            row_count=plan.record_count,
        )
    if plan.problems:
        return LoadExecutionResult(mode="execute", outcome="nothing_to_load", plan=plan, row_count=0)
    if client is None:
        raise ValueError("client is required when execute=True")

    if ensure_target_table:
        ddl_state = _ensure_target_table(client, job_base=plan.job_base, ddl_sql=plan.create_table_sql)
        if ddl_state != "DONE":
            return LoadExecutionResult(
                mode="execute",
                outcome="in_progress" if ddl_state == "RUNNING" else "failed",
                plan=plan,
            )

    staged_rows = [record.model_dump(mode="json") for record in plan.records]
    staged = _run_step(
        client,
        f"stg_{plan.job_base}",
        lambda job_id: client.load_staging_rows(
            job_id=job_id,
            rows=staged_rows,
            table=plan.staging,
            schema=report_tags_history_bq_schema(),
        ),
    )
    if staged != "DONE":
        return LoadExecutionResult(
            mode="execute",
            outcome="in_progress" if staged == "RUNNING" else "failed",
            plan=plan,
        )

    merged = _run_step(
        client,
        f"merge_{plan.job_base}",
        lambda job_id: client.run_script(job_id=job_id, sql=plan.merge_sql),
    )
    outcome = {"DONE": "loaded", "RUNNING": "in_progress"}.get(merged, "failed")
    return LoadExecutionResult(
        mode="execute",
        outcome=outcome,
        plan=plan,
        row_count=plan.record_count if outcome == "loaded" else None,
    )


def main(argv: list[str] | None = None) -> int:
    import argparse
    import os

    from .ingest.td_carpark import GcsObjectStore

    parser = argparse.ArgumentParser(prog="python -m app.context_bq")
    sub = parser.add_subparsers(dest="cmd", required=True)

    ddl_cmd = sub.add_parser("ddl", help="print BigQuery DDL for context_history and report_tags_history")
    ddl_cmd.add_argument("--project", required=True)
    ddl_cmd.add_argument("--dataset", default="hkparking_history")

    load_cmd = sub.add_parser("load-context", help="plan (default) or --execute the daily context_history load")
    load_cmd.add_argument("--date", required=True, help="HKT date YYYY-MM-DD")
    load_cmd.add_argument("--bucket", default=os.environ.get("GCS_STATE_BUCKET", ""))
    load_cmd.add_argument("--project", default=os.environ.get("PROJECT_ID", ""))
    load_cmd.add_argument("--dataset", default=os.environ.get("BQ_DATASET", "hkparking_history"))
    load_cmd.add_argument("--execute", action="store_true", help="actually submit BigQuery jobs")
    load_cmd.add_argument("--location", default=os.environ.get("BQ_LOCATION", ""), help="BigQuery dataset location")

    args = parser.parse_args(argv)
    if args.cmd == "ddl":
        dataset_ref = f"{args.project}.{args.dataset}"
        print(
            context_history_create_table_sql(dataset_ref)
            + ";\n\n"
            + report_tags_history_create_table_sql(dataset_ref)
            + ";"
        )
        return 0

    if not args.bucket or not args.project:
        print(json.dumps({"severity": "ERROR", "message": "--bucket and --project required"}))
        return 2

    if args.execute and not args.location:
        print(json.dumps({"severity": "ERROR", "message": "--location (BQ_LOCATION) required with --execute"}))
        return 2

    client = GoogleContextBigQueryClient(args.project, args.location) if args.execute else None
    result = plan_or_load_context_history(
        store=GcsObjectStore(args.bucket),
        bucket=args.bucket,
        project=args.project,
        dataset=args.dataset,
        day=date.fromisoformat(args.date),
        client=client,
        execute=args.execute,
    )
    assert isinstance(result.plan, ContextHistoryLoadPlan)
    info = {
        "table": result.plan.table,
        "staging": result.plan.staging,
        "objects": len(result.plan.uris),
        "job_base": result.plan.job_base,
        "problems": result.plan.problems,
        "mode": result.mode,
        "outcome": result.outcome,
    }
    print(json.dumps(info, ensure_ascii=False))
    return 0 if result.outcome in ("planned", "loaded", "in_progress") else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
