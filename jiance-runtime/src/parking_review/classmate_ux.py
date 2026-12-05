"""Classmate-visible model UX: hide internals, route thinking, and forum upgrades.

This module never writes GitHub and never treats Discord as confirmation.
The everyday→deeper upgrade gate is deterministic: it follows the last
visible supplement tier, and does not re-judge from the current
programmatic reply (enter_pending / 高風險) to block a switch.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from parking_review.config import Config
from parking_review.models import ForumEvent, Reply
from parking_review.thread_history import PENDING_MARKERS, effective_history
from parking_review.usages import Usage

# Exact classmate request. Extra wording such as「個模型好廢」does not count.
UPGRADE_PHRASE = "用較深層模型再答"

TIER_EVERYDAY = "everyday"
TIER_DEEPER = "deeper"

# Forum-visible supplement labels. No model id, no thinking level.
# Do not append「不是官方記憶」: the confirm path already enforces that, and
# repeating it on every supplement does not change what classmates can do.
SUPPLEMENT_DISCLAIMER_EVERYDAY = "（以下係模型補充，而家用日常模型）"
SUPPLEMENT_DISCLAIMER_DEEP = "（以下係模型補充，而家用較深層模型）"
# Current short label for leftover crumbs (no tier). Legacy form is history only.
SUPPLEMENT_DISCLAIMER = "（以下係模型補充）"
SUPPLEMENT_DISCLAIMER_LEGACY = "（以下係模型補充，不是官方記憶）"

# Visible when the model supplement could not be produced after 429.
# Durable retry-queue marker on the original Discord post (DEC-014: not Firestore).
# Do not put model ids, thinking levels, or exception names here.
DEFERRED_SUPPLEMENT_NOTICE = (
    "模型暫時忙，補充稍後會再出。以上程式第一行仍然有效，唔使重新再交。"
)
DEFERRED_SUPPLEMENT_MARKER = "模型暫時忙，補充稍後會再出"
# Slightly fuller confirmer-thread wording. Still no exception names or model ids.
DEFERRED_SUPPLEMENT_CONFIRMER = (
    "模型端點暫時未能完成補充，稍後會自動再試。以上程式回覆仍然有效。"
)
# Follow-up on the original post after a later successful retry.
SUPPLEMENT_FOLLOWUP_NOTICE = "先前模型忙，而家補上。唔使重新再交。"

# Stable visible phrases. Thread state is inferred from these after a restart.
UPGRADE_SWITCHED = "（已由日常模型改用較深層模型再答）"
UPGRADE_SWITCHED_STEM = "已由日常模型改用較深層模型再答"
UPGRADE_SWITCHED_LEGACY = "已改用較深層模型再答。"
ALREADY_DEEPEST = "呢題已經用緊較深層模型，係最高一檔自動模型，冇再高一檔。"
ALREADY_DEEPEST_LEGACY = "呢題已經用咗最高一檔自動模型，冇再高一檔。"
ASK_FOR_EVIDENCE = "請把試過咩、點失敗一齊貼出。"
SAME_DEEP_ALLOWED = "可以用同一個較深層模型再答一次，之後就要人接手。"
SAME_DEEP_RERAN = "（呢次用同一個較深層模型再答一次；之後就要人接手，唔好再靠換模型。）"
SAME_DEEP_RERAN_LEGACY = "呢次用同一個較深層模型再答一次，之後就要人接手，唔好再靠換模型。"
PERSON_TAKEOVER = "同一個較深層模型已經再答過一次，之後要人接手，唔好再靠換模型。"

ALREADY_DEEPEST_MESSAGE = ALREADY_DEEPEST + ASK_FOR_EVIDENCE + SAME_DEEP_ALLOWED

# Mentions of 高風險 that are explicitly “not high risk”.
_NOT_HIGH_RISK = (
    "未必須升級為全局或高風險",
    "程式未強制標高風險",
    "不是高風險",
    "唔算高風險",
    "並非高風險",
    "唔係高風險",
)

_EVIDENCE_HINTS = (
    "失敗",
    "試過",
    "過唔到",
    "報錯",
    "錯誤",
    "仍然",
    "唔得",
    "通過唔到",
    "跑唔過",
    "檢查失敗",
    "error",
    "failed",
    "traceback",
    "exception",
)

_PUNCT = r"[。.!！？?、，,]?"
_SENTENCE_SPLIT = re.compile(r"[。.!！？?\n]+")
_THINKING_MENTION = re.compile(
    r"(?:,\s*)?thinking\s+(low|medium|high|xhigh)",
    re.IGNORECASE,
)
_FAILED_SUPPLEMENT = re.compile(
    r"模型補充未能完成（[^）]*）。以上程式回覆仍然有效。|"
    r"模型補充未能完成[^\n]*"
)
DEEP_FALLBACK_SENTENCE = "（較深層模型未能使用，已改用日常模型。呢句不是官方記憶。）"
_FALLBACK_USED_EVERYDAY = "較深層模型未能使用，已改用日常模型"

# Visible deeper-tier signals, including pre-fix leftovers. Order does not
# include a bare「日常模型」/「較深層模型」scan of the fallback sentence.
_DEEPER_VISIBLE = (
    UPGRADE_SWITCHED_STEM,
    UPGRADE_SWITCHED_LEGACY.rstrip("。"),
    "而家用較深層模型",
    "gemini-4-neon",
    ALREADY_DEEPEST,
    ALREADY_DEEPEST_LEGACY,
    SAME_DEEP_RERAN,
    SAME_DEEP_RERAN_LEGACY,
    PERSON_TAKEOVER,
)

_EVERYDAY_VISIBLE = (
    "而家用日常模型",
    "gemini-4-hydrogen",
)

_UPGRADE_USED_MARKS = (
    UPGRADE_SWITCHED_STEM,
    UPGRADE_SWITCHED_LEGACY.rstrip("。"),
)

_ASKED_DEEPEST_MARKS = (
    ALREADY_DEEPEST,
    ALREADY_DEEPEST_LEGACY,
)

# Starts of a classmate-visible supplement block (new labels, then legacy).
_SUPPLEMENT_STARTS = (
    "\n\n" + UPGRADE_SWITCHED,
    "\n\n" + UPGRADE_SWITCHED_STEM,
    "\n\n" + UPGRADE_SWITCHED_LEGACY.rstrip("。"),
    "\n\n" + SAME_DEEP_RERAN,
    "\n\n" + SAME_DEEP_RERAN_LEGACY,
    "\n\n" + SUPPLEMENT_DISCLAIMER_EVERYDAY,
    "\n\n" + SUPPLEMENT_DISCLAIMER_DEEP,
    "\n\n" + SUPPLEMENT_DISCLAIMER,
    "\n\n" + SUPPLEMENT_DISCLAIMER_LEGACY,
    "\n\n（以下係模型補充",
    "\n\n（模型補充",
)


@dataclass(frozen=True)
class ThreadModelState:
    upgrade_used: bool
    already_deep: bool
    failure_rerun_used: bool
    awaiting_evidence: bool
    last_enrich_was_deep: bool
    last_visible_tier: str | None = None


@dataclass(frozen=True)
class ModelRoute:
    deep: bool
    thinking_level: str


def is_upgrade_request(text: str) -> bool:
    """True when the exact upgrade phrase appears as its own sentence."""
    raw = (text or "").strip()
    if not raw:
        return False
    if re.fullmatch(rf"{_PUNCT}\s*{re.escape(UPGRADE_PHRASE)}\s*{_PUNCT}", raw):
        return True
    for part in _SENTENCE_SPLIT.split(raw):
        piece = part.strip()
        if not piece:
            continue
        if re.fullmatch(rf"{_PUNCT}\s*{re.escape(UPGRADE_PHRASE)}\s*{_PUNCT}", piece):
            return True
    return False


def has_failure_evidence(text: str) -> bool:
    """True when the message, besides the upgrade phrase, describes a failed attempt."""
    raw = text or ""
    remainder = re.sub(re.escape(UPGRADE_PHRASE), "", raw)
    remainder = re.sub(r"[。.!！？?\s，、,]+", "", remainder)
    if len(remainder) < 6:
        return False
    lower = raw.lower()
    for hint in _EVIDENCE_HINTS:
        if hint.isascii():
            if hint.lower() in lower:
                return True
        elif hint in raw:
            return True
    return False


def programmatic_says_high_risk(text: str) -> bool:
    """True when programmatic text labels the case as high-risk, not a negation."""
    blob = text or ""
    if "高風險" not in blob:
        return False
    masked = blob
    for snippet in _NOT_HIGH_RISK:
        masked = masked.replace(snippet, "")
    return "高風險" in masked


def reply_is_deep(reply: Reply | None) -> bool:
    if reply is None:
        return False
    return bool(reply.enter_pending) or programmatic_says_high_risk(reply.text or "")


def resolve_model_route(
    event: ForumEvent,
    reply: Reply,
    *,
    force_deep: bool = False,
) -> ModelRoute:
    """Pick everyday vs deeper model and a per-call thinking level. No classifier LLM."""
    if force_deep or reply_is_deep(reply):
        return ModelRoute(deep=True, thinking_level="high")
    if event.usage == Usage.QUERY:
        return ModelRoute(deep=False, thinking_level="medium")
    return ModelRoute(deep=False, thinking_level="high")


def visible_supplement_tier(text: str) -> str | None:
    """Return everyday/deeper from visible last-tier signals, or None if unmarked.

    Reads raw Discord history, including pre-fix hydrogen/neon leftovers.
    Does not use enter_pending or 高風險 inference.
    """
    blob = text or ""
    if not blob.strip():
        return None
    has_deeper = any(mark in blob for mark in _DEEPER_VISIBLE)
    has_everyday = any(mark in blob for mark in _EVERYDAY_VISIBLE)
    has_fallback = _FALLBACK_USED_EVERYDAY in blob
    # A successful deeper mark wins even if 日常模型 appears in the switch sentence
    # or a leftover fallback sentence sits in the same message.
    if has_deeper:
        return TIER_DEEPER
    if has_everyday or has_fallback:
        return TIER_EVERYDAY
    return None


def _history_infers_deep(text: str) -> bool:
    """Fallback only when no visible last-tier signal exists."""
    blob = text or ""
    if any(marker in blob for marker in PENDING_MARKERS):
        return True
    return programmatic_says_high_risk(blob)


def infer_thread_model_state(event: ForumEvent, reply: Reply) -> ThreadModelState:
    """Infer durable upgrade / deep / rerun flags from this thread's bot history.

    The last visible supplement tier wins. The current programmatic reply
    is not used to block an everyday→deeper switch.
    """
    upgrade_used = False
    failure_rerun_used = False
    asked_deepest = False
    last_bot = ""
    for msg in effective_history(event):
        if not msg.is_bot:
            continue
        text = msg.content or ""
        if not text.strip():
            continue
        last_bot = text
        if any(mark in text for mark in _UPGRADE_USED_MARKS):
            upgrade_used = True
        if SAME_DEEP_RERAN in text or SAME_DEEP_RERAN_LEGACY in text or PERSON_TAKEOVER in text:
            failure_rerun_used = True
        if any(mark in text for mark in _ASKED_DEEPEST_MARKS):
            asked_deepest = True

    last_visible_tier = visible_supplement_tier(last_bot) if last_bot else None
    if last_visible_tier == TIER_DEEPER:
        last_enrich_was_deep = True
    elif last_visible_tier == TIER_EVERYDAY:
        last_enrich_was_deep = False
    elif last_bot:
        last_enrich_was_deep = _history_infers_deep(last_bot)
    else:
        # No prior bot message: do not infer deep from the current reply.
        last_enrich_was_deep = False

    already_deep = upgrade_used or last_enrich_was_deep
    awaiting_evidence = asked_deepest and not failure_rerun_used
    return ThreadModelState(
        upgrade_used=upgrade_used,
        already_deep=already_deep,
        failure_rerun_used=failure_rerun_used,
        awaiting_evidence=awaiting_evidence,
        last_enrich_was_deep=last_enrich_was_deep,
        last_visible_tier=last_visible_tier,
    )


def should_force_upgrade(event: ForumEvent, state: ThreadModelState) -> bool:
    """True when the program must switch this turn from everyday to deeper."""
    if event.channel_kind != "forum" or not is_upgrade_request(event.content):
        return False
    if state.upgrade_used:
        return False
    if state.last_visible_tier == TIER_EVERYDAY:
        return True
    if state.last_visible_tier == TIER_DEEPER or state.already_deep:
        return False
    # No visible last-tier signal and history did not infer deep: honor the request.
    return True


def should_force_failure_rerun(event: ForumEvent, state: ThreadModelState) -> bool:
    if event.channel_kind != "forum" or state.failure_rerun_used:
        return False
    if not state.already_deep:
        return False
    if not has_failure_evidence(event.content):
        return False
    return is_upgrade_request(event.content) or state.awaiting_evidence


def supplement_block_index(text: str) -> int:
    """Index of a classmate-visible supplement block, or -1."""
    blob = text or ""
    hits = [blob.find(start) for start in _SUPPLEMENT_STARTS]
    hits = [i for i in hits if i >= 0]
    return min(hits) if hits else -1


def _model_id_needles(config: Config | None) -> tuple[str, ...]:
    names = ["gemini-4-hydrogen", "gemini-4-neon"]
    if config is not None:
        for raw in (config.vertex_model_fast, config.vertex_model_deep):
            name = (raw or "").strip()
            if name and name not in names:
                names.append(name)
    # Longer names first so a prefix override does not leave a stump.
    return tuple(sorted(names, key=len, reverse=True))


def sanitize_classmate_text(text: str, config: Config | None = None) -> str:
    """Strip model ids, thinking levels, enrich leftovers, and deep-fallback sentences."""
    blob = text or ""
    blob = blob.replace(DEEP_FALLBACK_SENTENCE, "")
    blob = _FAILED_SUPPLEMENT.sub("", blob)
    for name in _model_id_needles(config):
        blob = blob.replace(name, "")
    blob = _THINKING_MENTION.sub("", blob)
    # Collapse leftover “（模型補充，，不是官方記憶）” style crumbs. Do not invent a tier.
    blob = re.sub(r"（模型補充，+\s*不是官方記憶）", SUPPLEMENT_DISCLAIMER, blob)
    blob = re.sub(r"（模型補充，+\s*）", SUPPLEMENT_DISCLAIMER, blob)
    blob = re.sub(r"[ \t]+", " ", blob)
    blob = re.sub(r"\n{3,}", "\n\n", blob)
    return blob.strip() if text is None else blob


def build_forum_supplement_note(
    *,
    extra: str,
    deep: bool = False,
    switched: bool = False,
    reran: bool = False,
) -> str:
    """Visible supplement block: agreed short sentences, then model text."""
    # One label only: do not stack a switch/rerun sentence with a second tier line.
    lines: list[str] = []
    if switched:
        lines.append(UPGRADE_SWITCHED)
    elif reran:
        lines.append(SAME_DEEP_RERAN)
    elif deep:
        lines.append(SUPPLEMENT_DISCLAIMER_DEEP)
    else:
        lines.append(SUPPLEMENT_DISCLAIMER_EVERYDAY)
    body = (extra or "").strip()
    if body:
        lines.append(body)
    return "\n\n" + "\n".join(lines)
