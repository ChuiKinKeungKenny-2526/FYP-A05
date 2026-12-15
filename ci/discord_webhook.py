#!/usr/bin/env python3
"""Non-blocking one-way Discord webhook helper for Line A GitHub Actions.

Never prints or logs webhook URLs, tokens, or secrets. Any network or HTTP
failure logs at most an error code or exception type and returns False so CI
checks and merge gates are never broken by notification delivery.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

DISCORD_CONTENT_LIMIT = 2000
SAFE_CONTENT_LIMIT = 1950
ALLOWED_WEBHOOK_HOSTS = frozenset(
    {
        "discord.com",
        "discordapp.com",
        "canary.discord.com",
        "ptb.discord.com",
    }
)
USER_AGENT = "fyp-a05-ci-webhook"

WebhookTransport = Callable[[str, bytes, int], int]


def parse_github_discord_map(raw: str | None) -> dict[str, str]:
    """Parse JSON mapping ``{"github_login": "discord_user_id"}`` safely."""
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    mapping: dict[str, str] = {}
    for key, value in parsed.items():
        if not isinstance(key, str):
            continue
        login = key.strip().lstrip("@").lower()
        if not login:
            continue
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            discord_id = str(value)
        elif isinstance(value, str):
            discord_id = value.strip()
        else:
            continue
        if discord_id.isdigit() and 15 <= len(discord_id) <= 22:
            mapping[login] = discord_id
    return mapping


def format_discord_mention(
    github_login: str,
    mapping: dict[str, str],
    *,
    fallback_label: str = "",
) -> str:
    """Resolve GitHub login to ``<@discord_id>`` or fall back cleanly."""
    clean = (github_login or "").strip().lstrip("@")
    if clean:
        discord_id = mapping.get(clean.lower(), "")
        if discord_id:
            return f"<@{discord_id}>"
        return clean
    return fallback_label or "未知隊員"


def is_valid_webhook_url(url: str) -> bool:
    """Validate Discord webhook HTTPS endpoint without exposing the URL."""
    if not isinstance(url, str) or not url:
        return False
    cleaned = url.strip()
    if any(ch.isspace() for ch in cleaned):
        return False
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_WEBHOOK_HOSTS:
        return False
    if parsed.username or parsed.password:
        return False
    parts = [part for part in (parsed.path or "").split("/") if part]
    # /api/webhooks/<id>/<token> (optional /github or thread query)
    if len(parts) < 4 or parts[0] != "api" or parts[1] != "webhooks":
        return False
    if not parts[2].isdigit() or not parts[3]:
        return False
    return True


def _clamp_content(content: str) -> str:
    text = (content or "").strip()
    if len(text) <= SAFE_CONTENT_LIMIT:
        return text
    return text[: SAFE_CONTENT_LIMIT - 2] + "\n…"


def _default_transport(url: str, payload: bytes, timeout: int) -> int:
    request = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return int(getattr(response, "status", 204))


def send_discord_webhook(
    webhook_url: str,
    content: str,
    *,
    timeout: int = 10,
    transport: WebhookTransport | None = None,
) -> bool:
    """Send a one-way Discord webhook message. Never raises or leaks URLs."""
    cleaned_url = (webhook_url or "").strip()
    if not cleaned_url:
        return False
    if not is_valid_webhook_url(cleaned_url):
        sys.stderr.write("discord-webhook: invalid webhook URL format; skipped\n")
        sys.stderr.flush()
        return False
    text = _clamp_content(content)
    if not text:
        return False
    body: dict[str, Any] = {
        "content": text,
        "allowed_mentions": {"parse": ["users"]},
    }
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    sender = transport or _default_transport
    try:
        status = sender(cleaned_url, payload, timeout)
    except urllib.error.HTTPError as exc:
        code = exc.code if isinstance(exc.code, int) and not isinstance(exc.code, bool) else 0
        try:
            exc.close()
        except Exception:
            pass
        sys.stderr.write(f"discord-webhook: HTTP {code}; ignored\n")
        sys.stderr.flush()
        return False
    except Exception as exc:
        sys.stderr.write(f"discord-webhook: {type(exc).__name__}; ignored\n")
        sys.stderr.flush()
        return False
    if 200 <= status < 300:
        return True
    sys.stderr.write(f"discord-webhook: HTTP {status}; ignored\n")
    sys.stderr.flush()
    return False
