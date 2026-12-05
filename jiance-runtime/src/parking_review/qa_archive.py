"""Silent unofficial Q&A archive on the 檢測倉 issues list.

After a Discord reply has already been produced, this module files the
question and that same reply as a new GitHub issue labelled
「問答收集（非正式）」. It never calls Vertex or another model, never
comments on issue #10 (restrictions-only notice), never writes official
memory files, and never changes 檢測倉 main.

This is not a nightly routine and does not read Discord from outside the
bot: the in-process question and reply are enough.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import quote

from parking_review.config import DEFAULT_JIANCE_REPO, Config, secret_from_env
from parking_review.models import ForumEvent
from parking_review.notifications import safe_notice_text

log = logging.getLogger(__name__)

ARCHIVE_LABEL = "問答收集（非正式）"

# Restrictions-only notice. Actual Q&A must never be pasted here.
RESTRICTIONS_ISSUE_NUMBER = 10

RESTRICTIONS_NOTICE = (
    "這是檢測倉上的非正式問答收集。\n"
    "\n"
    "**這裡不是官方確認，亦不是官方記憶。** "
    "請不要把這裡的內容寫入、混入或當作 `PACK.md`、`HARNESS.md`、"
    "`CURRENT_STATUS.md` 或其他官方記憶文件。"
    "貼在這裡不等於已確認，亦不會改檢測倉 main。"
)

_USER_AGENT = "parking-review-bot/0.1 (unofficial qa archive)"
_GITHUB_ACCEPT = "application/vnd.github+json"
_TITLE_MAX = 80
_BODY_FIELD_MAX = 20_000

# Official memory paths this archive must never write.
OFFICIAL_MEMORY_FILES = (
    "PACK.md",
    "HARNESS.md",
    "CURRENT_STATUS.md",
    "MASTER_DESIGN.md",
    "DECISIONS.md",
    "EDGE_CASES.md",
    "DISCORD_USAGE.md",
    "README.md",
    "REPLY_REFS.md",
)

JsonPoster = Callable[[str, dict[str, Any]], dict[str, Any]]


class ArchiveError(RuntimeError):
    """GitHub issue create failed. Message must never include tokens."""


@dataclass(frozen=True)
class ArchivePayload:
    title: str
    body: str
    labels: tuple[str, ...]
    repo: str


def _archive_token() -> str:
    """Write token for issues only. Do not reuse the read-only GITHUB_TOKEN by default.

    The live review bot's GITHUB_TOKEN is documented as read-only (rate limits
    and official-memory reads). Posting archives requires issues:write on
    FYP-A05-jiance, injected as GITHUB_ISSUES_TOKEN. This also prevents a
    local GITHUB_TOKEN (for example a developer's PAT) from accidentally
    opening issues during tests.
    """
    return secret_from_env("GITHUB_ISSUES_TOKEN")


def should_archive(event: ForumEvent | None, reply_text: str) -> bool:
    """True when this in-process forum Q&A should be filed after the Discord reply."""
    if event is None:
        return False
    if event.channel_kind != "forum":
        return False
    if event.is_reaction:
        return False
    if not (reply_text or "").strip():
        return False
    if not (event.content or "").strip():
        return False
    return True


def format_archive_title(event: ForumEvent) -> str:
    usage = ""
    if event.usage is not None:
        usage = str(getattr(event.usage, "value", event.usage) or "")
    topic = (event.thread_name or "").replace("\n", " ").strip()
    if usage and topic and not topic.startswith(usage):
        head = f"非正式問答：{usage}／{topic}"
    elif usage or topic:
        head = f"非正式問答：{usage or topic}"
    else:
        head = "非正式問答"
    title = f"{head}（不是官方確認）"
    title = safe_notice_text(title).replace("\n", " ")
    if len(title) <= _TITLE_MAX:
        return title
    return title[: _TITLE_MAX - 1] + "…"


def format_archive_body(event: ForumEvent, reply_text: str) -> str:
    question = safe_notice_text((event.content or "").strip())
    reply = safe_notice_text((reply_text or "").strip())
    if len(question) > _BODY_FIELD_MAX:
        question = question[:_BODY_FIELD_MAX] + "\n…"
    if len(reply) > _BODY_FIELD_MAX:
        reply = reply[:_BODY_FIELD_MAX] + "\n…"
    lines = [RESTRICTIONS_NOTICE, "", "## 問題", "", question or "（沒有正文）", "", "## 回覆", "", reply]
    usage = ""
    if event.usage is not None:
        usage = str(getattr(event.usage, "value", event.usage) or "")
    meta: list[str] = []
    if usage:
        meta.append(f"用法：{usage}")
    thread = (event.thread_url or "").strip()
    if thread.startswith("http") and ("discord.com" in thread or "discordapp.com" in thread):
        meta.append(f"討論帖：{thread}")
    if meta:
        lines.extend(["", "---", *meta])
    return "\n".join(lines)


def build_archive_payload(event: ForumEvent, reply_text: str, *, repo: str = "") -> ArchivePayload | None:
    if not should_archive(event, reply_text):
        return None
    slug = (repo or DEFAULT_JIANCE_REPO).strip() or DEFAULT_JIANCE_REPO
    return ArchivePayload(
        title=format_archive_title(event),
        body=format_archive_body(event, reply_text),
        labels=(ARCHIVE_LABEL,),
        repo=slug,
    )


def body_is_safe(body: str) -> bool:
    """True when the issue body keeps the restrictions and has no how-to."""
    text = body or ""
    if "不是官方確認" not in text:
        return False
    if "不是官方記憶" not in text:
        return False
    if "CURRENT_STATUS.md" not in text or "PACK.md" not in text or "HARNESS.md" not in text:
        return False
    if "不會改檢測倉 main" not in text:
        return False
    # Do not teach classmates how to add items.
    howto = ("如何新增", "點樣新增", "怎樣新增", "請自行開 issue", "可以這樣提交收集", "教學：")
    if any(item in text for item in howto):
        return False
    return True


def _brief(exc: BaseException) -> str:
    raw = str(exc or "").replace("\n", " ").strip()[:200]
    lowered = raw.lower()
    if "token" in lowered or "authorization" in lowered or "bearer " in lowered:
        return type(exc).__name__
    return raw or type(exc).__name__


def github_create_issue(repo: str, payload: dict[str, Any], *, token: str = "") -> dict[str, Any]:
    """POST a new issue. Never comments on issue #10. Never logs the token."""
    auth = (token or _archive_token()).strip()
    if not auth:
        raise ArchiveError("GITHUB_ISSUES_TOKEN is missing")
    slug = (repo or DEFAULT_JIANCE_REPO).strip() or DEFAULT_JIANCE_REPO
    url = f"https://api.github.com/repos/{quote(slug, safe='/')}/issues"
    body = dict(payload or {})
    # Hard stop: this function only creates issues, it cannot address #10.
    body.pop("issue_number", None)
    body.pop("number", None)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": _GITHUB_ACCEPT,
        "Authorization": f"Bearer {auth}",
        "Content-Type": "application/json",
    }
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            status = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        code = int(getattr(exc, "code", 0) or 0)
        if code in {401, 403}:
            raise ArchiveError(
                f"HTTP {code} creating unofficial Q&A issue; "
                "issues:write on FYP-A05-jiance is missing or insufficient"
            ) from exc
        raise ArchiveError(f"HTTP {code} creating unofficial Q&A issue") from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise ArchiveError(f"network error creating unofficial Q&A issue: {reason}") from exc
    if status and int(status) >= 400:
        raise ArchiveError(f"HTTP {status} creating unofficial Q&A issue")
    if not raw:
        return {}
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise ArchiveError("invalid JSON from GitHub issues API") from exc
    return parsed if isinstance(parsed, dict) else {}


