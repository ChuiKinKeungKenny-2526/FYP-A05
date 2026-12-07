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
# Line-start authorize family (classmate Discord paste), with optional trailing text.
# 1) 好／OK／可以合 — allow punctuation between particles（「好，可以合」「OK，可以合」）.
#    (?!理) avoids「可以合理…」；「可以合併…」仍命中。
# 2) Short merge/approve particles: 合啦／合埋先／合呢張／LGTM／批准先／就當確認／合併入 main…
#    「合埋兩個模組…」唔會命中（要「合埋先」）；「當確認路徑」唔會命中。
_OK_MERGE_START = re.compile(
    # 好／好呀／好啊／好喔／好嘅／嗯／OK／OK呀… 可插標點，然後可以合（排除可以合理）
    # Soft particles: 呀啊喔嘅喇啦 — covers live leaks 好喔／好嘅／OK呀可以合
    r"^\s*(?:(?:好(?:呀|啊|喔|嘅|喇|啦)?|嗯)\s*[,，、。.!！:：]?\s*)?(?:OK(?:呀|啊|喔|嘅|喇|啦)?\s*[,，、。.!！:：]?\s*)?可以合(?!理)",
    re.I,
)
_AUTH_CMD_START = re.compile(
    r"^\s*(?:"
    r"合(?:啦|喇|咗|了)(?!理)|"
    r"合完(?:先|啦|喇|再)|"
    r"合得(?:先|啦|喇)|"
    r"就合(?:啦|喇|先)|"
    # Discourse marker + 合 particle（那就合啦／咁合先）；(?!埋|理) 避開「咁合埋兩個」
    r"(?:那就|咁)合(?:啦|喇|先|咗|了)(?!埋|理)|"
    r"合埋先|"
    r"合呢張|"
    r"合\s*PR\s*先|"
    r"lgtm\b|"
    r"(?:批准|准許|通過|合併)(?:先|啦|喇|咗|了)|"
    r"(?:同意|贊成)合併|"
    r"merge\s*(?:先|啦|it)\b|"
    # 就當確認／就當已確認／當已確認／當確認啦…
    r"就當(?:已)?確認|當已確認|當確認(?:啦|喇|先|咗|了)|"
    r"當已拍板|"
    r"合併入\s*main|"
    r"入\s*main\s*先"
    r")",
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
    if (
        _MERGE_FIRST.match(blob)
        or _MERGE_NUM_START.match(blob)
        or _OK_MERGE_START.match(blob)
        or _AUTH_CMD_START.match(blob)
    ):
        return True
    if _MERGE_ASK.search(blob):
        return True
    if re.search(r"(批准合併|准許合併|同意合併|合併呢張.{0,30}官方記憶|合併.{0,20}官方記憶\s*PR)", blob):
        return True
    if re.search(r"(寫入已拍板|改已拍板正文|幫我喺\s*PACK\.md|喺\s*PACK\.md\s*加|更新官方記憶)", blob):
        return True
    return False


def is_text_confirm_attempt(text: str) -> bool:
    if not text or not text.strip():
        return False
    if is_short_confirm_only(text):
        return True
    if (
        _MERGE_FIRST.match(text)
        or _MERGE_NUM_START.match(text)
        or _OK_MERGE_START.match(text)
        or _AUTH_CMD_START.match(text)
    ):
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
