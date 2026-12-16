"""Offline unit and API tests for isolated Cloud Demo endpoints (DEC-025)."""

from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import Settings
from app.demo import (
    DEMO_REPORTS_COLLECTION,
    DEMO_SCENARIOS_COLLECTION,
    build_default_demo_scenario,
    resolve_demo_scenario,
    validate_scenario_id,
)
from app.firestore import FirestoreRepository
from main import create_app


class _FakeDocumentSnapshot:
    def __init__(self, doc_id: str, data: dict[str, Any] | None) -> None:
        self.id = doc_id
        self._data = data
        self.exists = data is not None

    def to_dict(self) -> dict[str, Any] | None:
        return dict(self._data) if self._data is not None else None


class _FakeDocumentRef:
    def __init__(self, store: dict[str, dict[str, Any]], doc_id: str) -> None:
        self._store = store
        self._doc_id = doc_id

    @property
    def id(self) -> str:
        return self._doc_id

    async def get(self) -> _FakeDocumentSnapshot:
        return _FakeDocumentSnapshot(self._doc_id, self._store.get(self._doc_id))

    async def set(self, data: dict[str, Any], merge: bool = False) -> None:
        if merge and self._doc_id in self._store:
            merged = dict(self._store[self._doc_id])
            merged.update(data)
            self._store[self._doc_id] = merged
        else:
            self._store[self._doc_id] = dict(data)


class _FakeCollectionRef:
    def __init__(self, client: "_RecordingFakeFirestoreClient", store: dict[str, dict[str, Any]]) -> None:
        self._client = client
        self._store = store

    def document(self, doc_id: str | None = None) -> _FakeDocumentRef:
        if doc_id is None:
            doc_id = self._client.next_auto_id()
        return _FakeDocumentRef(self._store, doc_id)


class _RecordingFakeFirestoreClient:
    def __init__(self, collections: dict[str, dict[str, dict[str, Any]]] | None = None) -> None:
        self.collections: dict[str, dict[str, dict[str, Any]]] = (
            collections if collections is not None else {}
        )
        self.accessed_collections: list[str] = []
        self._auto_counter = 0

    def next_auto_id(self) -> str:
        self._auto_counter += 1
        return f"auto_demo_{self._auto_counter}"

    def collection(self, name: str) -> _FakeCollectionRef:
        self.accessed_collections.append(name)
        return _FakeCollectionRef(self, self.collections.setdefault(name, {}))

    def close(self) -> None:
        return None


class _MemoryDemoFirestoreRepo(FirestoreRepository):
    def __init__(self, settings: Settings, client: _RecordingFakeFirestoreClient) -> None:
        self._settings = settings
        self._client = client  # type: ignore[assignment]


class _EmptySnapshots:
    async def load_regions(self) -> list[Any]:
        return []


def _build_client(
    collections: dict[str, dict[str, dict[str, Any]]] | None = None,
) -> tuple[TestClient, _RecordingFakeFirestoreClient, _MemoryDemoFirestoreRepo]:
    fake_client = _RecordingFakeFirestoreClient(collections)
    settings = Settings(internal_api_key="test-key", project_id="demo-project")
    repo = _MemoryDemoFirestoreRepo(settings, fake_client)
    app = create_app(
        settings,
        repository=repo,
        snapshots=_EmptySnapshots(),
        poi_catalog=object(),  # type: ignore[arg-type]
    )
    return TestClient(app), fake_client, repo


