"""Offline unit tests for Phase 2a context_tags contract and TripReportFeedback."""

from __future__ import annotations

import asyncio
import unittest
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.context_sources import (
    HKT,
    SOURCE_TD_SPECIAL_TRAFFIC,
    ContextSourceEnvelope,
    ContextSourceStatus,
    TdSpecialTrafficPayload,
    TdTrafficIncident,
    unavailable_envelope,
)
from app.context_tags import (
    ISSUE_TAG_METADATA,
    LABEL_CJK_RE,
    LIVE_TAG_NEARBY_INCIDENT,
    LIVE_TAG_NEARBY_JAM,
    LIVE_TAG_SUSPECTED_BLOCKED,
    ContextTag,
    IssueTagCode,
    TagLayer,
    TagPriority,
    TagSeverity,
    build_nearby_incident_tag,
    build_suspected_blocked_tag,
    compute_traffic_adjustment,
)
from app.firestore import FirestoreRepository
from app.models import TripReportFeedback, TripReportRequest
from main import create_app

NOW_HKT = datetime(2026, 12, 15, 11, 30, 0, tzinfo=HKT)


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
    def __init__(self, store: dict[str, dict[str, Any]]) -> None:
        self._store = store

    def document(self, doc_id: str) -> _FakeDocumentRef:
        return _FakeDocumentRef(self._store, doc_id)


class _FakeFirestoreClient:
    def __init__(self, collections: dict[str, dict[str, dict[str, Any]]] | None = None) -> None:
        self._collections = collections if collections is not None else {}

    def collection(self, name: str) -> _FakeCollectionRef:
        return _FakeCollectionRef(self._collections.setdefault(name, {}))

    def close(self) -> None:
        return None


class _MemoryTripFirestoreRepo(FirestoreRepository):
    def __init__(self, settings: Settings, client: _FakeFirestoreClient) -> None:
        self._settings = settings
        self._client = client


class _RecordingTripRepo:
    def __init__(self) -> None:
        self.submissions: list[tuple[str, int, dict[str, Any]]] = []

    async def close(self) -> None:
        return None

    async def submit_trip_report(
        self, session_id: str, trip_timestamp: int, feedback: dict[str, Any]
    ) -> None:
        self.submissions.append((session_id, trip_timestamp, feedback))


class _EmptySnapshots:
    async def load_regions(self) -> list[Any]:
        return []


def _make_live_tag(
    code: str,
    *,
    label: str = "附近有意外",
    expires_at: datetime | None = None,
    layer: TagLayer = TagLayer.LIVE,
    priority: TagPriority = TagPriority.P0,
    severity: TagSeverity = TagSeverity.CRITICAL,
) -> ContextTag:
    obs = NOW_HKT - timedelta(minutes=5)
    exp = expires_at if expires_at is not None else NOW_HKT + timedelta(minutes=10)
    return ContextTag(
        code=code,
        label=label,
        layer=layer,
        priority=priority,
        severity=severity,
        detail="測試標籤說明。",
        observed_at=obs,
        expires_at=exp,
    )


class IssueTagMetadataTests(unittest.TestCase):
    def test_nine_core_issue_tags_have_valid_cjk_labels_and_severities(self) -> None:
        expected = {
            IssueTagCode.NARROW_ENTRANCE: ("入口偏窄", TagSeverity.WARNING),
            IssueTagCode.STEEP_OR_NARROW_RAMP: ("斜路窄彎", TagSeverity.WARNING),
            IssueTagCode.LOW_HEIGHT_LIMIT: ("限高較低", TagSeverity.WARNING),
            IssueTagCode.HARD_TO_FIND_ENTRANCE: ("入口難搵", TagSeverity.INFO),
            IssueTagCode.TIGHT_BAYS: ("車位偏窄", TagSeverity.INFO),
            IssueTagCode.EXIT_QUEUE_SLOW: ("出閘易塞", TagSeverity.INFO),
            IssueTagCode.PAYMENT_FRICTION: ("繳費不便", TagSeverity.INFO),
            IssueTagCode.SUSPECTED_OCCUPIED: ("疑似霸位", TagSeverity.WARNING),
            IssueTagCode.POOR_SIGNAL_INDOOR: ("場內無訊號", TagSeverity.INFO),
        }
        self.assertEqual(len(IssueTagCode), 9)
        self.assertEqual(set(ISSUE_TAG_METADATA.keys()), set(IssueTagCode))
        for code, (expected_label, expected_severity) in expected.items():
            meta = ISSUE_TAG_METADATA[code]
            self.assertEqual(meta.label, expected_label)
            self.assertEqual(meta.severity, expected_severity)
            self.assertRegex(meta.label, LABEL_CJK_RE)
            self.assertTrue(2 <= len(meta.label) <= 5)


