"""Short Discord notifications. Long discussion belongs in the forum thread."""

from __future__ import annotations

import re

from parking_review.models import PendingDraft
from parking_review.reply_refs import (
    INDEX_GAP_KEY_PREFIX,
    REF_CONFIRM_PATH,
    REF_CONFIRMER_DISCUSSION,
    IndexGap,
    cite_line,
    is_official_public_url,
    replace_github_urls,
    short_github_index,
)

# Neutralize mass mentions in user-supplied notice fields. Do not @everyone/@here.
_MASS_MENTION_RE = re.compile(r"@(everyone|here)", re.I)


def mention_user(user_id: str) -> str:
    """Return a Discord user mention, or empty if the id is missing or not a snowflake."""
    uid = (user_id or "").strip()
    if uid.isdigit():
        return f"<@{uid}>"
    return ""


def safe_notice_text(text: str) -> str:
    """Keep user text readable, but do not let it fire @everyone / @here."""
    return _MASS_MENTION_RE.sub(lambda m: "@\u200b" + m.group(1), text or "")


def format_inspect_notice(
    *,
    title: str,
    link: str,
    conclusion: str = "",
    high_risk_summary: str = "",
    author_id: str = "",
) -> str:
    bits = [f"檢查通知：{safe_notice_text(replace_github_urls(title))}".strip()]
    if conclusion:
        bits.append(f"結果：{safe_notice_text(replace_github_urls(conclusion))}")
    if high_risk_summary:
        bits.append(f"高風險摘要：{safe_notice_text(high_risk_summary)}")
    if (link or "").startswith("http"):
        short = short_github_index(link)
        if short:
            bits.append(short)
        elif "discord.com" in link or "discordapp.com" in link or "discord.gg" in link:
            bits.append(f"連結：{link}")
    bits.append("要傾就去論壇開帖或喺原審查帖跟住傾，唔好喺本頻道開長討論。")
    text = "\n".join(bits)
    mention = mention_user(author_id)
    if mention:
        return f"{mention} {text}"
    return text


def format_pending_notice(
    *,
    draft: PendingDraft,
    thread_url: str,
    status_board_url: str = "",
    want: str = "",
    impact: str = "",
    entry_reasons: list[str] | None = None,
    confirmer_user_id: str = "",
) -> str:
    mention = mention_user(confirmer_user_id)
    title = safe_notice_text(draft.title)
    head = f"待確認通知：{title}"
    if mention:
        head = f"{mention} {head}"

    lines = [
        head,
        f"建議版本：{draft.short_version}；指紋 `{draft.fingerprint[:12]}`",
        f"想改乜：{safe_notice_text(want) or '（建議未有寫明）'}",
        f"影響邊度：{safe_notice_text(impact) or '（建議未有寫明）'}",
    ]
    if entry_reasons:
        reasons = "；".join(safe_notice_text(r) for r in entry_reasons if r)
        lines.append(f"點解入隊：{reasons}" if reasons else "點解入隊：程式已將此建議列入待確認。")
    else:
        lines.append("點解入隊：程式已將此建議列入待確認。")

    thread = thread_url or "（本地測試，未有 Discord 連結）"
    lines.append(f"討論帖：{thread}")
    lines.append(
        "指定確認人請喺呢條通知底下嘅確認人討論串傾同貼確認版正文。"
        "呢條通知唔等於已確認，亦唔好喺本頻道開長討論。"
    )
    # Short index only; raw GitHub board URLs belong in 倉庫索引, not this notice.
    # status_board_url is accepted for backward compatibility but not printed.
    del status_board_url
    lines.append("現況板")
    if draft.status_board_note:
        lines.append(draft.status_board_note)
    lines.append("確認唔係喺呢度打字完成，亦唔可以用反應或「OK」代替。")
    lines.append(cite_line([REF_CONFIRM_PATH, REF_CONFIRMER_DISCUSSION]))
    return "\n".join(lines)


def attach_confirmer_thread_info(
    notice: str,
    *,
    thread_url: str = "",
    failed: bool = False,
) -> str:
    """Append the private confirmer-thread jump link, or a creation-failure note."""
    from parking_review.confirmer_thread import THREAD_CREATE_FAILED_LINE

    blob = (notice or "").rstrip()
    if failed or not (thread_url or "").strip():
        line = THREAD_CREATE_FAILED_LINE
    else:
        line = (
            f"確認人討論串：{thread_url.strip()}\n"
            "請喺呢條私人討論串貼確認版正文同繼續傾；唔好喺 #待確認通知 頻道開長討論。"
        )
    if line in blob:
        return blob
    return blob + "\n" + line