class DemoHelperUnitTests(unittest.TestCase):
    def test_builtin_default_scenario_is_fresh_copy_with_three_tiers(self) -> None:
        first = build_default_demo_scenario()
        second = build_default_demo_scenario()
        first["carpark_tags"]["CP_LANGHAM"][0]["label"] = "MUTATED"
        self.assertNotEqual(second["carpark_tags"]["CP_LANGHAM"][0]["label"], "MUTATED")
        self.assertTrue(second["is_demo"])
        self.assertEqual(second["source"], "builtin_fallback")
        self.assertIn("CP_LANGHAM", second["carpark_tags"])
        for slot_key in ("slot_0", "slot_1", "slot_2"):
            tags = second["slot_tags"][slot_key]
            self.assertEqual({tag["tier"] for tag in tags}, {1, 2, 3})
            self.assertTrue(all(tag["is_demo"] is True for tag in tags))

    def test_resolve_demo_scenario_forces_is_demo_and_source_for_firestore_doc(self) -> None:
        resolved = resolve_demo_scenario(
            "rainy_weekend",
            {
                "is_demo": False,
                "source": "tampered",
                "carpark_tags": {
                    "CP_LANGHAM": [{"tier": 1, "code": "DEMO_Q", "label": "入口排長龍", "is_demo": False}]
                },
                "slot_tags": {
                    "slot_0": [{"tier": 2, "code": "TIGHT_BAYS", "label": "柱位偏窄"}]
                },
            },
        )
        self.assertEqual(resolved["scenario_id"], "rainy_weekend")
        self.assertTrue(resolved["is_demo"])
        self.assertEqual(resolved["source"], "firestore")
        self.assertTrue(resolved["carpark_tags"]["CP_LANGHAM"][0]["is_demo"])
        self.assertTrue(resolved["slot_tags"]["slot_0"][0]["is_demo"])

    def test_validate_scenario_id_rejects_unsafe_values(self) -> None:
        for bad in ("", "a/b", "..", ".", "a..b", "__reserved__", "has space", "a" * 65):
            with self.assertRaises(ValueError):
                validate_scenario_id(bad)