class ContextTagModelTests(unittest.TestCase):
    def test_context_tag_requires_aware_timestamps_and_valid_expiry_order(self) -> None:
        tag = ContextTag(
            code="NARROW_ENTRANCE",
            label="入口偏窄",
            layer=TagLayer.STATIC,
            priority=TagPriority.P2,
            severity=TagSeverity.WARNING,
            detail="通道偏窄。",
            observed_at=NOW_HKT - timedelta(hours=1),
            expires_at=NOW_HKT + timedelta(hours=1),
        )
        self.assertTrue(tag.is_active(NOW_HKT))
        self.assertFalse(tag.is_active(NOW_HKT + timedelta(hours=1)))
        self.assertFalse(tag.is_active(NOW_HKT + timedelta(hours=2)))
        with self.assertRaises(ValueError):
            tag.is_active(datetime(2026, 12, 15, 11, 30, 0))

        # Equal observed_at and expires_at is allowed, and already inactive at expires_at.
        zero_ttl = ContextTag(
            code="NARROW_ENTRANCE",
            label="入口偏窄",
            layer=TagLayer.STATIC,
            priority=TagPriority.P2,
            severity=TagSeverity.WARNING,
            detail="通道偏窄。",
            observed_at=NOW_HKT,
            expires_at=NOW_HKT,
        )
        self.assertFalse(zero_ttl.is_active(NOW_HKT))

        # Naive timestamps rejected.
        with self.assertRaises(ValidationError):
            ContextTag(
                code="NARROW_ENTRANCE",
                label="入口偏窄",
                layer=TagLayer.STATIC,
                priority=TagPriority.P2,
                severity=TagSeverity.WARNING,
                detail="通道偏窄。",
                observed_at=datetime(2026, 12, 15, 11, 0, 0),
                expires_at=NOW_HKT + timedelta(hours=1),
            )
        with self.assertRaises(ValidationError):
            ContextTag(
                code="NARROW_ENTRANCE",
                label="入口偏窄",
                layer=TagLayer.STATIC,
                priority=TagPriority.P2,
                severity=TagSeverity.WARNING,
                detail="通道偏窄。",
                observed_at=NOW_HKT,
                expires_at=datetime(2026, 12, 15, 12, 0, 0),
            )

        # expires_at earlier than observed_at rejected.
        with self.assertRaises(ValidationError):
            ContextTag(
                code="NARROW_ENTRANCE",
                label="入口偏窄",
                layer=TagLayer.STATIC,
                priority=TagPriority.P2,
                severity=TagSeverity.WARNING,
                detail="通道偏窄。",
                observed_at=NOW_HKT,
                expires_at=NOW_HKT - timedelta(seconds=1),
            )

        # Extra fields and non-2..5-CJK labels rejected.
        with self.assertRaises(ValidationError):
            ContextTag(
                code="NARROW_ENTRANCE",
                label="入口偏窄",
                layer=TagLayer.STATIC,
                priority=TagPriority.P2,
                severity=TagSeverity.WARNING,
                detail="通道偏窄。",
                observed_at=NOW_HKT,
                expires_at=NOW_HKT + timedelta(hours=1),
                unexpected="nope",
            )
        for bad_label in ("窄", "超過五個中文字", "Narrow"):
            with self.assertRaises(ValidationError):
                ContextTag(
                    code="NARROW_ENTRANCE",
                    label=bad_label,
                    layer=TagLayer.STATIC,
                    priority=TagPriority.P2,
                    severity=TagSeverity.WARNING,
                    detail="通道偏窄。",
                    observed_at=NOW_HKT,
                    expires_at=NOW_HKT + timedelta(hours=1),
                )


