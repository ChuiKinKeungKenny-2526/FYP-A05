"""100% offline unit tests for Phase 1c context polling worker and CLI."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path

from app.context_polling import (
    CONTEXT_HISTORY_PREFIX,
    TRIGGER_ACTIVE_QUERIES,
    TRIGGER_WEATHER_WARNING,
    ContextHistoryRecord,
    PollingConfig,
    PollingMode,
    PollingState,
)
from app.context_sources import (
    EPD_EV_CHARGERS_URL,
    HK_HOLIDAYS_URL,
    HKO_RHRREAD_URL,
    HKO_WARNSUM_URL,
    HKO_WEATHER_TTL_SECONDS,
    HKT,
    SOURCE_EPD_EV_CHARGERS,
    SOURCE_HK_HOLIDAYS,
    SOURCE_HKO_WEATHER,
    SOURCE_TD_SPECIAL_TRAFFIC,
    TD_SPECIAL_TRAFFIC_URL,
    ContextSourceEnvelope,
    ContextSourceStatus,
    EpdEvChargersPayload,
    EvChargerStation,
    FetchError,
    FetchResult,
    HkHolidaysPayload,
    HkoWeatherPayload,
    TdSpecialTrafficPayload,
    TdTrafficIncident,
)
from app.context_worker import (
    CONTEXT_LATEST_OBJECT,
    CONTEXT_POLLING_STATE_OBJECT,
    CONTEXT_SOURCE_IDS,
    ContextLatestSnapshot,
    main,
    run_context_worker_once,
)
from app.ingest.td_carpark import PreconditionFailed

SERVER_DIR = Path(__file__).resolve().parents[1]
BASE_HKT = datetime(2026, 12, 15, 10, 0, 0, tzinfo=HKT)


class FakeObjectStore:
    """In-memory ObjectStore implementing generation CAS and ifGenerationMatch=0."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.generations: dict[str, int] = {}
        self.write_calls: list[tuple[str, int]] = []
        self.read_calls: list[str] = []

    def read(self, name: str) -> tuple[bytes | None, int]:
        self.read_calls.append(name)
        if name not in self.objects:
            return None, 0
        return self.objects[name], self.generations[name]

    def write(self, name: str, data: bytes, if_generation_match: int) -> int:
        self.write_calls.append((name, if_generation_match))
        current_gen = self.generations.get(name, 0)
        if if_generation_match != current_gen:
            raise PreconditionFailed(name)
        next_gen = current_gen + 1
        self.objects[name] = data
        self.generations[name] = next_gen
        return next_gen


def _holidays_json(dates: list[str] | None = None) -> bytes:
    payload = {"dates": dates if dates is not None else ["2026-12-25"]}
    return json.dumps(payload).encode("utf-8")


def _rhrread_json(observed_at: datetime, max_rainfall: float = 0.0) -> bytes:
    payload = {
        "updateTime": observed_at.isoformat(),
        "rainfall": {"data": [{"place": "Central & Western District", "max": max_rainfall}]},
    }
    return json.dumps(payload).encode("utf-8")


def _warnsum_json(warnings: list[str] | None = None) -> bytes:
    payload: dict[str, dict[str, str]] = {}
    for code in warnings or []:
        payload[code] = {"code": code, "actionCode": "ISSUE"}
    return json.dumps(payload).encode("utf-8")


def _traffic_xml(incident_ids: list[str] | None = None) -> bytes:
    items = []
    for msg_id in incident_ids or []:
        items.append(
            f"<message>"
            f"<msgID>{msg_id}</msgID>"
            f"<Headline>Incident {msg_id}</Headline>"
            f"<ChinText>突發交通消息 {msg_id}</ChinText>"
            f"<IncidentStatus>ACTIVE</IncidentStatus>"
            f"<CurrentStatus>1</CurrentStatus>"
            f"</message>"
        )
    return f"<body xmlns:xsi='http://www.w3.org/2001/XMLSchema-instance'>{''.join(items)}</body>".encode(
        "utf-8"
    )


