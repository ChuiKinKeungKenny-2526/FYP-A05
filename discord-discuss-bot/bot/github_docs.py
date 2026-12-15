"""Read-only public GitHub documentation store for Line B native tool calls."""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import PurePosixPath
from typing import Any, Callable

from bot.config import DEFAULT_DOCS_REF, DEFAULT_DOCS_REPO

_READABLE_EXTS = frozenset({".md", ".txt", ".yaml", ".yml", ".json"})
_MAX_DOC_CHARS = 24_000
_PRIORITY_DOCS = (
    "README.md",
    "docs/USER_FUNCTIONS.md",
    "docs/OFFICIAL_STATUS.md",
    "docs/TARGET_ARCHITECTURE.md",
    "docs/TARGET_VS_CURRENT.md",
    "docs/TARGET_ARCHITECTURE_COMPONENTS.md",
    "jiance檢測倉/PACK.md",
    "jiance檢測倉/CURRENT_STATUS.md",
    "jiance檢測倉/MASTER_DESIGN.md",
    "jiance檢測倉/DECISIONS.md",
    "jiance檢測倉/EDGE_CASES.md",
)

HttpGetter = Callable[[str], bytes]


def _default_get(url: str) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in (
        "api.github.com",
        "raw.githubusercontent.com",
    ):
        raise ValueError("disallowed doc host")
    req = urllib.request.Request(
        url,
        method="GET",
        headers={"User-Agent": "fyp-a05-discuss-bot/1.0"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read(2_000_000)


def is_readable_doc_path(path: str) -> bool:
    clean = (path or "").strip().replace("\\", "/")
    if not clean or clean.startswith("/") or "\x00" in clean:
        return False
    parts = PurePosixPath(clean).parts
    if ".." in parts or any(part.startswith(".env") for part in parts):
        return False
    name = parts[-1].lower()
    if "secret" in name and not name.endswith((".md", ".example")):
        return False
    suffix = PurePosixPath(clean).suffix.lower()
    if suffix not in _READABLE_EXTS:
        return False
    return (
        len(parts) == 1
        or parts[0] in ("docs", "jiance檢測倉")
    )


class GitHubDocStore:
    """Strictly read-only doc access against a public GitHub repo + ref."""

    def __init__(
        self,
        repo: str = DEFAULT_DOCS_REPO,
        ref: str = DEFAULT_DOCS_REF,
        *,
        ttl_s: int = 300,
        getter: HttpGetter | None = None,
    ) -> None:
        self.repo = (repo or DEFAULT_DOCS_REPO).strip().strip("/")
        self.ref = (ref or DEFAULT_DOCS_REF).strip()
        self.ttl_s = max(1, ttl_s)
        self._get = getter or _default_get
        self._tree_cache: tuple[float, list[str]] | None = None
        self._doc_cache: dict[str, tuple[float, str]] = {}

    def list_docs(self) -> list[str]:
        now = time.monotonic()
        if self._tree_cache and (now - self._tree_cache[0]) < self.ttl_s:
            return list(self._tree_cache[1])
        url = (
            f"https://api.github.com/repos/{self.repo}/git/trees/"
            f"{urllib.parse.quote(self.ref, safe='')}?recursive=1"
        )
        payload = json.loads(self._get(url).decode("utf-8"))
        paths = sorted(
            item["path"]
            for item in (payload.get("tree") or [])
            if isinstance(item, dict)
            and item.get("type") == "blob"
            and is_readable_doc_path(str(item.get("path") or ""))
        )
        self._tree_cache = (now, paths)
        return list(paths)

    def _fetch_text(self, path: str) -> str:
        clean = (path or "").strip().replace("\\", "/").lstrip("./")
        if not is_readable_doc_path(clean):
            raise ValueError(f"path not readable: {path}")
        now = time.monotonic()
        cached = self._doc_cache.get(clean)
        if cached and (now - cached[0]) < self.ttl_s:
            return cached[1]
        quoted_path = urllib.parse.quote(clean, safe="/")
        quoted_ref = urllib.parse.quote(self.ref, safe="")
        url = f"https://raw.githubusercontent.com/{self.repo}/{quoted_ref}/{quoted_path}"
        text = self._get(url).decode("utf-8", errors="replace")
        if len(text) > _MAX_DOC_CHARS:
            text = text[:_MAX_DOC_CHARS] + "\n...[truncated]"
        self._doc_cache[clean] = (now, text)
        return text

    def read_doc(self, path: str, *, tracker: list[str] | None = None) -> str:
        clean = (path or "").strip().replace("\\", "/").lstrip("./")
        try:
            text = self._fetch_text(clean)
        except Exception as exc:
            return f"[讀取失敗：{clean} ({type(exc).__name__})]"
        if tracker is not None and clean not in tracker:
            tracker.append(clean)
        return text

    def search_docs(self, query: str) -> list[dict[str, Any]]:
        tokens = [tok.lower() for tok in (query or "").strip().split() if tok]
        if not tokens:
            return []
        try:
            available = self.list_docs()
        except Exception:
            available = list(_PRIORITY_DOCS)
        available_set = set(available)
        ordered = [p for p in _PRIORITY_DOCS if p in available_set] + [
            p for p in available if p not in _PRIORITY_DOCS
        ]
        hits: list[dict[str, Any]] = []
        for path in ordered[:35]:
            lowered_path = path.lower()
            if all(tok in lowered_path for tok in tokens):
                hits.append({"path": path, "snippet": f"檔名符合：{path}"})
                if len(hits) >= 10:
                    return hits
                continue
            try:
                text = self._fetch_text(path)
            except Exception:
                continue
            for line in text.splitlines():
                lowered_line = line.lower()
                if any(tok in lowered_line for tok in tokens):
                    snippet = " ".join(line.split())[:160]
                    hits.append({"path": path, "snippet": snippet})
                    break
            if len(hits) >= 10:
                break
        return hits
