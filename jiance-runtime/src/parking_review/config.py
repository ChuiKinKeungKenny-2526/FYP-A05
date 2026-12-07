"""Runtime config from environment. No secret values live in this file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Official product App cloud. This project must never be a write target.
PRODUCT_CLOUD_PROJECT = "total-velocity-507606-q2"

# Vertex capacity only. Not billing accounts. Never include the product cloud.
# parking-review-sa has roles/aiplatform.user on both (read-only IAM, 2026-12-06).
# One generate() calls only the first after a 429, still at global, then the
# primary project at eu. The second name is not called on that same request.
DEFAULT_VERTEX_FAILOVER_PROJECTS = (
    "fyp-a05-jiance-standby",
    "fyp-a05-jiance-standby-3",
)


def parse_vertex_failover_projects(
    raw: str | None,
    *,
    primary: str = "",
    use_default_if_unset: bool = False,
) -> tuple[str, ...]:
    """Parse a comma-separated Vertex failover list. Drops the product cloud and the primary."""
    if raw is None and use_default_if_unset:
        items = list(DEFAULT_VERTEX_FAILOVER_PROJECTS)
    else:
        items = [part.strip() for part in (raw or "").split(",")]
    primary = (primary or "").strip()
    out: list[str] = []
    for item in items:
        name = (item or "").strip()
        if not name or name == PRODUCT_CLOUD_PROJECT or name == primary:
            continue
        if name not in out:
            out.append(name)
    return tuple(out)


# Official memory lives in the product repo, under this folder.
DEFAULT_JIANCE_REPO = "ChuiKinKeungKenny-2526/FYP-A05"
DEFAULT_PRODUCT_REPO = "ChuiKinKeungKenny-2526/FYP-A05"
DEFAULT_JIANCE_MEMORY_PREFIX = "jiance檢測倉"

# Unofficial Q&A issues stay on the existing issues list.
# This repository is not the official memory source.
ISSUES_ARCHIVE_REPO = "ChuiKinKeungKenny-2526/FYP-A05-jiance"


def memory_prefix(value: str | None) -> str:
    return (value or "").strip().strip("/")


def join_memory_path(prefix: str | None, path: str) -> str:
    """Prefix an official-memory path. A path that already has the prefix stays."""
    folder = memory_prefix(prefix)
    clean = (path or "").lstrip("/")
    if not clean:
        return folder
    if not folder or clean == folder or clean.startswith(folder + "/"):
        return clean
    return f"{folder}/{clean}"


def github_memory_source(repo: str, prefix: str | None) -> str:
    slug = (repo or "").strip().strip("/")
    folder = memory_prefix(prefix)
    if folder:
        return f"github:{slug}/{folder}"
    return f"github:{slug}"


def split_github_memory_source(source: str) -> tuple[str, str]:
    """Return (owner/repo, prefix) from a github source or repo string."""
    raw = (source or "").strip()
    if raw.startswith("github:"):
        raw = raw.split(":", 1)[1]
    raw = raw.strip().strip("/")
    parts = [part for part in raw.split("/") if part]
    if len(parts) >= 3:
        return f"{parts[0]}/{parts[1]}", "/".join(parts[2:])
    if len(parts) == 2:
        return f"{parts[0]}/{parts[1]}", ""
    return raw, ""

REQUIRED_MEMORY_FILES = (
    "README.md",
    "PACK.md",
    "MASTER_DESIGN.md",
    "EDGE_CASES.md",
    "CURRENT_STATUS.md",
    "DECISIONS.md",
    "HARNESS.md",
    "DISCORD_USAGE.md",
    "scripts/check_memory_schema.py",
    "CODEOWNERS",
)

# Loaded with official memory when present. Not required: the smoke fixture
# PACK-v1.3 @ 58b564e3 predates this file, and a missing snapshot must not
# fail the load or be treated as a second official truth.
OPTIONAL_MEMORY_FILES = (
    "REPLY_REFS.md",
)

PRODUCT_DOC_FILES = (
    "README.md",
    "docs/UNIFIED_BASELINE.md",
    "docs/OFFICIAL_STATUS.md",
    "docs/CICD_DESIGN.md",
)


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


# 代碼已入、記憶未確認自動排程。預設關閉，唔會自動開 ALIGN pull request。
# 只有呢個環境變數設成 1、true、on、yes 先至開啟。
STATUS_ALIGN_POLLER_ENV = "STATUS_ALIGN_POLLER_ENABLED"
_STATUS_ALIGN_POLLER_ON = frozenset({"1", "true", "on", "yes"})


def read_status_align_poller_enabled() -> bool:
    """讀自動排程開關。未設定、空白或其他值都係關閉。"""
    return _env(STATUS_ALIGN_POLLER_ENV).lower() in _STATUS_ALIGN_POLLER_ON


@dataclass(frozen=True)
class Config:
    memory_source: str = "github"  # github | local
    jiance_repo: str = DEFAULT_JIANCE_REPO
    jiance_ref: str = "main"
    jiance_memory_prefix: str = DEFAULT_JIANCE_MEMORY_PREFIX
    product_repo: str = DEFAULT_PRODUCT_REPO
    product_ref: str = "main"
    memory_local_root: Path | None = None
    llm_provider: str = "stub"
    vertex_project: str = ""
    vertex_location: str = ""
    vertex_model_fast: str = ""
    vertex_model_deep: str = ""
    vertex_thinking_level: str = "high"
    vertex_failover_projects: tuple[str, ...] = DEFAULT_VERTEX_FAILOVER_PROJECTS
    discord_guild_id: str = ""
    discord_forum_channel_id: str = ""
    discord_inspect_notify_channel_id: str = ""
    discord_pending_notify_channel_id: str = ""
    discord_usage_channel_id: str = ""
    discord_confirmer_user_id: str = ""
    # Unofficial GitHub↔Discord map. Empty bucket leaves the collector idle.
    # Writes are allowed only in Project B (fyp-a05-jiance-review).
    account_map_project: str = ""
    account_map_bucket: str = ""
    account_map_object: str = "unofficial/github-discord-map/v1.json"
    # 代碼已入、記憶未確認自動排程。預設關閉。
    status_align_poller_enabled: bool = False

    @staticmethod
    def from_env() -> "Config":
        root = _env("MEMORY_LOCAL_ROOT")
        if "JIANCE_MEMORY_PREFIX" in os.environ:
            prefix = memory_prefix(os.environ.get("JIANCE_MEMORY_PREFIX"))
        else:
            prefix = DEFAULT_JIANCE_MEMORY_PREFIX
        return Config(
            memory_source=_env("MEMORY_SOURCE", "github") or "github",
            jiance_repo=_env("JIANCE_REPO", DEFAULT_JIANCE_REPO) or DEFAULT_JIANCE_REPO,
            jiance_ref=_env("JIANCE_REF", "main") or "main",
            jiance_memory_prefix=prefix,
            product_repo=_env("PRODUCT_REPO", DEFAULT_PRODUCT_REPO) or DEFAULT_PRODUCT_REPO,
            product_ref=_env("PRODUCT_REF", "main") or "main",
            memory_local_root=Path(root) if root else None,
            llm_provider=_env("LLM_PROVIDER", "stub") or "stub",
            vertex_project=_env("VERTEX_PROJECT"),
            vertex_location=_env("VERTEX_LOCATION"),
            vertex_model_fast=_env("VERTEX_MODEL_FAST"),
            vertex_model_deep=_env("VERTEX_MODEL_DEEP"),
            vertex_thinking_level=_env("VERTEX_THINKING_LEVEL", "high") or "high",
            vertex_failover_projects=parse_vertex_failover_projects(
                os.environ.get("VERTEX_FAILOVER_PROJECTS")
                if "VERTEX_FAILOVER_PROJECTS" in os.environ
                else None,
                primary=_env("VERTEX_PROJECT"),
                use_default_if_unset=True,
            ),
            discord_guild_id=_env("DISCORD_GUILD_ID"),
            discord_forum_channel_id=_env("DISCORD_FORUM_CHANNEL_ID"),
            discord_inspect_notify_channel_id=_env("DISCORD_INSPECT_NOTIFY_CHANNEL_ID"),
            discord_pending_notify_channel_id=_env("DISCORD_PENDING_NOTIFY_CHANNEL_ID"),
            discord_usage_channel_id=_env("DISCORD_USAGE_CHANNEL_ID"),
            discord_confirmer_user_id=_env("DISCORD_CONFIRMER_USER_ID"),
            account_map_project=_env("GITHUB_DISCORD_MAP_PROJECT"),
            account_map_bucket=_env("GITHUB_DISCORD_MAP_BUCKET"),
            account_map_object=_env("GITHUB_DISCORD_MAP_OBJECT")
            or "unofficial/github-discord-map/v1.json",
            status_align_poller_enabled=read_status_align_poller_enabled(),
        )


def secret_from_env(name: str) -> str:
    """Read a secret from the process environment (injected by Secret Manager).

    Never log the return value.
    """
    return os.environ.get(name, "").strip()
