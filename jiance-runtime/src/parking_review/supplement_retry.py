"""Retry a failed model supplement from the original Discord post.

The queue is the official forum post itself (the visible deferred notice),
plus a short in-process last-attempt map to avoid hammering Vertex.
This is not official memory, not Firestore (DEC-014), and not the product cloud.
Notifications and retries stay on the project-1 review bot only.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from parking_review.classmate_ux import (
    DEFERRED_SUPPLEMENT_CONFIRMER,
    DEFERRED_SUPPLEMENT_MARKER,
    DEFERRED_SUPPLEMENT_NOTICE,
    SUPPLEMENT_FOLLOWUP_NOTICE,
    sanitize_classmate_text,
    supplement_block_index,
)
from parking_review.config import Config
from parking_review.github_events import is_review_usage_tag, review_event_for_pr
from parking_review.models import ForumEvent, OfficialMemory, Reply, ThreadMessage
from parking_review.usages import Usage, parse_usage

log = logging.getLogger(__name__)

# How often the in-process poller wakes. Actual Vertex retries are gated below.
DEFERRED_POLL_INTERVAL_SECONDS = 180
RETRY_MIN_AGE_SECONDS = 180
RETRY_GIVE_UP_SECONDS = 6 * 3600
_BACKOFF_SECONDS = (180, 600, 1200, 1800)

# In-process only. Soft anti-hammer state; the Discord post remains the queue.
_LAST_ATTEMPT_AT: dict[str, float] = {}
_ATTEMPT_COUNT: dict[str, int] = {}


@dataclass
class DeferredSupplementJob:
    """One unresolved deferred supplement, inferred from thread history."""

    thread_id: str
    key: str
    user_content: str
    user_author: str = "classmate"
    user_author_id: str = ""
    history_before: list[ThreadMessage] = field(default_factory=list)
    deferred_message_id: str = ""
    deferred_created_at: datetime | None = None
    usage: Usage | None = None
    tags: tuple[str, ...] = ()
    thread_name: str = ""
    thread_url: str = ""
    pr_url: str = ""


def job_key(thread_id: str, deferred_message_id: str = "") -> str:
    tid = (thread_id or "").strip()
    mid = (deferred_message_id or "").strip()
    return f"{tid}:{mid}" if mid else tid


def is_deferred_supplement_text(text: str) -> bool:
    return DEFERRED_SUPPLEMENT_MARKER in (text or "")


def visible_supplement_index(text: str) -> int:
    """Index of a visible supplement block, including single-newline attachments.

    supplement_block_index looks for a blank line before the disclaimer.
    Forum enrich inserts the block with a single newline before 索引／依據.
    """
    idx = supplement_block_index(text)
    if idx >= 0:
        return idx
    blob = text or ""
    hits: list[int] = []
    for start in (
        "（以下係模型補充",
        "（模型補充",
        "已由日常模型改用較深層模型再答",
    ):
        found = blob.find(start)
        if found >= 0:
            hits.append(found)
    return min(hits) if hits else -1


def is_successful_supplement_followup(text: str) -> bool:
    blob = text or ""
    if SUPPLEMENT_FOLLOWUP_NOTICE in blob:
        return True
    return visible_supplement_index(blob) >= 0 and not is_deferred_supplement_text(blob)


def usage_from_tags(tags: tuple[str, ...] | list[str]) -> Usage | None:
    for tag in tags or ():
        usage = parse_usage(tag)
        if usage is not None:
            return usage
    return None


def find_unresolved_deferred_job(
    messages: list[ThreadMessage],
    *,
    thread_id: str,
    thread_name: str = "",
    thread_url: str = "",
    tags: tuple[str, ...] = (),
    created_at_by_id: dict[str, datetime] | None = None,
    starter_content: str = "",
    starter_author: str = "",
) -> DeferredSupplementJob | None:
    """Return the earliest unresolved deferred bot notice in oldest-to-newest history."""
    created_at_by_id = created_at_by_id or {}
    deferred_index = None
    for i, msg in enumerate(messages):
        if not msg.is_bot:
            continue
        if is_deferred_supplement_text(msg.content or ""):
            deferred_index = i
            break
    if deferred_index is None:
        return None
    for later in messages[deferred_index + 1 :]:
        if later.is_bot and is_successful_supplement_followup(later.content or ""):
            return None
    trigger = None
    for prior in reversed(messages[:deferred_index]):
        if not prior.is_bot and (prior.content or "").strip():
            trigger = prior
            break
    if trigger is None and (starter_content or "").strip():
        content = starter_content
        author = starter_author or "classmate"
        author_id = ""
        history: list[ThreadMessage] = []
    elif trigger is not None:
        content = trigger.content
        author = trigger.author
        author_id = trigger.author_id
        history = list(messages[: messages.index(trigger)])
    else:
        # Bot starter (auto-open) immediately before the deferred reply.
        for prior in reversed(messages[:deferred_index]):
            if (prior.content or "").strip():
                trigger = prior
                break
        if trigger is None:
            return None
        content = trigger.content
        author = trigger.author
        author_id = trigger.author_id
        history = list(messages[: messages.index(trigger)])
    deferred = messages[deferred_index]
    usage = usage_from_tags(tags)
    pr_url = ""
    if usage == Usage.REVIEW_PR or any(is_review_usage_tag(t) for t in tags):
        import re

        pr_match = re.search(r"https://github\.com/[^\s)>]+/pull/\d+", content, re.I)
        if pr_match:
            pr_url = pr_match.group(0).rstrip(").,]")
        usage = usage or Usage.REVIEW_PR
    created = created_at_by_id.get(deferred.message_id)
    return DeferredSupplementJob(
        thread_id=thread_id,
        key=job_key(thread_id, deferred.message_id),
        user_content=content,
        user_author=author or "classmate",
        user_author_id=author_id,
        history_before=history,
        deferred_message_id=deferred.message_id,
        deferred_created_at=created,
        usage=usage,
        tags=tuple(tags or ()),
        thread_name=thread_name,
        thread_url=thread_url,
        pr_url=pr_url,
    )


def retry_is_due(
    *,
    key: str,
    now: datetime | None = None,
    deferred_created_at: datetime | None = None,
    last_attempt_at: float | None = None,
    attempt_count: int | None = None,
    now_ts: float | None = None,
) -> bool:
    """Whether a Vertex retry should run now. Conservative; does not hammer."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    ts = now_ts if now_ts is not None else current.timestamp()
    if deferred_created_at is not None:
        created = deferred_created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        age = (current - created).total_seconds()
        if age < RETRY_MIN_AGE_SECONDS:
            return False
        if age > RETRY_GIVE_UP_SECONDS:
            return False
    last = last_attempt_at if last_attempt_at is not None else _LAST_ATTEMPT_AT.get(key)
    count = attempt_count if attempt_count is not None else _ATTEMPT_COUNT.get(key, 0)
    if last is None:
        return True
    wait = _BACKOFF_SECONDS[min(count, len(_BACKOFF_SECONDS) - 1)]
    return (ts - last) >= wait