def redirect_from_inspect_channel() -> str:
    return "呢個頻道只放短通知。請返論壇開帖或喺原審查帖繼續傾。"


def redirect_from_pending_channel() -> str:
    return (
        "呢度只通知指定確認人有項目入隊列。確認唔係喺呢度打字完成。"
        "請到呢條通知底下嘅確認人討論串繼續傾；同學討論請返論壇。"
    )



def _hk_now_label() -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    now = datetime.now(ZoneInfo("Asia/Hong_Kong"))
    return now.strftime("%Y-%m-%d %H:%M") + "（香港時間）"


def extract_gap_key(text: str) -> str:
    match = re.search(rf"{re.escape(INDEX_GAP_KEY_PREFIX)}(\S+)", text or "")
    return match.group(1) if match else ""


def is_open_gap_notice(text: str, key: str) -> bool:
    """True if this #檢查通知 is the still-unpatched backlog for `key`."""
    if not key or extract_gap_key(text) != key:
        return False
    if "狀態：已補" in (text or ""):
        return False
    return True


def find_open_gap_notice(texts: list[str], key: str) -> str:
    """Return the first still-open backlog notice for this key, or empty."""
    for item in texts or []:
        if is_open_gap_notice(item, key):
            return item
    return ""


def format_index_gap_notice(
    gap: IndexGap,
    *,
    reply_jump: str = "",
    count: int = 1,
    last_seen: str = "",
) -> str:
    """Short #檢查通知 for a missing index entry. Discord-only; never writes GitHub."""
    name = safe_notice_text(gap.short_name or gap.key)
    lines = [f"檢查通知：索引未有「{name}」，暫用完整連結"]
    if gap.url and is_official_public_url(gap.url):
        # Official public page only; do not shorten this fallback URL.
        lines.append(gap.url)
    jump = (reply_jump or "").strip()
    if jump.startswith("http") and ("discord.com" in jump or "discordapp.com" in jump or "discord.gg" in jump):
        lines.append(f"返去該則回覆：{jump}")
    lines.append("要傾就去論壇開帖或喺原審查帖跟住傾，唔好喺本頻道開長討論。")
    status = f"狀態：未補 · 次數 {max(1, int(count))}"
    if last_seen:
        status += f" · 最後出現 {last_seen}"
    lines.append(status)
    lines.append(f"{INDEX_GAP_KEY_PREFIX}{gap.key}")
    text = "\n".join(lines)
    # Mass mentions must never fire, even if a short name tried to include them.
    return safe_notice_text(text).replace("@everyone", "@\u200beveryone").replace("@here", "@\u200bhere")


def plan_index_gap_notice(
    gap: IndexGap,
    existing_texts: list[str] | None = None,
    *,
    reply_jump: str = "",
) -> str:
    """Format a new notice, or empty if an open notice for this key already exists."""
    if not gap or not gap.key:
        return ""
    if find_open_gap_notice(list(existing_texts or []), gap.key):
        return ""
    return format_index_gap_notice(gap, reply_jump=reply_jump)


_COUNT_RE = re.compile(r"次數\s+(\d+)")


def bump_gap_notice(text: str, *, last_seen: str = "") -> str:
    """Update count / last-seen on an existing still-open notice. No new post."""
    blob = text or ""
    seen = last_seen or _hk_now_label()

    def _inc(match: re.Match[str]) -> str:
        return f"次數 {int(match.group(1)) + 1}"

    if _COUNT_RE.search(blob):
        blob = _COUNT_RE.sub(_inc, blob, count=1)
    elif "狀態：未補" in blob:
        blob = blob.replace("狀態：未補", "狀態：未補 · 次數 2", 1)
    if "最後出現" in blob:
        blob = re.sub(r"· 最後出現 [^\n]+", f"· 最後出現 {seen}", blob, count=1)
    elif "狀態：未補" in blob:
        blob = re.sub(r"(狀態：未補[^\n]*)", lambda m: m.group(1) + f" · 最後出現 {seen}", blob, count=1)
    return blob


def format_supplement_ready_notice(
    *,
    thread_url: str,
    title: str = "",
    author_id: str = "",
) -> str:
    """Short #檢查通知 after a deferred model supplement is later posted.

    Used for 請審查 posts that already use this channel; discussion stays on the original thread.
    """
    return format_inspect_notice(
        title=title or "模型補充已寫喺討論帖",
        link=thread_url or "",
        conclusion="模型補充已寫喺討論帖，唔使重新再交。",
        author_id=author_id,
    )
