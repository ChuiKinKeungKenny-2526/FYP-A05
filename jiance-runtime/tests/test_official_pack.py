"""Official pack, answer limits, and one-basis product-function replies."""

from __future__ import annotations

import unittest
from pathlib import Path

from parking_review.config import Config
from parking_review.git_memory import git_ref_commit, parse_pack_version
from parking_review.models import ForumEvent, OfficialMemory
from parking_review.official_pack import (
    LIVE_CLOUD,
    NEEDS_DECISION,
    NOT_IN_DOCS,
    NOT_PRECISE,
    TOO_OPEN,
    classify_answer_limit,
    guard_model_supplement,
    load_model_product_docs,
    render_model_official_pack,
)
from parking_review.citations import apply_index_policy
from parking_review.reviewer import _forum_enrich_user_prompt, _handle_query, enforce_required_points, handle_event
from parking_review.usages import Usage

REPO = Path(__file__).resolve().parents[2]

QUESTIONS = (
    "而家 App 有哪些使用者功能？",
    "你覺得整體應該點先做得最好？",
    "個掣點用？",
    "下個學期會唔會加汽車共享？",
    "同學可唔可以自己開官方記憶 PR，定要點樣先算正式確認？",
    "而家審查雲 revision 係邊個、流量幾多？",
)


def _memory() -> tuple[OfficialMemory, str]:
    folder = REPO / "jiance檢測倉"
    sha = git_ref_commit(REPO, "main")
    names = (
        "PACK.md",
        "CURRENT_STATUS.md",
        "DISCORD_USAGE.md",
        "HARNESS.md",
        "REPLY_REFS.md",
        "MASTER_DESIGN.md",
        "EDGE_CASES.md",
        "DECISIONS.md",
        "README.md",
        "CODEOWNERS",
        "scripts/check_memory_schema.py",
    )
    files = {
        name: (folder / name).read_text(encoding="utf-8")
        for name in names
        if (folder / name).is_file()
    }
    memory = OfficialMemory(
        commit_sha=sha or "local-unknown",
        pack_version=parse_pack_version(files["PACK.md"]),
        files=files,
        ref="main",
        source="local-check",
    )
    return memory, sha or ""


def _config() -> Config:
    return Config(
        memory_source="local",
        memory_local_root=REPO,
        jiance_memory_prefix="jiance檢測倉",
        llm_provider="stub",
        product_ref="main",
        jiance_ref="main",
    )


def _ask(content: str, memory: OfficialMemory, cfg: Config):
    event = ForumEvent(usage=Usage.QUERY, content=content, author="同學")
    reply = _handle_query(event, memory, cfg)
    return apply_index_policy(enforce_required_points(reply, event, memory), event, memory)


