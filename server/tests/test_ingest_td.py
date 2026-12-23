import json
import unittest
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.ingest import td_carpark as td
from app.models import RegionSnapshot, SnapshotManifest
from main import create_app
from test_api import FakeRepository, FakeSnapshots

FIXTURES = Path(__file__).parent / "fixtures"
HKT = timezone(timedelta(hours=8))
NOW = datetime(2026, 11, 5, 22, 30, tzinfo=HKT).astimezone(UTC)
SOURCE_TS = datetime(2026, 11, 5, 14, 29, 30, tzinfo=UTC)


def _raw(name):
    return (FIXTURES / name).read_bytes()


def _load(name):
    return json.loads(_raw(name).decode("utf-8-sig"))


class FakeStore:
    def __init__(self, objects=None):
        self.objects = {k: (v, 1) for k, v in (objects or {}).items()}
        self.writes = []
        self.fail_on = set()

    def read(self, name):
        if name not in self.objects:
            return None, 0
        return self.objects[name]

    def write(self, name, data, if_generation_match):
        current = self.objects.get(name, (None, 0))[1]
        if name in self.fail_on or current != if_generation_match:
            raise td.PreconditionFailed(name)
        self.objects[name] = (data, current + 1)
        self.writes.append(name)
        return current + 1

    def list(self, prefix):
        return sorted((k, g) for k, (_, g) in self.objects.items() if k.startswith(prefix))

    def json(self, name):
        return json.loads(self.objects[name][0].decode("utf-8"))


class FakeFetcher:
    def __init__(self, vacancy=None, info=None, etag='"v1"', not_modified=False, fail=False):
        self.vacancy = vacancy if vacancy is not None else _raw("td_vacancy_sample.json")
        self.info = info if info is not None else _raw("td_info_sample.json")
        self.etag = etag
        self.not_modified = not_modified
        self.fail = fail
        self.calls = []

    def __call__(self, url, etag):
        self.calls.append((url, etag))
        if self.fail:
            raise td.FetchError("boom")
        if url == td.VACANCY_URL:
            if self.not_modified and etag == self.etag:
                return td.FetchResult(status=304, etag=etag)
            return td.FetchResult(200, self.vacancy, self.etag, SOURCE_TS)
        return td.FetchResult(200, self.info, '"i1"', SOURCE_TS)


class TransformTests(unittest.TestCase):
    def setUp(self):
        self.snapshot, self.stats = td.transform(
            _load("td_vacancy_sample.json"), _load("td_info_sample.json"), NOW, SOURCE_TS
        )
        self.by_id = {c["carpark_id"]: c for c in self.snapshot["carparks"]}

    def test_mapping_cases(self):
        self.assertEqual(self.by_id["tdc_a_fresh"]["vacancies"], 42)
        self.assertEqual(self.by_id["tdc_a_fresh"]["name"], "apm 停車場")
        self.assertEqual(self.by_id["tdc_a_fresh"]["region_id"], "KWUN_TONG")
        self.assertEqual(self.by_id["tdc_a_fresh"]["type"], "INDOOR")
        self.assertEqual(
            (self.by_id["tdc_a_fresh"]["lat"], self.by_id["tdc_a_fresh"]["lng"]),
            (22.31255, 114.22512),
        )
        self.assertEqual(self.by_id["tdc_b_full"]["vacancies"], 0)
        self.assertEqual(self.by_id["tdc_b_flag"]["vacancies"], -1)
        self.assertEqual(self.by_id["tdc_c_closed"]["vacancies"], -1)
        self.assertFalse(self.by_id["tdc_c_closed"]["is_open"])
        self.assertEqual(self.by_id["tdc_c_closed"]["region_id"], "CENTRAL_AND_WESTERN")
        self.assertEqual(self.by_id["tdc_a_stale"]["vacancies"], -1)
        self.assertTrue(self.by_id["tdc_a_stale"]["is_open"])

    def test_dropped_rows(self):
        for dropped in ("tdc_out_bbox", "tdc_no_info", "tdc_moto_only", "tdc_monthly_only"):
            self.assertNotIn(dropped, self.by_id)
        self.assertEqual(self.stats["in"], 9)
        self.assertEqual(self.stats["out"], 5)
        self.assertEqual(self.stats["bad_geo"], 1)
        self.assertEqual(self.stats["no_info"], 1)
        self.assertEqual(self.stats["no_private_hourly"], 2)
        self.assertEqual(self.stats["with_vacancy"], 2)

    def test_snapshot_validates_and_is_degraded_when_small(self):
        region = RegionSnapshot.model_validate(self.snapshot)
        self.assertEqual(region.region_id, "HK_TD")
        self.assertEqual(region.source_snapshot_ts, SOURCE_TS.isoformat())
        self.assertEqual(region.source_status, "degraded")  # < 300 carparks
        self.assertFalse(self.snapshot["is_demo"])

    def test_manifest_values_are_strings_and_validate(self):
        manifest = td.build_manifest(self.snapshot, None, include_demo=False)
        SnapshotManifest.model_validate(manifest)
        self.assertEqual(list(manifest["regions"]), ["HK_TD"])
        for value in manifest["regions"]["HK_TD"].values():
            self.assertIsInstance(value, str)
        self.assertFalse(manifest["is_demo"])

    def test_manifest_keeps_demo_region_only_when_asked(self):
        existing = {"regions": {"MK_DEMO": {"object": "regions/MK_DEMO/snapshot.json"}}}
        self.assertNotIn(
            "MK_DEMO", td.build_manifest(self.snapshot, existing, include_demo=False)["regions"]
        )
        kept = td.build_manifest(self.snapshot, existing, include_demo=True)
        self.assertEqual(kept["regions"]["MK_DEMO"]["object"], "regions/MK_DEMO/snapshot.json")
        SnapshotManifest.model_validate(kept)


