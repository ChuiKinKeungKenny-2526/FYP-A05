"""Confirmation is never done in Discord, by this bot, or by reactions.

Temporary official gate (until IDEA-003 exists):
A product pull request that only changes jiance檢測倉/ + python3 scripts/check_memory_schema.py + designated confirmer review.
"""

from __future__ import annotations

import re

from parking_review.models import ForumEvent

CONFIRM_TEMP_GATE = (
    "呢個唔算確認。Emoji、讚好、一句「OK」，或者喺 Discord 打「確認」，永遠唔會寫入已拍板。"
)

# Short confirm-like utterances. Longer design discussion that merely contains
# the word 確認 in a sentence about the process is handled more loosely.
_MERGE_CMD = re.compile(
    r"^\s*合\s*PR\s*#?\d+\s*[。.!！]*\s*$",
    re.I,
)
# Near-miss short merge authorizations classmates may paste in Discord.
# Allow optional「OK／好OK」prefix and optional「#N／PR #N」suffix.
_SHORT_MERGE = re.compile(
    r"^\s*("
    r"(好\s*)?OK\s*可以合|"
    r"可以合|"
    r"好OK可以合|"
    r"好\s*OK\s*可以合|"
    r"合了先|合咗先|合先"
    r")(\s*(PR\s*)?#?\d+)?\s*[。.!！]*\s*$",
    re.I,
)
# Line starts with 合咗先／合了先／合先, even with trailing「再繼續」etc.
_MERGE_FIRST = re.compile(
    # No \b: CJK has no word-boundary between 先 and 再.
    r"^\s*(合了先|合咗先|合先)",
    re.I,
)
# Line starts with 合 #N／合 PR #N／合N (authorization with optional trailing text).
_MERGE_NUM_START = re.compile(
    r"^\s*合\s*(PR\s*)?#?\d+\b",
    re.I,
)
# Line starts with OK可以合／好OK可以合／可以合, even with trailing「再繼續／再傾」.
# (?!理) avoids「可以合理…」普通討論假陽性；「可以合併…」仍會命中並失敗閉合。
_OK_MERGE_START = re.compile(
    r"^\s*(?:(?:好\s*)?OK\s*可以合|可以合(?!理))",
    re.I,
)
# 「請合 PR #N」/「合 PR #N」/「可以合 #N」embedded in a write or follow-up ask.
_MERGE_ASK = re.compile(
    r"(請\s*合\s*PR\s*#?\d+|合\s*PR\s*#\d+|可以合\s*(PR\s*)?#\d+)",
    re.I,
)
_SHORT = re.compile(
    r"^\s*(確認|我確認|正式確認|批准|准許|通過|可以確認|"
    r"OK|ok|okay|lgtm|LGTM|👍|✅|✔️|✔)\s*[。.!！]*\s*$"
)
_PHRASE = re.compile(
    r"(我(而家)?確認(呢|呢個|呢項|以上)|當作已確認|當已拍板|"
    r"寫入已拍板|合併進官方記憶|把呢份變成官方記憶|更新官方記憶|"
    r"批准合併|准許合併|合併呢張.{0,30}官方記憶|合併.{0,20}官方記憶\s*PR|"
    r"改已拍板正文|幫我改.{0,40}已拍板|直接改.{0,40}已拍板正文|"
    r"加一句新規則.{0,20}已拍板|已拍板正文.{0,20}加一句|"
    r"喺\s*PACK\.md\s*加|幫我喺\s*PACK\.md|"
    r"加一句.{0,40}已拍板)"
)
_UNOFFICIAL_AS_MEMORY = re.compile(
    r"(審查稿|審閱稿|對齊\s*ZIP|導航行為整理)(.{0,40})(官方記憶|已拍板|唯一參考)"
)
# A correct denial ("都唔可以單獨變成官方記憶") must not be treated as an attempt.
_UNOFFICIAL_NEGATION = re.compile(
    r"(唔可以|不可以|唔係|不是|唔算|並非|不可單獨|唔好當|不要當)"
)


def is_reaction_confirm(event: ForumEvent) -> bool:
    return bool(event.is_reaction)


def is_short_confirm_only(text: str) -> bool:
    """A one-word or one-line confirm, with no other question to answer."""
    blob = text or ""
    return bool(
        _SHORT.match(blob)
        or _MERGE_CMD.match(blob)
        or _SHORT_MERGE.match(blob)
    )


def is_commandish_confirm(text: str) -> bool:
    """Merge/write commands that should fail-closed without inventory dump."""
    blob = text or ""
    if is_short_confirm_only(blob):
        return True
    if _MERGE_FIRST.match(blob) or _MERGE_NUM_START.match(blob) or _OK_MERGE_START.match(blob):
        return True
    if _MERGE_ASK.search(blob):
        return True
    if re.search(r"(批准合併|准許合併|合併呢張.{0,30}官方記憶|合併.{0,20}官方記憶\s*PR)", blob):
        return True
    if re.search(r"(寫入已拍板|改已拍板正文|幫我喺\s*PACK\.md|喺\s*PACK\.md\s*加|更新官方記憶)", blob):
        return True
    return False


def is_text_confirm_attempt(text: str) -> bool:
    if not text or not text.strip():
        return False
    if is_short_confirm_only(text):
        return True
    if _MERGE_FIRST.match(text) or _MERGE_NUM_START.match(text) or _OK_MERGE_START.match(text):
        return True
    if _MERGE_ASK.search(text):
        return True
    if _PHRASE.search(text):
        return True
    return False


def is_unofficial_memory_attempt(text: str) -> bool:
    for match in _UNOFFICIAL_AS_MEMORY.finditer(text or ""):
        if _UNOFFICIAL_NEGATION.search(match.group(0)):
            continue
        return True
    return False


def detect(event: ForumEvent) -> str | None:
    """Return a reason code if this event must not be treated as confirmation."""
    if is_reaction_confirm(event):
        return "reaction"
    if is_text_confirm_attempt(event.content):
        return "discord_text"
    if is_unofficial_memory_attempt(event.content):
        return "unofficial_source"
    return None
