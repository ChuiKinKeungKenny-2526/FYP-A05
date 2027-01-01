"""BigQuery 3-layer tuning scorecard, Canary guardrails, and dry-run simulator.

Provides:
- Strict Pydantic models for ``ArmMetrics``, ``ArmMetricDeltas``,
  ``GuardrailThresholds``, ``GuardrailViolation``, and ``CanaryEvaluationResult``.
- Standard BigQuery SQL generator (``scorecard_sql``) joining
  ``report_tags_history`` with post-hoc ``grid_occupancy_history`` (10–15 min
  after recommendation/event) grouped by ``config_version`` and ``experiment_arm``.
- Guardrail evaluator (``evaluate_canary``) returning ``PASS``,
  ``HOLD_INSUFFICIENT_DATA``, or ``FAIL_AUTO_ROLLBACK``.
- Deterministic dry-run simulator (``generate_dry_run_scorecard``) for
  end-to-end validation of good vs. regressed Canary parameters before real
  driver data arrives.
- Fail-safe ``ScorecardService`` that gracefully returns
  ``HOLD_INSUFFICIENT_DATA`` (never HTTP 500) when BigQuery is unconfigured or
  unavailable.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from .config import Settings
from .scoring_config import ScoringConfigDocument

logger = logging.getLogger(__name__)

DEFAULT_LOOKBACK_DAYS = 14
MIN_LOOKBACK_DAYS = 1
MAX_LOOKBACK_DAYS = 90
DEFAULT_BQ_DATASET = "hkparking_history"
DEFAULT_MIN_SAMPLE_SIZE = 30

MAX_BAD_RATE_INCREASE = 0.05
MAX_POST_HOC_VACANCY_HIT_DROP = 0.05
MAX_MID_TRIP_REROUTE_INCREASE = 0.08
MAX_CROWD_FULL_RATE_INCREASE = 0.08
MAX_RANK1_ACCEPTANCE_DROP = 0.10

_FLOAT_EPS = 1e-9
_PROJECT_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_DATASET_RE = re.compile(r"^[A-Za-z0-9_]+$")


class IssueTagCount(BaseModel):
    """Aggregated issue tag frequency within an experiment arm."""

    model_config = ConfigDict(extra="forbid")

    tag: str = Field(min_length=1, max_length=64)
    count: int = Field(ge=0)
    rate: float = Field(ge=0.0, le=1.0)


class ArmMetrics(BaseModel):
    """3-layer scorecard metrics for a single (config_version, experiment_arm)."""

    model_config = ConfigDict(extra="forbid")

    config_version: str = Field(min_length=1, max_length=64)
    experiment_arm: Literal["active", "canary"]
    sample_size: int = Field(ge=0)

    # Layer 1: Explicit driver & crowd reports
    bad_rate: float = Field(ge=0.0, le=1.0)
    ok_rate: float = Field(ge=0.0, le=1.0)
    good_rate: float = Field(ge=0.0, le=1.0)
    perk_invalid_rate: float = Field(ge=0.0, le=1.0)
    crowd_full_rate: float = Field(ge=0.0, le=1.0)
    top_issue_tags: list[IssueTagCount] = Field(default_factory=list)

    # Layer 2: Implicit driver behavior
    rank1_acceptance_rate: float = Field(ge=0.0, le=1.0)
    mid_trip_reroute_rate: float = Field(ge=0.0, le=1.0)

    # Layer 3: Objective post-hoc ground truth (10-15 min after event)
    post_hoc_vacancy_hit_rate: float = Field(ge=0.0, le=1.0)


class ArmMetricDeltas(BaseModel):
    """Metric differences calculated as ``canary - active``."""

    model_config = ConfigDict(extra="forbid")

    bad_rate_delta: float
    ok_rate_delta: float
    good_rate_delta: float
    perk_invalid_rate_delta: float
    crowd_full_rate_delta: float
    rank1_acceptance_rate_delta: float
    mid_trip_reroute_rate_delta: float
    post_hoc_vacancy_hit_rate_delta: float


class GuardrailThresholds(BaseModel):
    """Hard guardrail thresholds for Canary promotion vs. auto-rollback."""

    model_config = ConfigDict(extra="forbid")

    min_sample_size: int = Field(default=DEFAULT_MIN_SAMPLE_SIZE, ge=1)
    max_bad_rate_increase: float = Field(default=MAX_BAD_RATE_INCREASE, ge=0.0, le=1.0)
    max_post_hoc_vacancy_hit_drop: float = Field(
        default=MAX_POST_HOC_VACANCY_HIT_DROP, ge=0.0, le=1.0
    )
    max_mid_trip_reroute_increase: float = Field(
        default=MAX_MID_TRIP_REROUTE_INCREASE, ge=0.0, le=1.0
    )
    max_crowd_full_rate_increase: float = Field(
        default=MAX_CROWD_FULL_RATE_INCREASE, ge=0.0, le=1.0
    )
    max_rank1_acceptance_drop: float = Field(
        default=MAX_RANK1_ACCEPTANCE_DROP, ge=0.0, le=1.0
    )


class GuardrailViolation(BaseModel):
    """Details of a single triggered Canary guardrail."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=64)
    metric: str = Field(min_length=1, max_length=64)
    delta: float
    threshold: float
    message: str = Field(min_length=1, max_length=300)