class RunOnceTests(unittest.TestCase):
    """Job/CLI path now uses the shared lease/CAS protocol (app/shared_cache.py)."""

    def snapshot_of(self, store):
        return store.json(store.json(td.MANIFEST_OBJECT)["regions"]["HK_TD"]["object"])

    def test_first_run_leases_writes_immutable_snapshot_then_publishes(self):
        store = FakeStore()
        result = td.run_once(store, FakeFetcher(), now=NOW)
        self.assertEqual((result.exit_code, result.outcome), (0, "published"))
        self.assertEqual(store.writes[0], td.MANIFEST_OBJECT)  # lease (ifGenerationMatch=0)
        self.assertEqual(store.writes[-1], td.MANIFEST_OBJECT)  # publish (ifGenerationMatch=G1)
        self.assertTrue(any(w.startswith("regions/HK_TD/snapshots/") for w in store.writes))
        manifest = SnapshotManifest.model_validate(store.json(td.MANIFEST_OBJECT))
        self.assertIsNone(manifest.owner_token)
        self.assertEqual(manifest.sources["td_carpark"].etag, '"v1"')
        RegionSnapshot.model_validate(self.snapshot_of(store))
        self.assertNotIn(td.STATE_OBJECT, store.objects)  # old unmanaged state path retired

    def test_not_modified_only_advances_checked_at(self):
        store = FakeStore()
        fetcher = FakeFetcher(not_modified=True)
        td.run_once(store, fetcher, now=NOW)
        before = store.json(td.MANIFEST_OBJECT)
        later = NOW + timedelta(minutes=5)
        result = td.run_once(store, fetcher, now=later)
        after = store.json(td.MANIFEST_OBJECT)
        self.assertEqual(result.outcome, "published")
        self.assertEqual(after["regions"], before["regions"])  # source age unchanged
        self.assertEqual(after["checked_at"], later.isoformat())
        self.assertEqual(fetcher.calls[-1], (td.VACANCY_URL, '"v1"'))

    def test_same_hash_does_not_refetch_info_or_republish(self):
        store = FakeStore()
        td.run_once(store, FakeFetcher(etag='"a"'), now=NOW)
        pointer = store.json(td.MANIFEST_OBJECT)["regions"]["HK_TD"]
        fetcher = FakeFetcher(etag='"b"')
        td.run_once(store, fetcher, now=NOW + timedelta(minutes=2))
        self.assertEqual(len(fetcher.calls), 1)
        self.assertEqual(store.json(td.MANIFEST_OBJECT)["regions"]["HK_TD"], pointer)

    def test_existing_demo_region_is_preserved(self):
        demo = json.dumps(
            {"source": "DEMO", "is_demo": True,
             "regions": {"MK_DEMO": {"object": "regions/MK_DEMO/snapshot.json"}}}
        ).encode()
        store = FakeStore({td.MANIFEST_OBJECT: demo})
        td.run_once(store, FakeFetcher(), now=NOW)
        manifest = store.json(td.MANIFEST_OBJECT)
        self.assertEqual(sorted(manifest["regions"]), ["HK_TD", "MK_DEMO"])
        self.assertFalse(manifest["is_demo"])
        store = FakeStore({td.DEMO_REGION_OBJECT: b"{}"})
        td.run_once(store, FakeFetcher(), now=NOW, include_demo=True)
        self.assertIn("MK_DEMO", store.json(td.MANIFEST_OBJECT)["regions"])

    def test_lease_conflict_means_another_run_won(self):
        store = FakeStore()
        store.fail_on.add(td.MANIFEST_OBJECT)
        result = td.run_once(store, FakeFetcher(), now=NOW)
        self.assertEqual((result.exit_code, result.outcome), (0, "lost_lease"))
        self.assertEqual(store.writes, [])

    def test_fetch_failures_keep_snapshot_backoff_then_degrade(self):
        store = FakeStore()
        td.run_once(store, FakeFetcher(), now=NOW)
        good = store.json(td.MANIFEST_OBJECT)["regions"]["HK_TD"]["object"]
        t = NOW
        for attempt in (1, 2, 3):
            t += timedelta(hours=1)  # past any backoff
            result = td.run_once(store, FakeFetcher(fail=True), now=t)
            self.assertEqual(result.exit_code, 1)
            m = store.json(td.MANIFEST_OBJECT)
            self.assertEqual(m["regions"]["HK_TD"]["object"], good)
            self.assertEqual(m["sources"]["td_carpark"]["consecutive_failures"], attempt)
        self.assertEqual(m["regions"]["HK_TD"]["source_status"], "degraded")
        self.assertEqual(m["checked_at"], NOW.isoformat())  # failures never advance checked_at
        recovered = _load("td_vacancy_sample.json")
        recovered["car_park"][0]["vehicle_type"][0]["service_category"][0]["vacancy"] = 7
        td.run_once(store, FakeFetcher(vacancy=json.dumps(recovered).encode(), etag='"v9"'),
                    now=t + timedelta(hours=1))
        self.assertEqual(store.json(td.MANIFEST_OBJECT)["sources"]["td_carpark"]["consecutive_failures"], 0)


