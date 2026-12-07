"""Official text the model actually reads, and limits on guessing.

The programmatic reply stays a precise excerpt. This pack is the original
wording for the model. It does not confirm, and it is not a second baseline.
"""

from __future__ import annotations

import re

from parking_review.config import Config
from parking_review.excerpts import is_live_inventory_question, mentioned_item_ids
from parking_review.git_memory import ProductDocSnapshot, load_product_snapshot
from parking_review.models import OfficialMemory
from parking_review.product_facts import asks_fact_sheet, tip_label
from parking_review.query_topics import (
    asks_apply,
    asks_bot_limits,
    asks_confirm_path,
    asks_firestore_truth,
    asks_high_risk_list,
    asks_interim_limits,
    asks_memory_plan,
    asks_suggestion_format,
    asks_vacancy_ingest,
)
from parking_review.required_points import asks_board_status, asks_pack_version

# Product official docs the model must see in full. Handoff files are included
# with old「未 commit」lines marked as the state at that time.
MODEL_PRODUCT_FILES = (
    "docs/USER_FUNCTIONS.md",
    "README.md",
    "docs/OFFICIAL_STATUS.md",
    "docs/UNIFIED_BASELINE.md",
    "docs/HANDOFF_SHORT.md",
    "docs/CODE_MAP.md",
    "docs/REAL_MODE_HANDOFF.md",
)

# Approved body in jiance檢測倉. Not a second baseline.
APPROVED_BODY_FILES = (
    "PACK.md",
    "MASTER_DESIGN.md",
    "EDGE_CASES.md",
    "DECISIONS.md",
    "HARNESS.md",
    "DISCORD_USAGE.md",
    "REPLY_REFS.md",
    "README.md",
    "CODEOWNERS",
    "scripts/check_memory_schema.py",
)

_HISTORICAL_NOTE_FILES = {
    "docs/HANDOFF_SHORT.md",
    "docs/CODE_MAP.md",
    "docs/REAL_MODE_HANDOFF.md",
}

TOO_OPEN = "too_open"
NOT_PRECISE = "not_precise"
NOT_IN_DOCS = "not_in_docs"
LIVE_CLOUD = "live_cloud"
NEEDS_DECISION = "needs_decision"

FUTURE_MARKERS = (
    "會唔會加",
    "會不會加",
    "下個學期",
    "將來會",
    "有冇計劃",
    "有沒有計劃",
)

_TOO_OPEN = (
    "整體",
    "點先做得最好",
    "成個應該",
    "最好嘅做法",
    "最好的做法",
)

_VAGUE_CONTROL = ("個掣", "個按鈕", "呢個掣", "邊個掣", "點用", "點撳")

_NAMED_CONTROLS = (
    "出發",
    "現場即泊",
    "確認已泊妥",
    "提交反饋",
    "取消",
    "偏好",
    "地圖",
    "設定",
    "今日行程",
    "羅盤",
    "搵位",
    "車場",
    "靜音",
    "結束",
    "確認去呢個",
    "新手教學",
)

_DECISION = (
    "請你拍板",
    "幫我拍板",
    "新拍板",
    "要新拍板",
    "應唔應該改",
    "可唔可以改官方",
    "請你決定",
    "你決定一下",
    "可唔可以當已拍板",
)

_FUTURE_SPLIT = ("會唔會加", "會不會加", "有冇計劃加", "有沒有計劃加")

LIMIT_TEXT = {
    TOO_OPEN: (
        "未能準確回答。呢條題目太開放，官方文件冇寫一套整體方案，我唔會估，亦唔會當成確認。"
        "請收窄到邊一個畫面、邊一條路徑，定係邊份文件嘅差距。"
    ),
    NOT_PRECISE: "未能準確回答。未講清楚係邊個畫面、邊個掣。請講明邊一頁、邊個掣。",
    NOT_IN_DOCS: "未能準確回答。官方文件未寫到呢項，我唔會估。",
    LIVE_CLOUD: (
        "未能準確回答。呢條要即時雲端數字（修訂名或流量），我唔會寫成已核實，亦唔會猜 revision 名。"
        "請直接睇現況板原文。"
    ),
    NEEDS_DECISION: (
        "未能準確回答。呢項要新拍板，第一線唔可以確認，亦唔會估。"
        "同學唔可以開只改 jiance檢測倉/ 嘅官方記憶 pull request；"
        "合官方記憶、入 main、改正式雲仍然只有指定確認人。呢則唔係確認。"
    ),
}


def mark_historical_uncommitted(text: str) -> str:
    """Mark old「未 commit」lines as the state at that time, not a current fact."""
    out: list[str] = []
    for line in (text or "").splitlines():
        if "未 commit" in line and "當時狀態" not in line:
            line = line.rstrip() + "（當時狀態，唔係而家事實）"
        out.append(line)
    return "\n".join(out)


