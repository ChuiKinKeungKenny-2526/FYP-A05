"""Suggestion version fingerprint: same text → same hash; one character change → new hash.

Humans see a short version (v1 / v2 / v3). The full hash is for verification only.
"""

from __future__ import annotations

import hashlib
import re


def canonicalize(text: str) -> str:
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(lines).strip() + "\n"


def fingerprint(text: str) -> str:
    body = canonicalize(text).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


# Accept v3, and explicit suffixes such as v3-test. Do not silently drop the suffix.
_SHORT_RE = re.compile(r"^v(\d+)(?:[-.][A-Za-z0-9]+)*$", re.I)
_SHORT_SEARCH = re.compile(r"\bv(\d+)(?:[-.][A-Za-z0-9]+)*\b", re.I)


def parse_short_version(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    if _SHORT_RE.match(text):
        return text.lower()
    match = _SHORT_SEARCH.search(text)
    return match.group(0).lower() if match else ""


def next_short_version(current: str) -> str:
    parsed = parse_short_version(current)
    if not parsed:
        return "v1"
    stem = re.match(r"^v(\d+)(.*)$", parsed, re.I)
    return f"v{int(stem.group(1)) + 1}{stem.group(2)}"
