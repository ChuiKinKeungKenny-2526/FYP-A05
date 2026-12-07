"""Explicit fact questions are summarised from official docs, not waved at the board."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from parking_review.config import Config
from parking_review.models import ForumEvent, OfficialMemory
from parking_review.product_facts import _cell
from parking_review.reviewer import handle_event
from parking_review.smoke import run_fact_reply_checks
from parking_review.usages import Usage


class FactReplyTests(unittest.TestCase):
    def test_documented_questions_leave_the_board_fallback(self) -> None:
        self.assertEqual(run_fact_reply_checks(), [])

    def test_github_summary_cites_the_fetched_main_tip(self) -> None:
        sha = "0123456789abcdef"
        readme = (
            "# 泊車副駕\n\n"
            "香港用車時嘅泊車副駕 App。\n\n"
            "## 而家點行\n\n"
            "行程狀態喺 TripRuntime。\n"
        )
        baseline = "# 統一起點同已知差距\n\n未另列使用者功能。\n"
        status = "## 元件齊、路徑打通（線上仍未驗）\n\n- 推薦：`POST /v1/recommend-and-route`\n"

        def fake_file(_repo: str, ref: str, path: str) -> str:
            self.assertEqual(ref, "main")
            if path == "README.md":
                return readme
            if path == "docs/UNIFIED_BASELINE.md":
                return baseline
            if path == "docs/OFFICIAL_STATUS.md":
                return status
            if path == "docs/CICD_DESIGN.md":
                return "# ci\n"
            raise AssertionError(path)

        memory = OfficialMemory(
            commit_sha="deadbeefcafebabe",
            pack_version="PACK-test",
            files={"PACK.md": "pack", "CURRENT_STATUS.md": "板"},
            ref="main",
        )
        cfg = Config(
            memory_source="github",
            product_repo="ChuiKinKeungKenny-2526/FYP-A05",
            product_ref="main",
            llm_provider="stub",
        )
        with (
            patch("parking_review.git_memory.fetch_commit_sha", return_value=sha) as fetched,
            patch("parking_review.git_memory.fetch_github_file", side_effect=fake_file),
        ):
            reply = handle_event(
                ForumEvent(
                    usage=Usage.QUERY,
                    content="List all Current functions of the app (user)",
                    author="同學",
                ),
                config=cfg,
                memory=memory,
            )
        self.assertGreaterEqual(fetched.call_count, 1)
        self.assertEqual(fetched.call_args.args[1], "main")
        self.assertIn("TripRuntime", reply.text)
        self.assertIn("main 尖 `01234567`", reply.text)
        self.assertNotIn("58b564e3", reply.text)
        self.assertNotIn("喺而家呢版現況板未對到更貼題嘅答案", reply.text)
        self.assertNotIn("檢測倉冇清單", reply.text)
        self.assertIn("|", reply.text)
        self.assertNotIn("POST /v1/", reply.text)
        self.assertFalse(reply.enter_pending)

    def test_cell_keeps_a_whole_sentence_and_closed_ticks(self) -> None:
        long = "行程狀態留喺畫面。" + ("其後仲有一句好長嘅補充，" * 30)
        cell = _cell(long, limit=40)
        self.assertEqual(cell, "行程狀態留喺畫面。")
        self.assertNotIn("…", cell)
        raw = "用家見到 `TripRuntime` 保存行程，" + ("後面仲有好長嘅字，" * 20)
        clipped = _cell(raw, limit=24)
        self.assertEqual(clipped.count("`") % 2, 0)
        self.assertNotIn("…", clipped)


if __name__ == "__main__":
    unittest.main()