class ModuleEntryPointTests(unittest.TestCase):
    def test_python_m_runs_package_module(self):
        # `python -m` must use the module shared_cache imports, or its PreconditionFailed
        # handler misses the __main__ copy's exception (second Cloud Run Job run failed with 412).
        import runpy
        from unittest import mock

        with mock.patch.object(td, "main", return_value=0) as package_main:
            with self.assertRaises(SystemExit) as exit_info:
                runpy.run_module("app.ingest.td_carpark", run_name="__main__")
        package_main.assert_called_once_with()
        self.assertEqual(exit_info.exception.code, 0)


class PostIngestFlagsAndContentTypeTests(unittest.TestCase):
    def _capture_stdout_logs(self, buf):
        return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]

    def test_dry_run_rejects_with_history_and_with_context(self):
        for flag in ("--archive-raw", "--with-history", "--with-context"):
            with self.assertRaises(SystemExit) as exit_info:
                td.main(["--dry-run", flag])
            self.assertEqual(exit_info.exception.code, 2, flag)

    def test_with_history_and_with_context_run_in_order_on_success(self):
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        from unittest import mock

        from app import context_worker, history

        fake_store = FakeStore()
        order = []

        def fake_capture(store, *, include_demo=False):
            order.append(("history", store, include_demo))
            return SimpleNamespace(
                outcome="captured",
                slot=history.slot_for(NOW),
                regions={"HK_TD": "written"},
            )

        def fake_context(*, execute=False, store=None):
            order.append(("context", execute, store))
            return SimpleNamespace(
                history_write_outcome="written",
                failed_sources=[],
                warnings=[],
                summary=lambda: {"dry_run": False, "history_write_outcome": "written"},
            )

        buf = io.StringIO()
        with (
            mock.patch.object(td, "GcsObjectStore", return_value=fake_store),
            mock.patch.object(td, "run_once", return_value=td.RunResult(0, "published")),
            mock.patch.object(history, "capture_once", side_effect=fake_capture),
            mock.patch.object(context_worker, "run_context_worker_once", side_effect=fake_context),
            redirect_stdout(buf),
        ):
            code = td.main(["--bucket", "gs://test", "--with-history", "--with-context"])

        self.assertEqual(code, 0)
        self.assertEqual(order, [("history", fake_store, False), ("context", True, fake_store)])
        logs = self._capture_stdout_logs(buf)
        self.assertEqual([l["severity"] for l in logs], ["INFO", "INFO", "INFO"])
        self.assertEqual(logs[1]["task"], "history_capture")
        self.assertEqual(logs[2]["task"], "context_worker")

    def test_history_exception_warns_without_blocking_context_or_exit_code(self):
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        from unittest import mock

        from app import context_worker, history

        fake_store = FakeStore()
        ctx_called = []

        def fake_context(*, execute=False, store=None):
            ctx_called.append((execute, store))
            return SimpleNamespace(
                history_write_outcome="written",
                failed_sources=[],
                warnings=[],
                summary=lambda: {"dry_run": False},
            )

        buf = io.StringIO()
        with (
            mock.patch.object(td, "GcsObjectStore", return_value=fake_store),
            mock.patch.object(td, "run_once", return_value=td.RunResult(0, "published")),
            mock.patch.object(history, "capture_once", side_effect=RuntimeError("history boom")),
            mock.patch.object(context_worker, "run_context_worker_once", side_effect=fake_context),
            redirect_stdout(buf),
        ):
            code = td.main(["--bucket", "gs://test", "--with-history", "--with-context"])

        self.assertEqual(code, 0)
        self.assertEqual(ctx_called, [(True, fake_store)])
        logs = self._capture_stdout_logs(buf)
        self.assertEqual(logs[0]["severity"], "INFO")
        self.assertEqual((logs[1]["task"], logs[1]["severity"], logs[1]["outcome"]), ("history_capture", "WARNING", "exception"))
        self.assertIn("history boom", logs[1]["error"])
        self.assertEqual((logs[2]["task"], logs[2]["severity"]), ("context_worker", "INFO"))

    def test_history_region_failure_and_context_exception_warn_but_exit_zero(self):
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        from unittest import mock

        from app import context_worker, history

        fake_store = FakeStore()
        buf = io.StringIO()
        with (
            mock.patch.object(td, "GcsObjectStore", return_value=fake_store),
            mock.patch.object(td, "run_once", return_value=td.RunResult(0, "published")),
            mock.patch.object(
                history,
                "capture_once",
                return_value=SimpleNamespace(
                    outcome="captured",
                    slot=history.slot_for(NOW),
                    regions={"HK_TD": "failed:OSError"},
                ),
            ),
            mock.patch.object(context_worker, "run_context_worker_once", side_effect=RuntimeError("context boom")),
            redirect_stdout(buf),
        ):
            code = td.main(["--bucket", "gs://test", "--with-history", "--with-context"])

        self.assertEqual(code, 0)
        logs = self._capture_stdout_logs(buf)
        self.assertEqual(logs[0]["severity"], "INFO")
        self.assertEqual((logs[1]["task"], logs[1]["severity"]), ("history_capture", "WARNING"))
        self.assertEqual((logs[2]["task"], logs[2]["severity"], logs[2]["outcome"]), ("context_worker", "WARNING", "exception"))
        self.assertIn("context boom", logs[2]["error"])

    def test_context_history_write_failure_warns_but_exit_zero(self):
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        from unittest import mock

        from app import context_worker

        buf = io.StringIO()
        with (
            mock.patch.object(td, "GcsObjectStore", return_value=FakeStore()),
            mock.patch.object(td, "run_once", return_value=td.RunResult(0, "published")),
            mock.patch.object(
                context_worker,
                "run_context_worker_once",
                return_value=SimpleNamespace(
                    history_write_outcome="failed:OSError",
                    failed_sources=[],
                    warnings=[],
                    summary=lambda: {"history_write_outcome": "failed:OSError"},
                ),
            ),
            redirect_stdout(buf),
        ):
            code = td.main(["--bucket", "gs://test", "--with-context"])

        self.assertEqual(code, 0)
        logs = self._capture_stdout_logs(buf)
        self.assertEqual((logs[1]["task"], logs[1]["severity"]), ("context_worker", "WARNING"))

    def test_live_ingest_failure_skips_post_ingest_tasks(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        from app import context_worker, history

        buf = io.StringIO()
        with (
            mock.patch.object(td, "GcsObjectStore", return_value=FakeStore()),
            mock.patch.object(td, "run_once", return_value=td.RunResult(1, "failed")),
            mock.patch.object(history, "capture_once") as mock_hist,
            mock.patch.object(context_worker, "run_context_worker_once") as mock_ctx,
            redirect_stdout(buf),
        ):
            code = td.main(["--bucket", "gs://test", "--with-history", "--with-context"])

        self.assertEqual(code, 1)
        mock_hist.assert_not_called()
        mock_ctx.assert_not_called()

    def test_gcs_object_store_write_content_types(self):
        uploads = []

        class FakeBlob:
            def __init__(self, name):
                self.name = name
                self.cache_control = None
                self.generation = 7

            def upload_from_string(self, data, *, content_type, if_generation_match):
                uploads.append((self.name, content_type, if_generation_match, self.cache_control))

        class FakeBucket:
            def blob(self, name):
                return FakeBlob(name)

        class FakeGexc:
            PreconditionFailed = td.PreconditionFailed

        store = object.__new__(td.GcsObjectStore)
        store._gexc = FakeGexc
        store._bucket = FakeBucket()

        store.write("history/grid_occupancy/slot=0800.ndjson.gz", b"\x1f\x8b", 0)
        store.write("raw/meters.csv", b"a,b\n", 0)
        store.write("regions/HK_TD/snapshot.json", b"{}", 0)

        self.assertEqual(
            uploads,
            [
                ("history/grid_occupancy/slot=0800.ndjson.gz", "application/gzip", 0, "no-store"),
                ("raw/meters.csv", "text/csv", 0, "no-store"),
                ("regions/HK_TD/snapshot.json", "application/json", 0, "no-store"),
            ],
        )


class HttpFetchTests(unittest.TestCase):
    def test_backoff_retries_then_raises(self):
        sleeps = []
        with self.assertRaises(td.FetchError):
            td.http_fetch("http://127.0.0.1:9/never", attempts=4, timeout=0.2, sleep=sleeps.append)
        self.assertEqual(sleeps, [2, 2, 2])


class IngestedCardsTests(unittest.TestCase):
    def test_recommend_cards_from_td_snapshot_include_lat_lng(self):
        snapshot, _ = td.transform(
            _load("td_vacancy_sample.json"),
            _load("td_info_sample.json"),
            datetime.now(UTC),
            datetime.now(UTC),
        )
        region = RegionSnapshot.model_validate(snapshot)
        app = create_app(
            Settings(internal_api_key="k", gcs_state_bucket="unused"),
            repository=FakeRepository(),
            snapshots=FakeSnapshots([region]),
        )
        with TestClient(app) as client:
            response = client.post(
                "/v1/recommend-and-route",
                headers={"X-Internal-API-Key": "k"},
                json={
                    "session_id": "sess_td",
                    "origin_lat": 22.31,
                    "origin_lng": 114.22,
                    "dest_lat": 22.31255,
                    "dest_lng": 114.22512,
                },
            )
        self.assertEqual(response.status_code, 200)
        cards = response.json()["cards"]
        self.assertTrue(cards)
        by_id = {card["carpark_id"]: card for card in cards}
        self.assertIn("tdc_a_fresh", by_id)
        self.assertEqual(by_id["tdc_a_fresh"]["lat"], 22.31255)
        self.assertEqual(by_id["tdc_a_fresh"]["lng"], 114.22512)
        for card in cards:
            self.assertIsInstance(card["lat"], float)
            self.assertIsInstance(card["lng"], float)
