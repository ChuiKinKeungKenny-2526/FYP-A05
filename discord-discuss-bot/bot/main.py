"""Discord gateway + Cloud Run HTTP health server for Line B read-only bot."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Iterable

from bot.config import BotConfig
from bot.github_docs import GitHubDocStore
from bot.qa_logger import GcsQaLogger
from bot.vertex_agent import AgentResult, DiscussAgent

log = logging.getLogger(__name__)
DISCORD_CHUNK_LIMIT = 1900
# Discord role mention token. discord.py's raw_role_mentions uses the same shape.
_ROLE_MENTION_RE = re.compile(r"<@&(\d+)>")


def _role_tag_bot_id(role: Any) -> str:
    """User id of the bot that owns this managed role, from Role.tags.bot_id."""
    tags = getattr(role, "tags", None)
    value = getattr(tags, "bot_id", None) if tags is not None else None
    if value is None:
        return ""
    return str(value)


def _resolve_role(getter: Any, role_id: Any) -> Any:
    candidates: list[Any] = []
    for candidate in (role_id, str(role_id)):
        if candidate not in candidates:
            candidates.append(candidate)
    try:
        numeric = int(str(role_id))
    except (TypeError, ValueError):
        numeric = None
    if numeric is not None and numeric not in candidates:
        candidates.append(numeric)
    for candidate in candidates:
        role = getter(candidate)
        if role is not None:
            return role
    return None


def _raw_mentioned_role_ids(message: Any) -> list[Any]:
    raw = getattr(message, "raw_role_mentions", None)
    if raw is None:
        raw = getattr(message, "mention_roles", None)
    if raw is not None:
        return list(raw)
    return _ROLE_MENTION_RE.findall(str(getattr(message, "content", "") or ""))


def _mentioned_bot_role_ids(message: Any, bot_user_id: str) -> list[str]:
    """Mentioned role ids whose Discord ``tags.bot_id`` is this bot.

    That tag marks the bot's own managed role. Other role mentions do not match.
    discord.py exposes resolved roles on ``role_mentions``; raw ``mention_roles``
    and ``raw_role_mentions`` ids are resolved from the guild cache.
    """
    bot_id = str(bot_user_id or "")
    if not bot_id:
        return []

    roles: list[Any] = []
    seen_roles: set[str] = set()

    def add_role(role: Any) -> None:
        if role is None:
            return
        key = str(getattr(role, "id", "") or "") or str(id(role))
        if key in seen_roles:
            return
        seen_roles.add(key)
        roles.append(role)

    for role in getattr(message, "role_mentions", None) or []:
        add_role(role)

    guild = getattr(message, "guild", None)
    getter = getattr(guild, "get_role", None) if guild is not None else None
    if callable(getter):
        for role_id in _raw_mentioned_role_ids(message):
            add_role(_resolve_role(getter, role_id))

    matched: list[str] = []
    seen_ids: set[str] = set()
    for role in roles:
        if _role_tag_bot_id(role) != bot_id:
            continue
        role_id = str(getattr(role, "id", "") or "")
        if not role_id or role_id in seen_ids:
            continue
        seen_ids.add(role_id)
        matched.append(role_id)
    return matched


def strip_bot_mention(
    content: str,
    bot_user_id: str,
    bot_role_ids: Iterable[str] | None = None,
) -> str:
    text = (content or "").strip()
    if bot_user_id:
        text = re.sub(rf"<@!?{re.escape(str(bot_user_id))}>", "", text)
    for role_id in bot_role_ids or ():
        if role_id:
            text = re.sub(rf"<@&{re.escape(str(role_id))}>", "", text)
    return " ".join(text.split())


def split_discord_chunks(text: str, limit: int = DISCORD_CHUNK_LIMIT) -> list[str]:
    clean = (text or "").strip()
    if not clean:
        return []
    chunks: list[str] = []
    while clean:
        if len(clean) <= limit:
            chunks.append(clean)
            break
        cut = clean.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(clean[:cut].rstrip())
        clean = clean[cut:].lstrip()
    return [c for c in chunks if c]


def should_respond(
    message: Any,
    *,
    bot_user_id: str,
    allowed_channel_ids: frozenset[str],
    reply_author_id: str | None = None,
) -> bool:
    author = getattr(message, "author", None)
    if author is None or getattr(author, "bot", False):
        return False
    if bot_user_id and str(getattr(author, "id", "") or "") == str(bot_user_id):
        return False
    channel = getattr(message, "channel", None)
    chan_id = str(getattr(channel, "id", "") or "")
    parent_id = str(getattr(channel, "parent_id", "") or "")
    if chan_id not in allowed_channel_ids and parent_id not in allowed_channel_ids:
        return False
    mentions = getattr(message, "mentions", None) or []
    mentioned = any(str(getattr(u, "id", "") or "") == str(bot_user_id) for u in mentions)
    if not mentioned and bot_user_id:
        content = str(getattr(message, "content", "") or "")
        mentioned = f"<@{bot_user_id}>" in content or f"<@!{bot_user_id}>" in content
    mentioned_role = bool(_mentioned_bot_role_ids(message, bot_user_id))
    is_reply_to_bot = bool(bot_user_id and reply_author_id and str(reply_author_id) == str(bot_user_id))
    return mentioned or mentioned_role or is_reply_to_bot


async def _resolve_reply(message: Any) -> tuple[str | None, str]:
    ref = getattr(message, "reference", None)
    if ref is None:
        return None, ""
    resolved = getattr(ref, "resolved", None)
    if resolved is None and getattr(ref, "message_id", None):
        channel = getattr(message, "channel", None)
        fetcher = getattr(channel, "fetch_message", None)
        if callable(fetcher):
            try:
                resolved = await fetcher(ref.message_id)
            except Exception:
                return None, ""
    if resolved is None:
        return None, ""
    ref_author = getattr(resolved, "author", None)
    return (
        str(getattr(ref_author, "id", "") or "") or None,
        str(getattr(resolved, "content", "") or ""),
    )


async def handle_message(
    message: Any,
    *,
    bot_user_id: str,
    config: BotConfig,
    agent: DiscussAgent,
    qa_logger: GcsQaLogger,
    background_tasks: set[asyncio.Task[Any]] | None = None,
) -> bool:
    reply_author_id, reply_context = await _resolve_reply(message)
    if not should_respond(
        message,
        bot_user_id=bot_user_id,
        allowed_channel_ids=config.allowed_channel_ids,
        reply_author_id=reply_author_id,
    ):
        return False
    content = str(getattr(message, "content", "") or "")
    question = strip_bot_mention(content, bot_user_id, _mentioned_bot_role_ids(message, bot_user_id))
    if not question:
        await message.reply("請問你想查或者討論邊一部份？（例如現況、架構設計、或者規則）", mention_author=False)
        return True

    try:
        typing_fn = getattr(getattr(message, "channel", None), "typing", None)
        if callable(typing_fn):
            async with typing_fn():
                result: AgentResult = await asyncio.to_thread(agent.answer, question, reply_context=reply_context)
        else:
            result = await asyncio.to_thread(agent.answer, question, reply_context=reply_context)
    except Exception as exc:
        log.warning("DiscussAgent failed (%s)", type(exc).__name__)
        await message.reply("抱歉，暫時讀唔到文件或模型服務繁忙，請稍後再試。", mention_author=False)
        return True

    chunks = split_discord_chunks(result.answer) or ["（無回覆內容）"]
    await message.reply(chunks[0], mention_author=False)
    for extra in chunks[1:]:
        await message.channel.send(extra)

    if qa_logger.enabled:
        task = asyncio.create_task(
            qa_logger.log_background(
                channel_id=str(getattr(getattr(message, "channel", None), "id", "") or ""),
                message_id=str(getattr(message, "id", "") or ""),
                author_id=str(getattr(getattr(message, "author", None), "id", "") or ""),
                question=question,
                answer=result.answer,
                docs_read=result.docs_read,
                model_rung=result.model_rung,
                latency_ms=result.latency_ms,
            )
        )
        if background_tasks is not None:
            background_tasks.add(task)
            task.add_done_callback(background_tasks.discard)
    return True


def start_health_server(port: int) -> ThreadingHTTPServer:
    class _HealthHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), _HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def run_bot() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("DISCORD_BOT_TOKEN is required")
    config = BotConfig.from_env()
    start_health_server(config.port)

    import discord

    doc_store = GitHubDocStore(config.docs_repo, config.docs_ref, ttl_s=config.docs_cache_ttl_s)
    agent = DiscussAgent(
        doc_store,
        primary_project=config.vertex_primary_project,
        standby_project=config.vertex_standby_project,
        model=config.vertex_model,
    )
    qa_logger = GcsQaLogger(
        bucket=config.qa_log_gcs_bucket,
        prefix=config.qa_log_gcs_prefix,
        project=config.qa_log_gcs_project,
    )

    intents = discord.Intents.default()
    intents.message_content = True
    intents.guilds = True
    client = discord.Client(intents=intents)
    bg_tasks: set[asyncio.Task[Any]] = set()

    @client.event
    async def on_ready() -> None:
        log.info("Line B discuss bot signed in as %s", client.user)

    @client.event
    async def on_message(message: Any) -> None:
        bot_id = str(getattr(client.user, "id", "") or "")
        await handle_message(
            message,
            bot_user_id=bot_id,
            config=config,
            agent=agent,
            qa_logger=qa_logger,
            background_tasks=bg_tasks,
        )

    client.run(token)


if __name__ == "__main__":
    run_bot()
