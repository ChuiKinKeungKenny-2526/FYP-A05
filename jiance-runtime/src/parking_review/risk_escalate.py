"""High-risk suggestion escalation: ask 是, then notify the confirmer.

Classmate「是」only escalates a complete risk suggestion into 待確認.
It is never official confirmation. Official confirmation remains
a product PR that only changes jiance檢測倉/ + check_memory_schema.py + the designated confirmer saying
「合 PR #N」to the evaluation assistant. This module never writes
GitHub, never merges product main, and never applies to official cloud.
"""

from __future__ import annotations

import re

from parking_review.high_risk import HighRiskResult
from parking_review.models import ForumEvent, Suggestion
from parking_review.suggestion import parse_suggestion
from parking_review.thread_history import (
    effective_history,
    prior_complete_suggestions,
    thread_already_pending,
)

# Distinctive ask line, used to recognise a thread waiting for「是」.
ASK_SUBMIT_MARKER = "若你仍然想提交，請再單獨回覆「是」。"

YES_NOT_CONFIRM = "呢個「是」只係升級到指定確認人，不是正式確認，亦唔等於已拍板。"

_YES_RE = re.compile(r"^是\s*[。.!！]?$")


def is_escalate_yes(text: str) -> bool:
    """True only for a standalone「是」(optional trailing punctuation)."""
    raw = (text or "").strip()
    if not raw:
        return False
    return bool(_YES_RE.fullmatch(raw))


def format_ask_still_submit(
    *,
    version: str = "",
    risk: HighRiskResult | None = None,
    entry_reasons: list[str] | None = None,
    superseded: list[str] | None = None,
) -> str:
    """Ask the classmate to answer 是 before 待確認 is opened."""
    lines: list[str] = []
    if risk is not None and risk.forced:
        reasons = "、".join(risk.reasons) if risk.reasons else "高風險篩查命中"
        lines.append(f"程式已標呢次為高風險：{reasons}。呢個不是格式問題。")
    else:
        why = "；".join(r for r in (entry_reasons or []) if r)
        if why:
            lines.append(f"呢次不是格式問題，但要先交指定確認人。{why}。")
        else:
            lines.append("呢次不是格式問題，但要先交指定確認人。")
    label = f"呢份建議 {version}" if (version or "").strip() else "呢份建議"
    lines.append(f"{label}尚未入待確認。{ASK_SUBMIT_MARKER}")
    if superseded:
        lines.append(
            "若你再答「是」，先前嘅建議版本 "
            + "、".join(superseded)
            + f" 就會作廢，而家以 {version or '呢一版'} 為準。"
        )
    lines.append(YES_NOT_CONFIRM)
    lines.append(
        "喺 Discord 打「確認」或「是」都唔會寫入已拍板，"
        "機械人亦唔會合併產品 pull request 或自動 apply。"
    )
    return "\n".join(lines)


def format_escalated_to_confirmer(
    *,
    version: str = "",
    fingerprint: str = "",
    forced_high_risk: bool = False,
    high_risk_wait: str = "",
    interim: str = "",
    void_line: str = "",
) -> str:
    """Tell the classmate to wait after they answered 是. Not confirmation."""
    lines: list[str] = []
    if void_line:
        lines.append(void_line.rstrip())
    lines.append("已收到你再答嘅「是」，已通知指定確認人。請等指定確認人確認。")
    lines.append(YES_NOT_CONFIRM)
    lines.append(
        "正式確認仍然要走只改 jiance檢測倉/ 嘅產品倉 pull request，並由指定確認人講「合 PR #N」。"
        "喺 Discord 打「確認」或「是」都不是正式確認。"
    )
    if forced_high_risk and high_risk_wait:
        lines.append(high_risk_wait)
    else:
        lines.append("未確認之前，唔好當已拍板，亦唔好合併入產品 main 或 apply。")
    if interim:
        lines.append(interim.rstrip())
    bits = []
    if version:
        bits.append(f"建議版本：{version}")
    if fingerprint:
        bits.append(f"指紋 `{fingerprint[:12]}`")
    if bits:
        lines.append("；".join(bits))
    return "\n".join(lines)


def format_yes_already_pending(*, version: str = "") -> str:
    label = f"呢份建議 {version}" if (version or "").strip() else "呢份建議"
    return (
        f"{label}已經入咗待確認，請等指定確認人。"
        f"{YES_NOT_CONFIRM}"
        "機械人亦唔會合併產品 pull request 或自動 apply。"
    )


def format_yes_not_awaiting() -> str:
    return (
        "而家未見到要再確認提交嘅風險建議。"
        "呢個「是」不是正式確認，亦唔會通知指定確認人。"
    )


def latest_complete_suggestion(event: ForumEvent) -> Suggestion | None:
    found = prior_complete_suggestions(event)
    return found[-1] if found else None


def thread_awaiting_escalate(event: ForumEvent) -> bool:
    """True when the latest complete suggestion was asked to answer 是, and is not yet pending."""
    suggestion = latest_complete_suggestion(event)
    if suggestion is None or not suggestion.complete:
        return False
    history = effective_history(event)
    last_complete_idx = -1
    for i, msg in enumerate(history):
        if msg.is_bot:
            continue
        parsed = parse_suggestion(msg.content or "")
        if parsed.complete and parsed.short_version:
            last_complete_idx = i
    if last_complete_idx < 0:
        return False
    saw_ask = False
    for msg in history[last_complete_idx + 1 :]:
        if not msg.is_bot:
            continue
        text = msg.content or ""
        if ASK_SUBMIT_MARKER in text:
            saw_ask = True
        if any(
            marker in text
            for marker in (
                "已準備待確認草稿",
                "待確認通知：",
                "已收到你再答嘅「是」，已通知指定確認人",
            )
        ):
            return False
    return saw_ask


def pending_version_already_queued(event: ForumEvent, version: str) -> bool:
    """True when this thread already entered pending for this version (or any, if version empty)."""
    if not thread_already_pending(event):
        return False
    if not (version or "").strip():
        return True
    history = effective_history(event)
    # A later ask for a newer version means the old pending item is being replaced.
    last_ask_after_pending = False
    saw_pending = False
    for msg in history:
        if not msg.is_bot:
            continue
        text = msg.content or ""
        if "已準備待確認草稿" in text or "待確認通知：" in text or "已收到你再答嘅「是」，已通知指定確認人" in text:
            saw_pending = True
            last_ask_after_pending = False
        if ASK_SUBMIT_MARKER in text:
            last_ask_after_pending = True
    if last_ask_after_pending:
        return False
    return saw_pending
