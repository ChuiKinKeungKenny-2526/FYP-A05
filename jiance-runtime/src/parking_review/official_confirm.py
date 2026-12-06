"""Notify the classmate after official confirmation of an official-memory PR.

Official memory PRs are product-repo pull requests that only change files
under `jiance檢測倉/` and are merged into main. A product feature PR is not
official-memory confirmation. Confirmation still requires check_memory_schema.py
and the designated confirmer saying「合 PR #N」to the evaluation assistant.
Discord「確認」or classmate「是」is not official confirmation.

A notice only tells the classmate they may now merge the product pull
request and apply via the official apply.yml workflow. It must never say
the official cloud was already updated, and it must never merge or apply.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from urllib.parse import quote

from parking_review.config import (
    DEFAULT_JIANCE_MEMORY_PREFIX,
    DEFAULT_JIANCE_REPO,
    DEFAULT_PRODUCT_REPO,
    memory_prefix,
)
from parking_review.github_events import (
    GitHubPollError,
    JsonFetch,
    _brief,
    github_api_get_json,
)
from parking_review.notifications import mention_user, safe_notice_text
from parking_review.reply_refs import is_official_public_url, short_github_index

import logging

log = logging.getLogger(__name__)

PRODUCT_APPLY_WORKFLOW_URL = (
    f"https://github.com/{DEFAULT_PRODUCT_REPO}/actions/workflows/apply.yml"
)

POST_CONFIRM_MARKER = "確認後通知："

# How far back a first poll may look. Older merged PRs are ignored.
DEFAULT_LOOKBACK_DAYS = 14
_MAX_PR_PAGES = 3
@dataclass(frozen=True)
class JianceMergedPullRequest:
    number: int
    title: str
    html_url: str
    body: str
    merged: bool
    merged_at: str
    user_login: str
    base_ref: str = "main"

    @property
    def short_index(self) -> str:
        return short_github_index(self.html_url) or f"產品 PR #{self.number}"


@dataclass(frozen=True)
class PendingDiscussion:
    """A forum thread that may be waiting on official confirmation. Not official memory."""

    thread_id: str = ""
    thread_url: str = ""
    title: str = ""
    body: str = ""
    recent_text: str = ""
    author_id: str = ""
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class PostConfirmPlan:
    jiance_pr: JianceMergedPullRequest
    discussion: PendingDiscussion
    product_pr_url: str = ""
    forum_text: str = ""
    inspect_notice: str = ""


def jiance_pr_from_api(payload: dict[str, Any], *, default_repo: str = "") -> JianceMergedPullRequest:
    raw = payload or {}
    user = raw.get("user") if isinstance(raw.get("user"), dict) else {}
    base = raw.get("base") if isinstance(raw.get("base"), dict) else {}
    repo_obj = base.get("repo") if isinstance(base.get("repo"), dict) else {}
    repo = ""
    if isinstance(repo_obj, dict):
        repo = str(repo_obj.get("full_name") or "")
    if not repo:
        repo = default_repo or DEFAULT_JIANCE_REPO
    number = int(raw.get("number") or 0)
    html = str(raw.get("html_url") or "").strip()
    if not html and number and repo:
        html = f"https://github.com/{repo}/pull/{number}"
    merged_at = str(raw.get("merged_at") or "").strip()
    merged = bool(raw.get("merged")) or bool(merged_at)
    return JianceMergedPullRequest(
        number=number,
        title=str(raw.get("title") or "").strip(),
        html_url=html,
        body=str(raw.get("body") or ""),
        merged=merged,
        merged_at=merged_at,
        user_login=str(user.get("login") or "").strip(),
        base_ref=str(base.get("ref") or "").strip() or "main",
    )


def _parse_merged_at(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def is_recent_merge(pr: JianceMergedPullRequest, *, now: datetime | None = None, days: int = DEFAULT_LOOKBACK_DAYS) -> bool:
    if pr is None or not pr.merged or pr.number <= 0:
        return False
    merged = _parse_merged_at(pr.merged_at)
    if merged is None:
        return False
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return merged >= current - timedelta(days=max(1, int(days)))


def _memory_paths_only(paths: list[str], prefix: str) -> bool:
    """True only when every changed file lives under the official-memory folder."""
    folder = memory_prefix(prefix)
    if not paths:
        return False
    if not folder:
        return True
    root = folder + "/"
    return all(path == folder or path.startswith(root) for path in paths)


def _pull_request_files(slug: str, number: int, fetch: JsonFetch) -> list[str]:
    encoded = quote(slug, safe="/")
    paths: list[str] = []
    for page in range(1, 11):
        url = (
            f"https://api.github.com/repos/{encoded}/pulls/{number}/files"
            f"?per_page=100&page={page}"
        )
        data = fetch(url)
        if not data:
            break
        if not isinstance(data, list):
            raise GitHubPollError("unexpected GitHub pull files payload")
        for item in data:
            if not isinstance(item, dict):
                continue
            name = str(item.get("filename") or "").strip()
            if name:
                paths.append(name)
        if len(data) < 100:
            break
    return paths


def list_recently_merged_jiance_prs(
    repo: str = DEFAULT_JIANCE_REPO,
    *,
    base: str = "main",
    fetch: JsonFetch | None = None,
    now: datetime | None = None,
    days: int = DEFAULT_LOOKBACK_DAYS,
    memory_prefix: str = DEFAULT_JIANCE_MEMORY_PREFIX,
) -> list[JianceMergedPullRequest]:
    """Recently merged product PRs that only change the official-memory folder."""
    getter = fetch or github_api_get_json
    slug = (repo or DEFAULT_JIANCE_REPO).strip() or DEFAULT_JIANCE_REPO
    base_ref = (base or "main").strip() or "main"
    folder = memory_prefix if memory_prefix is not None else DEFAULT_JIANCE_MEMORY_PREFIX
    encoded = quote(slug, safe="/")
    out: list[JianceMergedPullRequest] = []
    for page in range(1, _MAX_PR_PAGES + 1):
        url = (
            f"https://api.github.com/repos/{encoded}/pulls"
            f"?state=closed&base={quote(base_ref)}&sort=updated&direction=desc"
            f"&per_page=100&page={page}"
        )
        data = getter(url)
        if not data:
            break
        if not isinstance(data, list):
            raise GitHubPollError("unexpected GitHub pulls payload")
        oldest_still_recent = False
        for item in data:
            if not isinstance(item, dict):
                continue
            pr = jiance_pr_from_api(item, default_repo=slug)
            if pr.base_ref and pr.base_ref != base_ref:
                continue
            if not pr.merged:
                continue
            if not is_recent_merge(pr, now=now, days=days):
                continue
            oldest_still_recent = True
            try:
                paths = _pull_request_files(slug, pr.number, getter)
            except Exception as exc:
                log.warning(
                    "official memory PR file list skipped #%s (%s)",
                    pr.number,
                    type(exc).__name__,
                )
                continue
            if not _memory_paths_only(paths, folder):
                continue
            out.append(pr)
        if len(data) < 100:
            break
        if not oldest_still_recent:
            break
    # Oldest first so notices go out in merge order.
    out.sort(key=lambda item: (_parse_merged_at(item.merged_at) or datetime.min.replace(tzinfo=timezone.utc), item.number))
    return out


def list_recently_merged_jiance_prs_safe(
    repo: str = DEFAULT_JIANCE_REPO,
    **kwargs: Any,
) -> list[JianceMergedPullRequest]:
    try:
        return list_recently_merged_jiance_prs(repo, **kwargs)
    except Exception as exc:
        log.warning(
            "檢測倉 merged PR list failed (%s: %s)",
            type(exc).__name__,
            _brief(exc),
        )
        return []


_DISCORD_URL_RE = re.compile(
    r"https?://(?:www\.)?(?:discord(?:app)?\.com/channels/\d+/\d+(?:/\d+)?|discord\.gg/\S+)",
    re.I,
)
_PRODUCT_PR_RE = re.compile(
    rf"https?://(?:www\.)?github\.com/{re.escape(DEFAULT_PRODUCT_REPO)}/pull/(\d+)\b",
    re.I,
)
_FINGERPRINT_RE = re.compile(r"\b([0-9a-f]{12,64})\b", re.I)
_VERSION_RE = re.compile(r"(?:建議版本|短版本號|版本)\s*[：:]\s*(v[0-9][^\s，。,]*)", re.I)


def extract_discord_urls(text: str) -> list[str]:
    return list(dict.fromkeys(m.group(0).rstrip(").,，。") for m in _DISCORD_URL_RE.finditer(text or "")))


def extract_product_pr_urls(text: str) -> list[str]:
    found: list[str] = []
    for m in _PRODUCT_PR_RE.finditer(text or ""):
        url = f"https://github.com/{DEFAULT_PRODUCT_REPO}/pull/{m.group(1)}"
        if url not in found:
            found.append(url)
    return found


def extract_fingerprints(text: str) -> list[str]:
    return list(dict.fromkeys(m.group(1).lower() for m in _FINGERPRINT_RE.finditer(text or "")))


def extract_short_versions(text: str) -> list[str]:
    return list(dict.fromkeys(m.group(1) for m in _VERSION_RE.finditer(text or "")))


def _blob(discussion: PendingDiscussion) -> str:
    return "\n".join(
        part
        for part in (
            discussion.title,
            discussion.body,
            discussion.recent_text,
            discussion.thread_url,
        )
        if part
    )


def discussion_looks_pending(discussion: PendingDiscussion) -> bool:
    blob = _blob(discussion)
    return any(
        marker in blob
        for marker in (
            "已準備待確認草稿",
            "待確認通知：",
            "已收到你再答嘅「是」，已通知指定確認人",
            "要等指定確認人確認呢次高風險更新",
        )
    )


def already_notified_for_pr(discussion: PendingDiscussion, pr: JianceMergedPullRequest) -> bool:
    blob = _blob(discussion)
    if not blob or pr.number <= 0:
        return False
    key = f"{POST_CONFIRM_MARKER}{pr.short_index}"
    if key in blob:
        return True
    if POST_CONFIRM_MARKER in blob and (pr.html_url and pr.html_url in blob):
        return True
    return False


def _thread_url_matches(discussion: PendingDiscussion, urls: list[str]) -> bool:
    thread = (discussion.thread_url or "").strip().rstrip("/")
    if not thread:
        return False
    for url in urls:
        candidate = (url or "").strip().rstrip("/")
        if not candidate:
            continue
        if candidate == thread or candidate.startswith(thread + "/") or thread.startswith(candidate + "/"):
            return True
        # Compare channel id (second numeric path after /channels/guild/thread)
        mid = re.search(r"/channels/\d+/(\d+)", thread)
        cid = re.search(r"/channels/\d+/(\d+)", candidate)
        if mid and cid and mid.group(1) == cid.group(1):
            return True
    return False


def _fingerprint_overlap(pr_text: str, discussion_text: str) -> bool:
    left = extract_fingerprints(pr_text)
    right = extract_fingerprints(discussion_text)
    for item in left:
        for other in right:
            if item.startswith(other[:12]) or other.startswith(item[:12]):
                return True
    return False


def match_discussion_to_pr(
    pr: JianceMergedPullRequest,
    discussion: PendingDiscussion,
) -> tuple[bool, str]:
    """Return (matched, product_pr_url). Requires a strong identifier overlap."""
    pr_text = f"{pr.title}\n{pr.body}\n{pr.html_url}"
    disc = _blob(discussion)
    product_from_pr = extract_product_pr_urls(pr_text)
    product_from_disc = extract_product_pr_urls(disc)
    product_url = ""
    for url in product_from_pr:
        if url in product_from_disc or url in disc:
            product_url = url
            break
    if not product_url and len(product_from_pr) == 1 and product_from_pr[0] in disc:
        product_url = product_from_pr[0]
    if not product_url and len(product_from_disc) == 1 and product_from_disc[0] in pr_text:
        product_url = product_from_disc[0]

    strong = False
    if _thread_url_matches(discussion, extract_discord_urls(pr_text)):
        strong = True
    if _fingerprint_overlap(pr_text, disc):
        strong = True
    if product_url:
        strong = True
    if not strong:
        return False, ""
    if not discussion_looks_pending(discussion) and "請審查" not in " ".join(discussion.tags):
        # A strong id is not enough if the thread never entered the confirm path
        # and is not a review post.
        return False, product_url
    return True, product_url


def format_post_confirm_forum_text(
    *,
    jiance_pr: JianceMergedPullRequest,
    product_pr_url: str = "",
    author_id: str = "",
) -> str:
    lines = [
        f"{POST_CONFIRM_MARKER}{jiance_pr.short_index} 已合併。",
        "指定確認人已確認呢次。你而家可以合併產品 pull request，再打開 "
        f"{PRODUCT_APPLY_WORKFLOW_URL} 做 apply；揀分支 main，confirm 必須正好輸入 APPLY，再等批准。",
        "呢個唔等於正式雲端已經更新，機械人亦唔會自動合併或自動套用。",
    ]
    if product_pr_url and is_official_public_url(product_pr_url):
        short = short_github_index(product_pr_url)
        if short:
            lines.append(f"產品 pull request：{short}。")
        else:
            lines.append(f"產品 pull request：{product_pr_url}")
    mention = mention_user(author_id)
    text = "\n".join(lines)
    if mention:
        return f"{mention} {text}"
    return text


def format_post_confirm_inspect_notice(
    *,
    jiance_pr: JianceMergedPullRequest,
    product_pr_url: str = "",
    author_id: str = "",
    thread_url: str = "",
) -> str:
    title = f"{POST_CONFIRM_MARKER}{jiance_pr.short_index} 已合併，可以合併產品 pull request 同 apply"
    bits = [f"檢查通知：{safe_notice_text(title)}"]
    bits.append(
        "你而家可以合併產品 pull request，再打開 "
        f"{PRODUCT_APPLY_WORKFLOW_URL} 做 apply；揀分支 main，confirm 必須正好輸入 APPLY，再等批准。"
    )
    bits.append("呢個唔等於正式雲端已經更新，機械人亦唔會自動合併或自動套用。")
    if product_pr_url and is_official_public_url(product_pr_url):
        short = short_github_index(product_pr_url)
        bits.append(short or product_pr_url)
    jump = (thread_url or "").strip()
    if jump.startswith("http") and ("discord.com" in jump or "discordapp.com" in jump):
        bits.append(f"討論帖：{jump}")
    bits.append("要傾就去論壇開帖或喺原審查帖跟住傾，唔好喺本頻道開長討論。")
    text = "\n".join(bits)
    mention = mention_user(author_id)
    if mention:
        return f"{mention} {text}"
    return text


def plan_post_confirm_notices(
    prs: Iterable[JianceMergedPullRequest],
    discussions: Iterable[PendingDiscussion],
    *,
    now: datetime | None = None,
    days: int = DEFAULT_LOOKBACK_DAYS,
) -> list[PostConfirmPlan]:
    """Pure planner: one notice plan per matching (merged PR, discussion) pair."""
    planned: list[PostConfirmPlan] = []
    seen: set[tuple[int, str]] = set()
    discussions = list(discussions or [])
    for pr in prs or []:
        if not is_recent_merge(pr, now=now, days=days):
            continue
        for discussion in discussions:
            if already_notified_for_pr(discussion, pr):
                continue
            ok, product_url = match_discussion_to_pr(pr, discussion)
            if not ok:
                continue
            key = (pr.number, discussion.thread_id or discussion.thread_url)
            if key in seen:
                continue
            seen.add(key)
            planned.append(
                PostConfirmPlan(
                    jiance_pr=pr,
                    discussion=discussion,
                    product_pr_url=product_url,
                    forum_text=format_post_confirm_forum_text(
                        jiance_pr=pr,
                        product_pr_url=product_url,
                        author_id=discussion.author_id,
                    ),
                    inspect_notice=format_post_confirm_inspect_notice(
                        jiance_pr=pr,
                        product_pr_url=product_url,
                        author_id=discussion.author_id,
                        thread_url=discussion.thread_url,
                    ),
                )
            )
    return planned
