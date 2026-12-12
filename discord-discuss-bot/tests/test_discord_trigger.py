"""Tests for Line B Discord channel/mention/reply trigger and non-blocking GCS logging."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from bot.config import BotConfig  # noqa: E402
from bot.main import handle_message, should_respond, strip_bot_mention  # noqa: E402
from bot.qa_logger import GcsQaLogger  # noqa: E402
from bot.vertex_agent import AgentResult  # noqa: E402


class _FakeChannel:
    def __init__(self, cid: str, parent_id: str = "") -> None:
        self.id = cid
        self.parent_id = parent_id
        self.sent: list[str] = []

    async def send(self, content: str) -> None:
        self.sent.append(content)


class _FakeMessage:
    def __init__(
        self,
        *,
        msg_id: str = "5001",
        author_id: str = "u1",
        is_bot: bool = False,
        channel_id: str = "chan-test",
        parent_id: str = "",
        content: str = "",
        mentions: list[object] | None = None,
        role_mentions: list[object] | None = None,
        mention_roles: list[object] | None = None,
        guild: object | None = None,
        reference: object | None = None,
    ) -> None:
        self.id = msg_id
        self.author = SimpleNamespace(id=author_id, bot=is_bot)
        self.channel = _FakeChannel(channel_id, parent_id)
        self.content = content
        self.mentions = mentions or []
        self.role_mentions = role_mentions or []
        self.mention_roles = mention_roles
        self.guild = guild
        self.reference = reference
        self.replies: list[str] = []

    async def reply(self, content: str, **_kwargs) -> None:
        self.replies.append(content)


class _FakeAgent:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def answer(self, question: str, *, reply_context: str = "") -> AgentResult:
        self.calls.append((question, reply_context))
        return AgentResult(
            answer="呢個係香港廣東話回答。\n\n📎 參考：README.md",
            docs_read=["README.md"],
            model_rung="primary_global",
            latency_ms=123,
        )


class DiscordTriggerTests(unittest.TestCase):
    def test_trigger_requires_allowed_channel_and_mention_or_reply_to_bot(self) -> None:
        allowed = frozenset({"chan-test"})
        bot_id = "999"

        # Normal teammate chat in allowed channel -> ignored.
        plain = _FakeMessage(channel_id="chan-test", content="大家點睇今日進度？")
        self.assertFalse(should_respond(plain, bot_user_id=bot_id, allowed_channel_ids=allowed))

        # Mentioned in another channel -> ignored.
        wrong_chan = _FakeMessage(
            channel_id="chan-public",
            content="<@999> 問個問題",
            mentions=[SimpleNamespace(id=bot_id)],
        )
        self.assertFalse(should_respond(wrong_chan, bot_user_id=bot_id, allowed_channel_ids=allowed))

        # Mentioned in allowed channel -> respond.
        ok_mention = _FakeMessage(
            channel_id="chan-test",
            content="<@!999> 現況點呀？",
            mentions=[SimpleNamespace(id=bot_id)],
        )
        self.assertTrue(should_respond(ok_mention, bot_user_id=bot_id, allowed_channel_ids=allowed))
        self.assertEqual(strip_bot_mention(ok_mention.content, bot_id), "現況點呀？")

        # Reply to bot in allowed channel -> respond; reply to teammate -> ignore.
        reply_bot = _FakeMessage(channel_id="chan-test", content="咁目標設計呢？")
        self.assertTrue(
            should_respond(reply_bot, bot_user_id=bot_id, allowed_channel_ids=allowed, reply_author_id=bot_id)
        )
        self.assertFalse(
            should_respond(reply_bot, bot_user_id=bot_id, allowed_channel_ids=allowed, reply_author_id="u2")
        )

    def test_bot_managed_role_mention_calls_the_bot(self) -> None:
        allowed = frozenset({"chan-test"})
        bot_id = "999"
        bot_role = SimpleNamespace(id=888, tags=SimpleNamespace(bot_id=999))
        other_bot_role = SimpleNamespace(id=777, tags=SimpleNamespace(bot_id=111))
        plain_role = SimpleNamespace(id=666, tags=None)
        # Same digits as the bot user, but this is a role mention, not a user mention.
        role_id_collides_with_user = SimpleNamespace(id=bot_id, tags=None)

        user_mention = _FakeMessage(
            channel_id="chan-test",
            content="<@999> 現況點呀？",
            mentions=[SimpleNamespace(id=bot_id)],
        )
        self.assertTrue(should_respond(user_mention, bot_user_id=bot_id, allowed_channel_ids=allowed))

        own_role = _FakeMessage(
            channel_id="chan-test",
            content="<@&888> 現況點呀？",
            role_mentions=[bot_role],
        )
        self.assertTrue(should_respond(own_role, bot_user_id=bot_id, allowed_channel_ids=allowed))
        self.assertEqual(
            strip_bot_mention(own_role.content, bot_id, ["888"]),
            "現況點呀？",
        )

        # mention_roles carries ids; the guild cache identifies the bot's managed role.
        guild = SimpleNamespace(get_role=lambda role_id: bot_role if str(role_id) == "888" else None)
        from_payload = _FakeMessage(
            channel_id="chan-test",
            content="<@&888> 架構設計？",
            mention_roles=[888],
            guild=guild,
        )
        self.assertTrue(should_respond(from_payload, bot_user_id=bot_id, allowed_channel_ids=allowed))

        unrelated = _FakeMessage(
            channel_id="chan-test",
            content="<@&777> 你好",
            role_mentions=[other_bot_role, plain_role],
        )
        self.assertFalse(should_respond(unrelated, bot_user_id=bot_id, allowed_channel_ids=allowed))

        collided = _FakeMessage(
            channel_id="chan-test",
            content="<@&999> 你好",
            role_mentions=[role_id_collides_with_user],
        )
        self.assertFalse(should_respond(collided, bot_user_id=bot_id, allowed_channel_ids=allowed))

        # A role-mention token alone is not a call unless the role belongs to this bot.
        bare_role_text = _FakeMessage(channel_id="chan-test", content="<@&888> 現況點呀？")
        self.assertFalse(should_respond(bare_role_text, bot_user_id=bot_id, allowed_channel_ids=allowed))

        plain = _FakeMessage(channel_id="chan-test", content="大家點睇今日進度？")
        self.assertFalse(should_respond(plain, bot_user_id=bot_id, allowed_channel_ids=allowed))

        wrong_chan = _FakeMessage(
            channel_id="chan-public",
            content="<@&888> 現況點呀？",
            role_mentions=[bot_role],
        )
        self.assertFalse(should_respond(wrong_chan, bot_user_id=bot_id, allowed_channel_ids=allowed))

        from_bot = _FakeMessage(
            channel_id="chan-test",
            author_id=bot_id,
            is_bot=True,
            content="<@&888> 現況點呀？",
            role_mentions=[bot_role],
        )
        self.assertFalse(should_respond(from_bot, bot_user_id=bot_id, allowed_channel_ids=allowed))

    def test_managed_role_mention_is_stripped_before_the_agent(self) -> None:
        async def _run() -> None:
            cfg = BotConfig(allowed_channel_ids=frozenset({"chan-test"}))
            agent = _FakeAgent()
            bot_role = SimpleNamespace(id=888, tags=SimpleNamespace(bot_id=999))
            other_role = SimpleNamespace(id=777, tags=SimpleNamespace(bot_id=111))
            msg = _FakeMessage(
                channel_id="chan-test",
                content="<@999> <@&888> <@&777> 目標設計係點？",
                mentions=[SimpleNamespace(id="999")],
                role_mentions=[bot_role, other_role],
            )
            handled = await handle_message(
                msg,
                bot_user_id="999",
                config=cfg,
                agent=agent,
                qa_logger=GcsQaLogger(bucket=""),
            )
            self.assertTrue(handled)
            self.assertEqual(agent.calls, [("<@&777> 目標設計係點？", "")])

            role_only = _FakeMessage(
                channel_id="chan-test",
                content="<@&888> 而家嘅規則係點？",
                role_mentions=[bot_role],
            )
            handled_role = await handle_message(
                role_only,
                bot_user_id="999",
                config=cfg,
                agent=agent,
                qa_logger=GcsQaLogger(bucket=""),
            )
            self.assertTrue(handled_role)
            self.assertEqual(agent.calls[1], ("而家嘅規則係點？", ""))

            ignored = _FakeMessage(
                channel_id="chan-public",
                content="<@&888> 唔好答",
                role_mentions=[bot_role],
            )
            handled_ignored = await handle_message(
                ignored,
                bot_user_id="999",
                config=cfg,
                agent=agent,
                qa_logger=GcsQaLogger(bucket=""),
            )
            self.assertFalse(handled_ignored)
            self.assertEqual(len(agent.calls), 2)
            self.assertEqual(ignored.replies, [])

        asyncio.run(_run())

    def test_reply_succeeds_even_when_gcs_upload_fails(self) -> None:
        async def _run() -> None:
            cfg = BotConfig(allowed_channel_ids=frozenset({"chan-test"}))
            agent = _FakeAgent()

            def failing_uploader(_b: str, _o: str, _p: bytes) -> None:
                raise RuntimeError("GCS offline")

            qa_logger = GcsQaLogger(
                bucket="fyp-a05-jiance-qa-logs",
                uploader=failing_uploader,
            )
            ref = SimpleNamespace(resolved=SimpleNamespace(author=SimpleNamespace(id="999"), content="前文"))
            msg = _FakeMessage(
                msg_id="777",
                author_id="u88",
                channel_id="chan-test",
                content="再講詳細啲",
                reference=ref,
            )
            tasks: set[asyncio.Task] = set()
            handled = await handle_message(
                msg,
                bot_user_id="999",
                config=cfg,
                agent=agent,
                qa_logger=qa_logger,
                background_tasks=tasks,
            )
            self.assertTrue(handled)
            self.assertEqual(len(msg.replies), 1)
            self.assertIn("香港廣東話回答", msg.replies[0])
            if tasks:
                await asyncio.gather(*tasks)

        with self.assertLogs("bot.qa_logger", level="WARNING"):
            asyncio.run(_run())

    def test_typing_context_manager_used_when_supported(self) -> None:
        events: list[str] = []

        class _TypingCtx:
            async def __aenter__(self) -> None:
                events.append("enter_typing")

            async def __aexit__(self, *_args: object) -> None:
                events.append("exit_typing")

        class _TypingChannel(_FakeChannel):
            def typing(self) -> _TypingCtx:
                return _TypingCtx()

        class _TracingAgent:
            def answer(self, _question: str, *, reply_context: str = "") -> AgentResult:
                events.append("agent_answer")
                return AgentResult(
                    answer="測試回覆。",
                    docs_read=[],
                    model_rung="primary_global",
                    latency_ms=10,
                )

        async def _run() -> None:
            cfg = BotConfig(allowed_channel_ids=frozenset({"chan-test"}))
            msg = _FakeMessage(
                msg_id="888",
                author_id="u88",
                channel_id="chan-test",
                content="<@999> 測試 typing",
                mentions=[SimpleNamespace(id="999")],
            )
            msg.channel = _TypingChannel("chan-test")
            qa_logger = GcsQaLogger(bucket="")
            handled = await handle_message(
                msg,
                bot_user_id="999",
                config=cfg,
                agent=_TracingAgent(),  # type: ignore[arg-type]
                qa_logger=qa_logger,
            )
            self.assertTrue(handled)
            self.assertEqual(msg.replies, ["測試回覆。"])

        asyncio.run(_run())
        self.assertEqual(events, ["enter_typing", "agent_answer", "exit_typing"])


if __name__ == "__main__":
    unittest.main()
