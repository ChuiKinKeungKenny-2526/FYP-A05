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
from parking_review.models import ForumEvent, OfficialMemory
from parking_review.product_facts import asks_user_functions
from parking_review.query_topics import (
    asks_align_online,
    asks_format_vs_official,
    asks_reply_refs_role,
)
from parking_review.reviewer import handle_event
from parking_review.usages import Usage

REPO = Path(__file__).resolve().parents[2]
FALLBACK = "喺而家呢版現況板未對到更貼題嘅答案。請直接睇現況板原文。"


class ZhaiNearMissTests(unittest.TestCase):
    def test_ok_可以合_with_number_fails_closed(self) -> None:
        for text in (
            "OK 可以合 #85",
            "OK可以合",
            "可以合 #85",
            "可以合 PR #85",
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

    def test_function_inventory_not_confirm(self) -> None:
        text = "而家 App 有哪些使用者功能？"
        self.assertFalse(is_text_confirm_attempt(text))
        self.assertFalse(is_commandish_confirm(text))

    def test_align_mixed_doc_triggers_split(self) -> None:
        text = "現況板寫 ALIGN 代碼已入記憶未確認，但確認路徑又寫狀態欄寫入已上線，邊句先啱？"
        self.assertTrue(asks_align_online(text))

    def test_format_vs_official(self) -> None:
        text = "格式例子入面嗰張功能表同 USER_FUNCTIONS 邊份先係官方？"
        self.assertTrue(asks_format_vs_official(text))
        self.assertFalse(asks_format_vs_official("而家 App 有哪些使用者功能？"))

    def test_app_有冇_without_功能_word(self) -> None:
        text = "App 有冇『基本定位』同『汽車共享』？"
        self.assertTrue(asks_user_functions(text))
        self.assertTrue(asks_user_functions("App 有冇『基本定位』同『汽車共享』呢兩個功能？"))

    def test_reply_refs_role(self) -> None:
        text = "REPLY_REFS 最新版表係咪完整功能總表？"
        self.assertTrue(asks_reply_refs_role(text))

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

    def test_ordinary_query_defaults_to_official_docs_not_未對到(self) -> None:
        memory = self._local_memory()
        cfg = self._cfg()

        def fake_file(_repo: str, ref: str, path: str) -> str:
            p = REPO / path
            if p.is_file():
                return p.read_text(encoding="utf-8")
            raise FileNotFoundError(path)

        with (
            patch("parking_review.git_memory.fetch_commit_sha", return_value="abcd1234deadbeef"),
            patch("parking_review.git_memory.fetch_github_file", side_effect=fake_file),
        ):
            reply = handle_event(
                ForumEvent(usage=Usage.QUERY, content="泊車副駕係做乜嘅？", author="同學"),
                config=cfg,
                memory=memory,
            )
        self.assertNotIn(FALLBACK, reply.text)
        self.assertFalse(reply.confirm_attempt_rejected)
        self.assertIn("官方", reply.text)
        self.assertTrue(
            "docs/USER_FUNCTIONS.md" in reply.text
            or "README.md" in reply.text
            or "依據：" in reply.text
        )
        self.assertNotIn("基本定位", reply.text)

    def test_confirm_still_rejects_before_default_docs(self) -> None:
        memory = self._local_memory()
        cfg = self._cfg()
        reply = handle_event(
            ForumEvent(usage=Usage.QUERY, content="OK 可以合 #99", author="同學"),
            config=cfg,
            memory=memory,
        )
        self.assertTrue(reply.confirm_attempt_rejected)
        self.assertIn("唔會當成確認", reply.text)
        self.assertNotIn(FALLBACK, reply.text)
        self.assertNotIn("現況板待確認項", reply.text)

    def test_reply_refs_still_directory_not_user_functions_dump(self) -> None:
        memory = self._local_memory()
        cfg = self._cfg()
        reply = handle_event(
            ForumEvent(
                usage=Usage.QUERY,
                content="REPLY_REFS 最新版表係咪完整功能總表？",
                author="同學",
            ),
            config=cfg,
            memory=memory,
        )
        self.assertIn("只係引用目錄", reply.text)
        self.assertNotIn("## 1. App 係做乜", reply.text)
        self.assertNotIn(FALLBACK, reply.text)


if __name__ == "__main__":
    unittest.main()
