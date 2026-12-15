"""Offline unit tests for Phase 3 J3 deterministic context insights synthesizer."""

from __future__ import annotations

import ast
import hashlib
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from app.context_bq import ReportSourceType, ReportTagHistoryRecord
from app.context_insights import (
    CHRONIC_PAIN_SOURCE,
    CONDITIONAL_TAG_HOLIDAY_FULL_FAST,
    CONDITIONAL_TAG_PEAK_FULL_FAST,
    CONDITIONAL_TAG_RAINY_FULL_FAST,
    CarparkConditionalSummary,
    ConditionBucketStats,
    EmergingCandidateState,
    EmergingStatus,
    OccupancyContextSample,
    derive_conditional_tags,
    emerging_state_to_context_tag,
    evaluate_chronic_pain,
    evaluate_emerging_candidate,
    summarize_occupancy_context_samples,
    synthesize_daily_carpark_insights,
)
from app.context_sources import HKT, ContextSourceStatus
from app.context_tags import (
    ContextTag,
    IssueTagCode,
    TagLayer,
    TagPriority,
    TagSeverity,
)
from app.scoring_records import PainLevel, active_pain

NOW_HKT = datetime(2026, 12, 15, 3, 0, 0, tzinfo=HKT)
RUN_DATE = date(2026, 12, 15)


