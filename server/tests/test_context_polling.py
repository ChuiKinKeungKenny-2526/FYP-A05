"""Offline unit tests for Phase 1b 2-state adaptive polling and context_history writer."""

from __future__ import annotations

import json
import unittest
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError

from app import history as h
from app.context_polling import (
    CONTEXT_HISTORY_WRITE_ATTEMPTS,
    DEFAULT_BOOST_COOLDOWN_SECONDS,
    SOURCE_EPD_EV_CHARGERS,
    SOURCE_HK_HOLIDAYS,
    SOURCE_HKO_WEATHER,
    SOURCE_TD_SPECIAL_TRAFFIC,
    TRIGGER_ACTIVE_QUERIES,
    TRIGGER_NEW_TRAFFIC_INCIDENT,
    TRIGGER_WEATHER_WARNING,
    ContextHistoryRecord,
    PollingConfig,
    PollingMode,
    PollingState,
    build_context_history_record,
    context_history_object_name,
    due_sources,
    evaluate_polling_mode,
    mark_sources_checked,
    write_context_history_slot,
)
from app.context_sources import (
    HKT,
    ContextSourceEnvelope,
    ContextSourceStatus,
    HkHolidaysPayload,
    HkoWeatherPayload,
    TdSpecialTrafficPayload,
    TdTrafficIncident,
    unavailable_envelope,
)
from app.ingest.td_carpark import PreconditionFailed

BASE_HKT = datetime(2026, 12, 15, 10, 0, 0, tzinfo=HKT)


def _ok_holidays(now: datetime, *, dates: list[str] | None = None) -> ContextSourceEnvelope[HkHolidaysPayload]:
    return ContextSourceEnvelope(
        source_id=SOURCE_HK_HOLIDAYS,
        status=ContextSourceStatus.OK,
        observed_at=now - timedelta(hours=1),
        expires_at=now + timedelta(hours=23),
        payload=HkHolidaysPayload(dates=dates if dates is not None else ["2026-12-25"]),
    )


def _ok_weather(
    now: datetime,
    *,
    is_raining: bool = False,
    active_warnings: list[str] | None = None,
    max_rainfall_mm: float | None = 0.0,
) -> ContextSourceEnvelope[HkoWeatherPayload]:
    return ContextSourceEnvelope(
        source_id=SOURCE_HKO_WEATHER,
        status=ContextSourceStatus.OK,
        observed_at=now - timedelta(minutes=2),
        expires_at=now + timedelta(minutes=13),
        payload=HkoWeatherPayload(
            is_raining=is_raining,
            active_warnings=active_warnings if active_warnings is not None else [],
            max_rainfall_mm=max_rainfall_mm,
        ),
    )


def _ok_traffic(
    now: datetime,
    *,
    incident_ids: list[str] | None = None,
) -> ContextSourceEnvelope[TdSpecialTrafficPayload]:
    ids = incident_ids if incident_ids is not None else []
    incidents = [
        TdTrafficIncident(
            msg_id=msg_id,
            headline=f"Incident {msg_id}",
            text=f"Details {msg_id}",
            reference_date=now - timedelta(minutes=3),
            status="ACTIVE",
        )
        for msg_id in ids
    ]
    return ContextSourceEnvelope(
        source_id=SOURCE_TD_SPECIAL_TRAFFIC,
        status=ContextSourceStatus.OK,
        observed_at=now - timedelta(minutes=1),
        expires_at=now + timedelta(minutes=14),
        payload=TdSpecialTrafficPayload(incidents=incidents, incident_count=len(incidents)),
    )