def _ev_chargers_json() -> bytes:
    payload = {
        "stations": [
            {
                "station_id": "EV001",
                "name": "Central Station",
                "district": "Central & Western",
                "lat": 22.2819,
                "lng": 114.1588,
                "standard_count": 2,
                "medium_count": 1,
                "quick_count": 1,
            }
        ]
    }
    return json.dumps(payload).encode("utf-8")


class FakeHttpRouter:
    """Offline URL router recording request counts per URL."""

    def __init__(
        self,
        *,
        observed_at: datetime = BASE_HKT,
        warnings: list[str] | None = None,
        max_rainfall: float = 0.0,
        incident_ids: list[str] | None = None,
        fail_urls: dict[str, Exception] | None = None,
        bad_bodies: dict[str, bytes] | None = None,
    ) -> None:
        self.observed_at = observed_at
        self.warnings = warnings or []
        self.max_rainfall = max_rainfall
        self.incident_ids = incident_ids or []
        self.fail_urls = fail_urls or {}
        self.bad_bodies = bad_bodies or {}
        self.requested_urls: list[str] = []

    def __call__(self, url: str) -> FetchResult:
        self.requested_urls.append(url)
        if url in self.fail_urls:
            raise self.fail_urls[url]
        if url in self.bad_bodies:
            return FetchResult(status=200, body=self.bad_bodies[url], last_modified=self.observed_at)
        if url == HK_HOLIDAYS_URL:
            return FetchResult(status=200, body=_holidays_json(), last_modified=self.observed_at)
        if url == HKO_RHRREAD_URL:
            return FetchResult(
                status=200,
                body=_rhrread_json(self.observed_at, max_rainfall=self.max_rainfall),
            )
        if url == HKO_WARNSUM_URL:
            return FetchResult(status=200, body=_warnsum_json(self.warnings))
        if url == TD_SPECIAL_TRAFFIC_URL:
            return FetchResult(
                status=200,
                body=_traffic_xml(self.incident_ids),
                last_modified=self.observed_at,
            )
        if url == EPD_EV_CHARGERS_URL:
            return FetchResult(status=200, body=_ev_chargers_json(), last_modified=self.observed_at)
        raise AssertionError(f"Unexpected URL requested: {url}")