class DemoApiTests(unittest.TestCase):
    HEADERS = {"X-Internal-API-Key": "test-key"}

    def test_demo_endpoints_require_internal_api_key(self) -> None:
        client, _, _ = _build_client()
        with client:
            self.assertEqual(client.get("/v1/demo/scenarios").status_code, 401)
            self.assertEqual(
                client.get("/v1/demo/scenarios", headers={"X-Internal-API-Key": "wrong"}).status_code,
                401,
            )
            report_body = {
                "session_id": "demo_sess_1",
                "carpark_id": "CP_LANGHAM",
                "trip_timestamp": 1791823900,
                "rating_tag": "GOOD",
                "perk_status_tag": "VALID",
            }
            self.assertEqual(client.post("/v1/demo/reports", json=report_body).status_code, 401)
            self.assertEqual(
                client.post(
                    "/v1/demo/reports",
                    headers={"X-Internal-API-Key": "wrong"},
                    json=report_body,
                ).status_code,
                401,
            )

    def test_get_demo_scenarios_returns_firestore_doc_with_forced_is_demo(self) -> None:
        client, fake_client, _ = _build_client(
            {
                DEMO_SCENARIOS_COLLECTION: {
                    "default": {
                        "scenario_id": "default",
                        "is_demo": False,
                        "source": "manual_seed",
                        "context_override": {"weather": "RAINING", "is_holiday": False},
                        "carpark_tags": {
                            "CP_LANGHAM": [
                                {
                                    "tier": 1,
                                    "code": "DEMO_ENTRANCE_QUEUE",
                                    "label": "入口排長龍",
                                    "is_demo": False,
                                }
                            ]
                        },
                        "slot_tags": {
                            "slot_0": [{"tier": 3, "code": "DEMO_PERK", "label": "消費免費泊車2小時"}]
                        },
                    }
                }
            }
        )
        with client:
            resp = client.get("/v1/demo/scenarios", headers=self.HEADERS)
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(payload["scenario_id"], "default")
        self.assertIs(payload["is_demo"], True)
        self.assertEqual(payload["source"], "firestore")
        self.assertIs(payload["carpark_tags"]["CP_LANGHAM"][0]["is_demo"], True)
        self.assertIs(payload["slot_tags"]["slot_0"][0]["is_demo"], True)
        self.assertEqual(fake_client.accessed_collections, [DEMO_SCENARIOS_COLLECTION])

    def test_get_demo_scenarios_falls_back_when_missing_or_empty(self) -> None:
        for collections in (
            {},
            {DEMO_SCENARIOS_COLLECTION: {"default": {}}},
        ):
            client, fake_client, _ = _build_client(collections)
            with client:
                resp = client.get("/v1/demo/scenarios", headers=self.HEADERS)
            self.assertEqual(resp.status_code, 200)
            payload = resp.json()
            self.assertEqual(payload["scenario_id"], "default")
            self.assertIs(payload["is_demo"], True)
            self.assertEqual(payload["source"], "builtin_fallback")
            self.assertIn("context_override", payload)
            self.assertIn("CP_LANGHAM", payload["carpark_tags"])
            self.assertEqual(
                {tag["tier"] for tag in payload["carpark_tags"]["CP_LANGHAM"]},
                {1, 2, 3},
            )
            for slot_key in ("slot_0", "slot_1", "slot_2"):
                tags = payload["slot_tags"][slot_key]
                self.assertEqual({tag["tier"] for tag in tags}, {1, 2, 3})
                for tag in tags:
                    self.assertIn("code", tag)
                    self.assertIn("label", tag)
                    self.assertIs(tag["is_demo"], True)
            self.assertEqual(fake_client.accessed_collections, [DEMO_SCENARIOS_COLLECTION])

    def test_get_demo_scenarios_rejects_unsafe_scenario_id(self) -> None:
        client, fake_client, _ = _build_client()
        with client:
            for bad in ("a/b", "..", ".", "", "__bad__", "a b"):
                resp = client.get(
                    "/v1/demo/scenarios",
                    headers=self.HEADERS,
                    params={"scenario_id": bad},
                )
                self.assertEqual(resp.status_code, 422, msg=f"expected 422 for {bad!r}")
        self.assertEqual(fake_client.accessed_collections, [])

    def test_post_demo_reports_writes_only_demo_reports_and_forces_is_demo(self) -> None:
        client, fake_client, repo = _build_client(
            {
                "carpark_pain_points": {"CP_LANGHAM": {"recent_independent_report_sources": 0}},
                "active_sessions": {},
            }
        )
        with patch.dict(
            sys.modules,
            {
                "google.cloud.bigquery": None,
                "app.history_bq": None,
                "app.context_bq": None,
            },
        ):
            with client:
                resp = client.post(
                    "/v1/demo/reports",
                    headers=self.HEADERS,
                    json={
                        "session_id": "demo_sess_1",
                        "carpark_id": "CP_LANGHAM",
                        "scenario_id": "rainy_hk",
                        "trip_timestamp": 1791823900,
                        "rating_tag": "BAD",
                        "perk_status_tag": "INVALID",
                        "perk_notes": "商場免費泊車只限平日",
                        "issue_tags": ["入口排長龍", "柱位偏窄", "入口排長龍"],
                    },
                )
                omitted_notes_resp = client.post(
                    "/v1/demo/reports",
                    headers=self.HEADERS,
                    json={
                        "session_id": "demo_sess_2",
                        "carpark_id": "CP_REAL_1",
                        "trip_timestamp": 1791823901,
                        "rating_tag": "GOOD",
                        "perk_status_tag": "NONE",
                    },
                )

        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        self.assertEqual(body["status"], "ok")
        self.assertIs(body["is_demo"], True)
        self.assertTrue(body["report_id"])

        self.assertEqual(omitted_notes_resp.status_code, 201)

        stored_docs = fake_client.collections[DEMO_REPORTS_COLLECTION]
        self.assertEqual(len(stored_docs), 2)
        first_doc = stored_docs[body["report_id"]]
        self.assertIs(first_doc["is_demo"], True)
        self.assertEqual(first_doc["scenario_id"], "rainy_hk")
        self.assertEqual(first_doc["issue_tags"], ["入口排長龍", "柱位偏窄"])
        self.assertIsNotNone(first_doc["created_at"].tzinfo)
        self.assertEqual(first_doc["created_at"].tzinfo, UTC)

        second_doc = stored_docs[omitted_notes_resp.json()["report_id"]]
        self.assertEqual(second_doc["scenario_id"], "default")
        self.assertEqual(second_doc["perk_notes"], "")
        self.assertEqual(second_doc["issue_tags"], [])
        self.assertIs(second_doc["is_demo"], True)

        # Hard isolation guarantee: only demo_reports was touched.
        self.assertEqual(
            fake_client.accessed_collections,
            [DEMO_REPORTS_COLLECTION, DEMO_REPORTS_COLLECTION],
        )
        self.assertEqual(
            fake_client.collections["carpark_pain_points"],
            {"CP_LANGHAM": {"recent_independent_report_sources": 0}},
        )
        self.assertEqual(fake_client.collections["active_sessions"], {})
        self.assertNotIn("reports", fake_client.collections)
        self.assertNotIn("virtual_locks", fake_client.collections)
        self.assertNotIn("carpark_capacity", fake_client.collections)

        # Direct repository call cannot bypass server-forced is_demo=True.
        direct_result = asyncio.run(
            repo.create_demo_report(
                {
                    "session_id": "demo_sess_3",
                    "carpark_id": "CP_LANGHAM",
                    "scenario_id": "default",
                    "trip_timestamp": 1791823902,
                    "rating_tag": "OK",
                    "perk_status_tag": "NONE",
                    "perk_notes": None,
                    "issue_tags": ["斜路急彎"],
                    "is_demo": False,
                }
            )
        )
        self.assertIs(stored_docs[direct_result["report_id"]]["is_demo"], True)

    def test_post_demo_reports_validation_errors(self) -> None:
        client, fake_client, _ = _build_client()
        base = {
            "session_id": "demo_sess_1",
            "carpark_id": "CP_LANGHAM",
            "trip_timestamp": 1791823900,
            "rating_tag": "BAD",
            "perk_status_tag": "NONE",
        }
        invalid_payloads: list[dict[str, Any]] = [
            {**base, "issue_tags": ["t1", "t2", "t3", "t4"]},
            {**base, "issue_tags": [""]},
            {**base, "issue_tags": ["   "]},
            {**base, "issue_tags": ["x" * 33]},
            {**base, "session_id": "bad/id"},
            {**base, "session_id": "   "},
            {**base, "carpark_id": "bad/cp"},
            {**base, "carpark_id": "   "},
            {**base, "scenario_id": "a..b"},
            {**base, "trip_timestamp": 100},
            {**base, "perk_notes": "n" * 141},
            {**base, "unexpected": True},
        ]
        with client:
            for payload in invalid_payloads:
                resp = client.post("/v1/demo/reports", headers=self.HEADERS, json=payload)
                self.assertEqual(resp.status_code, 422, msg=f"expected 422 for {payload!r}")
        self.assertEqual(fake_client.accessed_collections, [])

    def test_trip_report_backward_compatibility_with_issue_tags(self) -> None:
        now = datetime.now(UTC)
        client, fake_client, _ = _build_client(
            {
                "active_sessions": {
                    "sess_legacy": {
                        "status": "PARKED_CONFIRMED",
                        "ratable": True,
                        "expire_at": now + timedelta(hours=12),
                    },
                    "sess_with_tags": {
                        "status": "PARKED_CONFIRMED",
                        "ratable": True,
                        "expire_at": now + timedelta(hours=12),
                    },
                    "sess_too_many": {
                        "status": "PARKED_CONFIRMED",
                        "ratable": True,
                        "expire_at": now + timedelta(hours=12),
                    },
                }
            }
        )
        with client:
            legacy_resp = client.post(
                "/v1/feedback/trip-report",
                headers=self.HEADERS,
                json={
                    "session_id": "sess_legacy",
                    "trip_timestamp": 1791823900,
                    "feedback": {
                        "rating_tag": "GOOD",
                        "perk_status_tag": "VALID",
                        "perk_notes": "",
                    },
                },
            )
            self.assertEqual(legacy_resp.status_code, 200)

            tags_resp = client.post(
                "/v1/feedback/trip-report",
                headers=self.HEADERS,
                json={
                    "session_id": "sess_with_tags",
                    "trip_timestamp": 1791823901,
                    "feedback": {
                        "rating_tag": "OK",
                        "perk_status_tag": "NONE",
                        "perk_notes": "入口略窄",
                        "issue_tags": ["NARROW_ENTRANCE", "TIGHT_BAYS"],
                    },
                },
            )
            self.assertEqual(tags_resp.status_code, 200)

            too_many_resp = client.post(
                "/v1/feedback/trip-report",
                headers=self.HEADERS,
                json={
                    "session_id": "sess_too_many",
                    "trip_timestamp": 1791823902,
                    "feedback": {
                        "rating_tag": "BAD",
                        "perk_status_tag": "NONE",
                        "perk_notes": "",
                        "issue_tags": [
                            "NARROW_ENTRANCE",
                            "STEEP_OR_NARROW_RAMP",
                            "LOW_HEIGHT_LIMIT",
                            "TIGHT_BAYS",
                        ],
                    },
                },
            )
            self.assertEqual(too_many_resp.status_code, 422)

        sessions = fake_client.collections["active_sessions"]
        self.assertEqual(sessions["sess_legacy"]["trip_report"]["feedback"]["issue_tags"], [])
        self.assertEqual(
            sessions["sess_with_tags"]["trip_report"]["feedback"]["issue_tags"],
            ["NARROW_ENTRANCE", "TIGHT_BAYS"],
        )
        self.assertNotIn("trip_report", sessions["sess_too_many"])


if __name__ == "__main__":
    unittest.main()
