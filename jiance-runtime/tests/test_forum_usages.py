# -*- coding: utf-8 -*-
"""Three forum tags, retired-tag redirects, and closed programmatic shells."""

from __future__ import annotations

import unittest
from pathlib import Path

from parking_review.config import Config
from parking_review.confirm_guard import is_commandish_confirm, is_text_confirm_attempt
from parking_review.models import Citation, ForumEvent, OfficialMemory, Reply
from parking_review.product_facts import usage_labels_from_memory
from parking_review.query_topics import asks_branch_not_current, asks_check_failure
from parking_review.reviewer import handle_event, needs_vertex_enrich, reply_is_closed_programmatic_shell
from parking_review.usages import ALL_USAGES, Usage, parse_usage

REPO = Path(__file__).resolve().parents[2]
RUN = "https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/99"
PR = "https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/99"


class ForumUsageTests(unittest.TestCase):
    def _memory(self) -> OfficialMemory:
        memory_dir = REPO / "jiance檢測倉"
        names = (
            "PACK.md",
            "CURRENT_STATUS.md",
            "HARNESS.md",
            "DISCORD_USAGE.md",
            "REPLY_REFS.md",
            "DECISIONS.md",
            "MASTER_DESIGN.md",
        )
        files = {
            name: (memory_dir / name).read_text(encoding="utf-8")
            for name in names
            if (memory_dir / name).is_file()
        }
        return OfficialMemory(
            commit_sha="localtest01",
            pack_version="PACK-v1.5",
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

    def test_labels_come_from_official_numbered_list(self) -> None:
        labels = usage_labels_from_memory(self._memory())
        self.assertEqual(labels, ["查詢／齋討論", "可行性初探", "提交改動建議"])
        self.assertEqual(tuple(ALL_USAGES), (Usage.QUERY, Usage.FEASIBILITY, Usage.SUGGESTION))
        self.assertIs(parse_usage("解釋檢查失敗"), Usage.EXPLAIN_CI)
        self.assertNotIn(Usage.EXPLAIN_CI, ALL_USAGES)

    def test_which_tags_names_the_three(self) -> None:
        memory = self._memory()
        for question in ("Discord 而家有邊啲用法？", "係咪仲有五個用法？"):
            with self.subTest(question=question):
                reply = handle_event(
                    ForumEvent(usage=Usage.QUERY, content=question, author="同學"),
                    config=self._cfg(),
                    memory=memory,
                )
                for label in ("查詢／齋討論", "可行性初探", "提交改動建議"):
                    self.assertIn(label, reply.text)
                self.assertIn("DISCORD_USAGE.md", reply.text)
                self.assertNotIn("請審查、準備入 main", reply.text)
                self.assertNotIn("解釋檢查失敗", reply.text)
                self.assertFalse(reply.confirm_attempt_rejected)

    def test_retired_tag_question_redirects(self) -> None:
        memory = self._memory()
        review = handle_event(
            ForumEvent(
                usage=Usage.QUERY,
                content="「請審查、準備入 main」呢個標籤仲用唔用？",
                author="同學",
            ),
            config=self._cfg(),
            memory=memory,
        )
        self.assertIn("GitHub 留言", review.text)
        self.assertNotIn("可以入", review.text)
        explain = handle_event(
            ForumEvent(usage=Usage.QUERY, content="解釋檢查失敗係點用？", author="同學"),
            config=self._cfg(),
            memory=memory,
        )
        self.assertIn("查詢／齋討論", explain.text)
        self.assertIn("完整", explain.text)
        self.assertNotIn("仍然保留", explain.text)

    def test_query_full_url_explains_check_failure(self) -> None:
        self.assertTrue(asks_check_failure("CI 過唔到，點解？"))
        self.assertFalse(asks_check_failure("行程點安排？"))
        memory = self._memory()
        reply = handle_event(
            ForumEvent(
                usage=Usage.QUERY,
                content=f"點解 CI 失敗？{RUN}",
                author="同學",
                changed_paths=["ingestion.tf"],
                diff_text="ingestion_enabled = false\n",
            ),
            config=self._cfg(),
            memory=memory,
        )
        self.assertIn("下一步", reply.text)
        self.assertIn("重建映像庫", reply.text)
        self.assertNotIn("解釋檢查失敗", reply.text)
        self.assertFalse(reply.inspect_notice)
        self.assertFalse(
            needs_vertex_enrich(
                reply,
                ForumEvent(usage=Usage.QUERY, content=f"點解 CI 失敗？{RUN}", author="同學", channel_kind="forum"),
                Config(llm_provider="vertex"),
            )
        )

    def test_bare_number_is_not_a_check_link(self) -> None:
        reply = handle_event(
            ForumEvent(usage=Usage.QUERY, content="PR #99 點解 CI 失敗？", author="同學"),
            config=self._cfg(),
            memory=self._memory(),
        )
        self.assertIn("完整", reply.text)
        self.assertIn("號碼", reply.text)
        self.assertNotIn("/pull/99", reply.text)

    def test_pr_url_also_explains(self) -> None:
        reply = handle_event(
            ForumEvent(usage=Usage.QUERY, content=f"呢張 PR 的 CI 失敗咗 {PR}", author="同學"),
            config=self._cfg(),
            memory=self._memory(),
        )
        self.assertIn("下一步", reply.text)
        self.assertIn("產品 PR #99", reply.text)

    def test_green_but_behind_is_not_a_ci_failure(self) -> None:
        question = "檢查全綠，但合併被擋，話分支未跟上 main。"
        self.assertTrue(asks_branch_not_current(question))
        reply = handle_event(
            ForumEvent(usage=Usage.QUERY, content=question, author="同學"),
            config=self._cfg(),
            memory=self._memory(),
        )
        self.assertIn("合併保護", reply.text)
        self.assertIn("同一張 pull request", reply.text)
        self.assertIn("另開", reply.text)
        self.assertNotIn("下一步：先睇產品倉 CI 日誌", reply.text)
        self.assertFalse(reply.confirm_attempt_rejected)

    def test_procedure_and_false_auth_unchanged(self) -> None:
        memory = self._memory()
        cfg = self._cfg()
        for text in (
            "可以合理地安排兩個模式。",
            "確認人合咗先至可以入產品 main。",
            "合埋兩個模組先傾",
        ):
            with self.subTest(text=text):
                self.assertFalse(is_commandish_confirm(text), text)
                self.assertFalse(is_text_confirm_attempt(text), text)
                reply = handle_event(
                    ForumEvent(usage=Usage.QUERY, content=text, author="同學"),
                    config=cfg,
                    memory=memory,
                )
                self.assertFalse(reply.confirm_attempt_rejected, text)
        howto = handle_event(
            ForumEvent(usage=Usage.QUERY, content="同學可唔可以自己開官方記憶 PR？", author="同學"),
            config=cfg,
            memory=memory,
        )
        self.assertFalse(howto.confirm_attempt_rejected)
        self.assertTrue(howto.text.lstrip().startswith("確認路徑"), howto.text[:80])

    def test_closed_shells_skip_enrich(self) -> None:
        cfg = Config(llm_provider="vertex")
        memory = self._memory()
        local = self._cfg()
        feasibility = handle_event(
            ForumEvent(usage=Usage.FEASIBILITY, content="可唔可以改口播文案？", author="同學"),
            config=local,
            memory=memory,
        )
        self.assertIn("今次唔入待確認", feasibility.text)
        self.assertFalse(
            needs_vertex_enrich(
                feasibility,
                ForumEvent(usage=Usage.FEASIBILITY, content="可唔可以改口播文案？", author="同學", channel_kind="forum"),
                cfg,
            )
        )
        pending_ask = Reply(
            text="呢份建議 v3尚未入待確認。若你仍然想提交，請再單獨回覆「是」。",
            citation=Citation(pack_version="PACK-v1.5", commit_sha="localtest01"),
        )
        self.assertTrue(reply_is_closed_programmatic_shell(pending_ask))
        self.assertFalse(
            needs_vertex_enrich(
                pending_ask,
                ForumEvent(usage=Usage.SUGGESTION, content="建議", author="同學", channel_kind="forum"),
                cfg,
            )
        )


if __name__ == "__main__":
    unittest.main()