class ContextWorkerTests(unittest.TestCase):
    def test_first_run_without_prior_state_fetches_all_and_writes_all_targets(self) -> None:
        store = FakeObjectStore()
        router = FakeHttpRouter(observed_at=BASE_HKT, incident_ids=["TD-1"])

        result = run_context_worker_once(
            now=BASE_HKT,
            execute=True,
            store=store,
            http_fetcher=router,
        )

        self.assertFalse(result.dry_run)
        self.assertEqual(result.due_sources, list(CONTEXT_SOURCE_IDS))
        self.assertEqual(result.fetched_sources, list(CONTEXT_SOURCE_IDS))
        self.assertEqual(result.failed_sources, [])
        self.assertEqual(result.previous_mode, PollingMode.NORMAL)
        self.assertEqual(result.next_mode, PollingMode.BOOST)  # TD-1 is a new incident vs empty state
        self.assertEqual(result.history_write_outcome, "written")
        self.assertTrue(result.latest_written)
        self.assertTrue(result.state_written)

        expected_history_key = f"{CONTEXT_HISTORY_PREFIX}/dt=20261215/hour=10/slot=1000.ndjson"
        self.assertEqual(result.history_object_name, expected_history_key)
        self.assertEqual(
            store.write_calls,
            [
                (expected_history_key, 0),
                (CONTEXT_LATEST_OBJECT, 0),
                (CONTEXT_POLLING_STATE_OBJECT, 0),
            ],
        )

        # Verify persisted cold history NDJSON
        history_raw = store.objects[expected_history_key].decode("utf-8").strip()
        history_record = ContextHistoryRecord.model_validate_json(history_raw)
        self.assertEqual(history_record.hk_holidays_status, ContextSourceStatus.OK)
        self.assertFalse(history_record.is_holiday)
        self.assertEqual(history_record.hko_weather_status, ContextSourceStatus.OK)
        self.assertEqual(history_record.td_special_traffic_status, ContextSourceStatus.OK)
        self.assertEqual(history_record.active_incident_ids, ["TD-1"])

        # Verify persisted hot snapshot and polling state
        latest = ContextLatestSnapshot.model_validate_json(store.objects[CONTEXT_LATEST_OBJECT])
        self.assertEqual(latest.polling_mode, PollingMode.BOOST)
        self.assertEqual(latest.context_sources.epd_ev_chargers.status, ContextSourceStatus.OK)
        self.assertEqual(latest.context_sources.epd_ev_chargers.payload.station_count, 1)

        saved_state = PollingState.model_validate_json(store.objects[CONTEXT_POLLING_STATE_OBJECT])
        self.assertEqual(saved_state.mode, PollingMode.BOOST)
        for sid in CONTEXT_SOURCE_IDS:
            self.assertEqual(saved_state.last_checked_at[sid], BASE_HKT)

    def test_interval_not_elapsed_skips_fetch_reevaluates_stale_and_handles_412(self) -> None:
        store = FakeObjectStore()
        # Custom config: weather interval is 20m while weather envelope expires in 3m.
        cfg = PollingConfig(
            normal_intervals_seconds={
                SOURCE_HKO_WEATHER: 1200,
                SOURCE_TD_SPECIAL_TRAFFIC: 600,
                SOURCE_HK_HOLIDAYS: 86400,
                SOURCE_EPD_EV_CHARGERS: 604800,
            },
            boost_intervals_seconds={
                SOURCE_HKO_WEATHER: 1200,
                SOURCE_TD_SPECIAL_TRAFFIC: 600,
                SOURCE_HK_HOLIDAYS: 86400,
                SOURCE_EPD_EV_CHARGERS: 604800,
            },
        )
        # Observed 3m before HKO weather TTL expiry -> expires at BASE_HKT + 3m.
        observed = BASE_HKT - timedelta(seconds=HKO_WEATHER_TTL_SECONDS - 180)
        router = FakeHttpRouter(observed_at=observed)

        first = run_context_worker_once(
            now=BASE_HKT,
            execute=True,
            config=cfg,
            store=store,
            http_fetcher=router,
        )
        self.assertEqual(first.source_statuses[SOURCE_HKO_WEATHER], ContextSourceStatus.OK)
        self.assertEqual(first.next_mode, PollingMode.NORMAL)
        first_slot_bytes = store.objects[first.history_object_name]
        router.requested_urls.clear()

        # Second run 5 minutes later (same 10:00 slot): nothing due, no upstream fetches, weather -> STALE.
        t_plus_5m = BASE_HKT + timedelta(minutes=5)
        second = run_context_worker_once(
            now=t_plus_5m,
            execute=True,
            config=cfg,
            store=store,
            http_fetcher=router,
        )
        self.assertEqual(second.due_sources, [])
        self.assertEqual(second.fetched_sources, [])
        self.assertEqual(router.requested_urls, [])
        self.assertEqual(second.source_statuses[SOURCE_HKO_WEATHER], ContextSourceStatus.STALE)
        # Original timestamps are preserved on STALE without fabrication.
        weather_env = second.latest_snapshot.context_sources.hko_weather
        self.assertEqual(weather_env.observed_at, observed)
        self.assertEqual(
            weather_env.expires_at,
            observed + timedelta(seconds=HKO_WEATHER_TTL_SECONDS),
        )
        # Immutable history slot 412 gracefully skipped; original bytes preserved.
        self.assertEqual(second.history_write_outcome, "exists")
        self.assertEqual(store.objects[first.history_object_name], first_slot_bytes)

        # Third run at 10:15 (new slot) where weather interval (20m) is STILL not elapsed:
        # weather remains STALE and cold history writes null weather fields per Method B.
        t_plus_15m = BASE_HKT + timedelta(minutes=15)
        third = run_context_worker_once(
            now=t_plus_15m,
            execute=True,
            config=cfg,
            store=store,
            http_fetcher=router,
        )
        self.assertNotIn(SOURCE_HKO_WEATHER, third.due_sources)
        self.assertEqual(third.source_statuses[SOURCE_HKO_WEATHER], ContextSourceStatus.STALE)
        self.assertEqual(third.history_write_outcome, "written")
        third_record = ContextHistoryRecord.model_validate_json(
            store.objects[third.history_object_name].decode("utf-8").strip()
        )
        self.assertEqual(third_record.hko_weather_status, ContextSourceStatus.STALE)
        self.assertIsNone(third_record.is_raining)
        self.assertIsNone(third_record.max_rainfall_mm)
        self.assertEqual(third_record.active_warnings, [])

    def test_boost_mode_triggered_by_hko_wrainy_warning_and_query_surge(self) -> None:
        store = FakeObjectStore()
        router = FakeHttpRouter(observed_at=BASE_HKT, warnings=["WRAINY"], max_rainfall=25.0)

        result = run_context_worker_once(
            now=BASE_HKT,
            execute=True,
            store=store,
            http_fetcher=router,
        )

        self.assertEqual(result.next_mode, PollingMode.BOOST)
        self.assertIn(TRIGGER_WEATHER_WARNING, result.trigger_reasons)
        self.assertEqual(result.latest_snapshot.polling_mode, PollingMode.BOOST)
        self.assertEqual(result.history_record.polling_mode, PollingMode.BOOST)
        self.assertEqual(result.history_record.active_warnings, ["WRAINY"])

        persisted_state = PollingState.model_validate_json(store.objects[CONTEXT_POLLING_STATE_OBJECT])
        persisted_latest = ContextLatestSnapshot.model_validate_json(store.objects[CONTEXT_LATEST_OBJECT])
        self.assertEqual(persisted_state.mode, PollingMode.BOOST)
        self.assertEqual(persisted_latest.polling_mode, PollingMode.BOOST)

        # In BOOST mode, td_special_traffic becomes due after 150s and hko_weather after 240s.
        router.requested_urls.clear()
        router.warnings = []
        router.observed_at = BASE_HKT + timedelta(seconds=150)
        at_150s = run_context_worker_once(
            now=BASE_HKT + timedelta(seconds=150),
            execute=False,
            store=store,
            http_fetcher=router,
        )
        self.assertEqual(at_150s.due_sources, [SOURCE_TD_SPECIAL_TRAFFIC])

        # Also verify active query surge (>=5) triggers BOOST independently.
        clean_store = FakeObjectStore()
        calm_router = FakeHttpRouter(observed_at=BASE_HKT)
        surge = run_context_worker_once(
            now=BASE_HKT,
            execute=True,
            recent_query_count_5m=5,
            store=clean_store,
            http_fetcher=calm_router,
        )
        self.assertEqual(surge.next_mode, PollingMode.BOOST)
        self.assertEqual(surge.trigger_reasons, [TRIGGER_ACTIVE_QUERIES])

    def test_single_source_fetch_error_and_corrupt_payload_degrade_to_unavailable(self) -> None:
        store = FakeObjectStore()
        # Seed existing state with a prior traffic incident ID to confirm non-OK preserves baseline.
        initial_state = PollingState(
            mode=PollingMode.NORMAL,
            last_incident_ids=["PRIOR-99"],
        )
        store.write(
            CONTEXT_POLLING_STATE_OBJECT,
            initial_state.model_dump_json().encode("utf-8"),
            0,
        )

        # 1. hko_weather raises FetchError, td_special_traffic returns malformed XML.
        router = FakeHttpRouter(
            observed_at=BASE_HKT,
            fail_urls={HKO_RHRREAD_URL: FetchError("upstream timeout")},
            bad_bodies={TD_SPECIAL_TRAFFIC_URL: b"<broken><xml"},
        )
        result = run_context_worker_once(
            now=BASE_HKT,
            execute=True,
            store=store,
            http_fetcher=router,
        )

        self.assertEqual(
            result.source_statuses[SOURCE_HKO_WEATHER], ContextSourceStatus.UNAVAILABLE
        )
        self.assertEqual(
            result.source_statuses[SOURCE_TD_SPECIAL_TRAFFIC], ContextSourceStatus.UNAVAILABLE
        )
        self.assertEqual(result.source_statuses[SOURCE_HK_HOLIDAYS], ContextSourceStatus.OK)
        self.assertEqual(result.source_statuses[SOURCE_EPD_EV_CHARGERS], ContextSourceStatus.OK)
        self.assertCountEqual(
            result.failed_sources, [SOURCE_HKO_WEATHER, SOURCE_TD_SPECIAL_TRAFFIC]
        )
        # Baseline incident IDs preserved when traffic source is UNAVAILABLE.
        self.assertEqual(result.state.last_incident_ids, ["PRIOR-99"])

        # Cold history must record None (never 0/False) for failed sources.
        history_record = ContextHistoryRecord.model_validate_json(
            store.objects[result.history_object_name].decode("utf-8").strip()
        )
        self.assertEqual(history_record.hko_weather_status, ContextSourceStatus.UNAVAILABLE)
        self.assertIsNone(history_record.is_raining)
        self.assertIsNone(history_record.max_rainfall_mm)
        self.assertEqual(history_record.active_warnings, [])
        self.assertEqual(
            history_record.td_special_traffic_status, ContextSourceStatus.UNAVAILABLE
        )
        self.assertIsNone(history_record.active_incident_count)
        self.assertEqual(history_record.active_incident_ids, [])
        self.assertEqual(history_record.hk_holidays_status, ContextSourceStatus.OK)

        # 2. Direct source_fetchers raising FetchError or returning corrupt non-envelope data.
        def raising_weather(_: datetime) -> ContextSourceEnvelope[HkoWeatherPayload]:
            raise FetchError("boom")

        def invalid_traffic(_: datetime) -> object:
            return {"not": "an envelope"}

        def ok_holidays(now: datetime) -> ContextSourceEnvelope[HkHolidaysPayload]:
            return ContextSourceEnvelope(
                source_id=SOURCE_HK_HOLIDAYS,
                status=ContextSourceStatus.OK,
                observed_at=now,
                expires_at=now + timedelta(days=1),
                payload=HkHolidaysPayload(dates=["2026-12-25"]),
            )

        def ok_ev(now: datetime) -> ContextSourceEnvelope[EpdEvChargersPayload]:
            return ContextSourceEnvelope(
                source_id=SOURCE_EPD_EV_CHARGERS,
                status=ContextSourceStatus.OK,
                observed_at=now,
                expires_at=now + timedelta(days=7),
                payload=EpdEvChargersPayload(
                    stations=[
                        EvChargerStation(
                            name="Test EV",
                            has_ev_charger=False,
                            has_quick_charger=False,
                        )
                    ],
                    station_count=1,
                ),
            )

        store2 = FakeObjectStore()
        result2 = run_context_worker_once(
            now=BASE_HKT,
            execute=True,
            store=store2,
            source_fetchers={
                SOURCE_HK_HOLIDAYS: ok_holidays,
                SOURCE_HKO_WEATHER: raising_weather,
                SOURCE_TD_SPECIAL_TRAFFIC: invalid_traffic,
                SOURCE_EPD_EV_CHARGERS: ok_ev,
            },
        )
        self.assertEqual(result2.source_statuses[SOURCE_HKO_WEATHER], ContextSourceStatus.UNAVAILABLE)
        self.assertEqual(
            result2.source_statuses[SOURCE_TD_SPECIAL_TRAFFIC], ContextSourceStatus.UNAVAILABLE
        )
        self.assertIsNone(result2.latest_snapshot.context_sources.hko_weather.observed_at)
        self.assertIsNone(result2.latest_snapshot.context_sources.hko_weather.expires_at)
        self.assertIsNone(result2.history_record.is_raining)
        self.assertIsNone(result2.history_record.active_incident_count)
        self.assertEqual(result2.history_write_outcome, "written")

    def test_dry_run_default_never_invokes_any_write_callbacks(self) -> None:
        write_calls: list[str] = []

        def fail_write_state(_: PollingState) -> None:
            write_calls.append("state")
            raise AssertionError("write_state must not be called in dry-run")

        def fail_write_latest(_: ContextLatestSnapshot) -> None:
            write_calls.append("latest")
            raise AssertionError("write_latest must not be called in dry-run")

        def fail_write_history(name: str, _data: bytes, _gen: int) -> None:
            write_calls.append(f"history:{name}")
            raise AssertionError("write_history_object must not be called in dry-run")

        router = FakeHttpRouter(observed_at=BASE_HKT, warnings=["WRAINY"])
        # Default call (execute omitted -> False)
        result = run_context_worker_once(
            now=BASE_HKT,
            http_fetcher=router,
            read_state=lambda: None,
            read_latest=lambda: None,
            write_state=fail_write_state,
            write_latest=fail_write_latest,
            write_history_object=fail_write_history,
        )

        self.assertTrue(result.dry_run)
        self.assertEqual(write_calls, [])
        self.assertFalse(result.state_written)
        self.assertFalse(result.latest_written)
        self.assertIsNone(result.history_write_outcome)

        summary = result.summary()
        self.assertTrue(summary["dry_run"])
        self.assertEqual(summary["due_sources"], list(CONTEXT_SOURCE_IDS))
        self.assertEqual(summary["next_mode"], "BOOST")
        self.assertEqual(summary["trigger_reasons"], [TRIGGER_WEATHER_WARNING])
        self.assertEqual(
            summary["history_object_name"],
            f"{CONTEXT_HISTORY_PREFIX}/dt=20261215/hour=10/slot=1000.ndjson",
        )

        # Also verify FakeObjectStore receives zero writes on dry-run.
        store = FakeObjectStore()
        result_store = run_context_worker_once(
            now=BASE_HKT,
            store=store,
            http_fetcher=FakeHttpRouter(observed_at=BASE_HKT),
        )
        self.assertTrue(result_store.dry_run)
        self.assertEqual(store.write_calls, [])
        self.assertEqual(store.objects, {})

    def test_cli_dry_run_execute_validation_and_module_entrypoint(self) -> None:
        # 1. Default CLI dry-run with --json produces structured summary and zero writes.
        store = FakeObjectStore()
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(
                ["--json"],
                now=BASE_HKT,
                store=store,
                http_fetcher=FakeHttpRouter(observed_at=BASE_HKT),
            )
        self.assertEqual(code, 0)
        self.assertEqual(store.write_calls, [])
        summary = json.loads(buf.getvalue())
        self.assertTrue(summary["dry_run"])
        self.assertEqual(summary["due_sources"], list(CONTEXT_SOURCE_IDS))
        self.assertEqual(summary["next_mode"], "NORMAL")
        self.assertEqual(
            summary["history_object_name"],
            f"{CONTEXT_HISTORY_PREFIX}/dt=20261215/hour=10/slot=1000.ndjson",
        )

        # 2. --execute without --bucket / GCS_STATE_BUCKET exits 2.
        err_buf = io.StringIO()
        with redirect_stdout(err_buf):
            code_missing = main(
                ["--execute", "--bucket", ""],
                now=BASE_HKT,
                http_fetcher=FakeHttpRouter(observed_at=BASE_HKT),
            )
        self.assertEqual(code_missing, 2)

        # 3. --execute --recent-queries 5 --json writes all 3 objects and switches to BOOST.
        exec_buf = io.StringIO()
        with redirect_stdout(exec_buf):
            code_exec = main(
                ["--execute", "--recent-queries", "5", "--json"],
                now=BASE_HKT,
                store=store,
                http_fetcher=FakeHttpRouter(observed_at=BASE_HKT),
            )
        self.assertEqual(code_exec, 0)
        exec_summary = json.loads(exec_buf.getvalue())
        self.assertFalse(exec_summary["dry_run"])
        self.assertEqual(exec_summary["next_mode"], "BOOST")
        self.assertEqual(exec_summary["history_write_outcome"], "written")
        self.assertTrue(exec_summary["state_written"])
        self.assertTrue(exec_summary["latest_written"])
        self.assertEqual(len(store.write_calls), 3)

        # 4. Module entrypoint works with python -m app.context_worker --help.
        proc = subprocess.run(
            [sys.executable, "-m", "app.context_worker", "--help"],
            cwd=str(SERVER_DIR),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("--execute", proc.stdout)
        self.assertIn("--dry-run", proc.stdout)
        self.assertIn("--recent-queries", proc.stdout)
        self.assertIn("--json", proc.stdout)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