class Layer3LiveTagBuildersTests(unittest.TestCase):
    def test_build_suspected_blocked_tag(self) -> None:
        single_source_doc = {
            "crowd_warning": True,
            "recent_independent_report_sources": 1,
            "updated_at": NOW_HKT - timedelta(minutes=10),
            "crowd_window_expires_at": NOW_HKT + timedelta(minutes=50),
        }
        tag1 = build_suspected_blocked_tag(single_source_doc, now=NOW_HKT)
        assert tag1 is not None
        self.assertEqual(tag1.code, LIVE_TAG_SUSPECTED_BLOCKED)
        self.assertEqual(tag1.label, "疑似受阻")
        self.assertEqual(tag1.layer, TagLayer.LIVE)
        self.assertEqual(tag1.priority, TagPriority.P0)
        self.assertEqual(tag1.severity, TagSeverity.WARNING)
        self.assertTrue(tag1.is_active(NOW_HKT))

        two_source_doc = {
            "crowd_warning": True,
            "recent_independent_report_sources": 2,
            "updated_at": (NOW_HKT - timedelta(minutes=5)).isoformat(),
            "crowd_window_expires_at": (NOW_HKT + timedelta(minutes=55)).isoformat(),
        }
        tag2 = build_suspected_blocked_tag(two_source_doc, now=NOW_HKT)
        assert tag2 is not None
        self.assertEqual(tag2.severity, TagSeverity.CRITICAL)
        self.assertEqual(tag2.priority, TagPriority.P0)

        expired_doc = {
            "crowd_warning": True,
            "recent_independent_report_sources": 2,
            "updated_at": NOW_HKT - timedelta(minutes=70),
            "crowd_window_expires_at": NOW_HKT - timedelta(minutes=10),
        }
        self.assertIsNone(build_suspected_blocked_tag(expired_doc, now=NOW_HKT))

        boundary_expired = dict(single_source_doc, crowd_window_expires_at=NOW_HKT)
        self.assertIsNone(build_suspected_blocked_tag(boundary_expired, now=NOW_HKT))

        for bad_doc in (
            None,
            {},
            {"crowd_warning": True, "recent_independent_report_sources": 1},
            {"crowd_warning": False, "recent_independent_report_sources": 2, "updated_at": NOW_HKT, "crowd_window_expires_at": NOW_HKT + timedelta(minutes=10)},
            {"crowd_warning": True, "recent_independent_report_sources": 0, "updated_at": NOW_HKT, "crowd_window_expires_at": NOW_HKT + timedelta(minutes=10)},
            {"crowd_warning": True, "recent_independent_report_sources": True, "updated_at": NOW_HKT, "crowd_window_expires_at": NOW_HKT + timedelta(minutes=10)},
            {"crowd_warning": True, "recent_independent_report_sources": 1, "updated_at": datetime(2026, 12, 15, 11, 0), "crowd_window_expires_at": NOW_HKT + timedelta(minutes=10)},
        ):
            self.assertIsNone(build_suspected_blocked_tag(bad_doc, now=NOW_HKT))

    def test_build_nearby_incident_tag_method_b_three_state(self) -> None:
        active_payload = TdSpecialTrafficPayload(
            incidents=[
                TdTrafficIncident(
                    msg_id="INC-1",
                    headline="告士打道西行交通意外",
                    text="告士打道西行近演藝學院部分行車線封閉。",
                    reference_date=NOW_HKT - timedelta(minutes=3),
                    status="ACTIVE",
                )
            ],
            incident_count=1,
        )
        ok_env = ContextSourceEnvelope(
            source_id=SOURCE_TD_SPECIAL_TRAFFIC,
            status=ContextSourceStatus.OK,
            observed_at=NOW_HKT - timedelta(minutes=3),
            expires_at=NOW_HKT + timedelta(minutes=12),
            payload=active_payload,
        )
        tag = build_nearby_incident_tag(ok_env, now=NOW_HKT)
        assert tag is not None
        self.assertEqual(tag.code, LIVE_TAG_NEARBY_INCIDENT)
        self.assertEqual(tag.label, "附近有意外")
        self.assertEqual(tag.layer, TagLayer.LIVE)
        self.assertEqual(tag.priority, TagPriority.P0)
        self.assertEqual(tag.severity, TagSeverity.CRITICAL)
        self.assertIn("告士打道西行交通意外", tag.detail)

        override_tag = build_nearby_incident_tag(
            ok_env, now=NOW_HKT, matched_headline="軒尼詩道突發封路"
        )
        assert override_tag is not None
        self.assertIn("軒尼詩道突發封路", override_tag.detail)

        empty_ok_env = ContextSourceEnvelope(
            source_id=SOURCE_TD_SPECIAL_TRAFFIC,
            status=ContextSourceStatus.OK,
            observed_at=NOW_HKT - timedelta(minutes=1),
            expires_at=NOW_HKT + timedelta(minutes=14),
            payload=TdSpecialTrafficPayload(incidents=[], incident_count=0),
        )
        self.assertIsNone(build_nearby_incident_tag(empty_ok_env, now=NOW_HKT))

        # Expired OK envelope -> resolve_status returns STALE -> None.
        self.assertIsNone(
            build_nearby_incident_tag(ok_env, now=NOW_HKT + timedelta(minutes=12))
        )

        # Explicit STALE envelope -> None even if expires_at > now.
        stale_env = ContextSourceEnvelope(
            source_id=SOURCE_TD_SPECIAL_TRAFFIC,
            status=ContextSourceStatus.STALE,
            observed_at=NOW_HKT - timedelta(minutes=3),
            expires_at=NOW_HKT + timedelta(minutes=12),
            payload=active_payload,
        )
        self.assertIsNone(build_nearby_incident_tag(stale_env, now=NOW_HKT))

        # UNAVAILABLE envelope -> None.
        unavail_env = unavailable_envelope(SOURCE_TD_SPECIAL_TRAFFIC)
        self.assertIsNone(build_nearby_incident_tag(unavail_env, now=NOW_HKT))
        self.assertIsNone(build_nearby_incident_tag(None, now=NOW_HKT))

    def test_compute_traffic_adjustment_and_cap(self) -> None:
        self.assertEqual(compute_traffic_adjustment([], now=NOW_HKT), 0)

        incident_tag = _make_live_tag(LIVE_TAG_NEARBY_INCIDENT, label="附近有意外")
        jam_tag = _make_live_tag(LIVE_TAG_NEARBY_JAM, label="附近擠塞", severity=TagSeverity.WARNING)
        blocked_tag = _make_live_tag(LIVE_TAG_SUSPECTED_BLOCKED, label="疑似受阻")

        self.assertEqual(compute_traffic_adjustment([incident_tag], now=NOW_HKT), -10)
        self.assertEqual(compute_traffic_adjustment([jam_tag], now=NOW_HKT), -5)
        self.assertEqual(compute_traffic_adjustment([incident_tag, jam_tag], now=NOW_HKT), -15)
        self.assertEqual(
            compute_traffic_adjustment([incident_tag, incident_tag, jam_tag], now=NOW_HKT),
            -15,
        )
        self.assertEqual(compute_traffic_adjustment([blocked_tag], now=NOW_HKT), 0)

        expired_incident = _make_live_tag(
            LIVE_TAG_NEARBY_INCIDENT,
            label="附近有意外",
            expires_at=NOW_HKT,
        )
        self.assertEqual(
            compute_traffic_adjustment([expired_incident, jam_tag], now=NOW_HKT),
            -5,
        )
        self.assertEqual(compute_traffic_adjustment([expired_incident], now=NOW_HKT), 0)


