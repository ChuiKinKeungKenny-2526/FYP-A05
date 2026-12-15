"""Confirmation is never done in Discord, by this bot, or by reactions.

Temporary official gate (until IDEA-003 exists):
A product pull request that only changes jiance檢測倉/ + python3 scripts/check_memory_schema.py + designated confirmer review.

Authorization near-misses use a *structural* matcher (stance → action → trail),
not an ever-growing list of full Discord utterances. Procedure questions
(可唔可以＋合／合併／…) are not authorization; query_topics.asks_confirm_path
routes those to 確認路徑.
"""

from __future__ import annotations

import re

from parking_review.models import ForumEvent

CONFIRM_TEMP_GATE = (
    "呢個唔算確認。Emoji、讚好、一句「OK」，或者喺 Discord 打「確認」，永遠唔會寫入已拍板。"
)

# --- Structural authorization grammar ---------------------------------
# Shape (line-start):  [stance / soft particle]*  ACTION  [trail]*
# Recognize the shape; do not enumerate every full phrase classmates may paste.

# Stance / soft-particle / short-ack class (leading). Punctuation allowed between tokens.
# Soft bits (的／耶／喔／嘅…) are tokens of the same class, not full-phrase entries.
# Short acks (收到／行／係／YES) stand where 好／嗯／OK would.
_STANCE_TOK = (
    r"(?:"
    r"好|OK|ok|Okay|okay|YES|Yes|yes|"
    r"嗯|喔|嘅|呀|啊|喇|啦|的|耶|"
    r"那就|咁|就|"
    r"收到|行|係"
    r")"
)
_GAP = r"[\s,，、。.!！:：]*"
_LEAD = rf"(?:{_STANCE_TOK}{_GAP})*"

# Closed action set (approval / merge / treat-as-confirmed). Exclusions:
#   可以合(?!理)  → 避开「可以合理…」
#   合埋先 only   → 「合埋兩個模組…」唔算
#   當確認+粒子   → 「當確認路徑」唔算
#   合＋粒子／PR／號 → bare「合」mid-sentence 唔算（要行首＋標記）
_ACTION = (
    r"(?:"
    r"可以合(?!理)|"
    r"合埋先|"
    r"合呢張|"
    r"合完|"
    r"合得|"
    r"合\s*PR|"
    r"合\s*#?\d+|"
    r"合(?:啦|喇|咗|了|先)|"
    r"lgtm\b|"
    r"merge\b|"
    r"ship\s*it\b|"
    # 批准／准許／通過 要有合併或粒子，避免單字討論誤中（單字由 _SHORT 處理）
    r"(?:批准|准許|通過)(?:合併|先|啦|喇|咗|了)|"
    r"(?:同意|贊成)合併|"
    r"合併入\s*main|"
    r"入\s*main\s*先|"
    # 合併＋粒子（唔要裸「合併兩個模式」）
    r"合併(?:先|啦|喇|咗|了)|"
    # 就當／當作 + 確認／拍板（唔要「當確認路徑」）
    r"就當(?:已)?(?:確認|拍板)|"
    r"當作已確認|"
    r"當已確認|"
    r"當確認(?=啦|喇|先|咗|了)|"
    r"當已拍板"
    r")"
)

# Trailing particles / follow-ups after the action (再繼續、#N、先…).
_TRAIL = (
    r"(?:"
    r"[\s,，、。.!！:：]*"
    r"(?:"
    r"先|啦|喇|咗|了|完|"
    r"再(?:繼續|傾)|"
    r"之後再(?:繼續|傾)|"
    r"完再(?:繼續|傾)|"
    r"it\b|"
    r"(?:PR\s*)?#?\d+"
    r")"
    r")*"
)

# Full line-start structural authorization.
_STRUCT_AUTH = re.compile(
    rf"^\s*{_LEAD}{_ACTION}{_TRAIL}",
    re.I,
)

# Procedure / howto about confirm-merge: never treat as authorization.
# Covers 可唔可以… and 點樣／要點／邊個／手續…＋合／確認 (confirm-path instead).
_PROCEDURE_Q = re.compile(r"可[唔不]可以", re.I)
_HOWTO_CUE = re.compile(
    r"(?:"
    r"要點(?:做|樣)?|點樣|點做|"
    r"點先(?:可以|算)?|"
    r"邊個|邊位|邊人|"
    r"手續|經邊|係點|"
    r"how\s+to\s+(?:confirm|merge)|how\s+do\s+i\s+(?:confirm|merge)"
    r")",
    re.I,
)
_CONFIRM_VERB = re.compile(r"(?:合|合併|確認|merge\b|lgtm\b|批准|准許)", re.I)

