"""Citation ids follow the loaded REPLY_REFS.md「最新版」 table."""

from __future__ import annotations

import unittest
from pathlib import Path

from parking_review.config import Config
from parking_review.interim_guidance import HEADER
from parking_review.models import ForumEvent, OfficialMemory
from parking_review.query_topics import quote_latest_section
from parking_review.reply_refs import latest_section_body, parse_latest_table, resolve_latest_ref
from parking_review.citations import apply_index_policy
from parking_review.reviewer import _handle_query, enforce_required_points, handle_event
from parking_review.usages import Usage


def _ask_query(event, config=None, memory=None):
    reply = _handle_query(event, memory, config)
    return apply_index_policy(enforce_required_points(reply, event, memory), event, memory)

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

    def test_procedural_replies_quote_the_loaded_latest_section(self) -> None:
        md = (_REPO / "jiance檢測倉" / "REPLY_REFS.md").read_text(encoding="utf-8")
        table = parse_latest_table(md)
        confirm_body = latest_section_body(md, "確認路徑")
        suggestion_body = latest_section_body(md, "建議格式")
        high_body = latest_section_body(md, "暫行限制-高風險")
        normal_body = latest_section_body(md, "暫行限制-普通")
        self.assertTrue(confirm_body)
        self.assertIn("自己改檔", confirm_body)
        self.assertIn("check_memory_schema", confirm_body)
        self.assertNotIn("呢版短寫法已停用", confirm_body)
        self.assertIn("自己喺 GitHub 合併", confirm_body)
        self.assertIn("兩個來源", suggestion_body)
        self.assertIn("建議紀錄", suggestion_body)
        self.assertIn("只係紀錄", suggestion_body)
        self.assertIn("審閱本身唔更新官方記憶", suggestion_body)
        self.assertIn("普通高風險", high_body)
        self.assertIn("最高風險", high_body)
        self.assertIn("ALIGN-###", normal_body)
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
        cfg = Config(memory_source="local", llm_provider="stub")

        def ask(content: str):
            return _ask_query(
                ForumEvent(usage=Usage.QUERY, content=content, author="同學"),
                config=cfg,
                memory=memory,
            )

        confirm = ask("指定確認人要點樣先算正式確認官方記憶？")
        self.assertIn(confirm_body, confirm.text)
        self.assertIn(quote_latest_section(memory, "確認路徑"), confirm.text)
        self.assertIn("自己喺 GitHub 合併", confirm.text)
        self.assertNotIn("建議請用固定格式", confirm.text)

        suggestion = ask("建議格式係點？建議要點寫？")
        self.assertIn(suggestion_body, suggestion.text)
        self.assertIn("兩個來源", suggestion.text)
        self.assertIn("只係紀錄", suggestion.text)
        self.assertIn("審閱本身唔更新官方記憶", suggestion.text)
        self.assertNotIn("建議請用固定格式", suggestion.text)
        self.assertIn(f"建議格式 {table['建議格式']}", suggestion.text)

        # A 查詢 does not enter pending, so the interim header sentence is not
        # left on the reply. The rest of the loaded latest section stays.
        def shown(body: str) -> str:
            return body.replace(HEADER, "").strip()

        interim = ask("暫行限制而家可以做咩？")
        self.assertIn(shown(high_body), interim.text)
        self.assertIn(shown(normal_body), interim.text)
        self.assertNotIn(HEADER, interim.text)
        high_only = ask("暫行限制-高風險而家可以做咩？")
        self.assertIn(shown(high_body), high_only.text)
        self.assertNotIn(shown(normal_body), high_only.text)
        self.assertNotIn(HEADER, high_only.text)


if __name__ == "__main__":
    unittest.main()
