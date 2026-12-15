"""Citation names for slim Discord replies.

These names match REPLY_REFS.md loaded with official memory. This module is
not a second official truth. Official memory is the product repo folder
`jiance檢測倉/`.

Runtime lookup uses the REPLY_REFS.md snapshot already loaded with official
memory. The smoke fixture PACK-v1.3 @ 58b564e3 has no index file; that
absence is not a second official truth, and built-in short ids stay short so
local smoke keeps working. A historical FYP-A05-jiance URL is not the
current official memory source.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from parking_review.config import (
    DEFAULT_JIANCE_MEMORY_PREFIX,
    DEFAULT_JIANCE_REPO,
    DEFAULT_PRODUCT_REPO,
    ISSUES_ARCHIVE_REPO,
    join_memory_path,
    memory_prefix,
    split_github_memory_source,
)

# Bare 編號 only. The version is the「最新版」row of the loaded REPLY_REFS.md.
REF_REPO_INDEX = "倉庫索引"
REF_CONFIRM_PATH = "確認路徑"
REF_INTERIM_HIGH = "暫行限制-高風險"
REF_INTERIM_NORMAL = "暫行限制-普通"
REF_CONFIRMER_DISCUSSION = "確認人討論"
REF_NOTIFY = "通知頻道"
REF_SUGGESTION_FORMAT = "建議格式"

# Short ids this bot may emit as 引用： names. Versions come from the loaded index.
ALLOWED_REF_IDS: frozenset[str] = frozenset(
    {
        REF_REPO_INDEX,
        REF_CONFIRM_PATH,
        REF_INTERIM_HIGH,
        REF_INTERIM_NORMAL,
        REF_CONFIRMER_DISCUSSION,
        REF_NOTIFY,
        REF_SUGGESTION_FORMAT,
    }
)

# Documented short alias. When an official index is loaded, the alias must
# also appear there (倉庫索引 short-form list). When the snapshot has no
# index file, this stays short so the PACK-v1.3 fixture still works.
BUILTIN_ALIASES: frozenset[str] = frozenset({"現況板"})

FALLBACK_MARK = "索引未有呢項，暫用完整連結"
INDEX_GAP_KEY_PREFIX = "index-gap:"

OFFICIAL_REPOS: tuple[str, ...] = (DEFAULT_JIANCE_REPO, DEFAULT_PRODUCT_REPO)

_GH_PATH = re.compile(
    r"https://github\.com/([^/\s]+)/([^/\s]+)/(pull|issues|actions/runs)/(\d+)",
    re.I,
)
_GH_ANY = re.compile(r"https://github\.com/[^\s)>]+", re.I)
_GH_BLOB = re.compile(
    r"^https://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+?)/?$",
    re.I,
)
_GENERIC_PR = re.compile(r"^(產品|檢測倉) PR #\d+$")
_GENERIC_CI = re.compile(r"^(產品|檢測倉) CI(?:\s+\d+)?$")
_GENERIC_ISSUE = re.compile(r"^(產品|檢測倉) issue #\d+$")
_GENERIC_FILE_AT = re.compile(r"^[\w.\-/]+ @ [0-9a-fA-F]{7,40}$")
_TABLE_SEP = re.compile(r"^[:\-\s]+$")


def short_github_index(url: str) -> str:
    """Turn a GitHub PR/CI URL into a short index name. Never return the raw URL."""
    raw = (url or "").strip()
    if not raw:
        return ""
    match = _GH_PATH.search(raw)
    if not match:
        return ""
    repo = match.group(2)
    kind = match.group(3).lower()
    num = match.group(4)
    prefix = "檢測倉" if "jiance" in repo.lower() else "產品"
    if kind == "pull":
        return f"{prefix} PR #{num}"
    if kind == "actions/runs":
        return f"{prefix} CI {num}"
    if kind == "issues":
        return f"{prefix} issue #{num}"
    return ""


def replace_github_urls(text: str) -> str:
    """Replace raw github.com URLs in bot text with short indexes, or drop them.

    Intentional index-gap fallback URLs (already marked) are left alone.
    The footer pointer is not passed through this helper.
    """

    def _repl(match: re.Match[str]) -> str:
        url = match.group(0)
        start = match.start()
        window = (text or "")[start : start + len(url) + 80]
        if FALLBACK_MARK in window:
            return url
        return short_github_index(url)

    return _GH_ANY.sub(_repl, text or "")


def cite_line(refs: list[str]) -> str:
    names = [name for name in dict.fromkeys(refs) if name]
    if not names:
        return ""
    return "引用：" + "、".join(names)


def is_historical_memory_url(url: str) -> bool:
    """True for a page on the old issues repository. Not a current official source."""
    raw = (url or "").strip()
    return bool(
        re.match(
            rf"^https://github\.com/{re.escape(ISSUES_ARCHIVE_REPO)}(?:/|$|\?|#)",
            raw,
            re.I,
        )
    )


def official_repo_slug(url: str) -> str:
    """Return 'owner/repo' if url is a current official public page, else ''."""
    raw = (url or "").strip()
    if is_historical_memory_url(raw):
        return ""
    match = re.match(
        r"^https://github\.com/(ChuiKinKeungKenny-2526/FYP-A05)(?:/|$|\?|#)",
        raw,
        re.I,
    )
    if not match:
        return ""
    return "ChuiKinKeungKenny-2526/FYP-A05"


def is_official_public_url(url: str) -> bool:
    return bool(official_repo_slug(url))


def short_file_at_commit(url: str) -> str:
    """Generic short form 檔名 @ commit, only when the blob ref is a commit SHA."""
    raw = (url or "").strip().rstrip("/")
    match = _GH_BLOB.match(raw)
    if not match:
        return ""
    owner, repo, ref, path = match.groups()
    if not official_repo_slug(f"https://github.com/{owner}/{repo}"):
        return ""
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}", ref):
        return ""
    name = (path or "").split("/")[-1]
    if not name or ".." in path:
        return ""
    sha = ref[:8] if len(ref) >= 8 else ref
    return f"{name} @ {sha}"


def is_generic_short_form(name: str) -> bool:
    token = (name or "").strip()
    if not token:
        return False
    if token in BUILTIN_ALIASES:
        # 現況板 is an alias, not a generic 檔名 @ commit form. Callers that
        # need "always-allowed generic forms only" should not use this alone
        # when an official index is loaded; use is_known_short_id.
        return False
    return bool(
        _GENERIC_PR.fullmatch(token)
        or _GENERIC_CI.fullmatch(token)
        or _GENERIC_ISSUE.fullmatch(token)
        or _GENERIC_FILE_AT.fullmatch(token)
    )


def parse_latest_table(reply_refs_md: str) -> dict[str, str]:
    """Parse the「最新版」 table into {編號: 版本}."""
    md = reply_refs_md or ""
    heading = re.search(r"^##\s*最新版\s*$", md, re.M)
    if not heading:
        return {}
    rest = md[heading.end() :]
    nxt = re.search(r"^##\s+", rest, re.M)
    section = rest[: nxt.start()] if nxt else rest
    table: dict[str, str] = {}
    for line in section.splitlines():
        raw = line.strip()
        if not raw.startswith("|"):
            continue
        cols = [c.strip() for c in raw.strip("|").split("|")]
        if len(cols) < 2:
            continue
        number, version = cols[0], cols[1]
        if not number or not version:
            continue
        if number == "編號" or version == "版本":
            continue
        if _TABLE_SEP.fullmatch(number) or _TABLE_SEP.fullmatch(version):
            continue
        table[number] = version
    return table


def latest_ref_labels(reply_refs_md: str) -> set[str]:
    return {f"{number} {version}" for number, version in parse_latest_table(reply_refs_md).items()}


def latest_section_body(reply_refs_md: str, number: str) -> str:
    """Body of the section named by the loaded「最新版」 table.

    The table is the directory. The matching ``## 編號 版本`` section is the
    text to quote. This does not edit REPLY_REFS.md and does not invent a
    version when the snapshot has no row.
    """
    token = (number or "").strip()
    version = parse_latest_table(reply_refs_md).get(token, "")
    if not token or not version:
        return ""
    match = re.search(
        rf"^##\s+{re.escape(token)}\s+{re.escape(version)}\s*$",
        reply_refs_md or "",
        re.M,
    )
    if not match:
        return ""
    rest = (reply_refs_md or "")[match.end() :]
    nxt = re.search(r"^##\s+", rest, re.M)
    section = rest[: nxt.start()] if nxt else rest
    return section.strip()


def resolve_latest_ref(name: str, reply_refs_md: str) -> str:
    """Turn a bare 編號, or a stale 編號 vN, into the loaded「最新版」 label.

    With no index snapshot, the bare id stays bare. This does not edit
    REPLY_REFS.md and does not invent a version.
    """
    token = (name or "").strip()
    table = parse_latest_table(reply_refs_md)
    if not token or not table:
        return token
    number = token
    versioned = re.fullmatch(r"(.+) (v\d+)", token)
    if versioned and versioned.group(1) in table:
        number = versioned.group(1)
    if number not in table:
        return token
    return f"{number} {table[number]}"


def rewrite_cite_lines(text: str, reply_refs_md: str) -> str:
    """Upgrade 引用： clauses to the loaded latest labels."""

    def _repl(match: re.Match[str]) -> str:
        parts = [part.strip() for part in match.group(1).split("、") if part.strip()]
        resolved = [resolve_latest_ref(part, reply_refs_md) for part in parts]
        return "引用：" + "、".join(resolved)

    return re.sub(r"引用：([^\n]+)", _repl, text or "")


def is_allowed_ref_token(token: str) -> bool:
    part = (token or "").strip()
    if part in ALLOWED_REF_IDS:
        return True
    versioned = re.fullmatch(r"(.+) v\d+", part)
    return bool(versioned and versioned.group(1) in ALLOWED_REF_IDS)


def documented_aliases(reply_refs_md: str) -> set[str]:
    """Short aliases listed as `名稱` → … in the latest 倉庫索引 section.

    Older sections stay in the file as history. The first heading is often a
    retired version and does not list 現況板, so reading only that section
    makes the reply fall back to a blob URL.
    """
    md = reply_refs_md or ""
    headings = list(re.finditer(r"^##\s*倉庫索引[^\n]*$", md, re.M))
    if not headings:
        return set()
    heading = headings[-1]
    rest = md[heading.end() :]
    nxt = re.search(r"^##\s+", rest, re.M)
    section = rest[: nxt.start()] if nxt else rest
    aliases: set[str] = set()
    for match in re.finditer(r"`([^`]+)`\s*→", section):
        token = match.group(1).strip()
        if not token or token.startswith("http") or "依據：" in token:
            continue
        if is_generic_short_form(token):
            continue
        if len(token) > 40:
            continue
        aliases.add(token)
    return aliases


def indexed_short_names(reply_refs_md: str) -> set[str]:
    names = latest_ref_labels(reply_refs_md)
    names.update(documented_aliases(reply_refs_md))
    return names


def index_markdown(memory: object | None) -> str:
    """REPLY_REFS.md from the already-loaded official-memory snapshot, if any."""
    files = getattr(memory, "files", None) or {}
    return files.get("REPLY_REFS.md", "") or ""


def is_known_short_id(name: str, reply_refs_md: str) -> bool:
    """True if this short id/name may be emitted without a fallback URL."""
    token = (name or "").strip()
    if not token:
        return False
    if is_generic_short_form(token):
        return True
    if (reply_refs_md or "").strip():
        return token in indexed_short_names(reply_refs_md)
    # No index in this official-memory snapshot (e.g. fixture PACK-v1.3).
    # Built-in ids stay short. This snapshot is not used to invent index rows.
    return token in ALLOWED_REF_IDS or token in BUILTIN_ALIASES


def normalize_repo_name(repo: str) -> str:
    raw = (repo or "").strip().strip("/")
    if raw.startswith("github:"):
        raw = raw.split(":", 1)[1].strip("/")
    slug, _prefix = split_github_memory_source(raw)
    name = slug.split("/")[-1] if slug else ""
    if name == "FYP-A05-jiance":
        # Historical repository name. Not the current official memory source.
        return "FYP-A05"
    return name or "FYP-A05"


def gap_key(repo: str, short_name_or_path: str) -> str:
    """Stable machine-readable key: repo + short name or path."""
    name = re.sub(r"\s+", " ", (short_name_or_path or "").strip())
    return f"{normalize_repo_name(repo)}:{name}"


def gap_key_from_url(url: str, short_name: str) -> str:
    slug = official_repo_slug(url) or DEFAULT_JIANCE_REPO
    token = (short_name or "").strip()
    if not token:
        match = _GH_BLOB.match((url or "").strip().rstrip("/"))
        if match:
            token = match.group(4)
        else:
            token = (url or "").rstrip("/").split("/")[-1]
    return gap_key(slug, token)


def official_blob_url(repo: str, sha: str, path: str, prefix: str | None = None) -> str:
    raw = (repo or "").strip()
    if raw.startswith("github:"):
        raw = raw.split(":", 1)[1]
    repo_slug, embedded = split_github_memory_source(raw)
    if repo_slug == ISSUES_ARCHIVE_REPO or repo_slug.endswith("/FYP-A05-jiance"):
        repo_slug = DEFAULT_JIANCE_REPO
        embedded = embedded or DEFAULT_JIANCE_MEMORY_PREFIX
    if "/" not in repo_slug:
        repo_slug = DEFAULT_JIANCE_REPO
    if repo_slug not in OFFICIAL_REPOS and not official_repo_slug(f"https://github.com/{repo_slug}"):
        repo_slug = DEFAULT_JIANCE_REPO
    folder = DEFAULT_JIANCE_MEMORY_PREFIX if prefix is None else prefix
    if not memory_prefix(folder) and embedded:
        folder = embedded
    ref = (sha or "main").strip() or "main"
    clean = join_memory_path(folder, path)
    if not clean or ".." in clean:
        return f"https://github.com/{repo_slug}"
    return f"https://github.com/{repo_slug}/blob/{ref}/{clean}"


@dataclass(frozen=True)
class IndexGap:
    key: str
    short_name: str
    url: str = ""


@dataclass(frozen=True)
class ResolvedCite:
    text: str
    gap: IndexGap | None = None
    known: bool = True


def resolve_cite(
    short_name: str,
    *,
    url: str = "",
    reply_refs_md: str = "",
    extra_urls: list[str] | None = None,
) -> ResolvedCite:
    """Prefer a short id or generic form. Fall back to one official URL + mark.

    Only one official public URL is kept, even if extra_urls lists related
    blob/tree pages. Non-official URLs are ignored.
    """
    name = (short_name or "").strip()
    candidates: list[str] = []
    for item in [url, *(extra_urls or [])]:
        raw = (item or "").strip()
        if raw and is_official_public_url(raw) and raw not in candidates:
            candidates.append(raw)
    if name and is_known_short_id(name, reply_refs_md):
        return ResolvedCite(text=name, gap=None, known=True)
    if not candidates:
        # No official page to open: do not invent a URL, and do not emit an
        # unknown short id as if it were indexed.
        return ResolvedCite(text="", gap=None, known=False)
    chosen = candidates[0]
    key = gap_key_from_url(chosen, name or chosen)
    gap = IndexGap(key=key, short_name=name or key, url=chosen)
    return ResolvedCite(text=f"{chosen}\n{FALLBACK_MARK}", gap=gap, known=False)


def official_url_count(text: str, *, ignore_pointer: str = "") -> int:
    blob = text or ""
    if ignore_pointer:
        blob = blob.replace(ignore_pointer, "")
    return len(_GH_ANY.findall(blob))



def sanitize_non_footer_github_urls(text: str, footer_pointer: str) -> str:
    """Convert leftover GitHub URLs to short forms, or drop them.

    The agreed footer pointer is preserved. An official URL already paired
    with FALLBACK_MARK is kept (exactly that one). Other blob/tree URLs are
    not dumped: PR/CI become generic short forms, blob-at-SHA becomes
    檔名 @ commit, everything else is removed.
    """
    placeholder = "@@FOOTER_INDEX_POINTER@@"
    work = (text or "").replace(footer_pointer, placeholder)

    def _next_mark(after: str) -> bool:
        return (after or "").lstrip(" \t\n").startswith(FALLBACK_MARK)

    def _repl(match: re.Match[str]) -> str:
        url = match.group(0)
        if _next_mark(work[match.end() :]):
            return url
        short = short_github_index(url)
        if short:
            return short
        file_at = short_file_at_commit(url)
        if file_at:
            return file_at
        return ""

    work = _GH_ANY.sub(_repl, work)
    work = re.sub(r"[ \t]+\n", "\n", work)
    work = re.sub(r"\n{3,}", "\n\n", work)
    return work.replace(placeholder, footer_pointer)