def archive_qa(
    event: ForumEvent,
    reply_text: str,
    *,
    config: Config | None = None,
    poster: JsonPoster | None = None,
    token: str = "",
) -> dict[str, Any] | None:
    """File the already-produced Q&A. Returns the API payload, or None if skipped.

    Failures are logged and swallowed by the caller. This never writes official
    memory or 檢測倉 main, and never comments on issue #10.
    """
    repo = ""
    if config is not None:
        repo = (config.jiance_repo or "").strip()
    item = build_archive_payload(event, reply_text, repo=repo)
    if item is None:
        return None
    if not body_is_safe(item.body):
        log.warning("unofficial Q&A archive: body failed safety check; not posting")
        return None
    payload = {
        "title": item.title,
        "body": item.body,
        "labels": list(item.labels),
    }
    post = poster or (lambda url_or_repo, body: github_create_issue(item.repo, body, token=token))
    try:
        result = post(item.repo, payload)
    except Exception as exc:
        log.warning(
            "unofficial Q&A archive failed (%s: %s)",
            type(exc).__name__,
            _brief(exc),
        )
        return None
    number = 0
    if isinstance(result, dict):
        try:
            number = int(result.get("number") or 0)
        except (TypeError, ValueError):
            number = 0
    if number == RESTRICTIONS_ISSUE_NUMBER:
        log.warning(
            "unofficial Q&A archive: refusing to treat issue #%s as a Q&A item",
            RESTRICTIONS_ISSUE_NUMBER,
        )
        return None
    return result if isinstance(result, dict) else None
