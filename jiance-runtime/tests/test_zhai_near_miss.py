# -*- coding: utf-8 -*-
from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from parking_review.config import Config
from parking_review.confirm_guard import (
    is_commandish_confirm,
    is_short_confirm_only,
    is_text_confirm_attempt,
)
from parking_review.models import Citation, ForumEvent, OfficialMemory, Reply
from parking_review.product_facts import asks_user_functions
from parking_review.query_topics import (
    asks_align_online,
    asks_format_vs_official,
    asks_reply_refs_role,
)
from parking_review.reviewer import handle_event, needs_vertex_enrich
from parking_review.usages import Usage

REPO = Path(__file__).resolve().parents[2]
# jiance-runtime/tests -> parents[1]=jiance-runtime, parents[2]=repo root? 
# Path: repo/jiance-runtime/tests/file -> parents[0]=tests, [1]=jiance-runtime, [2]=repo
FALLBACK = "喺而家呢版現況板未對到更貼題嘅答案。請直接睇現況板原文。"
DEFERRED = "模型暫時忙，補充稍後會再出"


class ZhaiNearMissTests(unittest.TestCase):
    def test_ok_可以合_with_number_fails_closed(self) -> None:
        for text in (
            "OK 可以合 #85",
            "OK可以合",
            "可以合 #85",
            "可以合",
            "好OK可以合",
            "合了先",
            "合咗先",
        ):
            with self.subTest(text=text):
                self.assertTrue(is_text_confirm_attempt(text), text)
                self.assertTrue(is_commandish_confirm(text), text)
                self.assertTrue(is_short_confirm_only(text), text)

    def test_批准合併_official_memory_fails_closed(self) -> None:
        text = "批准合併呢張官方記憶 PR。"
        self.assertTrue(is_text_confirm_attempt(text))
        self.assertTrue(is_commandish_confirm(text))

    def test_align_mixed_doc_triggers_split(self) -> None:
        self.assertTrue(
            asks_align_online(
                "現況板寫 ALIGN 代碼已入記憶未確認，但確認路徑又寫狀態欄寫入已上線，邊句先啱？"
            )
        )

    def test_format_vs_official(self) -> None:
        self.assertTrue(
            asks_format_vs_official("格式例子入面嗰張功能表同 USER_FUNCTIONS 邊份先係官方？")
        )

    def test_app_有冇_without_功能_word(self) -> None:
        self.assertTrue(asks_user_functions("App 有冇『基本定位』同『汽車共享』？"))

    def test_reply_refs_role(self) -> None:
        self.assertTrue(asks_reply_refs_role("REPLY_REFS 最新版表係咪完整功能總表？"))

    def test_limit_answers_skip_vertex_enrich(self) -> None:
        reply = Reply(
            text="未能準確回答。官方文件未寫到呢項，我唔會估。",
            citation=Citation(pack_version="PACK-test", commit_sha="x"),
        )
        cfg = Config(llm_provider="vertex")
        event = ForumEvent(usage=Usage.QUERY, content="下個學期會唔會加汽車共享？", author="同學")
        self.assertFalse(needs_vertex_enrich(reply, event, cfg))

    def _local_memory(self) -> OfficialMemory:
        memory_dir = REPO / "jiance檢測倉"
        files = {
            name: (memory_dir / name).read_text(encoding="utf-8")
            for name in ("PACK.md", "CURRENT_STATUS.md", "HARNESS.md", "REPLY_REFS.md", "DISCORD_USAGE.md")
            if (memory_dir / name).is_file()
        }
        return OfficialMemory(
            commit_sha="localtest01",
            pack_version="PACK-test",
            files=files,
            ref="main",
            source="local-check",
        )

    def _cfg(self) -> Config:
        return Config(
            memory_source="local",
            memory_local_root=REPO,
            jiance_memory_prefix="jiance檢測倉",
            llm_provider="stub",
            product_repo="local",
            product_ref="main",
            jiance_ref="main",
        )

    def test_rule_floor_answers_skip_vertex_enrich(self) -> None:
        reply = Reply(
            text=(
                "決定次序：先睇官方文件。\n"
                "官方／產品文件摘錄（輔助說明上面決定次序，唔係第二份基準）：\n"
                "• docs/USER_FUNCTIONS.md：香港用車時嘅泊車副駕。"
            ),
            citation=Citation(pack_version="PACK-test", commit_sha="x"),
        )
        cfg = Config(llm_provider="vertex")
        event = ForumEvent(
            usage=Usage.QUERY,
            content="格式例子入面嗰張功能表同 USER_FUNCTIONS 邊份先係官方？",
            author="同學",
        )
        self.assertFalse(needs_vertex_enrich(reply, event, cfg))

    def test_format_rule_has_official_floor(self) -> None:
        memory = self._local_memory()
        cfg = self._cfg()
        reply = handle_event(
            ForumEvent(
                usage=Usage.QUERY,
                content="格式例子入面嗰張功能表同 USER_FUNCTIONS 邊份先係官方？",
                author="同學",
            ),
            config=cfg,
            memory=memory,
        )
        self.assertIn("決定次序", reply.text)
        self.assertIn("官方／產品文件摘錄", reply.text)
        self.assertIn("docs/USER_FUNCTIONS.md", reply.text)
        self.assertNotIn(FALLBACK, reply.text)
        self.assertNotIn(DEFERRED, reply.text)

    def test_ordinary_query_defaults_to_official_docs_not_未對到(self) -> None:
        memory = self._local_memory()
        cfg = self._cfg()
        reply = handle_event(
            ForumEvent(usage=Usage.QUERY, content="泊車副駕係做乜嘅？", author="同學"),
            config=cfg,
            memory=memory,
        )
        self.assertNotIn(FALLBACK, reply.text)
        self.assertIn("官方", reply.text)

    def test_confirm_still_rejects_before_default_docs(self) -> None:
        memory = self._local_memory()
        cfg = self._cfg()
        reply = handle_event(
            ForumEvent(usage=Usage.QUERY, content="OK 可以合 #99", author="同學"),
            config=cfg,
            memory=memory,
        )
        self.assertTrue(reply.confirm_attempt_rejected)
        self.assertNotIn(FALLBACK, reply.text)


if __name__ == "__main__":
    unittest.main()