class FakeBucketWriter:
    """In-memory object store implementing ifGenerationMatch=0 semantics without GCS."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.calls: list[tuple[str, int]] = []

    def write(self, name: str, data: bytes, if_generation_match: int) -> int:
        self.calls.append((name, if_generation_match))
        if if_generation_match == 0 and name in self.objects:
            raise PreconditionFailed(name)
        self.objects[name] = data
        return 1


class AdaptivePollingStateMachineTests(unittest.TestCase):
    def test_three_boost_triggers_independently_escalate_normal_to_boost(self) -> None:
        # 1. HKO active weather warning
        state = PollingState()
        s1, reasons1 = evaluate_polling_mode(
            state,
            now=BASE_HKT,
            active_warnings=["WRAINY"],
            current_incident_ids=[],
            recent_query_count_5m=0,
        )
        self.assertEqual(s1.mode, PollingMode.BOOST)
        self.assertEqual(s1.last_boost_trigger_at, BASE_HKT)
        self.assertEqual(reasons1, [TRIGGER_WEATHER_WARNING])
        self.assertEqual(state.mode, PollingMode.NORMAL)  # input state is never mutated

        # 2. New TD special traffic incident
        s2, reasons2 = evaluate_polling_mode(
            PollingState(last_incident_ids=["100"]),
            now=BASE_HKT,
            active_warnings=[],
            current_incident_ids=["100", "200"],
            recent_query_count_5m=0,
        )
        self.assertEqual(s2.mode, PollingMode.BOOST)
        self.assertEqual(s2.last_boost_trigger_at, BASE_HKT)
        self.assertEqual(s2.last_incident_ids, ["100", "200"])
        self.assertEqual(reasons2, [TRIGGER_NEW_TRAFFIC_INCIDENT])

        # Same incident IDs on next poll do NOT trigger a new incident boost
        s2_repeat, reasons2_repeat = evaluate_polling_mode(
            PollingState(mode=PollingMode.NORMAL, last_incident_ids=["100", "200"]),
            now=BASE_HKT + timedelta(minutes=5),
            active_warnings=[],
            current_incident_ids=["200", "100"],
            recent_query_count_5m=0,
        )
        self.assertEqual(s2_repeat.mode, PollingMode.NORMAL)
        self.assertEqual(reasons2_repeat, [])

        # Unknown traffic source (None) preserves baseline without false re-trigger on recovery
        s2_unknown, reasons2_unknown = evaluate_polling_mode(
            s2_repeat,
            now=BASE_HKT + timedelta(minutes=10),
            active_warnings=[],
            current_incident_ids=None,
            recent_query_count_5m=0,
        )
        self.assertEqual(s2_unknown.last_incident_ids, ["100", "200"])
        self.assertEqual(reasons2_unknown, [])

        # 3. Active 5m query count threshold (4 stays NORMAL, 5 triggers BOOST)
        s3_below, reasons3_below = evaluate_polling_mode(
            PollingState(),
            now=BASE_HKT,
            active_warnings=[],
            current_incident_ids=[],
            recent_query_count_5m=4,
        )
        self.assertEqual(s3_below.mode, PollingMode.NORMAL)
        self.assertEqual(reasons3_below, [])

        s3_hit, reasons3_hit = evaluate_polling_mode(
            s3_below,
            now=BASE_HKT + timedelta(seconds=30),
            active_warnings=[],
            current_incident_ids=[],
            recent_query_count_5m=5,
        )
        self.assertEqual(s3_hit.mode, PollingMode.BOOST)
        self.assertEqual(s3_hit.last_boost_trigger_at, BASE_HKT + timedelta(seconds=30))
        self.assertEqual(reasons3_hit, [TRIGGER_ACTIVE_QUERIES])

    def test_boost_hysteresis_cooldown_19m59s_holds_and_20m_recovers(self) -> None:
        boosted, reasons = evaluate_polling_mode(
            PollingState(),
            now=BASE_HKT,
            active_warnings=["WTCSGNL"],
            current_incident_ids=["901"],
            recent_query_count_5m=7,
        )
        self.assertEqual(
            reasons,
            [TRIGGER_WEATHER_WARNING, TRIGGER_NEW_TRAFFIC_INCIDENT, TRIGGER_ACTIVE_QUERIES],
        )
        self.assertEqual(boosted.mode, PollingMode.BOOST)
        self.assertEqual(boosted.last_boost_trigger_at, BASE_HKT)

        # Conditions clear at +19m59s (1199s < 1200s): MUST stay BOOST
        almost = BASE_HKT + timedelta(seconds=DEFAULT_BOOST_COOLDOWN_SECONDS - 1)
        still_boost, r_almost = evaluate_polling_mode(
            boosted,
            now=almost,
            active_warnings=[],
            current_incident_ids=["901"],
            recent_query_count_5m=1,
        )
        self.assertEqual(still_boost.mode, PollingMode.BOOST)
        self.assertEqual(still_boost.last_boost_trigger_at, BASE_HKT)
        self.assertEqual(r_almost, [])

        # Exact 20m00s (1200s) with all conditions cleared: MUST drop to NORMAL
        recovered_at = BASE_HKT + timedelta(seconds=DEFAULT_BOOST_COOLDOWN_SECONDS)
        normal_state, r_recovered = evaluate_polling_mode(
            still_boost,
            now=recovered_at,
            active_warnings=[],
            current_incident_ids=[],
            recent_query_count_5m=0,
        )
        self.assertEqual(normal_state.mode, PollingMode.NORMAL)
        self.assertEqual(r_recovered, [])

        # Re-triggering mid-cooldown resets the 20-minute window
        retrigger_at = BASE_HKT + timedelta(minutes=10)
        reboosted, _ = evaluate_polling_mode(
            still_boost,
            now=retrigger_at,
            active_warnings=[],
            current_incident_ids=["901"],
            recent_query_count_5m=5,
        )
        self.assertEqual(reboosted.last_boost_trigger_at, retrigger_at)
        before_new_cooldown, _ = evaluate_polling_mode(
            reboosted,
            now=BASE_HKT + timedelta(minutes=25),  # 25m after first, only 15m after re-trigger
            active_warnings=[],
            current_incident_ids=["901"],
            recent_query_count_5m=0,
        )
        self.assertEqual(before_new_cooldown.mode, PollingMode.BOOST)

        # Custom PollingConfig overrides threshold and cooldown without hardcoding
        custom_cfg = PollingConfig(active_query_boost_threshold=2, boost_cooldown_seconds=60)
        c_boost, _ = evaluate_polling_mode(
            PollingState(),
            now=BASE_HKT,
            recent_query_count_5m=2,
            config=custom_cfg,
        )
        self.assertEqual(c_boost.mode, PollingMode.BOOST)
        c_hold, _ = evaluate_polling_mode(
            c_boost,
            now=BASE_HKT + timedelta(seconds=59),
            recent_query_count_5m=0,
            config=custom_cfg,
        )
        self.assertEqual(c_hold.mode, PollingMode.BOOST)
        c_drop, _ = evaluate_polling_mode(
            c_hold,
            now=BASE_HKT + timedelta(seconds=60),
            recent_query_count_5m=0,
            config=custom_cfg,
        )
        self.assertEqual(c_drop.mode, PollingMode.NORMAL)

    def test_due_sources_in_normal_and_boost_and_state_validation(self) -> None:
        all_sources = [
            SOURCE_HKO_WEATHER,
            SOURCE_TD_SPECIAL_TRAFFIC,
            SOURCE_HK_HOLIDAYS,
            SOURCE_EPD_EV_CHARGERS,
        ]
        # Never checked -> all sources are immediately due
        initial = PollingState()
        self.assertEqual(due_sources(initial, now=BASE_HKT, source_ids=all_sources), all_sources)

        checked = mark_sources_checked(initial, checked_at=BASE_HKT, source_ids=all_sources)
        self.assertEqual(due_sources(checked, now=BASE_HKT, source_ids=all_sources), [])

        # NORMAL intervals: td_special_traffic=600s, hko_weather=900s
        self.assertEqual(
            due_sources(checked, now=BASE_HKT + timedelta(seconds=599), source_ids=all_sources),
            [],
        )
        self.assertEqual(
            due_sources(checked, now=BASE_HKT + timedelta(seconds=600), source_ids=all_sources),
            [SOURCE_TD_SPECIAL_TRAFFIC],
        )
        self.assertEqual(
            due_sources(checked, now=BASE_HKT + timedelta(seconds=899), source_ids=all_sources),
            [SOURCE_TD_SPECIAL_TRAFFIC],
        )
        self.assertEqual(
            due_sources(checked, now=BASE_HKT + timedelta(seconds=900), source_ids=all_sources),
            [SOURCE_HKO_WEATHER, SOURCE_TD_SPECIAL_TRAFFIC],
        )

        # BOOST intervals: td_special_traffic=150s, hko_weather=240s
        boosted = checked.model_copy(update={"mode": PollingMode.BOOST, "last_boost_trigger_at": BASE_HKT})
        self.assertEqual(
            due_sources(boosted, now=BASE_HKT + timedelta(seconds=149), source_ids=all_sources),
            [],
        )
        self.assertEqual(
            due_sources(boosted, now=BASE_HKT + timedelta(seconds=150), source_ids=all_sources),
            [SOURCE_TD_SPECIAL_TRAFFIC],
        )
        self.assertEqual(
            due_sources(boosted, now=BASE_HKT + timedelta(seconds=239), source_ids=all_sources),
            [SOURCE_TD_SPECIAL_TRAFFIC],
        )
        self.assertEqual(
            due_sources(boosted, now=BASE_HKT + timedelta(seconds=240), source_ids=all_sources),
            [SOURCE_HKO_WEATHER, SOURCE_TD_SPECIAL_TRAFFIC],
        )

        # Static/low-frequency intervals unchanged until 1 day / 7 days
        self.assertEqual(
            due_sources(boosted, now=BASE_HKT + timedelta(seconds=86399), source_ids=[SOURCE_HK_HOLIDAYS, SOURCE_EPD_EV_CHARGERS]),
            [],
        )
        self.assertEqual(
            due_sources(boosted, now=BASE_HKT + timedelta(seconds=86400), source_ids=[SOURCE_HK_HOLIDAYS, SOURCE_EPD_EV_CHARGERS]),
            [SOURCE_HK_HOLIDAYS],
        )
        self.assertEqual(
            due_sources(boosted, now=BASE_HKT + timedelta(seconds=604800), source_ids=[SOURCE_EPD_EV_CHARGERS]),
            [SOURCE_EPD_EV_CHARGERS],
        )

        # PollingState strict validation: extra="forbid" & timezone-aware datetimes
        with self.assertRaises(ValidationError):
            PollingState(unexpected_field=123)  # type: ignore[call-arg]
        with self.assertRaises(ValidationError):
            PollingState(last_boost_trigger_at=datetime(2026, 12, 15, 10, 0))
        with self.assertRaises(ValidationError):
            PollingState(last_checked_at={SOURCE_HKO_WEATHER: datetime(2026, 12, 15, 10, 0)})


class ContextHistoryWriterTests(unittest.TestCase):
    def test_context_history_path_aligns_with_history_slot_for(self) -> None:
        cases = [
            # (timestamp, expected_interval, expected_path)
            (datetime(2026, 12, 15, 8, 7, tzinfo=HKT), 15, "history/context/dt=20261215/hour=08/slot=0800.ndjson"),
            (datetime(2026, 12, 15, 18, 49, tzinfo=HKT), 15, "history/context/dt=20261215/hour=18/slot=1845.ndjson"),
            (datetime(2026, 12, 15, 12, 22, tzinfo=HKT), 15, "history/context/dt=20261215/hour=12/slot=1215.ndjson"),
            (datetime(2026, 12, 15, 3, 45, tzinfo=HKT), 60, "history/context/dt=20261215/hour=03/slot=0300.ndjson"),
            # 2026-12-14 16:00 UTC == 2026-12-15 00:00 HKT
            (datetime(2026, 12, 14, 16, 0, tzinfo=UTC), 60, "history/context/dt=20261215/hour=00/slot=0000.ndjson"),
        ]
        for ts, expected_interval, expected_path in cases:
            expected_slot = h.slot_for(ts)
            self.assertEqual(expected_slot.interval_minutes, expected_interval)
            self.assertEqual(context_history_object_name(expected_slot), expected_path)

            writer = FakeBucketWriter()
            res = write_context_history_slot(
                now=ts,
                polling_mode=PollingMode.NORMAL,
                hk_holidays=_ok_holidays(ts),
                hko_weather=_ok_weather(ts),
                td_special_traffic=_ok_traffic(ts),
                write_object=writer.write,
            )
            self.assertEqual(res.outcome, "written")
            self.assertEqual(res.object_name, expected_path)
            self.assertEqual(res.slot, expected_slot)
            self.assertEqual(res.record.snapshot_date, f"{expected_slot.start:%Y-%m-%d}")
            self.assertEqual(res.record.slot_start, expected_slot.start.isoformat())
            self.assertEqual(res.record.slot_interval_minutes, expected_slot.interval_minutes)

    def test_method_b_unknown_never_becomes_false_or_zero(self) -> None:
        # Expired weather & unavailable traffic, plus explicit STALE holiday envelope
        expired_weather_obs = BASE_HKT - timedelta(minutes=30)
        expired_weather = ContextSourceEnvelope(
            source_id=SOURCE_HKO_WEATHER,
            status=ContextSourceStatus.OK,
            observed_at=expired_weather_obs,
            expires_at=BASE_HKT,  # now >= expires_at -> resolved to STALE
            payload=HkoWeatherPayload(
                is_raining=False,
                active_warnings=["WRAINY"],
                max_rainfall_mm=0.0,
            ),
        )
        stale_holidays = ContextSourceEnvelope(
            source_id=SOURCE_HK_HOLIDAYS,
            status=ContextSourceStatus.STALE,
            observed_at=BASE_HKT - timedelta(days=2),
            expires_at=BASE_HKT - timedelta(days=1),
            payload=HkHolidaysPayload(dates=["2026-12-15"]),
        )
        unavail_traffic = unavailable_envelope(SOURCE_TD_SPECIAL_TRAFFIC)

        rec = build_context_history_record(
            now=BASE_HKT,
            polling_mode=PollingMode.BOOST,
            hk_holidays=stale_holidays,
            hko_weather=expired_weather,
            td_special_traffic=unavail_traffic,
        )
        self.assertEqual(rec.hk_holidays_status, ContextSourceStatus.STALE)
        self.assertIsNone(rec.is_holiday)

        self.assertEqual(rec.hko_weather_status, ContextSourceStatus.STALE)
        self.assertIsNone(rec.is_raining)
        self.assertIsNone(rec.max_rainfall_mm)
        self.assertEqual(rec.active_warnings, [])
        # Original envelope timestamps remain untouched
        self.assertEqual(expired_weather.observed_at, expired_weather_obs)

        self.assertEqual(rec.td_special_traffic_status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(rec.active_incident_count)
        self.assertEqual(rec.active_incident_ids, [])
        self.assertEqual(rec.polling_mode, PollingMode.BOOST)

        # Missing (None) sources also default to UNAVAILABLE with None values
        rec_none = build_context_history_record(now=BASE_HKT, polling_mode=PollingMode.NORMAL)
        self.assertEqual(rec_none.hk_holidays_status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(rec_none.is_holiday)
        self.assertEqual(rec_none.hko_weather_status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(rec_none.is_raining)
        self.assertEqual(rec_none.td_special_traffic_status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(rec_none.active_incident_count)

        # When all sources are OK with dry/zero/non-holiday values, real False/0 are recorded
        rec_ok = build_context_history_record(
            now=BASE_HKT,
            polling_mode=PollingMode.NORMAL,
            hk_holidays=_ok_holidays(BASE_HKT, dates=["2026-12-25"]),
            hko_weather=_ok_weather(BASE_HKT, is_raining=False, active_warnings=[], max_rainfall_mm=0.0),
            td_special_traffic=_ok_traffic(BASE_HKT, incident_ids=[]),
        )
        self.assertEqual(rec_ok.hk_holidays_status, ContextSourceStatus.OK)
        self.assertIs(rec_ok.is_holiday, False)
        self.assertEqual(rec_ok.hko_weather_status, ContextSourceStatus.OK)
        self.assertIs(rec_ok.is_raining, False)
        self.assertEqual(rec_ok.max_rainfall_mm, 0.0)
        self.assertEqual(rec_ok.td_special_traffic_status, ContextSourceStatus.OK)
        self.assertEqual(rec_ok.active_incident_count, 0)
        self.assertEqual(rec_ok.active_incident_ids, [])

        # Direct construction rejects invented False/0 when status != OK
        with self.assertRaises(ValidationError):
            ContextHistoryRecord(
                snapshot_date="2026-12-15",
                slot_start=h.slot_for(BASE_HKT).start.isoformat(),
                slot_interval_minutes=15,
                captured_at=BASE_HKT.astimezone(UTC).isoformat(),
                is_holiday=None,
                hk_holidays_status=ContextSourceStatus.UNAVAILABLE,
                is_raining=False,  # forbidden when hko_weather_status != OK
                hko_weather_status=ContextSourceStatus.STALE,
                active_incident_count=None,
                td_special_traffic_status=ContextSourceStatus.UNAVAILABLE,
                polling_mode=PollingMode.NORMAL,
            )
        with self.assertRaises(ValidationError):
            ContextHistoryRecord(
                snapshot_date="2026-12-15",
                slot_start=h.slot_for(BASE_HKT).start.isoformat(),
                slot_interval_minutes=15,
                captured_at=BASE_HKT.astimezone(UTC).isoformat(),
                is_holiday=None,
                hk_holidays_status=ContextSourceStatus.UNAVAILABLE,
                is_raining=None,
                hko_weather_status=ContextSourceStatus.UNAVAILABLE,
                active_incident_count=0,  # forbidden when td_special_traffic_status != OK
                td_special_traffic_status=ContextSourceStatus.UNAVAILABLE,
                polling_mode=PollingMode.NORMAL,
            )

    def test_immutable_write_412_idempotent_skip_and_retry_bounds(self) -> None:
        writer = FakeBucketWriter()
        first = write_context_history_slot(
            now=BASE_HKT,
            polling_mode=PollingMode.BOOST,
            hk_holidays=_ok_holidays(BASE_HKT, dates=["2026-12-15"]),
            hko_weather=_ok_weather(BASE_HKT, is_raining=True, active_warnings=["WRAINY"], max_rainfall_mm=12.5),
            td_special_traffic=_ok_traffic(BASE_HKT, incident_ids=["286732"]),
            write_object=writer.write,
        )
        self.assertEqual(first.outcome, "written")
        self.assertEqual(first.attempts, 1)
        self.assertEqual(writer.calls, [(first.object_name, 0)])

        raw_bytes = writer.objects[first.object_name]
        lines = raw_bytes.decode("utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        payload = json.loads(lines[0])
        self.assertEqual(payload["snapshot_date"], "2026-12-15")
        self.assertEqual(payload["slot_start"], "2026-12-15T10:00:00+08:00")
        self.assertEqual(payload["slot_interval_minutes"], 15)
        self.assertTrue(payload["captured_at"].endswith("+00:00"))
        self.assertIs(payload["is_holiday"], True)
        self.assertIs(payload["is_raining"], True)
        self.assertEqual(payload["active_warnings"], ["WRAINY"])
        self.assertEqual(payload["max_rainfall_mm"], 12.5)
        self.assertEqual(payload["active_incident_count"], 1)
        self.assertEqual(payload["active_incident_ids"], ["286732"])
        self.assertEqual(payload["polling_mode"], "BOOST")

        # Second write in same slot -> 412 PreconditionFailed gracefully skipped
        second = write_context_history_slot(
            now=BASE_HKT + timedelta(minutes=3),
            polling_mode=PollingMode.NORMAL,
            write_object=writer.write,
        )
        self.assertEqual(second.outcome, "exists")
        self.assertEqual(second.object_name, first.object_name)
        self.assertEqual(writer.objects[first.object_name], raw_bytes)

        # Also handles HTTP 412 exception objects exposing .code == 412
        class Http412(RuntimeError):
            code = 412

        res_412 = write_context_history_slot(
            now=BASE_HKT,
            write_object=lambda _name, _data, _gen: (_ for _ in ()).throw(Http412("precondition failed")),
        )
        self.assertEqual(res_412.outcome, "exists")
        self.assertEqual(res_412.attempts, 1)

        # Lost ack on first write then 412 on retry -> idempotent "exists"
        state = {"n": 0}
        lost_ack_store = FakeBucketWriter()

        def lost_ack(name: str, data: bytes, gen: int) -> int:
            if state["n"] == 0:
                state["n"] += 1
                lost_ack_store.write(name, data, gen)
                raise OSError("connection reset after write")
            return lost_ack_store.write(name, data, gen)

        res_lost_ack = write_context_history_slot(now=BASE_HKT, write_object=lost_ack)
        self.assertEqual(res_lost_ack.outcome, "exists")
        self.assertEqual(res_lost_ack.attempts, 2)

        # Persistent non-412 failure retries bounded times and reports failed:<ExcType>
        fail_calls: list[str] = []

        def always_fail(name: str, _data: bytes, _gen: int) -> int:
            fail_calls.append(name)
            raise OSError("gcs down")

        res_failed = write_context_history_slot(now=BASE_HKT, write_object=always_fail)
        self.assertEqual(res_failed.outcome, "failed:OSError")
        self.assertEqual(res_failed.attempts, CONTEXT_HISTORY_WRITE_ATTEMPTS)
        self.assertEqual(len(fail_calls), CONTEXT_HISTORY_WRITE_ATTEMPTS)

        # Missing writer/store fails explicitly
        with self.assertRaises(ValueError):
            write_context_history_slot(now=BASE_HKT)


if __name__ == "__main__":
    unittest.main()
