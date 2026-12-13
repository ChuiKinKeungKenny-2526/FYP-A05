"""Designated-confirmer private thread: discussion, veto/pause, confirm-ready draft.

Official confirmation remains a product-repo PR that only changes jiance檢測倉/, merged after the confirmer says「合 PR #N」.
This module never writes GitHub or official memory.
"""

from __future__ import annotations

import re

from parking_review.models import ForumEvent
from parking_review.thread_history import VETO_HEADER, effective_history

# Exact phrase that marks wording as a confirm-ready draft. Not confirmation.
READY_PHRASE = "呢個就係確認版"
_OVERRULE_PHRASE = "已否決呢個反對"

READY_MARK_TEXT = (
    "已把呢份正文標成確認稿，可以開一張只改 jiance檢測倉/ 嘅產品倉 pull request。\n"
    "呢個仍然不是確認，更加不是已拍板。機械人唔會寫 GitHub。\n"
    "正式確認仍然要指定確認人講「合 PR #N」之後，先合併只改 jiance檢測倉/ 嘅產品倉 pull request。\n"
    "引用：確認路徑、確認人討論"
)

READY_BLOCKED_TEXT = (
    "而家唔能夠把正文標成確認稿，因為仍然有未回應嘅「第一線反對：」。\n"
    "請先回應呢個反對，或者之後喺官方記憶 PR 寫明「已否決呢個反對」。\n"
    "呢則「呢個就係確認版」唔算確認，機械人亦唔會寫 GitHub。\n"
    "引用：確認人討論"
)

# Visible confirmer-thread discussion fallback when Vertex is off or fails.
# Must stay short: no official-item catalogue, no confirmation ritual.
DISCUSSION_FALLBACK = (
    "第一線暫時未能完成判斷（模型未能回覆）。呢則回覆不是確認。"
)
DISCUSSION_NOT_CONFIRM = "呢則回覆不是確認。"

CONFIRMER_STARTER = (
    "討論去 #計劃討論。要「泊車副駕 測試」答，就 @ 佢，或者回覆佢之前嘅訊息。\n"
    "官方記憶確認係指定確認人自己改檔並合併。呢則回覆不是確認。\n"
    "引用：確認路徑"
)

THREAD_CREATE_FAILED_LINE = (
    "討論去 #計劃討論。官方記憶確認係指定確認人自己改檔並合併。"
    "喺呢度打字唔算確認。"
)

_PUNCT = r"[。.!！]?"


def is_confirm_ready_phrase(text: str) -> bool:
    """True only when the message is exactly the fixed phrase (optional trailing punctuation)."""
    raw = (text or "").strip()
    if not raw:
        return False
    return bool(re.fullmatch(rf"{re.escape(READY_PHRASE)}\s*{_PUNCT}", raw))


def is_confirmer_thread(event: ForumEvent | None) -> bool:
    return bool(event is not None and event.channel_kind == "confirmer_thread")


def unanswered_veto_in_thread(event: ForumEvent, extra_text: str = "") -> bool:
    """True when the latest「第一線反對：」has no later user reply (other than the ready phrase)."""
    history = effective_history(event)
    last_veto = -1
    for i, msg in enumerate(history):
        if VETO_HEADER in (msg.content or ""):
            last_veto = i
    if last_veto >= 0:
        for msg in history[last_veto + 1 :]:
            if msg.is_bot:
                continue
            body = (msg.content or "").strip()
            if body and not is_confirm_ready_phrase(body):
                return False
        return True
    return VETO_HEADER in (extra_text or "")


def confirmer_thread_name(title: str, version: str) -> str:
    base = f"確認 {version or ''}：{title or ''}".replace("\n", " ")
    base = re.sub(r"@(everyone|here)", "…", base, flags=re.I)
    base = re.sub(r"<@&?\d+>", "", base)
    base = re.sub(r"\s+", " ", base).strip(" ：:")
    return (base or "確認討論")[:100]
