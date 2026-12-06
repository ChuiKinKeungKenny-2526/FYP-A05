"""GitHub PR helpers for first-line review. No workflow is added to 檢測倉.

The Discord Gateway process may poll the public product-repo API and open a
「請審查、準備入 main」 forum post when none already exists. Optional
GITHUB_TOKEN is read-only, and only used to raise GitHub rate limits.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Iterable
from urllib.parse import quote

from parking_review.config import DEFAULT_PRODUCT_REPO, secret_from_env
from parking_review.high_risk import screen_paths
from parking_review.models import ForumEvent
from parking_review.notifications import format_inspect_notice
from parking_review.usages import Usage, parse_usage

log = logging.getLogger(__name__)

# In-process Gateway poll interval. Approved window is every 1–2 minutes.
POLL_INTERVAL_SECONDS = 90

_GITHUB_ACCEPT = "application/vnd.github+json"
_USER_AGENT = "parking-review-bot/0.1 (read-only product PR poll)"
_MAX_PR_PAGES = 10
_MAX_DIFF_CHARS = 80_000
_MAX_FILES = 100
_THREAD_TITLE_MAX = 100

# Logins treated as bots even if the API type is missing or odd.
_BOT_LOGINS = frozenset(
    {
        "dependabot",
        "dependabot[bot]",
        "renovate",
        "renovate[bot]",
        "github-actions",
        "github-actions[bot]",
        "pre-commit-ci[bot]",
        "imgbot",
        "imgbot[bot]",
        "snyk-bot",
        "greenkeeper[bot]",
    }
)


class GitHubPollError(RuntimeError):
    """Public GitHub API read failed. Never include tokens in the message."""


@dataclass(frozen=True)
class ProductPullRequest:
    number: int
    title: str
    html_url: str
    draft: bool
    base_ref: str
    state: str
    user_login: str
    user_type: str
    head_repo: str
    base_repo: str

    @property
    def is_fork(self) -> bool:
        if not (self.head_repo or "").strip():
            return True
        return _norm_repo(self.head_repo) != _norm_repo(self.base_repo)

    @property
    def author_is_bot(self) -> bool:
        return _author_is_bot(self.user_login, self.user_type)


@dataclass(frozen=True)
class ForumPostSnapshot:
    """One forum thread as seen for auto-open dedup. Not official memory."""

    title: str
    body: str
    tags: tuple[str, ...] = ()


JsonFetch = Callable[[str], Any]


def _norm_repo(repo: str) -> str:
    return (repo or "").strip().strip("/").lower()


def _author_is_bot(login: str, user_type: str) -> bool:
    typ = (user_type or "").strip().lower()
    if typ == "bot":
        return True
    name = (login or "").strip().lower()
    if not name:
        return False
    if name.endswith("[bot]"):
        return True
    if name in _BOT_LOGINS:
        return True
    return False


def product_pr_from_api(payload: dict[str, Any], *, default_repo: str = "") -> ProductPullRequest:
    """Build a ProductPullRequest from a GitHub pulls API object. No network."""
    raw = payload or {}
    user = raw.get("user") if isinstance(raw.get("user"), dict) else {}
    base = raw.get("base") if isinstance(raw.get("base"), dict) else {}
    head = raw.get("head") if isinstance(raw.get("head"), dict) else {}
    base_repo_obj = base.get("repo") if isinstance(base.get("repo"), dict) else {}
    head_repo_obj = head.get("repo") if isinstance(head.get("repo"), dict) else None
    base_repo = ""
    if isinstance(base_repo_obj, dict):
        base_repo = str(base_repo_obj.get("full_name") or "")
    if not base_repo:
        base_repo = default_repo
    head_repo = ""
    if isinstance(head_repo_obj, dict):
        head_repo = str(head_repo_obj.get("full_name") or "")
    html = str(raw.get("html_url") or "").strip()
    number = int(raw.get("number") or 0)
    if not html and number and (base_repo or default_repo):
        html = f"https://github.com/{base_repo or default_repo}/pull/{number}"
    return ProductPullRequest(
        number=number,
        title=str(raw.get("title") or "").strip(),
        html_url=html,
        draft=bool(raw.get("draft")),
        base_ref=str(base.get("ref") or "").strip(),
        state=str(raw.get("state") or "").strip().lower(),
        user_login=str(user.get("login") or "").strip(),
        user_type=str(user.get("type") or "").strip(),
        head_repo=head_repo,
        base_repo=base_repo,
    )


def should_auto_open_pr(
    pr: ProductPullRequest,
    *,
    product_repo: str = DEFAULT_PRODUCT_REPO,
    product_base: str = "main",
) -> bool:
    """True if this open product PR should get a review post (ignoring dedup)."""
    if pr is None or pr.number <= 0:
        return False
    if (pr.state or "open").lower() != "open":
        return False
    if pr.draft:
        return False
    if (pr.base_ref or "") != (product_base or "main"):
        return False
    if pr.author_is_bot:
        return False
    repo = _norm_repo(pr.base_repo or product_repo)
    if repo != _norm_repo(product_repo):
        return False
    if not (pr.html_url or "").strip():
        return False
    return True


def is_review_usage_tag(tag: str) -> bool:
    return parse_usage(tag) == Usage.REVIEW_PR


def text_mentions_product_pr(
    text: str,
    pr: ProductPullRequest,
    *,
    product_repo: str = "",
) -> bool:
    """True if title/body cites this product PR by URL or number."""
    blob = text or ""
    if not blob or pr.number <= 0:
        return False
    repo = _norm_repo(product_repo or pr.base_repo or DEFAULT_PRODUCT_REPO)
    escaped = re.escape(repo)
    n = pr.number
    url_re = re.compile(
        rf"https?://(?:www\.)?github\.com/{escaped}/pull/{n}(?:[/\?#]|\b)",
        re.I,
    )
    if url_re.search(blob):
        return True
    if re.search(rf"(?<![\w.])github\.com/{escaped}/pull/{n}(?:[/\?#]|\b)", blob, re.I):
        return True
    if re.search(rf"產品倉?\s*PR\s*#{n}\b", blob):
        return True
    cleaned = re.sub(
        r"https?://(?:www\.)?github\.com/[^/\s]+/[^/\s]*jiance[^/\s]*/pull/\d+",
        " ",
        blob,
        flags=re.I,
    )
    cleaned = re.sub(r"檢測倉\s*PR\s*#\d+", " ", cleaned, flags=re.I)
    if re.search(rf"(?<!\d)#{n}\b", cleaned):
        return True
    if re.search(rf"\bPR\s*#?\s*{n}\b", cleaned, re.I):
        return True
    if re.search(rf"\bpull/{n}\b", cleaned, re.I):
        return True
    return False


def review_thread_already_exists(
    pr: ProductPullRequest,
    posts: Iterable[ForumPostSnapshot],
    *,
    product_repo: str = "",
) -> bool:
    """True only for 官方討論 posts already tagged 請審查、準備入 main.

    An older 可行性／建議 thread that merely pasted the same PR does not count.
    """
    repo = product_repo or pr.base_repo or DEFAULT_PRODUCT_REPO
    for post in posts or []:
        tags = post.tags or ()
        if not any(is_review_usage_tag(t) for t in tags):
            continue
        blob = f"{post.title or ''}\n{post.body or ''}"
        if text_mentions_product_pr(blob, pr, product_repo=repo):
            return True
    return False


def plan_auto_open(
    prs: Iterable[ProductPullRequest],
    existing_posts: Iterable[ForumPostSnapshot],
    *,
    product_repo: str = DEFAULT_PRODUCT_REPO,
    product_base: str = "main",
) -> list[ProductPullRequest]:
    """PRs that should get a new review post, oldest number first."""
    posts = list(existing_posts or [])
    planned: list[ProductPullRequest] = []
    for pr in sorted((prs or []), key=lambda item: item.number):
        if not should_auto_open_pr(pr, product_repo=product_repo, product_base=product_base):
            continue
        if review_thread_already_exists(pr, posts, product_repo=product_repo):
            continue
        planned.append(pr)
        # Same cycle: treat the planned post as already reserved.
        payload = auto_open_review_thread_payload(pr.html_url, pr.title)
        posts.append(
            ForumPostSnapshot(
                title=payload["title"],
                body=payload["body"],
                tags=(payload["tag"],),
            )
        )
    return planned


def inspect_notice_for_ci(
    *,
    pr_url: str,
    conclusion: str,
    html_url: str,
    changed_paths: list[str] | None = None,
) -> str:
    risk = screen_paths(changed_paths or [])
    summary = "；".join(risk.reasons) if risk.reasons else ""
    return format_inspect_notice(
        title="產品倉 CI",
        link=html_url or pr_url,
        conclusion=conclusion,
        high_risk_summary=summary,
    )


def review_event_for_pr(
    *,
    pr_url: str,
    changed_paths: list[str],
    diff_text: str = "",
    author: str = "github",
    against_main: bool = True,
) -> ForumEvent | None:
    if not against_main:
        return None  # First period: only PRs targeting product main.
    return ForumEvent(
        usage=Usage.REVIEW_PR,
        content=f"請審查產品 PR：{pr_url}",
        author=author,
        pr_url=pr_url,
        changed_paths=changed_paths,
        diff_text=diff_text,
        channel_kind="forum",
        thread_url="",
    )


def _review_thread_title(pr_title: str) -> str:
    prefix = f"{Usage.REVIEW_PR.value}："
    raw = (pr_title or "").strip() or "產品 PR"
    title = prefix + raw
    if len(title) <= _THREAD_TITLE_MAX:
        return title
    keep = _THREAD_TITLE_MAX - len(prefix) - 1
    if keep < 8:
        return title[:_THREAD_TITLE_MAX]
    return prefix + raw[:keep] + "…"


def auto_open_review_thread_payload(pr_url: str, title: str) -> dict[str, str]:
    """Describe the forum post the bot should create for a product PR targeting main."""
    return {
        "tag": Usage.REVIEW_PR.value,
        "title": _review_thread_title(title),
        "body": (
            f"系統偵測到對住產品倉 main 嘅 pull request，但尚未見到審查帖。\n"
            f"PR：{pr_url}\n"
            "呢帖由第一線自動開出。"
        ),
    }


def github_api_get_json(url: str) -> Any:
    """GET a public GitHub API URL. Optional GITHUB_TOKEN is never logged."""
    headers = {"User-Agent": _USER_AGENT, "Accept": _GITHUB_ACCEPT}
    token = secret_from_env("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        raise GitHubPollError(f"HTTP {exc.code} reading GitHub API") from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise GitHubPollError(f"network error reading GitHub API: {reason}") from exc
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise GitHubPollError("invalid JSON from GitHub API") from exc


def list_open_product_prs(
    repo: str,
    *,
    base: str = "main",
    fetch: JsonFetch | None = None,
) -> list[ProductPullRequest]:
    """List open PRs targeting `base` on the product repo. Read-only."""
    getter = fetch or github_api_get_json
    slug = (repo or DEFAULT_PRODUCT_REPO).strip()
    base_ref = (base or "main").strip() or "main"
    encoded = quote(slug, safe="/")
    out: list[ProductPullRequest] = []
    for page in range(1, _MAX_PR_PAGES + 1):
        url = (
            f"https://api.github.com/repos/{encoded}/pulls"
            f"?state=open&base={quote(base_ref)}&per_page=100&page={page}"
        )
        data = getter(url)
        if not data:
            break
        if not isinstance(data, list):
            raise GitHubPollError("unexpected GitHub pulls payload")
        for item in data:
            if isinstance(item, dict):
                out.append(product_pr_from_api(item, default_repo=slug))
        if len(data) < 100:
            break
    return out


def fetch_pr_file_changes(
    repo: str,
    number: int,
    *,
    fetch: JsonFetch | None = None,
) -> tuple[list[str], str]:
    """Return (changed_paths, concatenated patches), capped. Read-only."""
    getter = fetch or github_api_get_json
    slug = (repo or DEFAULT_PRODUCT_REPO).strip()
    url = f"https://api.github.com/repos/{quote(slug, safe='/')}/pulls/{int(number)}/files?per_page=100"
    data = getter(url)
    if not data:
        return [], ""
    if not isinstance(data, list):
        raise GitHubPollError("unexpected GitHub pull files payload")
    paths: list[str] = []
    patches: list[str] = []
    total = 0
    for item in data[:_MAX_FILES]:
        if not isinstance(item, dict):
            continue
        path = str(item.get("filename") or "").strip()
        if path:
            paths.append(path)
        patch = str(item.get("patch") or "")
        if not patch:
            continue
        remain = _MAX_DIFF_CHARS - total
        if remain <= 0:
            break
        piece = patch if len(patch) <= remain else patch[:remain]
        patches.append(piece)
        total += len(piece)
    return paths, "\n".join(patches)


def fetch_pr_file_changes_safe(
    repo: str,
    number: int,
    *,
    fetch: JsonFetch | None = None,
) -> tuple[list[str], str]:
    try:
        return fetch_pr_file_changes(repo, number, fetch=fetch)
    except Exception as exc:
        log.warning(
            "product PR files: failed for #%s (%s: %s)",
            number,
            type(exc).__name__,
            _brief(exc),
        )
        return [], ""


def _brief(exc: BaseException) -> str:
    raw = str(exc or "").replace("\n", " ").strip()[:200]
    lowered = raw.lower()
    if "token" in lowered or "authorization" in lowered or "bearer " in lowered:
        return type(exc).__name__
    return raw or type(exc).__name__