def render_model_official_pack(memory: OfficialMemory, docs: ProductDocSnapshot) -> str:
    """Full official wording for the model, with the tips that were read."""
    lines = [
        "官方文件包（下面係原文，必須按原文同程式回覆作答，唔好只靠薄表）。",
        f"產品倉 {tip_label(docs.ref, docs.commit_sha)}。",
        f"檢測倉 {tip_label(getattr(memory, 'ref', '') or 'main', memory.commit_sha)}。",
        "即時雲端數字（修訂名、映像標籤、流量百分比）未經今次核實，唔好寫成已核實，亦唔好猜。",
        "舊交接入面嘅「未 commit」若標明當時狀態，就唔好當成而家事實。",
        "",
    ]
    for path in MODEL_PRODUCT_FILES:
        body = (docs.files.get(path) or "").strip()
        lines.append(f"===== 產品倉 {path} =====")
        if not body:
            lines.append("今次未讀到呢份。唔好把缺檔當成冇呢項，亦唔好估。")
        else:
            if path in _HISTORICAL_NOTE_FILES:
                body = mark_historical_uncommitted(body)
            lines.append(body)
        lines.append("")
    for path in APPROVED_BODY_FILES:
        body = (memory.text(path) or "").strip()
        lines.append(f"===== 檢測倉 jiance檢測倉/{path} =====")
        if not body:
            lines.append("今次未讀到呢份已拍板正文。唔好估。")
        else:
            lines.append(body)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def load_model_product_docs(config: Config | None) -> ProductDocSnapshot:
    if config is None:
        return ProductDocSnapshot()
    return load_product_snapshot(config, MODEL_PRODUCT_FILES)


def official_search_blob(memory: OfficialMemory, config: Config | None) -> str:
    """Text used only to see whether a future-feature noun is already written."""
    parts = [memory.text(path) for path in APPROVED_BODY_FILES]
    docs = load_model_product_docs(config)
    parts.extend(docs.files.get(path) or "" for path in MODEL_PRODUCT_FILES)
    return "\n".join(parts)


def has_programmed_answer(text: str) -> bool:
    """True when an existing official-text path should answer, not the limit."""
    blob = text or ""
    if mentioned_item_ids(blob):
        return True
    if asks_fact_sheet(blob) or asks_confirm_path(blob) or asks_suggestion_format(blob):
        return True
    if asks_interim_limits(blob) or asks_apply(blob) or asks_high_risk_list(blob):
        return True
    if asks_memory_plan(blob) or asks_bot_limits(blob) or asks_firestore_truth(blob):
        return True
    if asks_vacancy_ingest(blob) or asks_pack_version(blob) or asks_board_status(blob):
        return True
    return False


def asks_live_cloud_numbers(text: str) -> bool:
    """True when the ask wants a live revision, tag, or traffic figure."""
    blob = text or ""
    if is_live_inventory_question(blob):
        return True
    lower = blob.lower()
    if "審查雲" in blob or "審查雲端" in blob:
        return True
    # 「正式雲而家有邊啲數字」— live figures, not a generic OFFICIAL_STATUS dump.
    if "正式雲" in blob and any(k in blob for k in ("數字", "邊啲", "修訂", "流量", "revision")):
        return True
    if ("revision" in lower or "修訂" in blob) and any(
        k in blob for k in ("邊個", "係邊", "流量", "而家", "幾多", "名")
    ):
        return True
    if "流量" in blob and any(k in blob for k in ("幾多", "百分比", "%")):
        return True
    return False


def _named_control(blob: str) -> bool:
    return any(name in blob for name in _NAMED_CONTROLS)


def _too_open(text: str) -> bool:
    blob = text or ""
    if any(k in blob for k in _TOO_OPEN):
        return True
    return "你覺得" in blob and not _named_control(blob)


def _not_precise(text: str) -> bool:
    blob = text or ""
    if not any(k in blob for k in _VAGUE_CONTROL):
        return False
    return not _named_control(blob)


def _needs_decision(text: str) -> bool:
    blob = text or ""
    return any(k in blob for k in _DECISION)


def _future_topic(text: str) -> str:
    blob = text or ""
    for marker in _FUTURE_SPLIT:
        if marker in blob:
            tail = blob.split(marker, 1)[1]
            return re.sub(r"[？?。！!\s]", "", tail)
    return ""


def _not_in_docs(text: str, official_blob: str) -> bool:
    blob = text or ""
    if not any(marker in blob for marker in FUTURE_MARKERS):
        return False
    topic = _future_topic(blob)
    if not topic:
        return True
    return topic not in (official_blob or "")


def classify_answer_limit(text: str, official_blob: str = "") -> str | None:
    """Limit code, or None when approved text should answer.

    Procedural questions (how confirmation works) return None.
    """
    if has_programmed_answer(text):
        return None
    if asks_live_cloud_numbers(text):
        return LIVE_CLOUD
    if _too_open(text):
        return TOO_OPEN
    if _not_precise(text):
        return NOT_PRECISE
    if _needs_decision(text):
        return NEEDS_DECISION
    if _not_in_docs(text, official_blob):
        return NOT_IN_DOCS
    return None


def limit_reply(kind: str) -> str:
    return LIMIT_TEXT.get(kind) or LIMIT_TEXT[NOT_IN_DOCS]


_TABLE_LINE = re.compile(r"^\s*\|")
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？\n])")


def guard_model_supplement(program: str, supplement: str) -> str:
    """Drop a supplement that guesses, copies another table, or rewrites terms.

    Official wording such as「行程狀態」stays in the program reply. A supplement
    must not replace it with「行車狀態」or invent「基本定位」.
    """
    program = program or ""
    text = (supplement or "").strip()
    if not text:
        return ""
    if "未能準確回答" in program:
        return ""
    answered = any(
        k in program for k in ("官方文件摘錄", "使用者功能", "下面係按官方文件摘出")
    )
    if answered:
        kept_lines = [line for line in text.splitlines() if not _TABLE_LINE.match(line)]
        text = "\n".join(kept_lines)
    pieces = _SENTENCE_SPLIT.split(text)
    kept = [piece for piece in pieces if "行車狀態" not in piece and "基本定位" not in piece]
    return "".join(kept).strip()
