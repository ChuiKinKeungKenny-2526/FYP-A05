"""Load official memory from the product repo folder, never from chat history."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import yaml

from parking_review.config import (
    OPTIONAL_MEMORY_FILES,
    PRODUCT_DOC_FILES,
    REQUIRED_MEMORY_FILES,
    github_memory_source,
    join_memory_path,
    memory_prefix,
    Config,
)
from parking_review.models import MemoryItem, OfficialMemory

log = logging.getLogger(__name__)

USER_AGENT = "parking-review-box-draft/0.1 (read-only official memory)"

PACK_META_RE = re.compile(r"```pack-meta\s*\n(.*?)```", re.S)
ITEM_RE = re.compile(r"```memory-item\s*\n(.*?)```", re.S)
DECISION_RE = re.compile(r"```decision-item\s*\n(.*?)```", re.S)


class MemoryLoadError(RuntimeError):
    pass


def _http_get(url: str, accept: str = "text/plain") -> bytes:
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    # Optional token from Secret Manager. Never log this value.
    from parking_review.config import secret_from_env

    token = secret_from_env("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        url,
        headers=headers,
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise MemoryLoadError(f"HTTP {exc.code} reading {url}") from exc
    except urllib.error.URLError as exc:
        raise MemoryLoadError(f"network error reading {url}: {exc.reason}") from exc


def fetch_commit_sha(repo: str, ref: str) -> str:
    url = f"https://api.github.com/repos/{repo}/commits/{ref}"
    raw = _http_get(url, accept="application/vnd.github+json")
    data = json.loads(raw.decode("utf-8"))
    sha = data.get("sha")
    if not sha:
        raise MemoryLoadError(f"no sha in GitHub commit payload for {repo}@{ref}")
    return str(sha)


def github_raw_file_url(repo: str, ref: str, path: str) -> str:
    """Build a raw.githubusercontent.com URL with each path segment encoded.

    Slashes stay as separators. `ref` is encoded as one piece so a slash
    inside a ref is not left as an extra path separator. ASCII refs such as
    `main` stay unchanged.
    """
    slug = "/".join(quote(part, safe="") for part in (repo or "").strip().strip("/").split("/") if part)
    encoded_ref = quote((ref or "").strip(), safe="")
    encoded_path = "/".join(quote(part, safe="") for part in (path or "").split("/"))
    return f"https://raw.githubusercontent.com/{slug}/{encoded_ref}/{encoded_path}"


def fetch_github_file(repo: str, ref: str, path: str) -> str:
    return _http_get(github_raw_file_url(repo, ref, path)).decode("utf-8")


def _read_local(root: Path, path: str) -> str:
    p = root / path
    if not p.is_file():
        raise MemoryLoadError(f"local official file missing: {p}")
    return p.read_text(encoding="utf-8")


def parse_pack_version(pack_md: str) -> str:
    match = PACK_META_RE.search(pack_md)
    if match:
        meta = yaml.safe_load(match.group(1)) or {}
        version = meta.get("pack_version")
        if version:
            return str(version)
    heading = re.search(r"現行版本：\s*(\S+)", pack_md)
    if heading:
        return heading.group(1).strip()
    raise MemoryLoadError("PACK.md has no pack_version")


def _parse_items(markdown: str, fence_re: re.Pattern[str]) -> list[MemoryItem]:
    items: list[MemoryItem] = []
    for block in fence_re.findall(markdown):
        data = yaml.safe_load(block) or {}
        item_id = str(data.get("id") or "")
        if not item_id:
            continue
        links = data.get("links") or []
        if not isinstance(links, list):
            links = [str(links)]
        items.append(
            MemoryItem(
                id=item_id,
                category=str(data.get("category") or data.get("status") or ""),
                who=str(data.get("who") or ""),
                what=str(data.get("what") or data.get("summary") or data.get("title") or ""),
                area=str(data.get("area") or ""),
                revision=str(data.get("revision") or ""),
                until_when=data.get("until_when"),
                links=[str(x) for x in links],
                raw=block.strip(),
            )
        )
    return items


def parse_status_and_decisions(files: dict[str, str]) -> list[MemoryItem]:
    items = _parse_items(files.get("CURRENT_STATUS.md", ""), ITEM_RE)
    items.extend(_parse_items(files.get("DECISIONS.md", ""), DECISION_RE))
    return items


def load_official_memory(config: Config) -> OfficialMemory:
    """Read official files for this request. Chat history is never a source."""
    source = (config.memory_source or "github").lower()
    if source == "local":
        return _load_local(config)
    if source == "github":
        return _load_github(config)
    raise MemoryLoadError(f"unknown MEMORY_SOURCE: {config.memory_source}")


def _load_optional_files(files: dict[str, str], reader) -> None:
    """Attach optional official files when the current snapshot has them.

    A missing file (old fixture, or 檢測倉 ref before the index landed) is
    skipped. Never invent contents from the box draft.
    """
    for path in OPTIONAL_MEMORY_FILES:
        if path in files:
            continue
        try:
            text = reader(path)
        except MemoryLoadError:
            continue
        if text is not None:
            files[path] = text


def _local_root(config: Config) -> Path:
    """MEMORY_LOCAL_ROOT is the memory folder when the prefix is empty.

    When the prefix is set, MEMORY_LOCAL_ROOT is the product repo root.
    """
    if not config.memory_local_root:
        raise MemoryLoadError("MEMORY_LOCAL_ROOT is required when MEMORY_SOURCE=local")
    folder = memory_prefix(config.jiance_memory_prefix)
    if folder:
        return config.memory_local_root / folder
    return config.memory_local_root


def _load_local(config: Config) -> OfficialMemory:
    root = _local_root(config)
    files = {path: _read_local(root, path) for path in REQUIRED_MEMORY_FILES}
    def _optional_local(path: str) -> str:
        p = root / path
        if not p.is_file():
            raise MemoryLoadError(f"local official file missing: {p}")
        return p.read_text(encoding="utf-8")

    _load_optional_files(files, _optional_local)
    sha_file = root / "COMMIT.txt"
    if sha_file.is_file():
        sha = sha_file.read_text(encoding="utf-8").strip()
    else:
        sha = "local-unknown"
    return OfficialMemory(
        commit_sha=sha,
        pack_version=parse_pack_version(files["PACK.md"]),
        files=files,
        items=parse_status_and_decisions(files),
        source=f"local:{root}",
        ref="fixture",
    )


def _load_github(config: Config) -> OfficialMemory:
    sha = fetch_commit_sha(config.jiance_repo, config.jiance_ref)
    folder = memory_prefix(config.jiance_memory_prefix)

    def _read(path: str) -> str:
        return fetch_github_file(
            config.jiance_repo,
            config.jiance_ref,
            join_memory_path(folder, path),
        )

    files = {path: _read(path) for path in REQUIRED_MEMORY_FILES}
    _load_optional_files(files, _read)
    return OfficialMemory(
        commit_sha=sha,
        pack_version=parse_pack_version(files["PACK.md"]),
        files=files,
        items=parse_status_and_decisions(files),
        source=github_memory_source(config.jiance_repo, folder),
        ref=config.jiance_ref,
    )


def product_doc_candidates(config: Config, path: str) -> list[Path]:
    """Local files that may hold one product official doc.

    When the memory prefix is set, MEMORY_LOCAL_ROOT is the product repo root,
    so README.md and docs/ live beside jiance檢測倉/. The legacy
    ``<root>/product/<path>`` layout still counts. A missing file is empty,
    not a second official baseline.
    """
    root = config.memory_local_root
    if root is None:
        return []
    found: list[Path] = []
    if memory_prefix(config.jiance_memory_prefix):
        found.append(root / path)
    found.append(root / "product" / path)
    return found


def load_product_doc(config: Config, path: str) -> str:
    """Optional product official doc. Never treated as 檢測倉 official memory."""
    if (config.memory_source or "").lower() == "local":
        for candidate in product_doc_candidates(config, path):
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8")
        return ""
    return fetch_github_file(config.product_repo, config.product_ref, path)


def _local_product_commit(config: Config) -> str:
    """Explicit product tip file only. Do not reuse a 檢測倉 fixture COMMIT.txt."""
    root = config.memory_local_root
    if root is None:
        return ""
    names = ["PRODUCT_COMMIT.txt"]
    roots: list[Path] = []
    if memory_prefix(config.jiance_memory_prefix):
        roots.append(root)
    roots.append(root / "product")
    for base in roots:
        for name in names:
            candidate = base / name
            if candidate.is_file():
                token = candidate.read_text(encoding="utf-8").strip().split()
                return token[0] if token else ""
    return ""


def git_ref_commit(root: Path, ref: str) -> str:
    """Resolve a ref in a local checkout. Empty when git cannot answer."""
    name = (ref or "").strip()
    if root is None or not name:
        return ""
    for candidate in (name, f"origin/{name}"):
        try:
            out = subprocess.check_output(
                ["git", "-C", str(root), "rev-parse", "--verify", f"{candidate}^{{commit}}"],
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
        except (subprocess.CalledProcessError, OSError, subprocess.TimeoutExpired):
            continue
        token = out.decode("utf-8", errors="replace").strip()
        if re.fullmatch(r"[0-9a-fA-F]{7,40}", token):
            return token
    return ""


@dataclass(frozen=True)
class ProductDocSnapshot:
    """Product-repo official docs read for one question. Not a second baseline."""

    commit_sha: str = ""
    ref: str = "main"
    files: dict[str, str] = field(default_factory=dict)


def load_product_snapshot(
    config: Config, paths: tuple[str, ...] | None = None
) -> ProductDocSnapshot:
    """Read product official docs at the configured ref. Never raises.

    GitHub loads use the ref's commit, so the citation can name the current
    tip without a hardcoded sha. A failed read leaves that file out.
    """
    wanted = paths or PRODUCT_DOC_FILES
    ref = (config.product_ref or "main").strip() or "main"
    files: dict[str, str] = {}
    sha = ""
    if (config.memory_source or "").lower() == "local":
        sha = _local_product_commit(config)
        if (
            not sha
            and memory_prefix(config.jiance_memory_prefix)
            and config.memory_local_root is not None
        ):
            sha = git_ref_commit(config.memory_local_root, ref)
        for path in wanted:
            try:
                text = load_product_doc(config, path)
            except OSError:
                log.warning("local product doc unreadable: %s", path)
                continue
            if text:
                files[path] = text
        return ProductDocSnapshot(commit_sha=sha, ref=ref, files=files)

    try:
        sha = fetch_commit_sha(config.product_repo, ref)
    except MemoryLoadError:
        log.warning("product commit tip unreadable for %s@%s", config.product_repo, ref)
        sha = ""
    for path in wanted:
        try:
            files[path] = fetch_github_file(config.product_repo, ref, path)
        except MemoryLoadError:
            log.warning("product doc unreadable: %s@%s %s", config.product_repo, ref, path)
    return ProductDocSnapshot(commit_sha=sha, ref=ref, files=files)