class TripReportCompatibilityTests(unittest.TestCase):
    def test_pydantic_trip_report_backward_compat_and_validation(self) -> None:
        legacy_req = TripReportRequest.model_validate(
            {
                "session_id": "sess_legacy_1",
                "trip_timestamp": 1791823900,
                "feedback": {
                    "rating_tag": "GOOD",
                    "perk_status_tag": "VALID",
                    "perk_notes": "",
                },
            }
        )
        self.assertEqual(legacy_req.feedback.issue_tags, [])
        self.assertEqual(
            legacy_req.feedback.model_dump(),
            {
                "rating_tag": "GOOD",
                "perk_status_tag": "VALID",
                "perk_notes": "",
                "issue_tags": [],
            },
        )

        new_req = TripReportRequest.model_validate(
            {
                "session_id": "sess_new_1",
                "trip_timestamp": 1791823900,
                "feedback": {
                    "rating_tag": "BAD",
                    "perk_status_tag": "NONE",
                    "perk_notes": "入口窄",
                    "issue_tags": ["NARROW_ENTRANCE", "TIGHT_BAYS", "NARROW_ENTRANCE"],
                },
            }
        )
        self.assertEqual(
            new_req.feedback.issue_tags,
            [IssueTagCode.NARROW_ENTRANCE, IssueTagCode.TIGHT_BAYS],
        )

        # > 3 tags rejected.
        with self.assertRaises(ValidationError):
            TripReportFeedback.model_validate(
                {
                    "rating_tag": "BAD",
                    "perk_status_tag": "NONE",
                    "perk_notes": "",
                    "issue_tags": [
                        "NARROW_ENTRANCE",
                        "STEEP_OR_NARROW_RAMP",
                        "LOW_HEIGHT_LIMIT",
                        "TIGHT_BAYS",
                    ],
                }
            )

        # Unknown enum code rejected.
        with self.assertRaises(ValidationError):
            TripReportFeedback.model_validate(
                {
                    "rating_tag": "BAD",
                    "perk_status_tag": "NONE",
                    "perk_notes": "",
                    "issue_tags": ["UNKNOWN_CODE"],
                }
            )

        # Unknown extra key rejected.
        with self.assertRaises(ValidationError):
            TripReportFeedback.model_validate(
                {
                    "rating_tag": "GOOD",
                    "perk_status_tag": "NONE",
                    "perk_notes": "",
                    "extra_field": "bad",
                }
            )

    def test_firestore_submit_trip_report_accepts_legacy_and_new_payloads(self) -> None:
        now = datetime.now(UTC)
        sessions = {
            "sess_old": {
                "status": "PARKED_CONFIRMED",
                "ratable": True,
                "expire_at": now + timedelta(hours=12),
            },
            "sess_new": {
                "status": "PARKED_CONFIRMED",
                "ratable": True,
                "expire_at": now + timedelta(hours=12),
            },
        }
        fake_client = _FakeFirestoreClient({"active_sessions": sessions})
        repo = _MemoryTripFirestoreRepo(
            Settings(internal_api_key="test-key", project_id="demo"),
            fake_client,
        )

        async def run_checks() -> None:
            # Legacy 3-field payload works and normalizes issue_tags to [].
            await repo.submit_trip_report(
                "sess_old",
                1791823900,
                {
                    "rating_tag": "GOOD",
                    "perk_status_tag": "VALID",
                    "perk_notes": "",
                },
            )
            self.assertEqual(
                sessions["sess_old"]["trip_report"]["feedback"],
                {
                    "rating_tag": "GOOD",
                    "perk_status_tag": "VALID",
                    "perk_notes": "",
                    "issue_tags": [],
                },
            )

            # New payload with issue_tags deduplicates preserving order and stores plain strings.
            await repo.submit_trip_report(
                "sess_new",
                1791823900,
                {
                    "rating_tag": "OK",
                    "perk_status_tag": "NONE",
                    "perk_notes": "有少少窄",
                    "issue_tags": ["EXIT_QUEUE_SLOW", "NARROW_ENTRANCE", "EXIT_QUEUE_SLOW"],
                },
            )
            stored = sessions["sess_new"]["trip_report"]["feedback"]
            self.assertEqual(stored["issue_tags"], ["EXIT_QUEUE_SLOW", "NARROW_ENTRANCE"])
            self.assertTrue(all(type(item) is str for item in stored["issue_tags"]))

        asyncio.run(run_checks())

        sessions["sess_reject"] = {
            "status": "PARKED_CONFIRMED",
            "ratable": True,
            "expire_at": now + timedelta(hours=12),
        }
        invalid_payloads: list[dict[str, Any]] = [
            {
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
            {
                "rating_tag": "BAD",
                "perk_status_tag": "NONE",
                "perk_notes": "",
                "issue_tags": ["NOT_A_REAL_TAG"],
            },
            {
                "rating_tag": "BAD",
                "perk_status_tag": "NONE",
                "perk_notes": "",
                "issue_tags": "NARROW_ENTRANCE",
            },
            {
                "rating_tag": "BAD",
                "perk_status_tag": "NONE",
                "perk_notes": "",
                "issue_tags": [123],
            },
            {
                "rating_tag": "GOOD",
                "perk_status_tag": "NONE",
                "perk_notes": "",
                "unknown_key": True,
            },
        ]
        for payload in invalid_payloads:
            with self.assertRaises(ValueError):
                asyncio.run(repo.submit_trip_report("sess_reject", 1791823900, payload))

    def test_trip_report_endpoint_accepts_legacy_and_new_issue_tags(self) -> None:
        repo = _RecordingTripRepo()
        app = create_app(
            Settings(internal_api_key="test-key"),
            repository=repo,
            snapshots=_EmptySnapshots(),
            poi_catalog=object(),  # type: ignore[arg-type]
        )
        headers = {"X-Internal-API-Key": "test-key"}
        with TestClient(app) as client:
            legacy_resp = client.post(
                "/v1/feedback/trip-report",
                headers=headers,
                json={
                    "session_id": "sess_http_legacy",
                    "trip_timestamp": 1791823900,
                    "feedback": {
                        "rating_tag": "GOOD",
                        "perk_status_tag": "VALID",
                        "perk_notes": "",
                    },
                },
            )
            self.assertEqual(legacy_resp.status_code, 200)

            new_resp = client.post(
                "/v1/feedback/trip-report",
                headers=headers,
                json={
                    "session_id": "sess_http_new",
                    "trip_timestamp": 1791823901,
                    "feedback": {
                        "rating_tag": "BAD",
                        "perk_status_tag": "NONE",
                        "perk_notes": "坡道好斜",
                        "issue_tags": ["STEEP_OR_NARROW_RAMP", "LOW_HEIGHT_LIMIT"],
                    },
                },
            )
            self.assertEqual(new_resp.status_code, 200)

            bad_resp = client.post(
                "/v1/feedback/trip-report",
                headers=headers,
                json={
                    "session_id": "sess_http_bad",
                    "trip_timestamp": 1791823902,
                    "feedback": {
                        "rating_tag": "BAD",
                        "perk_status_tag": "NONE",
                        "perk_notes": "",
                        "issue_tags": ["INVALID_ENUM"],
                    },
                },
            )
            self.assertEqual(bad_resp.status_code, 422)

        self.assertEqual(repo.submissions[0][2]["issue_tags"], [])
        self.assertEqual(
            repo.submissions[1][2]["issue_tags"],
            ["STEEP_OR_NARROW_RAMP", "LOW_HEIGHT_LIMIT"],
        )


if __name__ == "__main__":
    unittest.main()
