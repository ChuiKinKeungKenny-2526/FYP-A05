"""Discord gateway adapter. Core review logic does not depend on discord.py.

This module is safe to import without a token. Starting the bot without
DISCORD_BOT_TOKEN exits with a clear message and must not invent credentials.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from parking_review.classmate_ux import supplement_block_index
from parking_review.config import Config, secret_from_env
from parking_review.confirmer_thread import CONFIRMER_STARTER, confirmer_thread_name
from parking_review.git_memory import load_official_memory
from parking_review.github_events import (
    ForumPostSnapshot,
    POLL_INTERVAL_SECONDS,
    is_review_usage_tag,
)
from parking_review.official_confirm import (
    PendingDiscussion,
    list_recently_merged_jiance_prs_safe,
    plan_post_confirm_notices,
)
from parking_review.account_map import (
    collect_account_map,
    extract_product_links,
    map_store_configured,
    sighting_from_message,
)
from parking_review.qa_archive import archive_qa, should_archive
from parking_review.pack_stamp import run_pack_stamp_cycle
from parking_review.return_flow import (
    BUTTON_CALLER,
    ButtonSpec,
    collect_surface,
    collection_card,
    hong_kong_today,
    is_collect_command,
    load_status_for_collect,
    parse_button,
    sync_return_flow,
    thread_id_from_url,
    Actor,
)
from parking_review.status_align import run_status_align_cycle
from parking_review.status_pending import schedule_status_pending
from parking_review.notifications import (
    attach_confirmer_thread_info,
    bump_gap_notice,
    extract_gap_key,
    format_supplement_ready_notice,
    is_open_gap_notice,
    safe_notice_text,
)
from parking_review.reviewer import (
    enrich_programmatic_reply,
    handle_event,
    handle_event_programmatic,
    needs_vertex_enrich,
)
from parking_review.supplement_retry import (
    DEFERRED_POLL_INTERVAL_SECONDS,
    RETRY_MIN_AGE_SECONDS,
    build_supplement_followup,
    event_from_job,
    find_unresolved_deferred_job,
    followup_after_first_line,
    job_key,
    mark_attempt,
    reply_has_deferred_supplement,
    retry_is_due,
    should_send_inspect_followup,
)
from parking_review.thread_history import THREAD_HISTORY_CAP, cap_history
from parking_review.usages import CLASSMATE_USAGES, Usage, parse_usage
from parking_review.models import ForumEvent, ThreadMessage

log = logging.getLogger(__name__)

# Official channel names from DISCORD_USAGE.md. Env IDs still win when set.
FORUM_NAMES = {"官方討論"}
INSPECT_NAMES = {"檢查通知"}
PENDING_NAMES = {"待確認通知"}
USAGE_NAMES = {"使用說明"}
DISCORD_CHUNK = 1900

# Per-thread asyncio locks: same-thread replies stay ordered; other threads proceed.
_THREAD_LOCKS: dict[str, asyncio.Lock] = {}


def thread_lock(thread_id: str) -> asyncio.Lock:
    key = (thread_id or "").strip() or "_none"
    lock = _THREAD_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _THREAD_LOCKS[key] = lock
    return lock


def split_discord_text(text: str, limit: int = DISCORD_CHUNK) -> list[str]:
    """Split long replies instead of silently truncating mid-sentence."""
    raw = (text or "").strip()
    if not raw:
        return []

    def chunks_of(s: str) -> list[str]:
        s = (s or "").strip()
        if not s:
            return []
        out: list[str] = []

        def append_piece(piece: str) -> None:
            if not piece:
                return
            if not out or len(out[-1]) + 2 + len(piece) > limit:
                if len(piece) <= limit:
                    out.append(piece)
                    return
                buf = ""
                for line in piece.split("\n"):
                    if len(line) > limit:
                        if buf:
                            out.append(buf)
                            buf = ""
                        for i in range(0, len(line), limit):
                            out.append(line[i : i + limit])
                    elif buf and len(buf) + 1 + len(line) <= limit:
                        buf = buf + "\n" + line
                    else:
                        if buf:
                            out.append(buf)
                        buf = line
                if buf:
                    out.append(buf)
            else:
                out[-1] = out[-1] + "\n\n" + piece

        for para in s.split("\n\n"):
            append_piece(para)
        return out

    idx = supplement_block_index(raw)
    if idx >= 0:
        head, tail = raw[:idx], raw[idx:].lstrip()
        return chunks_of(head) + chunks_of(tail)
    return chunks_of(raw)


async def _send_text(channel: Any, text: str) -> None:
    for chunk in split_discord_text(text):
        await channel.send(chunk)


def _exc_brief(exc: BaseException) -> str:
    """Short failure text for logs. Never include tokens or authorization headers."""
    status = getattr(exc, "status", None)
    code = getattr(exc, "code", None)
    raw = str(exc or "")
    lowered = raw.lower()
    if "token" in lowered or "authorization" in lowered or "bot " in lowered:
        raw = "redacted"
    else:
        raw = raw.replace("\n", " ").strip()[:200]
    bits = [str(x) for x in (status, code) if x is not None]
    if raw:
        bits.append(raw)
    return " ".join(bits) or type(exc).__name__


async def resolve_notify_channel(bot: Any, channel_id: str, kind: str) -> Any | None:
    """Look up a notify channel; fall back to fetch_channel. Log and return None on failure."""
    raw = (channel_id or "").strip()
    if not raw:
        log.warning("notify %s: channel id is empty", kind)
        return None
    try:
        cid = int(raw)
    except (TypeError, ValueError):
        log.warning("notify %s: channel id is not a snowflake", kind)
        return None
    ch = None
    getter = getattr(bot, "get_channel", None)
    if callable(getter):
        try:
            ch = getter(cid)
        except Exception as exc:
            log.warning(
                "notify %s: get_channel failed for %s (%s: %s)",
                kind,
                cid,
                type(exc).__name__,
                _exc_brief(exc),
            )
            ch = None
    if ch is not None:
        return ch
    fetcher = getattr(bot, "fetch_channel", None)
    if not callable(fetcher):
        log.warning(
            "notify %s: channel %s not in cache and fetch_channel is unavailable",
            kind,
            cid,
        )
        return None
    try:
        ch = await fetcher(cid)
    except Exception as exc:
        log.warning(
            "notify %s: cannot fetch channel %s (%s: %s)",
            kind,
            cid,
            type(exc).__name__,
            _exc_brief(exc),
        )
        return None
    if ch is None:
        log.warning("notify %s: channel %s not found", kind, cid)
    return ch


async def send_notice(bot: Any, channel_id: str, text: str, kind: str) -> bool:
    """Send a notify-channel message. Failures are logged and do not raise."""
    if not (text or "").strip():
        return False
    ch = await resolve_notify_channel(bot, channel_id, kind)
    if ch is None:
        return False
    try:
        await _send_text(ch, text)
        return True
    except Exception as exc:
        log.warning(
            "notify %s: send failed (%s: %s)",
            kind,
            type(exc).__name__,
            _exc_brief(exc),
        )
        return False


async def open_confirmer_thread(
    channel: Any,
    *,
    title: str = "",
    version: str = "",
    confirmer_user_id: str = "",
) -> tuple[Any, str]:
    """Create a private thread in #待確認通知. Returns (thread_or_None, jump_url)."""
    creator = getattr(channel, "create_thread", None)
    if not callable(creator):
        log.warning("confirmer thread: create_thread is unavailable")
        return None, ""
    name = confirmer_thread_name(title, version)
    kwargs: dict[str, Any] = {"name": name, "invitable": False}
    try:
        import discord  # type: ignore

        kwargs["type"] = discord.ChannelType.private_thread
    except Exception:
        kwargs["type"] = 12
    thread = None
    try:
        thread = await creator(**kwargs)
    except TypeError:
        try:
            thread = await creator(name=name)
        except Exception as exc:
            log.warning(
                "confirmer thread: create failed (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )
            return None, ""
    except Exception as exc:
        log.warning(
            "confirmer thread: create failed (%s: %s)",
            type(exc).__name__,
            _exc_brief(exc),
        )
        return None, ""
    if thread is None:
        log.warning("confirmer thread: create_thread returned no thread")
        return None, ""
    url = str(getattr(thread, "jump_url", "") or "")
    uid = (confirmer_user_id or "").strip()
    if uid.isdigit():
        adder = getattr(thread, "add_user", None)
        if callable(adder):
            try:
                try:
                    import discord  # type: ignore

                    target: Any = discord.Object(id=int(uid))
                except Exception:
                    target = int(uid)
                await adder(target)
            except Exception as exc:
                log.warning(
                    "confirmer thread: add confirmer failed (%s: %s)",
                    type(exc).__name__,
                    _exc_brief(exc),
                )
    return thread, url


async def send_pending_notice_with_thread(
    bot: Any,
    channel_id: str,
    text: str,
    *,
    title: str = "",
    version: str = "",
    confirmer_user_id: str = "",
) -> bool:
    """Send a thick pending notice and open a private confirmer thread when possible."""
    if not (text or "").strip():
        return False
    ch = await resolve_notify_channel(bot, channel_id, "pending")
    if ch is None:
        return False
    thread, url = await open_confirmer_thread(
        ch,
        title=title,
        version=version,
        confirmer_user_id=confirmer_user_id,
    )
    notice = attach_confirmer_thread_info(text, thread_url=url, failed=not bool(url))
    try:
        await _send_text(ch, notice)
    except Exception as exc:
        log.warning(
            "notify pending: send failed (%s: %s)",
            type(exc).__name__,
            _exc_brief(exc),
        )
        return False
    if thread is not None:
        try:
            await _send_text(thread, CONFIRMER_STARTER)
        except Exception as exc:
            log.warning(
                "confirmer thread: starter message failed (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )
    return True



async def _collect_channel_messages(channel: Any, *, limit: int = 100) -> list[tuple[Any, str]]:
    """Recent messages in a notify channel. Failures return an empty list."""
    if channel is None:
        return []
    history = getattr(channel, "history", None)
    if not callable(history):
        return []
    out: list[tuple[Any, str]] = []
    try:
        async for message in history(limit=limit):
            out.append((message, (getattr(message, "content", None) or "").strip()))
    except Exception as exc:
        log.warning(
            "index-gap notice: failed to load #檢查通知 history (%s: %s)",
            type(exc).__name__,
            _exc_brief(exc),
        )
        return []
    return out


async def send_index_gap_notices(bot: Any, channel_id: str, notices: list[str]) -> None:
    """Post each new index-gap notice, or bump an existing still-open one.

    The channel's own notices are the durable record. Never writes GitHub.
    """
    pending = [n for n in (notices or []) if (n or "").strip()]
    if not pending:
        return
    ch = await resolve_notify_channel(bot, channel_id, "inspect")
    if ch is None:
        return
    existing = await _collect_channel_messages(ch)
    for notice in pending:
        key = extract_gap_key(notice)
        found_msg = None
        found_text = ""
        if key:
            for msg, text in existing:
                if is_open_gap_notice(text, key):
                    found_msg = msg
                    found_text = text
                    break
        if found_msg is not None:
            bumped = bump_gap_notice(found_text)
            editor = getattr(found_msg, "edit", None)
            if callable(editor) and bumped != found_text:
                try:
                    await editor(content=bumped)
                except Exception as exc:
                    log.warning(
                        "index-gap notice: edit failed (%s: %s)",
                        type(exc).__name__,
                        _exc_brief(exc),
                    )
            continue
        try:
            await _send_text(ch, notice)
            existing.insert(0, (None, notice))
        except Exception as exc:
            log.warning(
                "index-gap notice: send failed (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )


async def deliver_forum_and_notices(
    *,
    thread_channel: Any,
    reply: Any,
    bot: Any,
    config: Config,
) -> None:
    """Forum thread reply first; inspect and pending notices afterwards, independently."""
    if reply.text:
        try:
            await _send_text(thread_channel, reply.text)
        except Exception as exc:
            log.warning(
                "forum reply failed (%s: %s); still attempting notices",
                type(exc).__name__,
                _exc_brief(exc),
            )
    if reply.inspect_notice and config.discord_inspect_notify_channel_id:
        await send_notice(
            bot,
            config.discord_inspect_notify_channel_id,
            reply.inspect_notice,
            "inspect",
        )
    gap_notices = list(getattr(reply, "index_gap_notices", None) or [])
    if gap_notices and config.discord_inspect_notify_channel_id:
        await send_index_gap_notices(
            bot,
            config.discord_inspect_notify_channel_id,
            gap_notices,
        )
    if reply.pending_notice and config.discord_pending_notify_channel_id:
        draft = getattr(reply, "pending_draft", None)
        await send_pending_notice_with_thread(
            bot,
            config.discord_pending_notify_channel_id,
            reply.pending_notice,
            title=getattr(draft, "title", "") or "",
            version=getattr(draft, "short_version", "") or "",
            confirmer_user_id=config.discord_confirmer_user_id,
        )


def _message_to_thread_turn(message: Any) -> ThreadMessage:
    author = getattr(message, "author", None)
    return ThreadMessage(
        author=str(
            getattr(author, "display_name", None)
            or getattr(author, "name", None)
            or author
            or ""
        ),
        author_id=str(getattr(author, "id", "") or ""),
        content=(getattr(message, "content", None) or "").strip(),
        is_bot=bool(getattr(author, "bot", False)),
        message_id=str(getattr(message, "id", "") or ""),
    )


async def fetch_thread_history(
    channel: Any,
    *,
    current_message_id: str = "",
    cap: int = THREAD_HISTORY_CAP,
) -> list[ThreadMessage]:
    """Load recent user+bot messages in this Discord thread. Newest-first fetch, oldest-to-newest result.

    Failures are logged and return an empty list so the reply can still go out.
    """
    if channel is None:
        return []
    history = getattr(channel, "history", None)
    if not callable(history):
        log.warning("forum history: channel has no history()")
        return []
    raw: list[ThreadMessage] = []
    try:
        async for message in history(limit=(cap or THREAD_HISTORY_CAP) + 5):
            raw.append(_message_to_thread_turn(message))
    except Exception as exc:
        log.warning(
            "forum history: failed to load thread messages (%s: %s)",
            type(exc).__name__,
            _exc_brief(exc),
        )
        return []
    return cap_history(raw, current_message_id=current_message_id, cap=cap)


def _norm_name(name: str) -> str:
    return (name or "").strip().lstrip("#")


def start_health_server() -> None:
    """Cloud Run requires a process listening on $PORT. Discord is outbound WS."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    port = int(os.environ.get("PORT", "8080"))

    class Health(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, format, *args):  # noqa: A003
            return

    server = HTTPServer(("0.0.0.0", port), Health)
    thread = threading.Thread(target=server.serve_forever, name="cloud-run-health", daemon=True)
    thread.start()
    log.info("health server listening on %s", port)


def resolve_event_channel_kind(
    *,
    channel_id: str,
    channel_name: str = "",
    parent_id: str = "",
    parent_name: str = "",
    is_thread: bool = False,
    config: Config,
) -> str:
    """Classify a message's channel, including private threads under #待確認通知."""
    if is_thread and parent_id:
        parent_kind = resolve_channel_kind(parent_id, config, parent_name)
        if parent_kind == "pending_notice":
            return "confirmer_thread"
        return parent_kind
    return resolve_channel_kind(channel_id, config, channel_name)


def resolve_channel_kind(channel_id: str, config: Config, channel_name: str = "") -> str:
    if config.discord_usage_channel_id and channel_id == config.discord_usage_channel_id:
        return "usage_readme"
    if config.discord_inspect_notify_channel_id and channel_id == config.discord_inspect_notify_channel_id:
        return "inspect_notice"
    if config.discord_pending_notify_channel_id and channel_id == config.discord_pending_notify_channel_id:
        return "pending_notice"
    if config.discord_forum_channel_id and channel_id == config.discord_forum_channel_id:
        return "forum"
    name = _norm_name(channel_name)
    if name in USAGE_NAMES:
        return "usage_readme"
    if name in INSPECT_NAMES:
        return "inspect_notice"
    if name in PENDING_NAMES:
        return "pending_notice"
    if name in FORUM_NAMES:
        return "forum"
    return "offtopic"


def event_from_discord_payload(
    *,
    content: str,
    author: str,
    tags: list[str],
    channel_id: str,
    thread_id: str,
    thread_name: str,
    thread_url: str,
    is_reaction: bool = False,
    reaction: str = "",
    channel_name: str = "",
    author_id: str = "",
    parent_id: str = "",
    parent_name: str = "",
    is_thread: bool = False,
    config: Config,
) -> ForumEvent:
    usage = None
    for tag in tags:
        usage = parse_usage(tag)
        if usage:
            break
    kind = resolve_event_channel_kind(
        channel_id=channel_id,
        channel_name=channel_name,
        parent_id=parent_id,
        parent_name=parent_name,
        is_thread=is_thread,
        config=config,
    )
    return ForumEvent(
        usage=usage,
        content=content,
        author=author,
        author_id=str(author_id or ""),
        thread_id=thread_id,
        thread_name=thread_name,
        thread_url=thread_url,
        channel_kind=kind,
        is_reaction=is_reaction,
        reaction=reaction,
    )


def require_bot_token() -> str:
    token = secret_from_env("DISCORD_BOT_TOKEN")
    if not token:
        raise SystemExit(
            "DISCORD_BOT_TOKEN is missing. Do not invent or hard-code a token. "
            "After Kenny creates the Discord application, put the token in "
            "Project B Secret Manager (see secrets/SECRET_MANAGER_LAYOUT.md) "
            "or an untracked local .env."
        )
    return token



async def collect_forum_post_snapshots(
    forum: Any,
    *,
    archived_limit: int = 100,
) -> list[ForumPostSnapshot]:
    """Read 官方討論 threads. This does not create posts."""
    out: list[ForumPostSnapshot] = []
    seen: set[str] = set()

    async def add_thread(thread: Any) -> None:
        tid = str(getattr(thread, "id", "") or "")
        if tid and tid in seen:
            return
        if tid:
            seen.add(tid)
        tags = tuple(
            str(getattr(t, "name", t) or "")
            for t in (getattr(thread, "applied_tags", None) or [])
        )
        title = str(getattr(thread, "name", "") or "")
        body = ""
        if any(is_review_usage_tag(tag) for tag in tags):
            starter = getattr(thread, "starter_message", None)
            if starter is None:
                fetcher = getattr(thread, "fetch_message", None)
                starter_id = getattr(thread, "id", None)
                if callable(fetcher) and starter_id is not None:
                    try:
                        starter = await fetcher(starter_id)
                    except Exception as exc:
                        log.warning(
                            "product PR poll: cannot fetch starter for %s (%s: %s)",
                            tid or title,
                            type(exc).__name__,
                            _exc_brief(exc),
                        )
                        starter = None
            body = str(getattr(starter, "content", "") or "") if starter is not None else ""
        out.append(ForumPostSnapshot(title=title, body=body, tags=tags))

    for thread in list(getattr(forum, "threads", None) or []):
        try:
            await add_thread(thread)
        except Exception as exc:
            log.warning(
                "product PR poll: skip active thread (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )
    archived = getattr(forum, "archived_threads", None)
    if callable(archived):
        try:
            try:
                iterator = archived(limit=archived_limit, private=False)
            except TypeError:
                iterator = archived(limit=archived_limit)
            async for thread in iterator:
                try:
                    await add_thread(thread)
                except Exception as exc:
                    log.warning(
                        "product PR poll: skip archived thread (%s: %s)",
                        type(exc).__name__,
                        _exc_brief(exc),
                    )
        except Exception as exc:
            log.warning(
                "product PR poll: cannot list archived threads (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )
    return out


async def create_forum_review_post(forum: Any, payload: dict[str, str]) -> Any | None:
    """Do not open a forum post for product-PR review.

    Review stays on GitHub pull-request comments. This bot does not create a post.
    """
    _ = (forum, payload)
    log.info("product PR auto-open is off; not creating a 請審查、準備入 main post")
    return None


def _bot_is_closed(bot: Any) -> bool:
    fn = getattr(bot, "is_closed", None)
    if callable(fn):
        try:
            return bool(fn())
        except Exception:
            return False
    return bool(fn)


async def resolve_forum_channel(bot: Any, config: Config) -> Any | None:
    """Resolve 官方討論 by configured ID, or by the official channel name.

    Live 00019 has no DISCORD_FORUM_CHANNEL_ID; incoming messages already
    fall back to the name 「官方討論」。Forum readers use the same fallback.
    """
    forum_id = (config.discord_forum_channel_id or "").strip()
    if forum_id:
        return await resolve_notify_channel(bot, forum_id, "forum")

    wanted = {_norm_name(n) for n in FORUM_NAMES}
    guilds: list[Any] = []
    guild_id = (config.discord_guild_id or "").strip()
    if guild_id.isdigit():
        getter = getattr(bot, "get_guild", None)
        guild = None
        if callable(getter):
            try:
                guild = getter(int(guild_id))
            except Exception as exc:
                log.warning(
                    "product PR poll: get_guild failed (%s: %s)",
                    type(exc).__name__,
                    _exc_brief(exc),
                )
        if guild is not None:
            guilds = [guild]
    if not guilds:
        raw = getattr(bot, "guilds", None) or []
        guilds = list(raw)

    seen: set[int] = set()
    candidates: list[Any] = []
    for guild in guilds:
        for attr in ("channels", "forum_channels"):
            for ch in list(getattr(guild, attr, None) or []):
                ident = id(ch)
                if ident in seen:
                    continue
                seen.add(ident)
                candidates.append(ch)
    walker = getattr(bot, "get_all_channels", None)
    if callable(walker):
        try:
            for ch in walker():
                ident = id(ch)
                if ident in seen:
                    continue
                seen.add(ident)
                candidates.append(ch)
        except Exception as exc:
            log.warning(
                "product PR poll: get_all_channels failed (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )

    for ch in candidates:
        if _norm_name(str(getattr(ch, "name", "") or "")) in wanted:
            return ch
    log.warning(
        "product PR poll: DISCORD_FORUM_CHANNEL_ID is empty and 官方討論 was not found"
    )
    return None


async def poll_and_open_review_threads(
    bot: Any,
    config: Config,
    *,
    list_prs: Any = None,
    fetch_files: Any = None,
    memory: Any = None,
) -> list[str]:
    """Do not open 「請審查、準備入 main」 posts.

    Returns no URLs. Posts a person already opened, including that tag, are
    still handled on message. This cycle does not read the product PR list
    and does not write GitHub.
    """
    _ = (bot, config, list_prs, fetch_files, memory)
    return []


def start_product_pr_poller(bot: Any, config: Config) -> None:
    """Do not start a poller that would open 「請審查、準備入 main」 posts.

    on_ready still calls this on connect and reconnect. Discussion handling
    stays on the message path.
    """
    _ = config
    if getattr(bot, "_product_pr_poller_started", False):
        return
    bot._product_pr_poller_started = True
    log.info("product PR auto-open is off; not creating 請審查、準備入 main posts")




def schedule_account_map_collect(message: Any, event: ForumEvent, config: Config) -> None:
    """Record an unofficial GitHub↔Discord pairing after a forum paste.

    Silent: no Discord reply, no auto-@, no official memory write. Failures
    are logged only. Idle when GITHUB_DISCORD_MAP_BUCKET is unset, so a
    later image roll can keep current behaviour until storage is ready.
    """
    if event.channel_kind != "forum" or event.is_reaction:
        return
    sighting = sighting_from_message(message, channel_kind=event.channel_kind)
    if not sighting.discord_user_id or sighting.is_bot:
        return
    if not extract_product_links(sighting.content, *sighting.extra_urls):
        return
    if not map_store_configured(config):
        log.info(
            "unofficial GitHub-Discord map skipped: GITHUB_DISCORD_MAP_BUCKET is not set"
        )
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        log.warning("unofficial GitHub-Discord map: no running event loop")
        return

    async def _run() -> None:
        try:
            await asyncio.to_thread(collect_account_map, sighting, config)
        except Exception as exc:
            log.warning(
                "unofficial GitHub-Discord map task failed (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )

    loop.create_task(_run(), name="unofficial-github-discord-map")


def _schedule_status_if_recorded(reply: Any, event: ForumEvent, config: Config) -> None:
    """程式真係記下待確認之後，先排程現況板窄路。失敗唔改變 Discord 回覆，亦唔係確認。"""
    try:
        schedule_status_pending(reply, event, config)
    except Exception as exc:
        log.warning("現況板待確認排程失敗（唔係確認）(%s)", type(exc).__name__)


def schedule_qa_archive(event: ForumEvent, reply_text: str, config: Config) -> None:
    """File the already-sent Discord Q&A after the reply exists. Never blocks Discord.

    Silent: failures are logged only. No extra model call. No Discord mention
    of the archive. Does not write official memory or 檢測倉 main.
    """
    if not should_archive(event, reply_text):
        return
    if not secret_from_env("GITHUB_ISSUES_TOKEN"):
        log.info(
            "unofficial Q&A archive skipped: GITHUB_ISSUES_TOKEN is not set "
            "(issues:write on FYP-A05-jiance is required)"
        )
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        log.warning("unofficial Q&A archive: no running event loop")
        return

    async def _run() -> None:
        try:
            await asyncio.to_thread(archive_qa, event, reply_text, config=config)
        except Exception as exc:
            log.warning(
                "unofficial Q&A archive task failed (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )

    loop.create_task(_run(), name="unofficial-qa-archive")


async def process_review_event(
    bot: Any,
    config: Config,
    event: ForumEvent,
    channel: Any,
    *,
    memory: Any = None,
    deliver_notices: bool = True,
    schedule_retry: bool = True,
) -> Any:
    """Compute the first line off the loop, deliver it, then enrich off the loop.

    Same-thread work is serialized by thread_lock. Vertex never runs on the
    Discord asyncio loop. A 429 keeps the first line and posts a short notice.
    """
    tid = str(event.thread_id or getattr(channel, "id", "") or "")
    async with thread_lock(tid):
        if memory is None:
            memory = await asyncio.to_thread(load_official_memory, config)
        first = await asyncio.to_thread(handle_event_programmatic, event, config, memory)
        if first.ignored and not (first.text or "").strip():
            return first
        if deliver_notices:
            await deliver_forum_and_notices(
                thread_channel=channel,
                reply=first,
                bot=bot,
                config=config,
            )
        elif first.text:
            await _send_text(channel, first.text)
        if not needs_vertex_enrich(first, event, config):
            schedule_qa_archive(event, first.text or "", config)
            _schedule_status_if_recorded(first, event, config)
            return first
        enriched = await asyncio.to_thread(
            enrich_programmatic_reply, first, event, memory, config
        )
        follow = followup_after_first_line(first, enriched)
        if follow:
            await _send_text(channel, follow)
        if (
            deliver_notices
            and first.inspect_notice
            and config.discord_inspect_notify_channel_id
            and follow
            and not reply_has_deferred_supplement(enriched)
        ):
            extra = "模型補充已寫喺討論帖。"
            if extra not in (first.inspect_notice or ""):
                await send_notice(
                    bot,
                    config.discord_inspect_notify_channel_id,
                    extra,
                    "inspect",
                )
        if schedule_retry and reply_has_deferred_supplement(enriched):
            schedule_deferred_retry(bot, config, channel, event)
        visible = first.text or ""
        if follow:
            visible = (visible.rstrip() + "\n\n" + follow) if visible.strip() else follow
        schedule_qa_archive(event, visible, config)
        _schedule_status_if_recorded(first, event, config)
        return enriched


def schedule_deferred_retry(
    bot: Any,
    config: Config,
    channel: Any,
    event: ForumEvent,
    *,
    delay: float | None = None,
) -> None:
    """Retry the supplement later without holding the event loop or the thread lock."""
    wait = RETRY_MIN_AGE_SECONDS if delay is None else float(delay)
    key = job_key(str(event.thread_id or getattr(channel, "id", "") or ""), "")
    mark_attempt(key)
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        log.warning("supplement retry: no running event loop to schedule task")
        return
    loop.create_task(
        _deferred_retry_after(bot, config, channel, event, wait, key),
        name=f"supplement-retry:{key}",
    )


async def _deferred_retry_after(
    bot: Any,
    config: Config,
    channel: Any,
    event: ForumEvent,
    delay: float,
    key: str,
) -> None:
    try:
        await asyncio.sleep(delay)
        if _bot_is_closed(bot):
            return
        tid = str(event.thread_id or getattr(channel, "id", "") or "")
        async with thread_lock(tid):
            memory = await asyncio.to_thread(load_official_memory, config)
            reply = await asyncio.to_thread(handle_event, event, config, memory)
            follow = build_supplement_followup(reply, config)
            if not follow:
                return
            await _send_text(channel, follow)
            if (
                event.usage is not None
                and should_send_inspect_followup_from_event(event)
                and config.discord_inspect_notify_channel_id
            ):
                notice = format_supplement_ready_notice(
                    thread_url=event.thread_url or "",
                    title=event.thread_name or "模型補充已寫喺討論帖",
                    author_id=event.author_id or "",
                )
                await send_notice(
                    bot,
                    config.discord_inspect_notify_channel_id,
                    notice,
                    "inspect",
                )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.warning(
            "supplement retry task failed (%s: %s)",
            type(exc).__name__,
            _exc_brief(exc),
        )


def should_send_inspect_followup_from_event(event: ForumEvent) -> bool:
    from parking_review.usages import Usage

    return event.usage == Usage.REVIEW_PR


def channel_kind_from_discord_channel(channel: Any, config: Config) -> str:
    """Classify a Discord channel the same way inbound messages are classified."""
    if channel is None:
        return ""
    parent = getattr(channel, "parent", None)
    parent_id = str(getattr(parent, "id", "") or getattr(channel, "parent_id", "") or "")
    self_id = str(getattr(channel, "id", "") or "")
    is_thread = bool(parent_id) and parent_id != self_id
    return resolve_event_channel_kind(
        channel_id=parent_id or self_id,
        channel_name=str(getattr(parent, "name", "") or getattr(channel, "name", "") or ""),
        parent_id=parent_id,
        parent_name=str(getattr(parent, "name", "") or ""),
        is_thread=is_thread,
        config=config,
    )


def build_component_view(buttons: tuple[ButtonSpec, ...] | list[ButtonSpec]):
    """Discord 確認掣。未能載入 discord.py 就交俾呼叫方改為只出文字。"""
    import discord  # type: ignore

    view = discord.ui.View(timeout=None)
    for spec in buttons:
        if spec.custom_id.startswith("rf:c:"):
            style = discord.ButtonStyle.primary
        elif spec.custom_id.startswith("rf:v:"):
            style = discord.ButtonStyle.danger
        else:
            style = discord.ButtonStyle.secondary
        view.add_item(
            discord.ui.Button(label=spec.label, custom_id=spec.custom_id, style=style)
        )
    return view


async def send_collection_card(channel: Any, card: Any, *, view_builder: Any = None) -> None:
    view = None
    if getattr(card, "buttons", ()):
        builder = view_builder or build_component_view
        try:
            view = builder(card.buttons)
        except Exception as exc:
            log.warning("回流未能附上確認掣（%s）", type(exc).__name__)
            view = None
    chunks = split_discord_text(card.text or "")
    if not chunks:
        return
    if view is None:
        for chunk in chunks:
            await channel.send(chunk)
        return
    for chunk in chunks[:-1]:
        await channel.send(chunk)
    await channel.send(chunks[-1], view=view)


async def maybe_handle_collect(
    config: Config,
    event: Any,
    channel: Any,
    *,
    loader: Any = None,
    now: Any = None,
    view_builder: Any = None,
) -> bool:
    """兩個收集入口。其他頻道交返審查。呢句本身唔係確認。"""
    if getattr(event, "is_reaction", False) or not is_collect_command(getattr(event, "content", "")):
        return False
    if not collect_surface(getattr(event, "channel_kind", "")):
        return False
    expected = (config.discord_confirmer_user_id or "").strip()
    author = (getattr(event, "author_id", "") or "").strip()
    if not expected or author != expected:
        await _send_text(
            channel,
            "官方記憶確認係指定確認人自己改檔，開一張只改 jiance檢測倉/ 嘅產品倉 pull request，睇過之後先合併。",
        )
        return True
    load = loader or load_status_for_collect
    try:
        status = await asyncio.to_thread(load, config)
    except Exception as exc:
        log.warning("回流收集讀唔到現況板（%s）", type(exc).__name__)
        await _send_text(channel, "而家讀唔到待確認隊列。呢個略過唔算確認。")
        return True
    card = collection_card(status, today=hong_kong_today(now))
    await send_collection_card(channel, card, view_builder=view_builder)
    return True


async def deliver_origin_notice(bot: Any, thread_url: str, text: str) -> bool:
    """喺原討論通知結果。送唔到就由呼叫方講明，唔當成未駁回。"""
    thread_id = thread_id_from_url(thread_url)
    if not thread_id or bot is None:
        return False
    channel = await resolve_notify_channel(bot, thread_id, "return-flow")
    if channel is None:
        return False
    try:
        await _send_text(channel, safe_notice_text(text))
        return True
    except Exception as exc:
        log.warning("回流原討論通知未送出（%s）", type(exc).__name__)
        return False


async def handle_return_component(
    bot: Any,
    config: Config,
    *,
    user_id: str,
    custom_id: str,
    channel: Any,
    kind: str,
    runner: Any = None,
) -> bool:
    """確認掣同駁回掣。文字同反應唔會入嚟。"""
    if not str(custom_id or "").startswith("rf:"):
        return False
    if channel is None:
        log.warning("回流掣缺少頻道")
        return True
    press = parse_button(custom_id)
    surface = collect_surface(kind)
    if press is None or not surface:
        await _send_text(
            channel,
            "官方記憶確認係指定確認人自己改檔並合併。",
        )
        return True
    actor = Actor(discord_user_id=user_id, surface=surface)

    def _run() -> Any:
        target = runner or sync_return_flow
        return target(
            press,
            actor=actor,
            config=config,
            caller=BUTTON_CALLER,
            confirmer_user_id=config.discord_confirmer_user_id,
        )

    outcome = await asyncio.to_thread(_run)
    if outcome.wrote:
        await _send_text(
            channel,
            f"已開產品倉 pull request #{outcome.pr_number}，未合併，唔算寫入完成。",
        )
        if outcome.notice and outcome.thread_url:
            sent = await deliver_origin_notice(bot, outcome.thread_url, outcome.notice)
            if not sent:
                await _send_text(channel, "睇唔到原討論。通知已寫喺嗰張 pull request 說明。")
        elif outcome.notice:
            await _send_text(channel, "睇唔到原討論。通知已寫喺嗰張 pull request 說明。")
    else:
        await _send_text(channel, outcome.reason or "未寫入。呢一下唔算確認。")
    return True


async def handle_discord_message(bot: Any, config: Config, message: Any) -> None:
    """on_message body, extracted so tests can run it without a live gateway."""
    if getattr(getattr(message, "author", None), "bot", False):
        return
    parent = getattr(message.channel, "parent", None)
    parent_id = str(getattr(parent, "id", "") or getattr(message.channel, "parent_id", "") or "")
    self_id = str(getattr(message.channel, "id", "") or "")
    is_thread = bool(parent_id) and parent_id != self_id
    channel_id = parent_id or self_id
    channel_name = str(getattr(parent, "name", "") or getattr(message.channel, "name", "") or "")
    parent_name = str(getattr(parent, "name", "") or "")
    tags = []
    applied = getattr(message.channel, "applied_tags", None) or getattr(parent, "applied_tags", None)
    if applied:
        tags = [getattr(t, "name", str(t)) for t in applied]
    thread = message.channel
    event = event_from_discord_payload(
        content=message.content or "",
        author=str(getattr(message.author, "display_name", message.author)),
        author_id=str(getattr(message.author, "id", "") or ""),
        tags=tags,
        channel_id=channel_id,
        thread_id=str(thread.id),
        thread_name=getattr(thread, "name", "") or "",
        thread_url=getattr(thread, "jump_url", "") or "",
        channel_name=channel_name,
        parent_id=parent_id,
        parent_name=parent_name,
        is_thread=is_thread,
        config=config,
    )
    os.environ.setdefault("MEMORY_SOURCE", config.memory_source)
    if event.channel_kind in {"forum", "confirmer_thread"}:
        event.thread_history = await fetch_thread_history(
            thread,
            current_message_id=str(getattr(message, "id", "") or ""),
        )
    else:
        event.thread_history = []
    schedule_account_map_collect(message, event, config)
    if await maybe_handle_collect(config, event, message.channel):
        return
    await process_review_event(bot, config, event, message.channel)


async def handle_discord_reaction(bot: Any, config: Config, payload: Any) -> None:
    """on_raw_reaction_add body. Review work runs off the Discord loop."""
    ch = bot.get_channel(payload.channel_id)
    if ch is None:
        fetcher = getattr(bot, "fetch_channel", None)
        if callable(fetcher):
            try:
                ch = await fetcher(payload.channel_id)
            except Exception as exc:
                log.warning(
                    "reaction: cannot fetch channel (%s: %s)",
                    type(exc).__name__,
                    _exc_brief(exc),
                )
                ch = None
    parent = getattr(ch, "parent", None) if ch is not None else None
    parent_id = str(getattr(parent, "id", "") or getattr(ch, "parent_id", "") or "")
    self_id = str(payload.channel_id)
    is_thread = bool(parent_id) and parent_id != self_id
    kind = resolve_event_channel_kind(
        channel_id=parent_id or self_id,
        channel_name=str(getattr(parent, "name", "") or getattr(ch, "name", "") or ""),
        parent_id=parent_id,
        parent_name=str(getattr(parent, "name", "") or ""),
        is_thread=is_thread,
        config=config,
    )
    event = ForumEvent(
        usage=None,
        content="",
        author=str(payload.user_id),
        author_id=str(getattr(payload, "user_id", "") or ""),
        thread_id=str(payload.channel_id),
        channel_kind=kind,
        is_reaction=True,
        reaction=str(getattr(payload.emoji, "name", payload.emoji)),
    )
    if event.channel_kind in {"offtopic", "usage_readme"}:
        return
    if ch is None:
        return
    await process_review_event(
        bot, config, event, ch, deliver_notices=False, schedule_retry=False
    )


async def iter_official_forum_threads(forum: Any, *, archived_limit: int = 50):
    """Yield official-forum thread objects. Failures skip one thread, not the cycle."""
    seen: set[str] = set()

    def mark(thread: Any) -> bool:
        tid = str(getattr(thread, "id", "") or "")
        if tid and tid in seen:
            return False
        if tid:
            seen.add(tid)
        return True

    for thread in list(getattr(forum, "threads", None) or []):
        if mark(thread):
            yield thread
    archived = getattr(forum, "archived_threads", None)
    if not callable(archived):
        return
    try:
        try:
            iterator = archived(limit=archived_limit, private=False)
        except TypeError:
            iterator = archived(limit=archived_limit)
        async for thread in iterator:
            if mark(thread):
                yield thread
    except Exception as exc:
        log.warning(
            "supplement retry: cannot list archived threads (%s: %s)",
            type(exc).__name__,
            _exc_brief(exc),
        )


async def poll_deferred_supplements(
    bot: Any,
    config: Config,
    *,
    memory: Any = None,
    now=None,
) -> int:
    """One poll cycle: retry deferred model supplements from official forum posts.

    Vertex and official-memory loads run off the Discord loop. A failed retry
    stays silent. Does not write GitHub or use Firestore.
    """
    posted = 0
    try:
        forum = await resolve_forum_channel(bot, config)
    except Exception as exc:
        log.warning(
            "supplement retry: cannot resolve forum (%s: %s)",
            type(exc).__name__,
            _exc_brief(exc),
        )
        return 0
    if forum is None:
        return 0
    loaded_memory = memory
    try:
        threads = [thread async for thread in iter_official_forum_threads(forum)]
    except Exception as exc:
        log.warning(
            "supplement retry: cannot list threads (%s: %s)",
            type(exc).__name__,
            _exc_brief(exc),
        )
        return 0
    for thread in threads:
        try:
            tid = str(getattr(thread, "id", "") or "")
            if not tid:
                continue
            history = await fetch_thread_history(thread)
            if not history:
                continue
            tags = tuple(
                str(getattr(t, "name", t) or "")
                for t in (getattr(thread, "applied_tags", None) or [])
            )
            created_at_by_id = {}
            raw_history = getattr(thread, "history", None)
            if callable(raw_history):
                try:
                    async for message in raw_history(limit=40):
                        mid = str(getattr(message, "id", "") or "")
                        created = getattr(message, "created_at", None)
                        if mid and created is not None:
                            created_at_by_id[mid] = created
                except Exception as exc:
                    log.warning(
                        "supplement retry: timestamp pass failed on %s (%s: %s)",
                        tid,
                        type(exc).__name__,
                        _exc_brief(exc),
                    )
            starter_content = ""
            starter = getattr(thread, "starter_message", None)
            if starter is not None:
                starter_content = str(getattr(starter, "content", "") or "")
            job = find_unresolved_deferred_job(
                history,
                thread_id=tid,
                thread_name=str(getattr(thread, "name", "") or ""),
                thread_url=str(getattr(thread, "jump_url", "") or ""),
                tags=tags,
                created_at_by_id=created_at_by_id,
                starter_content=starter_content,
            )
            if job is None:
                continue
            if not retry_is_due(key=job.key, now=now, deferred_created_at=job.deferred_created_at):
                continue
            mark_attempt(job.key)
            if loaded_memory is None:
                loaded_memory = await asyncio.to_thread(load_official_memory, config)
            paths: list[str] = []
            diff = ""
            if job.pr_url:
                try:
                    from parking_review.github_events import fetch_pr_file_changes_safe
                    from parking_review.config import DEFAULT_PRODUCT_REPO

                    repo = config.product_repo or DEFAULT_PRODUCT_REPO
                    number = int(job.pr_url.rstrip("/").split("/")[-1])
                    paths, diff = await asyncio.to_thread(
                        fetch_pr_file_changes_safe, repo, number
                    )
                except Exception as exc:
                    log.warning(
                        "supplement retry: PR file fetch failed (%s: %s)",
                        type(exc).__name__,
                        _exc_brief(exc),
                    )
                    paths, diff = [], ""
            event = event_from_job(job, changed_paths=list(paths or []), diff_text=diff or "")
            async with thread_lock(tid):
                reply = await asyncio.to_thread(
                    handle_event, event, config, loaded_memory
                )
                followup = build_supplement_followup(reply, config)
                if not followup:
                    continue
                await _send_text(thread, followup)
                schedule_qa_archive(event, followup, config)
                posted += 1
                if should_send_inspect_followup(job) and config.discord_inspect_notify_channel_id:
                    notice = format_supplement_ready_notice(
                        thread_url=job.thread_url,
                        title=job.thread_name or "模型補充已寫喺討論帖",
                        author_id=job.user_author_id,
                    )
                    await send_notice(
                        bot,
                        config.discord_inspect_notify_channel_id,
                        notice,
                        "inspect",
                    )
        except Exception as exc:
            log.warning(
                "supplement retry: thread failed (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )
    return posted


async def _supplement_retry_poll_loop(bot: Any, config: Config) -> None:
    waiter = getattr(bot, "wait_until_ready", None)
    if callable(waiter):
        try:
            await waiter()
        except Exception as exc:
            log.warning(
                "supplement retry poller: wait_until_ready failed (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )
    interval = DEFERRED_POLL_INTERVAL_SECONDS
    while not _bot_is_closed(bot):
        try:
            await poll_deferred_supplements(bot, config)
        except Exception as exc:
            log.warning(
                "supplement retry: cycle failed (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )
        try:
            await asyncio.sleep(interval)
        except asyncio.CancelledError:
            raise


def start_supplement_retry_poller(bot: Any, config: Config) -> None:
    """Start the in-process deferred-supplement poller once. No second Cloud Run."""
    if getattr(bot, "_supplement_retry_poller_started", False):
        return
    bot._supplement_retry_poller_started = True
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        log.warning("supplement retry poller: no running event loop")
        bot._supplement_retry_poller_started = False
        return
    loop.create_task(_supplement_retry_poll_loop(bot, config), name="supplement-retry-poller")
    log.info(
        "supplement retry poller started (every %s seconds, ingress unchanged)",
        DEFERRED_POLL_INTERVAL_SECONDS,
    )



OFFICIAL_CONFIRM_POLL_SECONDS = POLL_INTERVAL_SECONDS


def _author_snowflake(author: Any) -> str:
    if author is None:
        return ""
    uid = getattr(author, "id", None)
    if uid is None:
        return ""
    text_id = str(uid).strip()
    return text_id if text_id.isdigit() else ""


async def _recent_thread_messages(thread: Any, *, limit: int = 40) -> list[Any]:
    """Fetch recent messages oldest-to-newest. Failures yield an empty list."""
    history = getattr(thread, "history", None)
    if not callable(history):
        cached = list(getattr(thread, "messages", None) or [])
        return list(reversed(cached)) if cached and getattr(cached[0], "id", None) else cached
    collected: list[Any] = []
    try:
        async for message in history(limit=limit):
            collected.append(message)
    except Exception as exc:
        log.warning(
            "official confirm poll: cannot read history for %s (%s: %s)",
            getattr(thread, "id", "?"),
            type(exc).__name__,
            _exc_brief(exc),
        )
        return []
    collected.reverse()
    return collected


async def collect_pending_discussions(
    forum: Any,
    *,
    archived_limit: int = 50,
) -> list[PendingDiscussion]:
    """Read suggestion threads that may await official confirmation.

    Leftover review tags are not a current usage and are not collected here.
    """
    out: list[PendingDiscussion] = []
    seen: set[str] = set()

    async def add_thread(thread: Any) -> None:
        tid = str(getattr(thread, "id", "") or "")
        if tid and tid in seen:
            return
        if tid:
            seen.add(tid)
        tags = tuple(
            str(getattr(t, "name", t) or "")
            for t in (getattr(thread, "applied_tags", None) or [])
        )
        current = set(CLASSMATE_USAGES)
        usage_tags = [t for t in tags if parse_usage(t) in current]
        if not usage_tags and tags:
            # Retired forum tags are not collected. Collect/confirm stays a confirmer action.
            return
        if tags and not usage_tags:
            return
        messages = await _recent_thread_messages(thread)
        parts: list[str] = []
        author_id = ""
        for message in messages:
            content = str(getattr(message, "content", "") or "")
            if content:
                parts.append(content)
            if not author_id:
                author = getattr(message, "author", None)
                bot_flag = bool(getattr(author, "bot", False))
                if not bot_flag:
                    author_id = _author_snowflake(author)
        starter = getattr(thread, "starter_message", None)
        body = str(getattr(starter, "content", "") or "") if starter is not None else (parts[0] if parts else "")
        if not author_id and starter is not None:
            author_id = _author_snowflake(getattr(starter, "author", None))
        out.append(
            PendingDiscussion(
                thread_id=tid,
                thread_url=str(getattr(thread, "jump_url", "") or ""),
                title=str(getattr(thread, "name", "") or ""),
                body=body,
                recent_text="\n".join(parts),
                author_id=author_id,
                tags=tags,
            )
        )

    for thread in list(getattr(forum, "threads", None) or []):
        try:
            await add_thread(thread)
        except Exception as exc:
            log.warning(
                "official confirm poll: skip active thread (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )
    archived = getattr(forum, "archived_threads", None)
    if callable(archived):
        try:
            try:
                iterator = archived(limit=archived_limit, private=False)
            except TypeError:
                iterator = archived(limit=archived_limit)
            async for thread in iterator:
                try:
                    await add_thread(thread)
                except Exception as exc:
                    log.warning(
                        "official confirm poll: skip archived thread (%s: %s)",
                        type(exc).__name__,
                        _exc_brief(exc),
                    )
        except Exception as exc:
            log.warning(
                "official confirm poll: cannot list archived threads (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )
    return out


async def _resolve_forum_thread(forum: Any, thread_id: str) -> Any | None:
    tid = str(thread_id or "").strip()
    if not tid:
        return None
    for thread in list(getattr(forum, "threads", None) or []):
        if str(getattr(thread, "id", "") or "") == tid:
            return thread
    getter = getattr(forum, "get_thread", None)
    if callable(getter):
        try:
            found = getter(int(tid) if tid.isdigit() else tid)
            if found is not None:
                return found
        except Exception:
            pass
    return None


async def poll_and_notify_official_confirms(
    bot: Any,
    config: Config,
    *,
    list_prs: Any = None,
    discussions: Any = None,
    forum: Any = None,
) -> list[str]:
    """One poll cycle: notify classmates after an official-memory PR is merged.

    Never merges product main, never applies, never writes GitHub.
    """
    notified: list[str] = []
    forum_ch = forum
    if forum_ch is None:
        forum_ch = await resolve_forum_channel(bot, config)
    if forum_ch is None:
        return notified
    try:
        if list_prs is not None:
            loaded = list_prs() if callable(list_prs) else list_prs
            if asyncio.iscoroutine(loaded):
                loaded = await loaded
            prs = list(loaded)
        else:
            prs = await asyncio.to_thread(
                list_recently_merged_jiance_prs_safe,
                config.jiance_repo or "",
                base=config.jiance_ref or "main",
                memory_prefix=config.jiance_memory_prefix,
            )
    except Exception as exc:
        log.warning(
            "official confirm poll: list failed (%s: %s)",
            type(exc).__name__,
            _exc_brief(exc),
        )
        return notified
    try:
        if discussions is not None:
            loaded = discussions() if callable(discussions) else discussions
            if asyncio.iscoroutine(loaded):
                loaded = await loaded
            posts = list(loaded)
        else:
            posts = await collect_pending_discussions(forum_ch)
    except Exception as exc:
        log.warning(
            "official confirm poll: cannot read forum (%s: %s)",
            type(exc).__name__,
            _exc_brief(exc),
        )
        return notified
    planned = plan_post_confirm_notices(prs, posts)
    if not planned:
        return notified
    for item in planned:
        try:
            thread = await _resolve_forum_thread(forum_ch, item.discussion.thread_id)
            if thread is not None and item.forum_text:
                await _send_text(thread, item.forum_text)
            if item.inspect_notice and config.discord_inspect_notify_channel_id:
                await send_notice(
                    bot,
                    config.discord_inspect_notify_channel_id,
                    item.inspect_notice,
                    "inspect",
                )
            notified.append(item.jiance_pr.html_url or str(item.jiance_pr.number))
        except Exception as exc:
            log.warning(
                "official confirm poll: failed on official-memory PR #%s (%s: %s)",
                getattr(item.jiance_pr, "number", "?"),
                type(exc).__name__,
                _exc_brief(exc),
            )
    return notified


async def _official_confirm_poll_loop(bot: Any, config: Config) -> None:
    waiter = getattr(bot, "wait_until_ready", None)
    if callable(waiter):
        try:
            await waiter()
        except Exception as exc:
            log.warning(
                "official confirm poller: wait_until_ready failed (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )
    interval = OFFICIAL_CONFIRM_POLL_SECONDS
    while not _bot_is_closed(bot):
        try:
            await poll_and_notify_official_confirms(bot, config)
        except Exception as exc:
            log.warning(
                "official confirm poll: cycle failed (%s: %s)",
                type(exc).__name__,
                _exc_brief(exc),
            )
        try:
            await asyncio.sleep(interval)
        except asyncio.CancelledError:
            raise


def start_official_confirm_poller(bot: Any, config: Config) -> None:
    """Start the in-process 檢測倉 merge notifier. Safe to call again on reconnect."""
    if getattr(bot, "_official_confirm_poller_started", False):
        return
    bot._official_confirm_poller_started = True
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        log.warning("official confirm poller: no running event loop")
        bot._official_confirm_poller_started = False
        return
    loop.create_task(_official_confirm_poll_loop(bot, config), name="official-confirm-poller")
    log.info(
        "official confirm poller started (every %s seconds, ingress unchanged)",
        OFFICIAL_CONFIRM_POLL_SECONDS,
    )


def _status_align_poller_enabled(config: Config | None) -> bool:
    """自動開「代碼已入、記憶未確認」pull request 嘅開關。預設關閉。"""
    return bool(getattr(config, "status_align_poller_enabled", False))


def start_status_align_poller(bot: Any, config: Config) -> None:
    """程式定時睇已合併產品 PR。預設關閉，唔會自動開 pull request。模型唔可以呼叫呢條路。"""
    if not _status_align_poller_enabled(config):
        if not getattr(bot, "_status_align_poller_stopped_logged", False):
            bot._status_align_poller_stopped_logged = True
            log.info(
                "代碼已入寫入排程已經停咗：預設唔自動開「代碼已入、記憶未確認」pull request"
                "（STATUS_ALIGN_POLLER_ENABLED 未開啟；未合併，唔係確認）"
            )
        return
    if getattr(bot, "_status_align_poller_started", False):
        return
    bot._status_align_poller_started = True
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        log.warning("代碼已入寫入：沒有事件迴圈，略過（唔係確認）")
        bot._status_align_poller_started = False
        return
    loop.create_task(_status_align_poll_loop(bot, config), name="status-align-board")
    log.info("代碼已入寫入排程已開始（未合併，唔係確認）")


async def _status_align_poll_loop(bot: Any, config: Config) -> None:
    if not _status_align_poller_enabled(config):
        log.info("代碼已入寫入週期未跑：自動排程已經停咗（未合併，唔係確認）")
        return
    waiter = getattr(bot, "wait_until_ready", None)
    if callable(waiter):
        try:
            await waiter()
        except Exception as exc:
            log.warning("代碼已入寫入：等待就緒失敗（%s）", type(exc).__name__)
    announced = False
    while not _bot_is_closed(bot):
        try:
            outcomes = await asyncio.to_thread(run_status_align_cycle, config)
        except Exception as exc:
            log.warning("代碼已入寫入週期失敗（唔係確認）(%s)", type(exc).__name__)
            outcomes = []
        else:
            missing = [
                item
                for item in outcomes
                if (not item.wrote) and "GITHUB_STATUS_TOKEN" in (item.reason or "")
            ]
            if missing and not announced:
                log.info(
                    "代碼已入、記憶未確認略過：GITHUB_STATUS_TOKEN 未設定。"
                    "呢個略過唔係確認，亦唔會推送 main。"
                )
                announced = True
            for outcome in outcomes:
                if outcome.wrote:
                    log.info(
                        "代碼已入、記憶未確認已寫入產品倉 pull request #%s（未合併，唔係確認）",
                        outcome.pr_number,
                    )
        try:
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            raise


def start_pack_stamp_poller(bot: Any, config: Config) -> None:
    """程式定時睇已合併嘅官方記憶 PR。模型同訊息處理唔可以呼叫呢條路。"""
    if getattr(bot, "_pack_stamp_poller_started", False):
        return
    bot._pack_stamp_poller_started = True
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        log.warning("精煉包日期戳：沒有事件迴圈，略過（唔係確認）")
        bot._pack_stamp_poller_started = False
        return
    loop.create_task(_pack_stamp_poll_loop(bot, config), name="pack-stamp-date")
    log.info("精煉包日期戳排程已開始（未合併，唔係確認）")


async def _pack_stamp_poll_loop(bot: Any, config: Config) -> None:
    waiter = getattr(bot, "wait_until_ready", None)
    if callable(waiter):
        try:
            await waiter()
        except Exception as exc:
            log.warning("精煉包日期戳：等待就緒失敗（%s）", type(exc).__name__)
    announced = False
    while not _bot_is_closed(bot):
        try:
            outcomes = await asyncio.to_thread(run_pack_stamp_cycle, config)
        except Exception as exc:
            log.warning("精煉包日期戳週期失敗（唔係確認）(%s)", type(exc).__name__)
            outcomes = []
        else:
            missing = [
                item
                for item in outcomes
                if (not item.wrote) and "GITHUB_STATUS_TOKEN" in (item.reason or "")
            ]
            if missing and not announced:
                log.info(
                    "精煉包日期戳略過：GITHUB_STATUS_TOKEN 未設定。"
                    "呢個略過唔係確認，亦唔會推送 main。"
                )
                announced = True
            for outcome in outcomes:
                if outcome.wrote:
                    log.info(
                        "精煉包日期戳已寫入產品倉 pull request #%s（未合併，唔係確認）",
                        outcome.pr_number,
                    )
        try:
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            raise


def run_bot() -> None:
    """Start a gateway client if discord.py and a token are both present."""
    token = require_bot_token()
    try:
        import discord  # type: ignore
        from discord.ext import commands  # type: ignore
    except ImportError as exc:
        raise SystemExit(
            "discord.py is not installed. Core review still works via "
            "`python3 -m parking_review smoke`. Install discord.py only when "
            "ready to connect after Kenny creates the application."
        ) from exc

    config = Config.from_env()
    start_health_server()
    intents = discord.Intents.default()
    intents.message_content = True
    intents.guilds = True
    # 收集用互動入面嘅確認人 id，唔使 members intent。
    bot = commands.Bot(command_prefix="!", intents=intents)

    @bot.event
    async def on_ready() -> None:  # pragma: no cover - requires network
        log.info("Discord bot signed in as %s", bot.user)
        start_product_pr_poller(bot, config)
        start_official_confirm_poller(bot, config)
        start_status_align_poller(bot, config)
        start_pack_stamp_poller(bot, config)
        start_supplement_retry_poller(bot, config)

    @bot.event
    async def on_message(message: Any) -> None:  # pragma: no cover
        await handle_discord_message(bot, config, message)

    @bot.event
    async def on_raw_reaction_add(payload: Any) -> None:  # pragma: no cover
        # Reactions never confirm. Review work is off the Discord loop.
        await handle_discord_reaction(bot, config, payload)

    @bot.event
    async def on_interaction(interaction: Any) -> None:  # pragma: no cover
        data = getattr(interaction, "data", None) or {}
        custom_id = str(data.get("custom_id") or "")
        if not custom_id.startswith("rf:"):
            return
        response = getattr(interaction, "response", None)
        if response is not None:
            try:
                await response.defer()
            except Exception as exc:
                log.warning("回流掣未能先回應（%s）", type(exc).__name__)
        user = getattr(interaction, "user", None)
        channel = getattr(interaction, "channel", None)
        kind = channel_kind_from_discord_channel(channel, config) if channel is not None else ""
        await handle_return_component(
            bot,
            config,
            user_id=str(getattr(user, "id", "") or ""),
            custom_id=custom_id,
            channel=channel,
            kind=kind,
        )

    bot.run(token)