def _record_key(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _trip_report(
    *,
    carpark_id: str = "tdc_0042",
    event_dt: datetime,
    seed: str,
    rating_tag: str = "OK",
    perk_status_tag: str = "NONE",
    issue_tags: list[str] | None = None,
) -> ReportTagHistoryRecord:
    return ReportTagHistoryRecord(
        snapshot_date=f"{event_dt.astimezone(HKT):%Y-%m-%d}",
        event_ts=event_dt.astimezone(UTC).isoformat(),
        carpark_id=carpark_id,
        source_type=ReportSourceType.TRIP_REPORT,
        record_key=_record_key(seed),
        rating_tag=rating_tag,
        perk_status_tag=perk_status_tag,
        issue_tags=list(issue_tags or []),
        crowd_report_type=None,
        independent_source_count=None,
    )


def _crowd_report(
    *,
    carpark_id: str = "tdc_0042",
    event_dt: datetime,
    seed: str,
    crowd_report_type: str = "SUSPECTED_BLOCKED",
    independent_source_count: int = 1,
) -> ReportTagHistoryRecord:
    return ReportTagHistoryRecord(
        snapshot_date=f"{event_dt.astimezone(HKT):%Y-%m-%d}",
        event_ts=event_dt.astimezone(UTC).isoformat(),
        carpark_id=carpark_id,
        source_type=ReportSourceType.CROWD_REPORT,
        record_key=_record_key(seed),
        rating_tag=None,
        perk_status_tag=None,
        issue_tags=[],
        crowd_report_type=crowd_report_type,
        independent_source_count=independent_source_count,
    )


def _occ_sample(
    *,
    carpark_id: str = "tdc_0042",
    slot_start: datetime,
    vacant_count: int | None,
    vacancy_status: str = "COUNT",
    is_open: bool = True,
    source_status: str = "ok",
    is_holiday: bool | None = False,
    hk_holidays_status: ContextSourceStatus = ContextSourceStatus.OK,
    is_raining: bool | None = False,
    hko_weather_status: ContextSourceStatus = ContextSourceStatus.OK,
    is_peak: bool | None = False,
) -> OccupancyContextSample:
    return OccupancyContextSample(
        carpark_id=carpark_id,
        slot_start=slot_start,
        vacant_count=vacant_count,
        vacancy_status=vacancy_status,
        is_open=is_open,
        source_status=source_status,
        is_holiday=is_holiday,
        hk_holidays_status=hk_holidays_status,
        is_raining=is_raining,
        hko_weather_status=hko_weather_status,
        is_peak=is_peak,
    )


class TestEmergingCandidatePool(unittest.TestCase):
    def test_two_trips_stay_candidate(self) -> None:
        reports = [
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=5),
                seed="trip-1",
                issue_tags=[IssueTagCode.NARROW_ENTRANCE.value],
            ),
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=2),
                seed="trip-2",
                issue_tags=[IssueTagCode.NARROW_ENTRANCE.value],
            ),
        ]
        state = evaluate_emerging_candidate(
            carpark_id="tdc_0042",
            code=IssueTagCode.NARROW_ENTRANCE.value,
            reports=reports,
            now=NOW_HKT,
        )
        self.assertEqual(state.status, EmergingStatus.CANDIDATE)
        self.assertEqual(state.independent_trip_count_30d, 2)
        self.assertIsNone(state.upgraded_at)
        self.assertIsNone(state.expires_at)
        self.assertIsNone(emerging_state_to_context_tag(state, now=NOW_HKT))

    def test_three_independent_trips_promote_to_active(self) -> None:
        reports = [
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=20),
                seed="trip-1",
                issue_tags=[IssueTagCode.NARROW_ENTRANCE.value],
            ),
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=10),
                seed="trip-2",
                issue_tags=[IssueTagCode.NARROW_ENTRANCE.value],
            ),
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=1),
                seed="trip-3",
                issue_tags=[IssueTagCode.NARROW_ENTRANCE.value],
            ),
        ]
        state = evaluate_emerging_candidate(
            carpark_id="tdc_0042",
            code=IssueTagCode.NARROW_ENTRANCE.value,
            reports=reports,
            now=NOW_HKT,
        )
        self.assertEqual(state.status, EmergingStatus.ACTIVE)
        self.assertEqual(state.independent_trip_count_30d, 3)
        self.assertEqual(state.upgraded_at, NOW_HKT)
        self.assertIsNotNone(state.expires_at)

        tag = emerging_state_to_context_tag(state, now=NOW_HKT)
        self.assertIsNotNone(tag)
        assert tag is not None
        self.assertEqual(tag.code, IssueTagCode.NARROW_ENTRANCE.value)
        self.assertEqual(tag.label, "入口偏窄")
        self.assertEqual(tag.layer, TagLayer.STATIC)
        self.assertEqual(tag.priority, TagPriority.P2)
        self.assertEqual(tag.severity, TagSeverity.WARNING)
        self.assertTrue(tag.is_active(NOW_HKT))

    def test_duplicate_record_key_not_double_counted(self) -> None:
        reports = [
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=4),
                seed="same-trip",
                issue_tags=[IssueTagCode.TIGHT_BAYS.value],
            ),
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=4),
                seed="same-trip",
                issue_tags=[IssueTagCode.TIGHT_BAYS.value],
            ),
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=1),
                seed="second-trip",
                issue_tags=[IssueTagCode.TIGHT_BAYS.value],
            ),
        ]
        state = evaluate_emerging_candidate(
            carpark_id="tdc_0042",
            code=IssueTagCode.TIGHT_BAYS.value,
            reports=reports,
            now=NOW_HKT,
        )
        self.assertEqual(state.independent_trip_count_30d, 2)
        self.assertEqual(state.status, EmergingStatus.CANDIDATE)

    def test_reports_older_than_30d_excluded_from_promotion(self) -> None:
        reports = [
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=31),
                seed="old-1",
                issue_tags=[IssueTagCode.EXIT_QUEUE_SLOW.value],
            ),
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=5),
                seed="recent-1",
                issue_tags=[IssueTagCode.EXIT_QUEUE_SLOW.value],
            ),
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=1),
                seed="recent-2",
                issue_tags=[IssueTagCode.EXIT_QUEUE_SLOW.value],
            ),
        ]
        state = evaluate_emerging_candidate(
            carpark_id="tdc_0042",
            code=IssueTagCode.EXIT_QUEUE_SLOW.value,
            reports=reports,
            now=NOW_HKT,
        )
        self.assertEqual(state.independent_trip_count_30d, 2)
        self.assertEqual(state.status, EmergingStatus.CANDIDATE)

    def test_auto_fade_after_60_days_inactivity_and_active_grace_before_60(self) -> None:
        first_upgraded = NOW_HKT - timedelta(days=50)
        last_report = NOW_HKT - timedelta(days=45)
        prev_active = EmergingCandidateState(
            carpark_id="tdc_0042",
            code=IssueTagCode.LOW_HEIGHT_LIMIT.value,
            label="限高較低",
            status=EmergingStatus.ACTIVE,
            independent_trip_count_30d=3,
            last_reported_at=last_report,
            upgraded_at=first_upgraded,
            expires_at=NOW_HKT + timedelta(days=10),
        )

        # At 45 days inactivity (< 60 days): remains ACTIVE and preserves upgraded_at.
        still_active = evaluate_emerging_candidate(
            carpark_id="tdc_0042",
            code=IssueTagCode.LOW_HEIGHT_LIMIT.value,
            reports=[],
            now=NOW_HKT,
            previous_state=prev_active,
        )
        self.assertEqual(still_active.status, EmergingStatus.ACTIVE)
        self.assertEqual(still_active.upgraded_at, first_upgraded)
        self.assertEqual(still_active.expires_at, last_report + timedelta(days=60))
        self.assertIsNotNone(emerging_state_to_context_tag(still_active, now=NOW_HKT))

        # At 61 days inactivity (> 60 days): fades automatically and hot tag disappears.
        later_now = last_report + timedelta(days=61)
        faded = evaluate_emerging_candidate(
            carpark_id="tdc_0042",
            code=IssueTagCode.LOW_HEIGHT_LIMIT.value,
            reports=[],
            now=later_now,
            previous_state=still_active,
        )
        self.assertEqual(faded.status, EmergingStatus.FADED)
        self.assertIsNone(faded.expires_at)
        self.assertIsNone(emerging_state_to_context_tag(faded, now=later_now))

    def test_semi_open_custom_code_with_cjk_label(self) -> None:
        reports = [
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=i + 1),
                seed=f"custom-{i}",
                issue_tags=["EV_QUEUE_LONG"],
            )
            for i in range(3)
        ]
        state = evaluate_emerging_candidate(
            carpark_id="tdc_0042",
            code="EV_QUEUE_LONG",
            label="充電常排隊",
            reports=reports,
            now=NOW_HKT,
        )
        self.assertEqual(state.status, EmergingStatus.ACTIVE)
        tag = emerging_state_to_context_tag(state, now=NOW_HKT)
        self.assertIsNotNone(tag)
        assert tag is not None
        self.assertEqual(tag.code, "EV_QUEUE_LONG")
        self.assertEqual(tag.label, "充電常排隊")
        self.assertEqual(tag.severity, TagSeverity.INFO)