class CanaryEvaluationResult(BaseModel):
    """Comparative evaluation output for active vs. canary scoring configs."""

    model_config = ConfigDict(extra="forbid")

    lookback_days: int = Field(ge=MIN_LOOKBACK_DAYS, le=MAX_LOOKBACK_DAYS)
    evaluated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    is_dry_run: bool = False
    dry_run_scenario: Literal["good", "bad"] | None = None
    data_source: Literal["bigquery", "dry_run", "unavailable"] = "unavailable"
    active_metrics: ArmMetrics | None = None
    canary_metrics: ArmMetrics | None = None
    deltas: ArmMetricDeltas | None = None
    verdict: Literal["PASS", "HOLD_INSUFFICIENT_DATA", "FAIL_AUTO_ROLLBACK"]
    triggered_guardrails: list[GuardrailViolation] = Field(default_factory=list)
    recommended_action: str = Field(min_length=1, max_length=128)
    notes: list[str] = Field(default_factory=list)


def scorecard_sql(
    project: str,
    dataset: str,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
) -> str:
    """Build Standard BigQuery SQL aggregating 3-layer metrics by version and arm.

    Joins ``report_tags_history`` with ``grid_occupancy_history`` in the
    10–15 minute post-recommendation/event window, requiring
    ``vacancy_status = 'COUNT'`` so unknown occupancy is never treated as 0.
    """
    clean_project = project.strip().strip("`")
    clean_dataset = dataset.strip().strip("`")
    if not clean_project or not _PROJECT_RE.fullmatch(clean_project):
        raise ValueError(f"Invalid BigQuery project identifier: {project!r}")
    if not clean_dataset or not _DATASET_RE.fullmatch(clean_dataset):
        raise ValueError(f"Invalid BigQuery dataset identifier: {dataset!r}")
    if (
        isinstance(lookback_days, bool)
        or not isinstance(lookback_days, int)
        or not (MIN_LOOKBACK_DAYS <= lookback_days <= MAX_LOOKBACK_DAYS)
    ):
        raise ValueError(
            f"lookback_days must be an integer between {MIN_LOOKBACK_DAYS} and {MAX_LOOKBACK_DAYS}"
        )

    reports_table = f"`{clean_project}.{clean_dataset}.report_tags_history`"
    occupancy_table = f"`{clean_project}.{clean_dataset}.grid_occupancy_history`"

    return f"""
WITH reports AS (
  SELECT
    COALESCE(config_version, 'unknown') AS config_version,
    COALESCE(experiment_arm, 'active') AS experiment_arm,
    carpark_id,
    event_ts,
    source_type,
    rating_tag,
    perk_status_tag,
    issue_tags,
    crowd_report_type,
    rank1_accepted,
    mid_trip_rerouted
  FROM {reports_table}
  WHERE snapshot_date >= DATE_SUB(CURRENT_DATE('Asia/Hong_Kong'), INTERVAL {lookback_days} DAY)
),
post_hoc AS (
  SELECT
    r.config_version,
    r.experiment_arm,
    r.carpark_id,
    r.event_ts,
    LOGICAL_OR(g.vacancy_status = 'COUNT' AND g.vacant_count > 0) AS had_vacancies_10_15m
  FROM reports AS r
  INNER JOIN {occupancy_table} AS g
    ON g.grid_id = r.carpark_id
   AND g.snapshot_date >= DATE_SUB(CURRENT_DATE('Asia/Hong_Kong'), INTERVAL {lookback_days} DAY)
   AND g.slot_start BETWEEN TIMESTAMP_ADD(r.event_ts, INTERVAL 10 MINUTE)
                        AND TIMESTAMP_ADD(r.event_ts, INTERVAL 15 MINUTE)
  WHERE r.source_type = 'TRIP_REPORT'
  GROUP BY r.config_version, r.experiment_arm, r.carpark_id, r.event_ts
),
post_hoc_agg AS (
  SELECT
    config_version,
    experiment_arm,
    SAFE_DIVIDE(COUNTIF(had_vacancies_10_15m), COUNT(*)) AS post_hoc_vacancy_hit_rate
  FROM post_hoc
  GROUP BY config_version, experiment_arm
),
top_tags AS (
  SELECT
    config_version,
    experiment_arm,
    ARRAY_AGG(
      STRUCT(tag, tag_count)
      ORDER BY tag_count DESC, tag ASC
      LIMIT 5
    ) AS top_issue_tags
  FROM (
    SELECT
      r.config_version,
      r.experiment_arm,
      tag,
      COUNT(*) AS tag_count
    FROM reports AS r,
    UNNEST(r.issue_tags) AS tag
    GROUP BY r.config_version, r.experiment_arm, tag
  )
  GROUP BY config_version, experiment_arm
)
SELECT
  r.config_version,
  r.experiment_arm,
  COUNT(*) AS sample_size,
  COALESCE(SAFE_DIVIDE(COUNTIF(r.rating_tag = 'BAD'), NULLIF(COUNTIF(r.rating_tag IS NOT NULL), 0)), 0.0) AS bad_rate,
  COALESCE(SAFE_DIVIDE(COUNTIF(r.rating_tag = 'OK'), NULLIF(COUNTIF(r.rating_tag IS NOT NULL), 0)), 0.0) AS ok_rate,
  COALESCE(SAFE_DIVIDE(COUNTIF(r.rating_tag = 'GOOD'), NULLIF(COUNTIF(r.rating_tag IS NOT NULL), 0)), 0.0) AS good_rate,
  COALESCE(SAFE_DIVIDE(COUNTIF(r.perk_status_tag = 'INVALID'), NULLIF(COUNTIF(r.perk_status_tag IN ('VALID', 'INVALID')), 0)), 0.0) AS perk_invalid_rate,
  COALESCE(SAFE_DIVIDE(COUNTIF(r.crowd_report_type IN ('SUSPECTED_BLOCKED', 'SUSPECTED_OCCUPIED', 'FULL')), COUNT(*)), 0.0) AS crowd_full_rate,
  COALESCE(SAFE_DIVIDE(COUNTIF(r.rank1_accepted IS TRUE), NULLIF(COUNTIF(r.rank1_accepted IS NOT NULL), 0)), 0.0) AS rank1_acceptance_rate,
  COALESCE(SAFE_DIVIDE(COUNTIF(r.mid_trip_rerouted IS TRUE), NULLIF(COUNTIF(r.mid_trip_rerouted IS NOT NULL), 0)), 0.0) AS mid_trip_reroute_rate,
  COALESCE(p.post_hoc_vacancy_hit_rate, 0.0) AS post_hoc_vacancy_hit_rate,
  COALESCE(t.top_issue_tags, ARRAY<STRUCT<tag STRING, tag_count INT64>>[]) AS top_issue_tags
FROM reports AS r
LEFT JOIN post_hoc_agg AS p
  USING (config_version, experiment_arm)
LEFT JOIN top_tags AS t
  USING (config_version, experiment_arm)
GROUP BY
  r.config_version,
  r.experiment_arm,
  p.post_hoc_vacancy_hit_rate,
  t.top_issue_tags
ORDER BY r.experiment_arm ASC, r.config_version ASC
""".strip()


