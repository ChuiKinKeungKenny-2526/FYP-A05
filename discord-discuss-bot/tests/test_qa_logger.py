"""Tests for Line B zero-LLM-cost GCS Q&A logger."""

from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from bot.config import PRODUCT_CLOUD_PROJECT  # noqa: E402
from bot.qa_logger import GcsQaLogger  # noqa: E402


class QaLoggerTests(unittest.TestCase):
    def test_blank_bucket_disables_upload(self) -> None:
        uploaded: list[tuple[str, str, bytes]] = []
        logger = GcsQaLogger(
            bucket="",
            uploader=lambda b, o, p: uploaded.append((b, o, p)),
        )
        self.assertFalse(logger.enabled)
        result = logger.upload(
            channel_id="1",
            message_id="2",
            author_id="3",
            question="q",
            answer="a",
            docs_read=[],
            model_rung="primary_global",
            latency_ms=10,
        )
        self.assertIsNone(result)
        self.assertEqual(uploaded, [])

    def test_configured_bucket_uploads_expected_path_and_nine_fields(self) -> None:
        uploaded: list[tuple[str, str, bytes]] = []
        logger = GcsQaLogger(
            bucket="fyp-a05-jiance-qa-logs",
            prefix="qa-logs",
            project="fyp-a05-jiance-review",
            uploader=lambda b, o, p: uploaded.append((b, o, p)),
        )
        self.assertTrue(logger.enabled)
        dt_hk = datetime(2026, 12, 12, 14, 5, 9, tzinfo=timezone(timedelta(hours=8)))
        obj = logger.upload(
            channel_id="1001",
            message_id="2002",
            author_id="3003",
            question="現況係點？",
            answer="現況答覆。\n\n📎 參考：README.md",
            docs_read=["README.md"],
            model_rung="standby_global",
            latency_ms=456,
            dt_hk=dt_hk,
        )
        self.assertEqual(obj, "qa-logs/2026-12-12/140509_2002.json")
        self.assertEqual(len(uploaded), 1)
        bucket, name, raw = uploaded[0]
        self.assertEqual(bucket, "fyp-a05-jiance-qa-logs")
        self.assertEqual(name, "qa-logs/2026-12-12/140509_2002.json")
        data = json.loads(raw.decode("utf-8"))
        self.assertEqual(
            set(data.keys()),
            {
                "timestamp_hk",
                "channel_id",
                "message_id",
                "author_id",
                "question",
                "answer",
                "docs_read",
                "model_rung",
                "latency_ms",
            },
        )
        self.assertEqual(data["timestamp_hk"], "2026-12-12T14:05:09+08:00")
        self.assertEqual(data["docs_read"], ["README.md"])
        self.assertEqual(data["model_rung"], "standby_global")
        self.assertEqual(data["latency_ms"], 456)

    def test_refuses_product_cloud_project_or_bucket(self) -> None:
        with self.assertRaises(ValueError):
            GcsQaLogger(bucket="fyp-a05-jiance-qa-logs", project=PRODUCT_CLOUD_PROJECT)
        with self.assertRaises(ValueError):
            GcsQaLogger(bucket=f"{PRODUCT_CLOUD_PROJECT}-logs")


if __name__ == "__main__":
    unittest.main()
