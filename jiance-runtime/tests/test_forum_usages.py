# -*- coding: utf-8 -*-
"""Two forum tags, retired-tag redirects, and closed programmatic shells."""

from __future__ import annotations

import unittest
from pathlib import Path

from parking_review.config import Config
from parking_review.confirm_guard import is_commandish_confirm, is_text_confirm_attempt
from parking_review.models import Citation, ForumEvent, OfficialMemory, Reply
from parking_review.product_facts import usage_labels_from_memory
from parking_review.query_topics import (
    RETIRED_QUERY_SHELL,
    RETIRED_TAGS_STATUS_LINE,
    asks_branch_not_current,
    asks_check_failure,
    asks_retired_tag_status,
)
from parking_review.reviewer import (
    _handle_query,
    handle_event,
    needs_vertex_enrich,
    reply_is_closed_programmatic_shell,
)
from parking_review.usages import ALL_USAGES, RETIRED_USAGES, Usage, parse_usage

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
        self.assertEqual(labels, [])
        self.assertEqual(tuple(ALL_USAGES), ())
        self.assertEqual(
            tuple(RETIRED_USAGES),
            (
                Usage.QUERY,
                Usage.FEASIBILITY,
                Usage.SUGGESTION,
                Usage.REVIEW_PR,
                Usage.EXPLAIN_CI,
            ),
        )
        self.assertIs(parse_usage("查詢／齋討論"), Usage.QUERY)
        self.assertIs(parse_usage("可行性初探"), Usage.FEASIBILITY)
        self.assertIs(parse_usage("提交改動建議"), Usage.SUGGESTION)
        self.assertIs(parse_usage("解釋檢查失敗"), Usage.EXPLAIN_CI)
        self.assertNotIn(Usage.QUERY, ALL_USAGES)
        self.assertNotIn(Usage.FEASIBILITY, ALL_USAGES)
        self.assertNotIn(Usage.SUGGESTION, ALL_USAGES)
        self.assertNotIn(Usage.EXPLAIN_CI, ALL_USAGES)

    def test_which_tags_via_feasibility_or_memory(self) -> None:
        labels = usage_labels_from_memory(self._memory())
        self.assertEqual(labels, [])
        self.assertNotIn("查詢／齋討論", labels)
        self.assertNotIn("可行性初探", labels)

    def test_retired_query_tag_shell_no_dump(self) -> None:
        memory = self._memory()
        reply = handle_event(
            ForumEvent(usage=Usage.QUERY, content="電車資料點攞？", author="同學"),
            config=self._cfg(),
            memory=memory,
        )
        self.assertIn("#計劃討論", reply.text)
        self.assertIn("PACK.md", reply.text)
        self.assertIn("jiance檢測倉", reply.text)
        self.assertIn("CURRENT_STATUS.md", reply.text)
        self.assertNotIn("而家開帖只揀", reply.text)
        self.assertNotIn("下面係按官方文件摘出嘅摘要", reply.text)
        self.assertNotIn("現況板待確認項", reply.text)
        self.assertTrue(reply_is_closed_programmatic_shell(reply))
        self.assertFalse(
            needs_vertex_enrich(
                reply,
                ForumEvent(
                    usage=Usage.QUERY,
                    content="電車資料點攞？",
                    author="同學",
                    channel_kind="forum",
                ),
                Config(llm_provider="vertex"),
            )
        )

    def test_retired_query_status_question(self) -> None:
        q = "查詢／齋討論呢個標籤仲係咪正式用法？"
        self.assertTrue(asks_retired_tag_status(q))
        reply = handle_event(
            ForumEvent(usage=Usage.QUERY, content=q, author="同學"),
            config=self._cfg(),
            memory=self._memory(),
        )
        self.assertIn("#計劃討論", reply.text)
        self.assertIn("泊車副駕 測試", reply.text)
        self.assertNotIn("可行性初探", reply.text)
        self.assertNotIn("提交改動建議", reply.text)
        self.assertIn("PACK.md", reply.text)
        self.assertNotIn("而家開帖只揀", reply.text)
        self.assertNotIn("下面係按官方文件摘出嘅摘要", reply.text)
        self.assertTrue(reply_is_closed_programmatic_shell(reply))
        self.assertFalse(
            needs_vertex_enrich(
                reply,
                ForumEvent(usage=Usage.QUERY, content=q, author="同學", channel_kind="forum"),
                Config(llm_provider="vertex"),
            )
        )

    def test_feasibility_and_suggestion_are_retired_shells(self) -> None:
        memory = self._memory()
        feas = handle_event(
            ForumEvent(usage=Usage.FEASIBILITY, content="可唔可以改口播文案？", author="同學"),
            config=self._cfg(),
            memory=memory,
        )
        self.assertIn("#計劃討論", feas.text)
        self.assertIn("PACK.md", feas.text)
        self.assertIn("jiance檢測倉", feas.text)
        self.assertNotIn("今次唔入待確認", feas.text)
        self.assertFalse(feas.enter_pending)
        sug = handle_event(
            ForumEvent(
                usage=Usage.SUGGESTION,
                content="失敗咗乜：測試\n影響邊度：UI\n屬邊種用法：建議\n連到：無\n建議版本：v3",
                author="同學",
            ),
            config=self._cfg(),
            memory=memory,
        )
        self.assertIn("#計劃討論", sug.text)
        self.assertIn("PACK.md", sug.text)
        self.assertNotIn("今次唔入待確認", sug.text)
        self.assertFalse(sug.enter_pending)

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
        # Leftover QUERY shell (or status line) — must not advertise 查詢 as current entrance
        self.assertTrue(
            "#計劃討論" in explain.text or "已唔係同學正式用法標籤" in explain.text
        )
        self.assertNotIn("仍然保留", explain.text)

    def test_query_substance_helper_still_explains_check_failure(self) -> None:
        """_handle_query remains for substance/tests; Discord QUERY tag is retired."""
        self.assertTrue(asks_check_failure("CI 過唔到，點解？"))
        self.assertFalse(asks_check_failure("行程點安排？"))
        memory = self._memory()
        reply = _handle_query(
            ForumEvent(
                usage=Usage.QUERY,
                content=f"點解 CI 失敗？{RUN}",
                author="同學",
                ci_url=RUN,
                changed_paths=["ingestion.tf"],
                diff_text="ingestion_enabled = false\n",
            ),
            memory,
            self._cfg(),
        )
        self.assertIn("下一步", reply.text)
        self.assertIn("重建映像庫", reply.text)
        self.assertNotIn("解釋檢查失敗", reply.text)

    def test_bare_number_is_not_a_check_link(self) -> None:
        reply = _handle_query(
            ForumEvent(usage=Usage.QUERY, content="PR #99 點解 CI 失敗？", author="同學"),
            self._memory(),
            self._cfg(),
        )
        self.assertIn("完整", reply.text)
        self.assertIn("號碼", reply.text)
        self.assertNotIn("/pull/99", reply.text)

    def test_pr_url_also_explains(self) -> None:
        reply = _handle_query(
            ForumEvent(
                usage=Usage.QUERY,
                content=f"呢張 PR 的 CI 失敗咗 {PR}",
                author="同學",
                pr_url=PR,
            ),
            self._memory(),
            self._cfg(),
        )
        self.assertIn("下一步", reply.text)
        self.assertIn("產品 PR #99", reply.text)

    def test_green_but_behind_is_not_a_ci_failure(self) -> None:
        question = "檢查全綠，但合併被擋，話分支未跟上 main。"
        self.assertTrue(asks_branch_not_current(question))
        reply = _handle_query(
            ForumEvent(usage=Usage.QUERY, content=question, author="同學"),
            self._memory(),
            self._cfg(),
        )
        self.assertIn("合併保護", reply.text)
        self.assertIn("同一張 pull request", reply.text)
        self.assertIn("另開", reply.text)
        self.assertNotIn("下一步：先睇產品倉 CI 日誌", reply.text)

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
                # Substance path still answers confirm-path questions.
                reply = _handle_query(
                    ForumEvent(usage=Usage.QUERY, content=text, author="同學"),
                    memory,
                    cfg,
                )
                self.assertFalse(reply.confirm_attempt_rejected, text)
        howto = _handle_query(
            ForumEvent(usage=Usage.QUERY, content="同學可唔可以自己開官方記憶 PR？", author="同學"),
            memory,
            cfg,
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
        self.assertIn("#計劃討論", feasibility.text)
        self.assertIn("PACK.md", feasibility.text)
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
        retired = handle_event(
            ForumEvent(usage=Usage.QUERY, content="官方而家點定？", author="同學"),
            config=local,
            memory=memory,
        )
        self.assertTrue(reply_is_closed_programmatic_shell(retired))
        self.assertFalse(
            needs_vertex_enrich(
                retired,
                ForumEvent(usage=Usage.QUERY, content="官方而家點定？", author="同學", channel_kind="forum"),
                cfg,
            )
        )


if __name__ == "__main__":
    unittest.main()