class TestChronicPainEvaluation(unittest.TestCase):
    def test_multiday_crowd_reports_promote_to_chronic(self) -> None:
        reports = [
            _crowd_report(event_dt=NOW_HKT - timedelta(days=12), seed="c-1"),
            _crowd_report(event_dt=NOW_HKT - timedelta(days=6), seed="c-2"),
            _crowd_report(event_dt=NOW_HKT - timedelta(days=1), seed="c-3"),
        ]
        result = evaluate_chronic_pain(
            carpark_id="tdc_0042",
            reports=reports,
            now=NOW_HKT,
        )
        self.assertTrue(result.is_chronic)
        self.assertEqual(result.level, PainLevel.CHRONIC)
        self.assertEqual(result.reports_7d, 2)
        self.assertEqual(result.reports_14d, 3)
        self.assertEqual(result.reports_30d, 3)
        self.assertEqual(result.distinct_days_14d, 3)
        self.assertEqual(result.source, CHRONIC_PAIN_SOURCE)
        self.assertIsNotNone(result.pain_record)
        assert result.pain_record is not None
        self.assertEqual(result.pain_record.level, PainLevel.CHRONIC)
        self.assertIsNotNone(
            active_pain({"pain_record": result.pain_record.model_dump(mode="python")}, NOW_HKT)
        )
        self.assertIsNotNone(result.context_tag)
        assert result.context_tag is not None
        self.assertEqual(result.context_tag.code, IssueTagCode.SUSPECTED_OCCUPIED.value)
        self.assertEqual(result.context_tag.layer, TagLayer.STATIC)
        self.assertEqual(result.context_tag.priority, TagPriority.P1)

    def test_30d_multiday_bad_trips_promote_to_chronic(self) -> None:
        reports = [
            _trip_report(event_dt=NOW_HKT - timedelta(days=25), seed="b-1", rating_tag="BAD"),
            _trip_report(event_dt=NOW_HKT - timedelta(days=25, hours=2), seed="b-2", rating_tag="BAD"),
            _trip_report(event_dt=NOW_HKT - timedelta(days=20), seed="b-3", rating_tag="BAD"),
            _trip_report(event_dt=NOW_HKT - timedelta(days=18), seed="b-4", rating_tag="BAD"),
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=18, hours=1),
                seed="b-5",
                rating_tag="OK",
                issue_tags=[IssueTagCode.SUSPECTED_OCCUPIED.value],
            ),
        ]
        result = evaluate_chronic_pain(
            carpark_id="tdc_0042",
            reports=reports,
            now=NOW_HKT,
        )
        self.assertTrue(result.is_chronic)
        self.assertEqual(result.reports_30d, 5)
        self.assertEqual(result.distinct_days_30d, 3)
        self.assertEqual(result.level, PainLevel.CHRONIC)

    def test_single_day_burst_does_not_promote_to_chronic(self) -> None:
        same_day_base = NOW_HKT - timedelta(days=2)
        reports = [
            _crowd_report(
                event_dt=same_day_base + timedelta(minutes=i * 15),
                seed=f"burst-{i}",
            )
            for i in range(6)
        ]
        result = evaluate_chronic_pain(
            carpark_id="tdc_0042",
            reports=reports,
            now=NOW_HKT,
        )
        self.assertFalse(result.is_chronic)
        self.assertEqual(result.level, PainLevel.GENERAL)
        self.assertEqual(result.reports_14d, 6)
        self.assertEqual(result.distinct_days_14d, 1)
        self.assertIsNotNone(result.pain_record)
        assert result.pain_record is not None
        self.assertEqual(result.pain_record.level, PainLevel.GENERAL)
        self.assertIsNone(result.context_tag)

    def test_duplicate_keys_and_good_reports_ignored(self) -> None:
        reports = [
            _crowd_report(event_dt=NOW_HKT - timedelta(days=1), seed="dup-c"),
            _crowd_report(event_dt=NOW_HKT - timedelta(days=2), seed="dup-c"),
            _trip_report(
                event_dt=NOW_HKT - timedelta(days=3),
                seed="good-1",
                rating_tag="GOOD",
                issue_tags=[IssueTagCode.NARROW_ENTRANCE.value],
            ),
        ]
        result = evaluate_chronic_pain(
            carpark_id="tdc_0042",
            reports=reports,
            now=NOW_HKT,
        )
        self.assertFalse(result.is_chronic)
        self.assertEqual(result.reports_30d, 1)
        self.assertEqual(result.level, PainLevel.GENERAL)

    def test_no_pain_reports_returns_none_level(self) -> None:
        result = evaluate_chronic_pain(carpark_id="tdc_0042", reports=[], now=NOW_HKT)
        self.assertFalse(result.is_chronic)
        self.assertIsNone(result.level)
        self.assertIsNone(result.pain_record)
        self.assertIsNone(result.context_tag)
        self.assertIsNone(result.expires_at)