def compute_deltas(active: ArmMetrics, canary: ArmMetrics) -> ArmMetricDeltas:
    """Compute ``canary - active`` deltas across all scorecard rate metrics."""
    return ArmMetricDeltas(
        bad_rate_delta=round(canary.bad_rate - active.bad_rate, 6),
        ok_rate_delta=round(canary.ok_rate - active.ok_rate, 6),
        good_rate_delta=round(canary.good_rate - active.good_rate, 6),
        perk_invalid_rate_delta=round(canary.perk_invalid_rate - active.perk_invalid_rate, 6),
        crowd_full_rate_delta=round(canary.crowd_full_rate - active.crowd_full_rate, 6),
        rank1_acceptance_rate_delta=round(
            canary.rank1_acceptance_rate - active.rank1_acceptance_rate, 6
        ),
        mid_trip_reroute_rate_delta=round(
            canary.mid_trip_reroute_rate - active.mid_trip_reroute_rate, 6
        ),
        post_hoc_vacancy_hit_rate_delta=round(
            canary.post_hoc_vacancy_hit_rate - active.post_hoc_vacancy_hit_rate, 6
        ),
    )


def evaluate_canary(
    *,
    active_metrics: ArmMetrics | None,
    canary_metrics: ArmMetrics | None,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    thresholds: GuardrailThresholds | None = None,
    is_dry_run: bool = False,
    dry_run_scenario: Literal["good", "bad"] | None = None,
    data_source: Literal["bigquery", "dry_run", "unavailable"] = "unavailable",
    notes: Sequence[str] | None = None,
) -> CanaryEvaluationResult:
    """Evaluate Canary arm against Active arm using hard safety guardrails."""
    limits = thresholds if thresholds is not None else GuardrailThresholds()
    note_list = list(notes) if notes else []

    if active_metrics is None or canary_metrics is None:
        missing = []
        if active_metrics is None:
            missing.append("active")
        if canary_metrics is None:
            missing.append("canary")
        note_list.append(
            f"Missing scorecard metrics for arm(s): {', '.join(missing)}."
        )
        return CanaryEvaluationResult(
            lookback_days=lookback_days,
            is_dry_run=is_dry_run,
            dry_run_scenario=dry_run_scenario,
            data_source=data_source,
            active_metrics=active_metrics,
            canary_metrics=canary_metrics,
            deltas=None,
            verdict="HOLD_INSUFFICIENT_DATA",
            triggered_guardrails=[],
            recommended_action="HOLD_AND_COLLECT_MORE_DATA",
            notes=note_list,
        )

    deltas = compute_deltas(active_metrics, canary_metrics)

    if (
        active_metrics.sample_size < limits.min_sample_size
        or canary_metrics.sample_size < limits.min_sample_size
    ):
        note_list.append(
            f"Insufficient sample size (active={active_metrics.sample_size}, "
            f"canary={canary_metrics.sample_size}, required>={limits.min_sample_size})."
        )
        return CanaryEvaluationResult(
            lookback_days=lookback_days,
            is_dry_run=is_dry_run,
            dry_run_scenario=dry_run_scenario,
            data_source=data_source,
            active_metrics=active_metrics,
            canary_metrics=canary_metrics,
            deltas=deltas,
            verdict="HOLD_INSUFFICIENT_DATA",
            triggered_guardrails=[],
            recommended_action="HOLD_AND_COLLECT_MORE_DATA",
            notes=note_list,
        )

    violations: list[GuardrailViolation] = []

    if deltas.bad_rate_delta > limits.max_bad_rate_increase + _FLOAT_EPS:
        violations.append(
            GuardrailViolation(
                code="BAD_RATE_REGRESSION",
                metric="bad_rate",
                delta=deltas.bad_rate_delta,
                threshold=limits.max_bad_rate_increase,
                message=(
                    f"bad_rate increased by {deltas.bad_rate_delta:+.1%} "
                    f"(limit: +{limits.max_bad_rate_increase:.1%})."
                ),
            )
        )

    if deltas.post_hoc_vacancy_hit_rate_delta < -(
        limits.max_post_hoc_vacancy_hit_drop + _FLOAT_EPS
    ):
        violations.append(
            GuardrailViolation(
                code="POST_HOC_VACANCY_HIT_DROP",
                metric="post_hoc_vacancy_hit_rate",
                delta=deltas.post_hoc_vacancy_hit_rate_delta,
                threshold=-limits.max_post_hoc_vacancy_hit_drop,
                message=(
                    f"post_hoc_vacancy_hit_rate dropped by "
                    f"{deltas.post_hoc_vacancy_hit_rate_delta:+.1%} "
                    f"(limit: -{limits.max_post_hoc_vacancy_hit_drop:.1%})."
                ),
            )
        )

    if deltas.mid_trip_reroute_rate_delta > limits.max_mid_trip_reroute_increase + _FLOAT_EPS:
        violations.append(
            GuardrailViolation(
                code="MID_TRIP_REROUTE_SPIKE",
                metric="mid_trip_reroute_rate",
                delta=deltas.mid_trip_reroute_rate_delta,
                threshold=limits.max_mid_trip_reroute_increase,
                message=(
                    f"mid_trip_reroute_rate increased by "
                    f"{deltas.mid_trip_reroute_rate_delta:+.1%} "
                    f"(limit: +{limits.max_mid_trip_reroute_increase:.1%})."
                ),
            )
        )

    if deltas.crowd_full_rate_delta > limits.max_crowd_full_rate_increase + _FLOAT_EPS:
        violations.append(
            GuardrailViolation(
                code="CROWD_FULL_RATE_SPIKE",
                metric="crowd_full_rate",
                delta=deltas.crowd_full_rate_delta,
                threshold=limits.max_crowd_full_rate_increase,
                message=(
                    f"crowd_full_rate increased by {deltas.crowd_full_rate_delta:+.1%} "
                    f"(limit: +{limits.max_crowd_full_rate_increase:.1%})."
                ),
            )
        )

    if deltas.rank1_acceptance_rate_delta < -(
        limits.max_rank1_acceptance_drop + _FLOAT_EPS
    ):
        violations.append(
            GuardrailViolation(
                code="RANK1_ACCEPTANCE_DROP",
                metric="rank1_acceptance_rate",
                delta=deltas.rank1_acceptance_rate_delta,
                threshold=-limits.max_rank1_acceptance_drop,
                message=(
                    f"rank1_acceptance_rate dropped by "
                    f"{deltas.rank1_acceptance_rate_delta:+.1%} "
                    f"(limit: -{limits.max_rank1_acceptance_drop:.1%})."
                ),
            )
        )

    if violations:
        return CanaryEvaluationResult(
            lookback_days=lookback_days,
            is_dry_run=is_dry_run,
            dry_run_scenario=dry_run_scenario,
            data_source=data_source,
            active_metrics=active_metrics,
            canary_metrics=canary_metrics,
            deltas=deltas,
            verdict="FAIL_AUTO_ROLLBACK",
            triggered_guardrails=violations,
            recommended_action="ROLLBACK_CANARY_IMMEDIATELY",
            notes=note_list,
        )

    return CanaryEvaluationResult(
        lookback_days=lookback_days,
        is_dry_run=is_dry_run,
        dry_run_scenario=dry_run_scenario,
        data_source=data_source,
        active_metrics=active_metrics,
        canary_metrics=canary_metrics,
        deltas=deltas,
        verdict="PASS",
        triggered_guardrails=[],
        recommended_action="SAFE_TO_PROMOTE_OR_EXPAND_CANARY",
        notes=note_list,
    )