# Exact one-line confirm tokens (no other question).
_SHORT = re.compile(
    r"^\s*(確認|我確認|正式確認|批准|准許|通過|可以確認|"
    r"OK|ok|okay|lgtm|LGTM|👍|✅|✔️|✔)\s*[。.!！]*\s*$"
)

# Exact「合 PR #N」alone (also covered structurally; kept for short-only).
_MERGE_CMD = re.compile(
    r"^\s*合\s*PR\s*#?\d+\s*[。.!！]*\s*$",
    re.I,
)

# Embedded write/merge asks inside a longer paste.
_MERGE_ASK = re.compile(
    r"(請\s*合\s*PR\s*#?\d+|合\s*PR\s*#\d+|可以合\s*(PR\s*)?#\d+)",
    re.I,
)

# Write-official / treat-as-confirmed phrases (not particle dictionaries).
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
_UNOFFICIAL_NEGATION = re.compile(
    r"(唔可以|不可以|唔係|不是|唔算|並非|不可單獨|唔好當|不要當)"
)

# Mid-line commandish write/merge (not line-start Discord paste).
_WRITE_CMD = re.compile(
    r"(批准合併|准許合併|同意合併|贊成合併|"
    r"合併呢張.{0,30}官方記憶|合併.{0,20}官方記憶\s*PR|"
    r"寫入已拍板|改已拍板正文|幫我喺\s*PACK\.md|喺\s*PACK\.md\s*加|更新官方記憶)"
)


def _is_procedure_question(text: str) -> bool:
    """Howto / who / 可唔可以 about confirm-merge → 確認路徑，唔當授權。"""
    blob = text or ""
    if not blob.strip():
        return False
    if _PROCEDURE_Q.search(blob):
        return True
    # 「合 PR 要點做？」「邊個先可以合？」etc.
    if _HOWTO_CUE.search(blob) and _CONFIRM_VERB.search(blob):
        return True
    return False


def matches_structural_auth(text: str) -> bool:
    """True when the line matches stance* + action + trail* (authorization intent)."""
    blob = text or ""
    if not blob.strip():
        return False
    if _is_procedure_question(blob):
        return False
    return bool(_STRUCT_AUTH.match(blob))


def is_reaction_confirm(event: ForumEvent) -> bool:
    return bool(event.is_reaction)


def is_short_confirm_only(text: str) -> bool:
    """A one-word or one-line confirm, with no other question to answer."""
    blob = text or ""
    # Procedure-question shape is never a short authorize token.
    if _is_procedure_question(blob):
        return False
    if _SHORT.match(blob) or _MERGE_CMD.match(blob):
        return True
    # Whole-line structural auth with little else (used by short-only callers).
    if matches_structural_auth(blob) and len(blob.strip()) <= 40:
        # Exclude long discussion that merely starts with an auth-looking token.
        # Short Discord pastes (合咗先、OK可以合 #85) stay short-only.
        return True
    return False


def is_commandish_confirm(text: str) -> bool:
    """Merge/write commands that should fail-closed without inventory dump."""
    blob = text or ""
    # Write/merge embeds still fail-closed even if the paste also says 可唔可以.
    if _MERGE_ASK.search(blob) or _WRITE_CMD.search(blob):
        return True
    # Pure procedure questions are not authorization (confirm-path instead).
    if _is_procedure_question(blob):
        return False
    if is_short_confirm_only(blob) or matches_structural_auth(blob):
        return True
    return False


def is_text_confirm_attempt(text: str) -> bool:
    if not text or not text.strip():
        return False
    # Phrase / embedded merge-asks outrank the procedure-question carve-out,
    # so 「寫入已拍板，可唔可以？」still fail-closed.
    if _MERGE_ASK.search(text) or _PHRASE.search(text):
        return True
    if _is_procedure_question(text):
        return False
    if is_short_confirm_only(text) or matches_structural_auth(text):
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


def is_bare_acknowledgement(text: str) -> bool:
    """True when the whole post is only a short ack/thanks — no real question.

    Structural: after stripping punctuation/whitespace, every remaining character
    belongs to the closed stance/ack/thanks class already used for soft particles.
    Not an authorization matcher, and not an open synonym dictionary.
    「放行先」and other metaphorical phrases are intentionally excluded.
    """
    import re

    blob = (text or "").strip()
    if not blob:
        return True
    cleaned = re.sub(r"[\s,，、。.\.!！?？:：;；…~～「」『』\"'‘’“”]+", "", blob)
    if not cleaned:
        return True
    # Closed class only — same family as soft stance particles + common thanks.
    return bool(
        re.fullmatch(
            r"(?:"
            r"好的?|收到|行|係|嗯|喔|呀|啊|喇|啦|的|耶|"
            r"OK|ok|Okay|okay|YES|Yes|yes|"
            r"謝謝|唔該|多謝|感謝|thx|thanks|thankyou|Thanks|THX"
            r")+",
            cleaned,
            re.I,
        )
    )