class TestConditionalTagDerivation(unittest.TestCase):
    def test_holiday_and_rainy_and_peak_conditional_tags_emitted(self) -> None:
        samples: list[OccupancyContextSample] = []
        base_dt = NOW_HKT - timedelta(days=10)

        # 12 holiday samples: 9 low vacancy (75%), dry, off-peak
        for i in range(12):
            samples.append(
                _occ_sample(
                    slot_start=base_dt + timedelta(hours=i),
                    vacant_count=1 if i < 9 else 12,
                    is_holiday=True,
                    is_raining=False,
                    is_peak=False,
                )
            )

        # 12 rainy samples: 8 low vacancy (66.7%), weekday, off-peak
        for i in range(12):
            samples.append(
                _occ_sample(
                    slot_start=base_dt + timedelta(days=1, hours=i),
                    vacant_count=2 if i < 8 else 15,
                    is_holiday=False,
                    is_raining=True,
                    is_peak=False,
                )
            )

        # 12 peak samples: 9 low vacancy (75%), weekday, dry
        for i in range(12):
            samples.append(
                _occ_sample(
                    slot_start=base_dt + timedelta(days=2, hours=i),
                    vacant_count=0 if i < 9 else 10,
                    is_holiday=False,
                    is_raining=False,
                    is_peak=True,
                )
            )

        # 16 dry/weekday/off-peak baseline samples: 2 low vacancy (12.5%)
        for i in range(16):
            samples.append(
                _occ_sample(
                    slot_start=base_dt + timedelta(days=3, hours=i),
                    vacant_count=2 if i < 2 else 20,
                    is_holiday=False,
                    is_raining=False,
                    is_peak=False,
                )
            )

        tags = derive_conditional_tags(carpark_id="tdc_0042", now=NOW_HKT, samples=samples)
        by_code = {tag.code: tag for tag in tags}

        self.assertIn(CONDITIONAL_TAG_HOLIDAY_FULL_FAST, by_code)
        self.assertEqual(by_code[CONDITIONAL_TAG_HOLIDAY_FULL_FAST].active_when, ["HOLIDAY"])
        self.assertEqual(by_code[CONDITIONAL_TAG_HOLIDAY_FULL_FAST].layer, TagLayer.CONDITIONAL)
        self.assertEqual(by_code[CONDITIONAL_TAG_HOLIDAY_FULL_FAST].priority, TagPriority.P1)

        self.assertIn(CONDITIONAL_TAG_RAINY_FULL_FAST, by_code)
        self.assertEqual(by_code[CONDITIONAL_TAG_RAINY_FULL_FAST].active_when, ["RAINING"])
        self.assertEqual(by_code[CONDITIONAL_TAG_RAINY_FULL_FAST].layer, TagLayer.CONDITIONAL)
        self.assertEqual(by_code[CONDITIONAL_TAG_RAINY_FULL_FAST].priority, TagPriority.P1)

        self.assertIn(CONDITIONAL_TAG_PEAK_FULL_FAST, by_code)
        self.assertEqual(by_code[CONDITIONAL_TAG_PEAK_FULL_FAST].active_when, ["PEAK"])

    def test_insufficient_samples_safely_skipped(self) -> None:
        summary = CarparkConditionalSummary(
            carpark_id="tdc_0042",
            holiday=ConditionBucketStats(sample_count=5, low_vacancy_count=5),
            weekday=ConditionBucketStats(sample_count=30, low_vacancy_count=3),
            raining=ConditionBucketStats(sample_count=15, low_vacancy_count=12),
            dry=ConditionBucketStats(sample_count=10, low_vacancy_count=1),
        )
        tags = derive_conditional_tags(carpark_id="tdc_0042", now=NOW_HKT, summary=summary)
        self.assertEqual(tags, [])

    def test_small_delta_between_condition_and_baseline_skipped(self) -> None:
        summary = CarparkConditionalSummary(
            carpark_id="tdc_0042",
            holiday=ConditionBucketStats(sample_count=20, low_vacancy_count=12),  # 0.60
            weekday=ConditionBucketStats(sample_count=40, low_vacancy_count=20),  # 0.50 (delta 0.10 < 0.15)
        )
        tags = derive_conditional_tags(carpark_id="tdc_0042", now=NOW_HKT, summary=summary)
        self.assertEqual(tags, [])

    def test_none_and_non_ok_context_and_unknown_vacancy_never_fabricated(self) -> None:
        samples: list[OccupancyContextSample] = []
        base_dt = NOW_HKT - timedelta(days=5)

        # 20 samples where holiday/rain flags are None or Method B status is STALE/UNAVAILABLE
        for i in range(20):
            samples.append(
                _occ_sample(
                    slot_start=base_dt + timedelta(hours=i),
                    vacant_count=0,
                    is_holiday=None,
                    hk_holidays_status=ContextSourceStatus.STALE,
                    is_raining=None,
                    hko_weather_status=ContextSourceStatus.UNAVAILABLE,
                )
            )

        # 20 holiday/rain samples that have NO_COUNT / vacant_count=None (must NOT be treated as 0)
        for i in range(20):
            samples.append(
                _occ_sample(
                    slot_start=base_dt + timedelta(days=1, hours=i),
                    vacant_count=None,
                    vacancy_status="NO_COUNT",
                    is_holiday=True,
                    is_raining=True,
                )
            )

        # 30 closed / degraded samples
        for i in range(30):
            samples.append(
                _occ_sample(
                    slot_start=base_dt + timedelta(days=2, hours=i),
                    vacant_count=0,
                    is_open=False if i % 2 == 0 else True,
                    source_status="degraded" if i % 2 == 1 else "ok",
                    is_holiday=False,
                    is_raining=False,
                )
            )

        summary = summarize_occupancy_context_samples("tdc_0042", samples)
        assert summary.holiday is not None and summary.weekday is not None
        assert summary.raining is not None and summary.dry is not None
        self.assertEqual(summary.holiday.sample_count, 0)
        self.assertEqual(summary.weekday.sample_count, 0)
        self.assertEqual(summary.raining.sample_count, 0)
        self.assertEqual(summary.dry.sample_count, 0)
        self.assertEqual(summary.unknown_holiday_samples, 20)
        self.assertEqual(summary.unknown_weather_samples, 20)

        tags = derive_conditional_tags(carpark_id="tdc_0042", now=NOW_HKT, summary=summary)
        self.assertEqual(tags, [])

    def test_condition_bucket_validation_guards(self) -> None:
        with self.assertRaises(ValidationError):
            ConditionBucketStats(sample_count=5)
        with self.assertRaises(ValidationError):
            ConditionBucketStats(sample_count=5, low_vacancy_count=6)
        with self.assertRaises(ValidationError):
            ConditionBucketStats(sample_count=0, low_vacancy_count=1)


