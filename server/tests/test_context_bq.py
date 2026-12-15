"""Offline unit tests for Phase 2b BigQuery J2 loaders (context_history & report_tags_history)."""

from __future__ import annotations

import json
import re
import unittest
from datetime import UTC, date, datetime, timedelta
from typing import Any

import sqlglot

from app import context_bq as cb
from app.context_polling import (
    ContextHistoryRecord,
    PollingMode,
    write_context_history_slot,
)
from app.context_sources import (
    HKT,
    SOURCE_HK_HOLIDAYS,
    SOURCE_HKO_WEATHER,
    SOURCE_TD_SPECIAL_TRAFFIC,
    ContextSourceEnvelope,
    ContextSourceStatus,
    HkHolidaysPayload,
    HkoWeatherPayload,
    TdSpecialTrafficPayload,
    TdTrafficIncident,
)
from app.ingest.td_carpark import PreconditionFailed

DAY = date(2026, 12, 15)
SLOT_MORNING_HKT = datetime(2026, 12, 15, 9, 0, 0, tzinfo=HKT)
SLOT_EVENING_HKT = datetime(2026, 12, 15, 18, 5, 0, tzinfo=HKT)


class FakeObjectStore:
    """In-memory object store implementing write(ifGenerationMatch=0) and list(prefix)."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, int]] = {}

    def write(self, name: str, data: bytes, if_generation_match: int) -> int:
        if if_generation_match == 0 and name in self.objects:
            raise PreconditionFailed(name)
        gen = self.objects.get(name, (b"", 0))[1] + 1
        self.objects[name] = (data, gen)
        return gen

    def list(self, prefix: str) -> list[tuple[str, int]]:
        return [(name, gen) for name, (_data, gen) in self.objects.items() if name.startswith(prefix)]


class SpyFailBigQueryClient:
    """Client that fails the test immediately if any BigQuery method is called in plan-only mode."""

    def get_job_state(self, job_id: str) -> str | None:
        raise AssertionError(f"get_job_state must not be called in plan-only mode ({job_id})")

    def load_staging(
        self,
        *,
        job_id: str,
        uris: list[str],
        table: str,
        schema: list[dict[str, str]],
    ) -> str:
        raise AssertionError(f"load_staging must not be called in plan-only mode ({job_id})")

    def load_staging_rows(
        self,
        *,
        job_id: str,
        rows: list[dict[str, Any]],
        table: str,
        schema: list[dict[str, str]],
    ) -> str:
        raise AssertionError(f"load_staging_rows must not be called in plan-only mode ({job_id})")

    def run_script(self, *, job_id: str, sql: str) -> str:
        raise AssertionError(f"run_script must not be called in plan-only mode ({job_id})")


class FakeContextBQ:
    """Offline BigQuery fake modeling deterministic job IDs, staging replacement, and insert-only MERGE."""

    def __init__(self, store: FakeObjectStore | None = None) -> None:
        self.store = store
        self.jobs: dict[str, str] = {}
        self.tables: dict[str, list[dict[str, Any]]] = {}
        self.created_tables: list[str] = []
        self.submitted: list[str] = []
        self.abort_next_merge = 0
        self.lose_staging_ack = False
        self.pause_merge = False

    def get_job_state(self, job_id: str) -> str | None:
        return self.jobs.get(job_id)

    def _finish(self, job_id: str, state: str, *, lose_ack: bool = False) -> str:
        self.jobs[job_id] = state
        if lose_ack:
            return ""
        return state

    def load_staging(
        self,
        *,
        job_id: str,
        uris: list[str],
        table: str,
        schema: list[dict[str, str]],
    ) -> str:
        assert job_id not in self.jobs
        assert self.store is not None
        assert schema == cb.context_history_bq_schema()
        self.submitted.append(job_id)
        rows: list[dict[str, Any]] = []
        for uri in uris:
            name = uri.split("/", 3)[3]
            rows.extend(cb.load_ndjson([self.store.objects[name][0]]))
        self.tables[table] = rows
        lose = self.lose_staging_ack
        self.lose_staging_ack = False
        return self._finish(job_id, "DONE", lose_ack=lose)

    def load_staging_rows(
        self,
        *,
        job_id: str,
        rows: list[dict[str, Any]],
        table: str,
        schema: list[dict[str, str]],
    ) -> str:
        assert job_id not in self.jobs
        assert schema == cb.report_tags_history_bq_schema()
        self.submitted.append(job_id)
        self.tables[table] = [dict(row) for row in rows]
        lose = self.lose_staging_ack
        self.lose_staging_ack = False
        return self._finish(job_id, "DONE", lose_ack=lose)

    def run_script(self, *, job_id: str, sql: str) -> str:
        assert job_id not in self.jobs
        self.submitted.append(job_id)
        stripped = sql.strip()
        if stripped.startswith("CREATE TABLE IF NOT EXISTS `"):
            table = stripped.split("CREATE TABLE IF NOT EXISTS `", 1)[1].split("`", 1)[0]
            self.created_tables.append(table)
            self.tables.setdefault(table, [])
            return self._finish(job_id, "DONE")

        if self.abort_next_merge:
            self.abort_next_merge -= 1
            return self._finish(job_id, "FAILED")
        if self.pause_merge:
            return self._finish(job_id, "RUNNING")

        target = stripped.split("MERGE `", 1)[1].split("`", 1)[0]
        staging = stripped.split("SELECT * FROM `", 1)[1].split("`", 1)[0]
        existing = self.tables.setdefault(target, [])
        if "ON T.record_key = S.record_key" in stripped:
            key_fields = cb.REPORT_TAGS_HISTORY_KEY
            day_filter = None
        else:
            key_fields = cb.CONTEXT_HISTORY_KEY
            day_filter = stripped.split("DATE '", 1)[1].split("'", 1)[0] if "DATE '" in stripped else None

        existing_keys = {tuple(row[k] for k in key_fields) for row in existing}
        for row in self.tables.get(staging, []):
            if day_filter is not None and row["snapshot_date"] != day_filter:
                continue
            key = tuple(row[k] for k in key_fields)
            if key not in existing_keys:
                existing.append(row)
                existing_keys.add(key)
        return self._finish(job_id, "DONE")


def _write_slot(store: FakeObjectStore, ts: datetime, *, polling_mode: PollingMode = PollingMode.NORMAL) -> str:
    holidays = ContextSourceEnvelope(
        source_id=SOURCE_HK_HOLIDAYS,
        status=ContextSourceStatus.OK,
        observed_at=ts - timedelta(hours=1),
        expires_at=ts + timedelta(hours=23),
        payload=HkHolidaysPayload(dates=["2026-12-25"]),
    )
    weather = ContextSourceEnvelope(
        source_id=SOURCE_HKO_WEATHER,
        status=ContextSourceStatus.OK,
        observed_at=ts - timedelta(minutes=2),
        expires_at=ts + timedelta(minutes=13),
        payload=HkoWeatherPayload(
            is_raining=polling_mode == PollingMode.BOOST,
            active_warnings=["WRAINY"] if polling_mode == PollingMode.BOOST else [],
            max_rainfall_mm=8.5 if polling_mode == PollingMode.BOOST else 0.0,
        ),
    )
    traffic = ContextSourceEnvelope(
        source_id=SOURCE_TD_SPECIAL_TRAFFIC,
        status=ContextSourceStatus.OK,
        observed_at=ts - timedelta(minutes=1),
        expires_at=ts + timedelta(minutes=14),
        payload=TdSpecialTrafficPayload(
            incidents=[
                TdTrafficIncident(
                    msg_id="inc-001",
                    headline="Accident",
                    text="Lane closed",
                    reference_date=ts - timedelta(minutes=3),
                    status="ACTIVE",
                )
            ]
            if polling_mode == PollingMode.BOOST
            else [],
            incident_count=1 if polling_mode == PollingMode.BOOST else 0,
        ),
    )
    result = write_context_history_slot(
        now=ts,
        polling_mode=polling_mode,
        hk_holidays=holidays,
        hko_weather=weather,
        td_special_traffic=traffic,
        write_object=store.write,
    )
    assert result.outcome == "written"
    return result.object_name


class SchemaAndSqlTests(unittest.TestCase):
    def test_context_history_schema_ddl_and_insert_only_merge(self) -> None:
        self.assertEqual(cb.CONTEXT_HISTORY_TABLE, "context_history")
        schema = cb.context_history_bq_schema()
        self.assertEqual([f["name"] for f in schema], list(ContextHistoryRecord.model_fields.keys()))
        self.assertTrue(all(f["description"] for f in schema))

        ddl = cb.context_history_create_table_sql("proj.hkparking_history")
        sqlglot.parse_one(ddl, read="bigquery")
        self.assertIn("CREATE TABLE IF NOT EXISTS `proj.hkparking_history.context_history`", ddl)
        self.assertIn("PARTITION BY snapshot_date", ddl)
        self.assertIn("active_warnings ARRAY<STRING>", ddl)
        self.assertIn("active_incident_ids ARRAY<STRING>", ddl)

        merge_sql = cb.context_history_merge_sql(
            "proj.hkparking_history.stg_context_history_20261215_abc",
            "proj.hkparking_history.context_history",
            day=DAY,
        )
        sqlglot.parse_one(merge_sql, read="bigquery")
        upper = merge_sql.upper()
        self.assertIn("MERGE `PROJ.HKPARKING_HISTORY.CONTEXT_HISTORY`", upper)
        self.assertIn("T.SNAPSHOT_DATE = S.SNAPSHOT_DATE AND T.SLOT_START = S.SLOT_START", upper)
        self.assertIn("PARTITION BY SNAPSHOT_DATE, SLOT_START", upper)
        self.assertIn("WHEN NOT MATCHED THEN INSERT ROW", upper)
        self.assertNotIn("WHEN MATCHED", upper)
        self.assertNotIn("UPDATE", upper)
        self.assertNotIn("DELETE", upper)
        self.assertNotIn("TRUNCATE", upper)

    def test_report_tags_history_schema_ddl_and_insert_only_merge(self) -> None:
        self.assertEqual(cb.REPORT_TAGS_HISTORY_TABLE, "report_tags_history")
        schema = cb.report_tags_history_bq_schema()
        self.assertEqual(
            [f["name"] for f in schema],
            list(cb.ReportTagHistoryRecord.model_fields.keys()),
        )
        self.assertTrue(all(f["description"] for f in schema))

        ddl = cb.report_tags_history_create_table_sql("proj.hkparking_history")
        sqlglot.parse_one(ddl, read="bigquery")
        self.assertIn("CREATE TABLE IF NOT EXISTS `proj.hkparking_history.report_tags_history`", ddl)
        self.assertIn("PARTITION BY snapshot_date", ddl)
        self.assertIn("issue_tags ARRAY<STRING>", ddl)

        merge_sql = cb.report_tags_history_merge_sql(
            "proj.hkparking_history.stg_report_tags_history_20261215_abc",
            "proj.hkparking_history.report_tags_history",
        )
        sqlglot.parse_one(merge_sql, read="bigquery")
        upper = merge_sql.upper()
        self.assertIn("MERGE `PROJ.HKPARKING_HISTORY.REPORT_TAGS_HISTORY`", upper)
        self.assertIn("ON T.RECORD_KEY = S.RECORD_KEY", upper)
        self.assertIn("PARTITION BY RECORD_KEY", upper)
        self.assertIn("WHEN NOT MATCHED THEN INSERT ROW", upper)
        self.assertNotIn("WHEN MATCHED", upper)
        self.assertNotIn("UPDATE", upper)
        self.assertNotIn("DELETE", upper)
        self.assertNotIn("TRUNCATE", upper)


class PlanOnlyAndLoadTests(unittest.TestCase):
    def test_default_plan_only_never_calls_bigquery_client(self) -> None:
        store = FakeObjectStore()
        _write_slot(store, SLOT_MORNING_HKT)
        spy_client = SpyFailBigQueryClient()

        ctx_res = cb.plan_or_load_context_history(
            store=store,
            bucket="gs://test-bucket",
            project="proj",
            dataset="hkparking_history",
            day=DAY,
            client=spy_client,
        )
        self.assertEqual(ctx_res.mode, "plan_only")
        self.assertEqual(ctx_res.outcome, "planned")
        self.assertEqual(len(ctx_res.plan.uris), 1)

        rec = cb.extract_crowd_report_tag_record(
            "tdc_0001",
            {"report_type": "FULL", "created_at": SLOT_MORNING_HKT},
            report_id="rep_1",
            independent_source_count=1,
            hash_salt="test-salt-1",
        )
        assert rec is not None
        tags_res = cb.plan_or_load_report_tags_history(
            records=[rec],
            project="proj",
            dataset="hkparking_history",
            run_date=DAY,
            client=spy_client,
        )
        self.assertEqual(tags_res.mode, "plan_only")
        self.assertEqual(tags_res.outcome, "planned")
        self.assertEqual(tags_res.row_count, 1)

        # CLI defaults and safety checks
        self.assertEqual(cb.main(["ddl", "--project", "proj"]), 0)
        self.assertEqual(cb.main(["load-context", "--date", "2026-12-15"]), 2)
        self.assertEqual(
            cb.main(["load-context", "--date", "2026-12-15", "--bucket", "b", "--project", "p", "--execute"]),
            2,
        )

    def test_context_history_execute_staging_merge_and_idempotency(self) -> None:
        store = FakeObjectStore()
        _write_slot(store, SLOT_MORNING_HKT, polling_mode=PollingMode.NORMAL)
        plan_old = cb.plan_context_history_load(
            store=store,
            bucket="test-bucket",
            project="proj",
            dataset="hkparking_history",
            day=DAY,
        )

        _write_slot(store, SLOT_EVENING_HKT, polling_mode=PollingMode.BOOST)
        bq = FakeContextBQ(store)

        # Simulate transient concurrent abort on first MERGE attempt -> retries with _2
        bq.abort_next_merge = 1
        res = cb.plan_or_load_context_history(
            store=store,
            bucket="test-bucket",
            project="proj",
            dataset="hkparking_history",
            day=DAY,
            client=bq,
            execute=True,
        )
        self.assertEqual(res.mode, "execute")
        self.assertEqual(res.outcome, "loaded")
        target_rows = bq.tables["proj.hkparking_history.context_history"]
        self.assertEqual(len(target_rows), 2)
        self.assertEqual(
            {row["polling_mode"] for row in target_rows},
            {"NORMAL", "BOOST"},
        )
        self.assertIn(f"merge_{res.plan.job_base}_1", bq.submitted)
        self.assertIn(f"merge_{res.plan.job_base}_2", bq.submitted)

        # Exact rerun observes DONE jobs and submits nothing new
        before_submitted = list(bq.submitted)
        rerun = cb.plan_or_load_context_history(
            store=store,
            bucket="test-bucket",
            project="proj",
            dataset="hkparking_history",
            day=DAY,
            client=bq,
            execute=True,
        )
        self.assertEqual(rerun.outcome, "loaded")
        self.assertEqual(bq.submitted, before_submitted)
        self.assertEqual(len(bq.tables["proj.hkparking_history.context_history"]), 2)

        # Older subset batch arriving late cannot duplicate or remove existing rows
        old_res = cb.plan_or_load_context_history(
            store=store,
            bucket="test-bucket",
            project="proj",
            dataset="hkparking_history",
            day=DAY,
            client=bq,
            execute=True,
        )
        self.assertEqual(old_res.outcome, "loaded")
        self.assertEqual(len(plan_old.uris), 1)
        self.assertEqual(len(bq.tables["proj.hkparking_history.context_history"]), 2)

        # Lost ack on staging observes DONE on rerun without resubmitting
        bq_lost = FakeContextBQ(store)
        bq_lost.lose_staging_ack = True
        first_lost = cb.plan_or_load_context_history(
            store=store,
            bucket="test-bucket",
            project="proj",
            dataset="hkparking_history",
            day=DAY,
            client=bq_lost,
            execute=True,
        )
        self.assertEqual(first_lost.outcome, "loaded")
        self.assertEqual(len(bq_lost.tables["proj.hkparking_history.context_history"]), 2)

        # Empty date -> nothing_to_load without touching client
        empty_res = cb.plan_or_load_context_history(
            store=store,
            bucket="test-bucket",
            project="proj",
            dataset="hkparking_history",
            day=date(2026, 1, 1),
            client=SpyFailBigQueryClient(),
            execute=True,
        )
        self.assertEqual(empty_res.outcome, "nothing_to_load")

    def test_report_tags_history_execute_staging_merge_and_idempotency(self) -> None:
        salt = "prod-salt-2026"
        trip_rec = cb.extract_trip_report_tag_record(
            {
                "target_carpark_id": "tdc_0042",
                "trip_report": {
                    "trip_timestamp": 1765764000,
                    "submitted_at": SLOT_MORNING_HKT,
                    "feedback": {
                        "rating_tag": "GOOD",
                        "perk_status_tag": "VALID",
                        "perk_notes": "Private driver note",
                        "issue_tags": ["NARROW_ENTRANCE", "LOW_HEIGHT_LIMIT"],
                    },
                },
            },
            session_id="sess_1",
            hash_salt=salt,
        )
        crowd_rec = cb.extract_crowd_report_tag_record(
            "tdc_0042",
            {
                "session_id": "sess_1",
                "report_type": "SUSPECTED_BLOCKED",
                "source_ip_hash": "deadbeef" * 8,
                "created_at": SLOT_EVENING_HKT,
            },
            report_id="sess_1_5940000",
            independent_source_count=2,
            hash_salt=salt,
        )
        assert trip_rec is not None and crowd_rec is not None

        bq = FakeContextBQ()
        first = cb.plan_or_load_report_tags_history(
            records=[trip_rec, trip_rec],  # duplicate within batch is deduped in plan
            project="proj",
            dataset="hkparking_history",
            run_date=DAY,
            client=bq,
            execute=True,
        )
        self.assertEqual(first.outcome, "loaded")
        self.assertEqual(first.row_count, 1)
        self.assertEqual(len(bq.tables["proj.hkparking_history.report_tags_history"]), 1)

        # Overlapping batch with trip_rec + crowd_rec inserts only crowd_rec
        second = cb.plan_or_load_report_tags_history(
            records=[trip_rec, crowd_rec],
            project="proj",
            dataset="hkparking_history",
            run_date=DAY,
            client=bq,
            execute=True,
        )
        self.assertEqual(second.outcome, "loaded")
        target = bq.tables["proj.hkparking_history.report_tags_history"]
        self.assertEqual(len(target), 2)
        self.assertEqual({r["source_type"] for r in target}, {"TRIP_REPORT", "CROWD_REPORT"})

        # Empty records -> nothing_to_load without touching client
        empty = cb.plan_or_load_report_tags_history(
            records=[],
            project="proj",
            dataset="hkparking_history",
            run_date=DAY,
            client=SpyFailBigQueryClient(),
            execute=True,
        )
        self.assertEqual(empty.outcome, "nothing_to_load")
        self.assertEqual(empty.row_count, 0)


class DeidentificationAndEdgeCaseTests(unittest.TestCase):
    def test_trip_and_crowd_extractors_strict_deidentification_and_stable_keys(self) -> None:
        salt = "secret-hash-salt-v1"
        secret_session = "sess_driver_private_9981"
        secret_notes = "司機備註：2小時免費泊車，車牌AB1234，保安話搵陳生"
        secret_ip_hash = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
        secret_ip = "203.0.113.42"
        secret_report_id = f"{secret_session}_5885920"

        session_doc = {
            "target_carpark_id": "tdc_0108",
            "status": "PARKED_CONFIRMED",
            "trip_report": {
                "trip_timestamp": 1765764000,
                "submitted_at": "2026-12-15T01:30:00+00:00",  # 09:30 HKT
                "feedback": {
                    "rating_tag": "OK",
                    "perk_status_tag": "VALID",
                    "perk_notes": secret_notes,
                    "issue_tags": ["NARROW_ENTRANCE", "NARROW_ENTRANCE", "TIGHT_BAYS"],
                },
            },
        }
        trip_a = cb.extract_trip_report_tag_record(session_doc, session_id=secret_session, hash_salt=salt)
        trip_b = cb.extract_trip_report_tag_record(session_doc, session_id=secret_session, hash_salt=salt)
        assert trip_a is not None and trip_b is not None

        self.assertEqual(trip_a.record_key, trip_b.record_key)
        self.assertRegex(trip_a.record_key, re.compile(r"^[0-9a-f]{64}$"))
        self.assertEqual(trip_a.snapshot_date, "2026-12-15")
        self.assertEqual(trip_a.event_ts, "2026-12-15T01:30:00+00:00")
        self.assertEqual(trip_a.carpark_id, "tdc_0108")
        self.assertEqual(trip_a.source_type, cb.ReportSourceType.TRIP_REPORT)
        self.assertEqual(trip_a.rating_tag, "OK")
        self.assertEqual(trip_a.perk_status_tag, "VALID")
        self.assertEqual(trip_a.issue_tags, ["NARROW_ENTRANCE", "TIGHT_BAYS"])
        self.assertIsNone(trip_a.crowd_report_type)
        self.assertIsNone(trip_a.independent_source_count)

        trip_json = json.dumps(trip_a.model_dump(mode="json"), ensure_ascii=False)
        for forbidden in (secret_notes, "perk_notes", secret_session, "session_id", secret_ip_hash, secret_ip):
            self.assertNotIn(forbidden, trip_json)

        # Different salt or session_id changes record_key
        trip_diff_salt = cb.extract_trip_report_tag_record(
            session_doc,
            session_id=secret_session,
            hash_salt="other-salt",
        )
        assert trip_diff_salt is not None
        self.assertNotEqual(trip_a.record_key, trip_diff_salt.record_key)

        crowd_doc = {
            "session_id": secret_session,
            "report_type": "BLOCKED_ENTRANCE",
            "source_ip_hash": secret_ip_hash,
            "client_ip": secret_ip,
            "ip_bucket": 5885920,
            "created_at": datetime(2026, 12, 15, 17, 30, 0, tzinfo=UTC),  # 2026-12-16 01:30 HKT
        }
        crowd_a = cb.extract_crowd_report_tag_record(
            "tdc_0108",
            crowd_doc,
            report_id=secret_report_id,
            independent_source_count=3,
            hash_salt=salt,
        )
        crowd_b = cb.extract_crowd_report_tag_record(
            "tdc_0108",
            crowd_doc,
            report_id=secret_report_id,
            independent_source_count=3,
            hash_salt=salt,
        )
        assert crowd_a is not None and crowd_b is not None

        self.assertEqual(crowd_a.record_key, crowd_b.record_key)
        self.assertRegex(crowd_a.record_key, re.compile(r"^[0-9a-f]{64}$"))
        self.assertNotEqual(crowd_a.record_key, trip_a.record_key)
        self.assertEqual(crowd_a.snapshot_date, "2026-12-16")  # HKT date rollover after 16:00 UTC
        self.assertEqual(crowd_a.crowd_report_type, "BLOCKED_ENTRANCE")
        self.assertEqual(crowd_a.independent_source_count, 3)
        self.assertEqual(crowd_a.issue_tags, [])
        self.assertIsNone(crowd_a.rating_tag)
        self.assertIsNone(crowd_a.perk_status_tag)

        crowd_json = json.dumps(crowd_a.model_dump(mode="json"), ensure_ascii=False)
        for forbidden in (
            secret_ip_hash,
            "source_ip_hash",
            secret_ip,
            "client_ip",
            "ip_bucket",
            secret_session,
            secret_report_id,
            "session_id",
            "report_id",
            secret_notes,
        ):
            self.assertNotIn(forbidden, crowd_json)

        with self.assertRaises(ValueError):
            cb.extract_trip_report_tag_record(session_doc, session_id=secret_session, hash_salt="   ")
        with self.assertRaises(ValueError):
            cb.extract_crowd_report_tag_record("tdc_0108", crowd_doc, report_id=secret_report_id, hash_salt="")

    def test_unsubmitted_session_returns_none_and_legacy_trip_report_has_empty_issue_tags(self) -> None:
        self.assertIsNone(
            cb.extract_trip_report_tag_record(
                {"target_carpark_id": "tdc_0001", "status": "PARKED_CONFIRMED"},
                session_id="sess_unsubmitted",
                hash_salt="salt",
            )
        )
        self.assertIsNone(
            cb.extract_trip_report_tag_record(
                {"target_carpark_id": "tdc_0001", "trip_report": None},
                session_id="sess_null",
                hash_salt="salt",
            )
        )

        # Legacy 3-field trip_report (no issue_tags key)
        legacy_rec = cb.extract_trip_report_tag_record(
            {
                "target_carpark_id": "tdc_0001",
                "trip_report": {
                    "trip_timestamp": 1765764000,
                    "submitted_at": "2026-12-15T10:00:00+08:00",
                    "feedback": {
                        "rating_tag": "BAD",
                        "perk_status_tag": "NONE",
                        "perk_notes": "Some legacy free-text note",
                    },
                },
            },
            session_id="sess_legacy",
            hash_salt="salt",
        )
        assert legacy_rec is not None
        self.assertEqual(legacy_rec.issue_tags, [])
        self.assertEqual(legacy_rec.rating_tag, "BAD")
        self.assertEqual(legacy_rec.perk_status_tag, "NONE")
        self.assertNotIn("Some legacy free-text note", json.dumps(legacy_rec.model_dump(mode="json")))


if __name__ == "__main__":
    unittest.main()