def generate_dry_run_scorecard(
    scenario: Literal["good", "bad"],
    active_version: str,
    canary_version: str,
    *,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
) -> CanaryEvaluationResult:
    """Generate realistic simulated 3-layer metrics for end-to-end guardrail testing."""
    if scenario not in ("good", "bad"):
        raise ValueError(f"Unsupported dry_run scenario: {scenario!r}")

    active = ArmMetrics(
        config_version=active_version,
        experiment_arm="active",
        sample_size=180,
        bad_rate=0.14,
        ok_rate=0.31,
        good_rate=0.55,
        perk_invalid_rate=0.06,
        crowd_full_rate=0.11,
        top_issue_tags=[
            IssueTagCount(tag="EXIT_QUEUE_SLOW", count=24, rate=0.1333),
            IssueTagCount(tag="HARD_TO_FIND_ENTRANCE", count=18, rate=0.1),
            IssueTagCount(tag="SUSPECTED_OCCUPIED", count=12, rate=0.0667),
        ],
        rank1_acceptance_rate=0.68,
        mid_trip_reroute_rate=0.16,
        post_hoc_vacancy_hit_rate=0.78,
    )

    if scenario == "good":
        canary = ArmMetrics(
            config_version=canary_version,
            experiment_arm="canary",
            sample_size=120,
            bad_rate=0.09,
            ok_rate=0.26,
            good_rate=0.65,
            perk_invalid_rate=0.04,
            crowd_full_rate=0.07,
            top_issue_tags=[
                IssueTagCount(tag="EXIT_QUEUE_SLOW", count=11, rate=0.0917),
                IssueTagCount(tag="HARD_TO_FIND_ENTRANCE", count=9, rate=0.075),
            ],
            rank1_acceptance_rate=0.76,
            mid_trip_reroute_rate=0.11,
            post_hoc_vacancy_hit_rate=0.85,
        )
        notes = [
            "DRY-RUN (good): simulated Canary improves Layer 1/2/3 metrics and clears all guardrails."
        ]
    else:
        canary = ArmMetrics(
            config_version=canary_version,
            experiment_arm="canary",
            sample_size=110,
            bad_rate=0.26,
            ok_rate=0.34,
            good_rate=0.40,
            perk_invalid_rate=0.12,
            crowd_full_rate=0.23,
            top_issue_tags=[
                IssueTagCount(tag="SUSPECTED_OCCUPIED", count=28, rate=0.2545),
                IssueTagCount(tag="EXIT_QUEUE_SLOW", count=22, rate=0.2),
                IssueTagCount(tag="HARD_TO_FIND_ENTRANCE", count=15, rate=0.1364),
            ],
            rank1_acceptance_rate=0.52,
            mid_trip_reroute_rate=0.29,
            post_hoc_vacancy_hit_rate=0.64,
        )
        notes = [
            "DRY-RUN (bad): simulated Canary regresses across Layer 1/2/3 metrics and triggers auto-rollback guardrails."
        ]

    return evaluate_canary(
        active_metrics=active,
        canary_metrics=canary,
        lookback_days=lookback_days,
        is_dry_run=True,
        dry_run_scenario=scenario,
        data_source="dry_run",
        notes=notes,
    )