class OfficialPackTests(unittest.TestCase):
    def test_pack_reads_user_functions_and_marks_old_uncommitted(self) -> None:
        memory, sha = _memory()
        cfg = _config()
        docs = load_model_product_docs(cfg)
        article = docs.files.get("docs/USER_FUNCTIONS.md") or ""
        self.assertIn("行程狀態", article)
        self.assertNotIn("行車狀態", article)
        self.assertNotIn("基本定位", article)
        self.assertNotIn("FYP-A05-jiance", article)
        self.assertNotIn("臺", article)
        pack = render_model_official_pack(memory, docs)
        self.assertIn("===== 產品倉 docs/USER_FUNCTIONS.md =====", pack)
        self.assertIn("===== 產品倉 README.md =====", pack)
        self.assertIn("===== 產品倉 docs/OFFICIAL_STATUS.md =====", pack)
        self.assertIn("===== 產品倉 docs/UNIFIED_BASELINE.md =====", pack)
        self.assertIn("===== 產品倉 docs/HANDOFF_SHORT.md =====", pack)
        self.assertIn("===== 產品倉 docs/CODE_MAP.md =====", pack)
        self.assertIn("===== 產品倉 docs/REAL_MODE_HANDOFF.md =====", pack)
        self.assertIn("===== 檢測倉 jiance檢測倉/REPLY_REFS.md =====", pack)
        self.assertIn("===== 檢測倉 jiance檢測倉/PACK.md =====", pack)
        self.assertIn("未 commit）（當時狀態，唔係而家事實）", pack)
        self.assertIn("main 尖", pack)
        if sha:
            self.assertIn(sha[:8], pack)
        self.assertNotIn("ciance-runtime", pack)

    def test_limit_classes_and_procedure_is_not_a_limit(self) -> None:
        blob = "現場即泊已經寫喺用家功能。行程狀態留喺畫面。"
        self.assertEqual(classify_answer_limit(QUESTIONS[1], blob), TOO_OPEN)
        self.assertEqual(classify_answer_limit(QUESTIONS[2], blob), NOT_PRECISE)
        self.assertEqual(classify_answer_limit(QUESTIONS[3], blob), NOT_IN_DOCS)
        self.assertEqual(classify_answer_limit(QUESTIONS[5], blob), LIVE_CLOUD)
        self.assertEqual(classify_answer_limit("請你拍板加一個新規則", blob), NEEDS_DECISION)
        self.assertIsNone(classify_answer_limit(QUESTIONS[0], blob))
        self.assertIsNone(classify_answer_limit(QUESTIONS[4], blob))
        self.assertIsNone(classify_answer_limit("下個學期會唔會加現場即泊？", blob))

    def test_supplement_does_not_rewrite_official_terms_or_copy_a_table(self) -> None:
        program = (
            "使用者功能（官方文件摘錄）：\n"
            "Flutter 負責畫面同行程狀態。\n"
            "依據：docs/USER_FUNCTIONS.md @ main 尖 `abcd1234`。"
        )
        bad = (
            "行車狀態要開基本定位。\n"
            "| 行車狀態 | 基本定位 |\n"
            "| --- | --- |\n"
            "| 改寫 | 發明 |\n"
        )
        out = guard_model_supplement(program, bad)
        self.assertNotIn("行車狀態", out)
        self.assertNotIn("基本定位", out)
        self.assertNotIn("|", out)
        self.assertEqual(guard_model_supplement("未能準確回答。太開放。", "我建議改成三頁。"), "")

    def test_precise_list_has_one_basis_and_six_local_answers(self) -> None:
        memory, _sha = _memory()
        cfg = _config()
        answers = [_ask(text, memory, cfg) for text in QUESTIONS]
        functions = answers[0]
        self.assertIn("行程狀態", functions.text)
        self.assertIn("現場即泊", functions.text)
        self.assertIn("docs/USER_FUNCTIONS.md", functions.text)
        self.assertEqual(functions.text.count("依據："), 1)
        self.assertNotIn("行車狀態", functions.text)
        self.assertNotIn("基本定位", functions.text)
        self.assertNotIn("PACK.md @", functions.text)
        self.assertNotIn("現況板", functions.text)
        self.assertNotIn("模型補充", functions.text)
        self.assertFalse(functions.enter_pending)

        self.assertIn("未能準確回答", answers[1].text)
        self.assertIn("收窄", answers[1].text)
        self.assertIn("未能準確回答", answers[2].text)
        self.assertIn("邊個掣", answers[2].text)
        self.assertIn("未能準確回答", answers[3].text)
        self.assertIn("官方文件未寫到", answers[3].text)

        confirm = answers[4]
        self.assertNotIn("未能準確回答", confirm.text)
        self.assertIn("確認路徑", confirm.text)
        self.assertIn("唔可以自己開只改", confirm.text)
        self.assertIn("jiance檢測倉", confirm.text)
        self.assertIn("自己喺 GitHub 合併", confirm.text)
        self.assertNotIn("這則回覆就是確認", confirm.text)
        self.assertFalse(confirm.confirm_attempt_rejected)

        live = answers[5]
        self.assertIn("未能準確回答", live.text)
        self.assertIn("現況板原文", live.text)
        self.assertNotIn("parking-review-bot-", live.text)
        self.assertNotRegex(live.text, r"dest-[0-9a-f]{5,}")

        event = ForumEvent(usage=Usage.QUERY, content=QUESTIONS[0], author="同學")
        prompt = _forum_enrich_user_prompt(functions, event, memory, cfg)
        for heading in (
            "===== 產品倉 docs/USER_FUNCTIONS.md =====",
            "===== 產品倉 README.md =====",
            "===== 產品倉 docs/OFFICIAL_STATUS.md =====",
            "===== 產品倉 docs/UNIFIED_BASELINE.md =====",
            "===== 檢測倉 jiance檢測倉/HARNESS.md =====",
        ):
            self.assertIn(heading, prompt)
        self.assertIn("Flutter 負責畫面同行程狀態", prompt)
        self.assertIn("（當時狀態，唔係而家事實）", prompt)
        self.assertNotIn("可用嘅官方紀錄摘錄", prompt)
        self.assertTrue(all("模型補充" not in item.text for item in answers))


if __name__ == "__main__":
    unittest.main()
