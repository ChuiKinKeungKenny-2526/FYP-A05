"""Citation ids follow the loaded REPLY_REFS.md「最新版」 table."""

from __future__ import annotations

import unittest
from pathlib import Path

from parking_review.config import Config
from parking_review.models import ForumEvent, OfficialMemory
from parking_review.reply_refs import parse_latest_table, resolve_latest_ref
from parking_review.reviewer import handle_event
from parking_review.usages import Usage

_REPO = Path(__file__).resolve().parents[2]


class LatestRefTests(unittest.TestCase):
    def test_bare_and_stale_ids_resolve_to_the_loaded_latest(self) -> None:
        md = (_REPO / "jiance檢測倉" / "REPLY_REFS.md").read_text(encoding="utf-8")
        table = parse_latest_table(md)
        self.assertIn("確認路徑", table)
        self.assertIn("暫行限制-高風險", table)
        self.assertIn("建議格式", table)
        self.assertIn("確認人討論", table)
        self.assertIn("倉庫索引", table)
        self.assertIn("通知頻道", table)
        for number in (
            "確認路徑",
            "暫行限制-高風險",
            "暫行限制-普通",
            "建議格式",
            "確認人討論",
            "倉庫索引",
            "通知頻道",
        ):
            latest = f"{number} {table[number]}"
            self.assertEqual(resolve_latest_ref(number, md), latest)
            self.assertEqual(resolve_latest_ref(f"{number} v1", md), latest)
        self.assertEqual(resolve_latest_ref("確認路徑", ""), "確認路徑")

    def test_confirm_reply_quotes_the_loaded_latest_label(self) -> None:
        md = (_REPO / "jiance檢測倉" / "REPLY_REFS.md").read_text(encoding="utf-8")
        latest = f"確認路徑 {parse_latest_table(md)['確認路徑']}"
        memory = OfficialMemory(
            commit_sha="abc12345deadbeef",
            pack_version="PACK-test",
            files={
                "REPLY_REFS.md": md,
                "PACK.md": "pack",
                "HARNESS.md": "harness",
                "CURRENT_STATUS.md": "board",
            },
            ref="main",
        )
        reply = handle_event(
            ForumEvent(usage=Usage.QUERY, content="確認", author="同學"),
            config=Config(memory_source="local", llm_provider="stub"),
            memory=memory,
        )
        self.assertIn(latest, reply.text)
        if parse_latest_table(md)["確認路徑"] != "v1":
            self.assertNotIn("確認路徑 v1", reply.text)


if __name__ == "__main__":
    unittest.main()