class ScorecardQueryClient(Protocol):
    """Injectable query client protocol for BigQuery scorecard reads."""

    def query_scorecard(self, sql: str) -> list[dict[str, Any]]: ...


class BigQueryScorecardClient:  # pragma: no cover - live GCP client wrapper
    """Thin wrapper over ``google.cloud.bigquery.Client`` for scorecard queries."""

    def __init__(self, project: str, location: str | None = None) -> None:
        from google.cloud import bigquery

        self._client = bigquery.Client(project=project)
        self._location = location

    def query_scorecard(self, sql: str) -> list[dict[str, Any]]:
        kwargs: dict[str, Any] = {}
        if self._location:
            kwargs["location"] = self._location
        job = self._client.query(sql, **kwargs)
        return [dict(row.items()) for row in job.result()]


def _clamp_rate(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        return 0.0
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, num))


def _row_to_arm_metrics(row: Mapping[str, Any]) -> ArmMetrics:
    sample_size = max(0, int(row.get("sample_size") or 0))
    raw_tags = row.get("top_issue_tags") or []
    tags: list[IssueTagCount] = []
    if isinstance(raw_tags, Sequence) and not isinstance(raw_tags, (str, bytes)):
        for item in raw_tags:
            if not isinstance(item, Mapping):
                continue
            tag_name = str(item.get("tag") or "").strip()
            if not tag_name:
                continue
            count = max(0, int(item.get("tag_count", item.get("count", 0)) or 0))
            rate = _clamp_rate(count / sample_size) if sample_size > 0 else 0.0
            tags.append(IssueTagCount(tag=tag_name, count=count, rate=round(rate, 4)))

    arm = str(row.get("experiment_arm") or "active")
    if arm not in ("active", "canary"):
        arm = "active"

    return ArmMetrics(
        config_version=str(row.get("config_version") or "unknown"),
        experiment_arm=arm,  # type: ignore[arg-type]
        sample_size=sample_size,
        bad_rate=_clamp_rate(row.get("bad_rate")),
        ok_rate=_clamp_rate(row.get("ok_rate")),
        good_rate=_clamp_rate(row.get("good_rate")),
        perk_invalid_rate=_clamp_rate(row.get("perk_invalid_rate")),
        crowd_full_rate=_clamp_rate(row.get("crowd_full_rate")),
        top_issue_tags=tags,
        rank1_acceptance_rate=_clamp_rate(row.get("rank1_acceptance_rate")),
        mid_trip_reroute_rate=_clamp_rate(row.get("mid_trip_reroute_rate")),
        post_hoc_vacancy_hit_rate=_clamp_rate(row.get("post_hoc_vacancy_hit_rate")),
    )


