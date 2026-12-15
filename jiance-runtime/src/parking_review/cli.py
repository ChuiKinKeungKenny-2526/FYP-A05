"""Command-line entry for local smoke and a single review."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from parking_review.config import Config
from parking_review.git_memory import load_official_memory
from parking_review.models import ForumEvent
from parking_review.reviewer import handle_event
from parking_review.usages import Usage, parse_usage


def _default_fixture() -> Path:
    from parking_review.smoke import fixture_root

    return fixture_root()


def build_local_config(fixture: Path | None = None) -> Config:
    root = fixture or _default_fixture()
    return Config(
        memory_source="local",
        memory_local_root=root,
        llm_provider="stub",
        jiance_memory_prefix="",
    )


def cmd_review(args: argparse.Namespace) -> int:
    usage = parse_usage(args.usage) if args.usage else None
    if args.usage and usage is None:
        print(f"unknown usage: {args.usage}", file=sys.stderr)
        return 2
    cfg = build_local_config(Path(args.fixture) if args.fixture else None)
    if args.live_git:
        cfg = Config.from_env()
        # from_env may still be github
    memory = load_official_memory(cfg)
    event = ForumEvent(
        usage=usage,
        content=args.text or "",
        author=args.author,
        channel_kind=args.channel,
        is_reaction=args.reaction,
        pr_url=args.pr or "",
        changed_paths=[p for p in (args.paths or "").split(",") if p],
        diff_text=args.diff or "",
        ci_url=args.ci or "",
        ci_conclusion=args.ci_conclusion or "",
        thread_url=args.thread or "",
    )
    reply = handle_event(event, config=cfg, memory=memory)
    print(reply.text)
    if args.json:
        print(
            json.dumps(
                {
                    "enter_pending": reply.enter_pending,
                    "confirm_attempt_rejected": reply.confirm_attempt_rejected,
                    "inspect_notice": reply.inspect_notice,
                    "pending_notice": reply.pending_notice,
                    "pack_version": reply.citation.pack_version,
                    "commit": reply.citation.commit_sha,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0


def cmd_smoke(args: argparse.Namespace) -> int:
    from parking_review.smoke import run_smoke

    fixture = Path(args.fixture) if args.fixture else _default_fixture()
    return run_smoke(fixture)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="parking_review")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_review = sub.add_parser("review", help="run one first-line turn against official files")
    p_review.add_argument("--usage", default=Usage.QUERY.value)
    p_review.add_argument("--text", required=True)
    p_review.add_argument("--author", default="classmate")
    p_review.add_argument("--channel", default="forum")
    p_review.add_argument("--reaction", action="store_true")
    p_review.add_argument("--pr", default="")
    p_review.add_argument("--paths", default="")
    p_review.add_argument("--diff", default="")
    p_review.add_argument("--ci", default="")
    p_review.add_argument("--ci-conclusion", default="")
    p_review.add_argument("--thread", default="")
    p_review.add_argument("--fixture", default="")
    p_review.add_argument("--live-git", action="store_true", help="read GitHub main instead of the fixture")
    p_review.add_argument("--json", action="store_true")
    p_review.set_defaults(func=cmd_review)

    p_smoke = sub.add_parser("smoke", help="run the local five-usage smoke outline")
    p_smoke.add_argument("--fixture", default="")
    p_smoke.set_defaults(func=cmd_smoke)

    p_bot = sub.add_parser("bot", help="start Discord gateway (blocked without a real token)")
    p_bot.set_defaults(func=lambda _a: _run_bot())

    args = parser.parse_args(argv)
    return args.func(args)


def _run_bot() -> int:
    from parking_review.discord_adapter import run_bot

    run_bot()
    return 0
