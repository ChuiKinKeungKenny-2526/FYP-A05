# -*- coding: utf-8 -*-
from __future__ import annotations

import unittest

from parking_review.confirm_guard import (
    is_commandish_confirm,
    is_short_confirm_only,
    is_text_confirm_attempt,
)
from parking_review.product_facts import asks_user_functions
from parking_review.query_topics import (
    asks_align_online,
    asks_format_vs_official,
    asks_reply_refs_role,
)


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


if __name__ == "__main__":
    unittest.main()