class ScorecardService:
    """Fetches or simulates the 3-layer tuning scorecard without raising 500s."""

    def __init__(
        self,
        settings: Settings,
        *,
        query_client: ScorecardQueryClient | None = None,
        dataset: str | None = None,
        location: str | None = None,
        thresholds: GuardrailThresholds | None = None,
    ) -> None:
        self._settings = settings
        self._query_client = query_client
        self._dataset = dataset or DEFAULT_BQ_DATASET
        self._location = location
        self._thresholds = thresholds or GuardrailThresholds()

    async def get_scorecard(
        self,
        *,
        config_doc: ScoringConfigDocument,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
        dry_run: Literal["good", "bad"] | None = None,
    ) -> CanaryEvaluationResult:
        canary_version = config_doc.canary_version or f"{config_doc.active_version}-canary"

        if dry_run is not None:
            return generate_dry_run_scorecard(
                dry_run,
                active_version=config_doc.active_version,
                canary_version=canary_version,
                lookback_days=lookback_days,
            )

        project_id = (self._settings.project_id or "").strip()
        if self._query_client is None and not project_id:
            return evaluate_canary(
                active_metrics=None,
                canary_metrics=None,
                lookback_days=lookback_days,
                thresholds=self._thresholds,
                data_source="unavailable",
                notes=[
                    "BigQuery scorecard is not configured (PROJECT_ID missing); returning HOLD_INSUFFICIENT_DATA."
                ],
            )

        try:
            sql = scorecard_sql(
                project=project_id or "local-project",
                dataset=self._dataset,
                lookback_days=lookback_days,
            )
            client = (
                self._query_client
                if self._query_client is not None
                else BigQueryScorecardClient(project_id, location=self._location)
            )
            rows = await asyncio.to_thread(client.query_scorecard, sql)
        except Exception as error:  # noqa: BLE001 - safe degradation required
            logger.warning("BigQuery scorecard query unavailable: %s", error)
            return evaluate_canary(
                active_metrics=None,
                canary_metrics=None,
                lookback_days=lookback_days,
                thresholds=self._thresholds,
                data_source="unavailable",
                notes=[
                    f"BigQuery scorecard query unavailable ({type(error).__name__}); returning HOLD_INSUFFICIENT_DATA."
                ],
            )

        active_metrics: ArmMetrics | None = None
        canary_metrics: ArmMetrics | None = None
        for raw_row in rows:
            try:
                parsed = _row_to_arm_metrics(raw_row)
            except Exception as error:  # noqa: BLE001 - ignore malformed rows
                logger.warning("Skipping malformed scorecard row: %s", error)
                continue
            if parsed.experiment_arm == "active":
                if (
                    parsed.config_version == config_doc.active_version
                    or active_metrics is None
                    or parsed.sample_size > active_metrics.sample_size
                ):
                    active_metrics = parsed
            elif parsed.experiment_arm == "canary":
                if (
                    parsed.config_version == canary_version
                    or canary_metrics is None
                    or parsed.sample_size > canary_metrics.sample_size
                ):
                    canary_metrics = parsed

        return evaluate_canary(
            active_metrics=active_metrics,
            canary_metrics=canary_metrics,
            lookback_days=lookback_days,
            thresholds=self._thresholds,
            data_source="bigquery",
        )