class TestDailySynthesisAndNeedsSummary(unittest.TestCase):
    def test_needs_summary_true_only_when_new_report_arrived_today(self) -> None:
        today_trip_dt = datetime(2026, 12, 15, 0, 45, 0, tzinfo=HKT)
        today_crowd_dt = datetime(2026, 12, 15, 2, 10, 0, tzinfo=HKT)
        yesterday_dt = datetime(2026, 12, 14, 22, 0, 0, tzinfo=HKT)

        reports = [
            # Carpark A: new TRIP_REPORT today + 2 prior reports -> emerging promoted to ACTIVE
            _trip_report(
                carpark_id="cp_trip_today",
                event_dt=NOW_HKT - timedelta(days=5),
                seed="a-1",
                issue_tags=[IssueTagCode.NARROW_ENTRANCE.value],
            ),
            _trip_report(
                carpark_id="cp_trip_today",
                event_dt=NOW_HKT - timedelta(days=2),
                seed="a-2",
                issue_tags=[IssueTagCode.NARROW_ENTRANCE.value],
            ),
            _trip_report(
                carpark_id="cp_trip_today",
                event_dt=today_trip_dt,
                seed="a-3",
                issue_tags=[IssueTagCode.NARROW_ENTRANCE.value],
            ),
            # Carpark B: new CROWD_REPORT today
            _crowd_report(
                carpark_id="cp_crowd_today",
                event_dt=today_crowd_dt,
                seed="b-1",
            ),
            # Carpark C: historical reports only (none on RUN_DATE)
            _crowd_report(
                carpark_id="cp_no_new_report",
                event_dt=yesterday_dt,
                seed="c-1",
            ),
            _crowd_report(
                carpark_id="cp_no_new_report",
                event_dt=NOW_HKT - timedelta(days=4),
                seed="c-2",
            ),
            _crowd_report(
                carpark_id="cp_no_new_report",
                event_dt=NOW_HKT - timedelta(days=8),
                seed="c-3",
            ),
        ]

        # Carpark D: only occupancy samples today (no reports at all)
        occ_samples = [
            _occ_sample(
                carpark_id="cp_occ_only",
                slot_start=NOW_HKT - timedelta(hours=1),
                vacant_count=5,
            )
        ]

        static_ev_tag = ContextTag(
            code="EV_CHARGER_AVAILABLE",
            label="設有充電位",
            layer=TagLayer.STATIC,
            priority=TagPriority.P3,
            severity=TagSeverity.POSITIVE,
            detail="環保署資料顯示場內設有公共電動車充電設施。",
            observed_at=NOW_HKT - timedelta(days=1),
            expires_at=NOW_HKT + timedelta(days=30),
        )

        # Also check SUSPECTED_OCCUPIED deduplication: CHRONIC (P1) supersedes ACTIVE emerging (P2)
        chronic_and_emerging_reports = [
            _trip_report(
                carpark_id="cp_no_new_report",
                event_dt=NOW_HKT - timedelta(days=10 + i),
                seed=f"occ-{i}",
                issue_tags=[IssueTagCode.SUSPECTED_OCCUPIED.value],
            )
            for i in range(3)
        ]

        cond_summaries = {
            "cp_trip_today": CarparkConditionalSummary(
                carpark_id="cp_trip_today",
                holiday=ConditionBucketStats(sample_count=15, low_vacancy_count=12),
                weekday=ConditionBucketStats(sample_count=30, low_vacancy_count=3),
            )
        }

        bundles = synthesize_daily_carpark_insights(
            run_date=RUN_DATE,
            now=NOW_HKT,
            report_records=[*reports, *chronic_and_emerging_reports],
            occupancy_samples=occ_samples,
            conditional_summaries=cond_summaries,
            base_static_tags={"cp_trip_today": [static_ev_tag]},
            carpark_ids=["cp_trip_today", "cp_crowd_today", "cp_no_new_report", "cp_occ_only"],
        )

        self.assertTrue(bundles["cp_trip_today"].needs_summary)
        self.assertEqual(bundles["cp_trip_today"].stats.trip_reports_today, 1)
        self.assertEqual(bundles["cp_trip_today"].stats.active_emerging_count, 1)
        self.assertEqual(
            [t.code for t in bundles["cp_trip_today"].conditional_tags],
            [CONDITIONAL_TAG_HOLIDAY_FULL_FAST],
        )
        self.assertEqual(
            [t.code for t in bundles["cp_trip_today"].context_tags],
            [
                CONDITIONAL_TAG_HOLIDAY_FULL_FAST,  # P1
                IssueTagCode.NARROW_ENTRANCE.value,  # P2
                "EV_CHARGER_AVAILABLE",  # P3
            ],
        )
        # Ensure JSON serialization works cleanly
        serialized = bundles["cp_trip_today"].model_dump(mode="json")
        self.assertTrue(serialized["needs_summary"])

        self.assertTrue(bundles["cp_crowd_today"].needs_summary)
        self.assertEqual(bundles["cp_crowd_today"].stats.crowd_reports_today, 1)

        # Historical-only carpark still gets CHRONIC computed deterministically, but skips Gemini summary
        self.assertFalse(bundles["cp_no_new_report"].needs_summary)
        self.assertTrue(bundles["cp_no_new_report"].chronic_pain.is_chronic)
        occ_tags = [
            t
            for t in bundles["cp_no_new_report"].static_tags
            if t.code == IssueTagCode.SUSPECTED_OCCUPIED.value
        ]
        self.assertEqual(len(occ_tags), 1)
        self.assertEqual(occ_tags[0].priority, TagPriority.P1)

        self.assertFalse(bundles["cp_occ_only"].needs_summary)
        self.assertEqual(bundles["cp_occ_only"].stats.total_reports_30d, 0)

    def test_no_llm_or_network_imports_in_context_insights(self) -> None:
        src_path = Path(__file__).resolve().parents[1] / "app" / "context_insights.py"
        tree = ast.parse(src_path.read_text(encoding="utf-8"))
        imported_modules: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_modules.append(node.module)

        forbidden_tokens = (
            "gemini",
            "genai",
            "vertexai",
            "google.cloud",
            "urllib",
            "requests",
            "httpx",
            "firestore",
            "bigquery",
        )
        for mod in imported_modules:
            lowered = mod.lower()
            for token in forbidden_tokens:
                self.assertNotIn(token, lowered, f"Forbidden import detected: {mod}")