def mark_attempt(key: str, *, at: float | None = None) -> None:
    ts = at if at is not None else time.time()
    _LAST_ATTEMPT_AT[key] = ts
    _ATTEMPT_COUNT[key] = _ATTEMPT_COUNT.get(key, 0) + 1


def clear_attempt(key: str) -> None:
    _LAST_ATTEMPT_AT.pop(key, None)
    _ATTEMPT_COUNT.pop(key, None)


def event_from_job(
    job: DeferredSupplementJob,
    *,
    changed_paths: list[str] | None = None,
    diff_text: str = "",
) -> ForumEvent:
    if job.usage == Usage.REVIEW_PR and job.pr_url:
        event = review_event_for_pr(
            pr_url=job.pr_url,
            changed_paths=list(changed_paths or []),
            diff_text=diff_text or "",
            author=job.user_author or "github",
            against_main=True,
        )
        if event is not None:
            event.thread_id = job.thread_id
            event.thread_name = job.thread_name
            event.thread_url = job.thread_url
            event.thread_history = list(job.history_before)
            if job.user_author_id:
                event.author_id = job.user_author_id
            return event
    return ForumEvent(
        usage=job.usage,
        content=job.user_content,
        author=job.user_author or "classmate",
        author_id=job.user_author_id,
        thread_id=job.thread_id,
        thread_name=job.thread_name,
        thread_url=job.thread_url,
        channel_kind="forum",
        pr_url=job.pr_url,
        changed_paths=list(changed_paths or []),
        diff_text=diff_text or "",
        thread_history=list(job.history_before),
    )


def build_supplement_followup(enriched: Reply, config: Config | None = None) -> str:
    """Forum follow-up text only. Empty if the enrich still has no supplement."""
    blob = sanitize_classmate_text(enriched.text or "", config)
    if not blob or is_deferred_supplement_text(blob):
        return ""
    idx = visible_supplement_index(blob)
    if idx < 0:
        return ""
    block = blob[idx:].strip()
    if not block:
        return ""
    return f"{SUPPLEMENT_FOLLOWUP_NOTICE}\n\n{block}"


def should_send_inspect_followup(job: DeferredSupplementJob) -> bool:
    if job.usage == Usage.REVIEW_PR:
        return True
    return any(is_review_usage_tag(tag) for tag in job.tags)


def retry_deferred_supplement(
    job: DeferredSupplementJob,
    config: Config,
    memory: OfficialMemory,
    *,
    changed_paths: list[str] | None = None,
    diff_text: str = "",
    handle_event: Callable[..., Reply] | None = None,
) -> str:
    """Re-run review+enrich for a deferred job. Return follow-up text, or empty.

    Does not post to Discord, does not write GitHub, and does not emit new
    pending notices. A failed retry stays silent (the original notice remains).
    """
    from parking_review.reviewer import handle_event as _handle

    runner = handle_event or _handle
    event = event_from_job(job, changed_paths=changed_paths, diff_text=diff_text)
    reply = runner(event, config=config, memory=memory)
    return build_supplement_followup(reply, config)

def reply_has_deferred_supplement(reply: Reply) -> bool:
    return is_deferred_supplement_text(getattr(reply, "text", "") or "")


def followup_after_first_line(first: Reply, enriched: Reply) -> str:
    """Text to post after the programmatic first line was already delivered.

    Returns the deferred notice, a model supplement block, or a confirmer
    replacement body. Empty if nothing new should be sent.
    """
    first_text = (first.text or "").strip()
    enriched_text = (enriched.text or "").strip()
    if not enriched_text or enriched_text == first_text:
        return ""
    if is_deferred_supplement_text(enriched_text) and not is_deferred_supplement_text(first_text):
        if DEFERRED_SUPPLEMENT_NOTICE in enriched_text:
            return DEFERRED_SUPPLEMENT_NOTICE
        if DEFERRED_SUPPLEMENT_CONFIRMER in enriched_text:
            return DEFERRED_SUPPLEMENT_CONFIRMER
        return DEFERRED_SUPPLEMENT_NOTICE
    idx = visible_supplement_index(enriched_text)
    if idx >= 0 and visible_supplement_index(first_text) < 0:
        return enriched_text[idx:].strip()
    if first_text and enriched_text.startswith(first_text):
        return enriched_text[len(first_text):].strip()
    # Confirmer discussion: model text replaced the fallback body.
    return enriched_text
