"""Runtime configuration for Line B read-only Discord discussion bot."""

from __future__ import annotations

import os
from dataclasses import dataclass

PRODUCT_CLOUD_PROJECT = "total-velocity-507606-q2"
DEFAULT_PROJECT_B = "fyp-a05-jiance-review"
DEFAULT_STANDBY_PROJECT = "fyp-a05-jiance-standby"
DEFAULT_DOCS_REPO = "ChuiKinKeungKenny-2526/FYP-A05"
DEFAULT_DOCS_REF = "main"
DEFAULT_VERTEX_MODEL = "gemini-4-hydrogen"
DEFAULT_QA_LOG_PREFIX = "qa-logs"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def parse_channel_ids(raw: str | None) -> frozenset[str]:
    if not raw:
        return frozenset()
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def assert_not_product_cloud(project: str, label: str = "project") -> str:
    clean = (project or "").strip()
    if clean == PRODUCT_CLOUD_PROJECT or PRODUCT_CLOUD_PROJECT in clean:
        raise ValueError(f"refusing to target product cloud in {label}")
    return clean


@dataclass(frozen=True)
class BotConfig:
    allowed_channel_ids: frozenset[str] = frozenset()
    docs_repo: str = DEFAULT_DOCS_REPO
    docs_ref: str = DEFAULT_DOCS_REF
    docs_cache_ttl_s: int = 300
    vertex_primary_project: str = DEFAULT_PROJECT_B
    vertex_standby_project: str = DEFAULT_STANDBY_PROJECT
    vertex_model: str = DEFAULT_VERTEX_MODEL
    qa_log_gcs_bucket: str = ""
    qa_log_gcs_prefix: str = DEFAULT_QA_LOG_PREFIX
    qa_log_gcs_project: str = DEFAULT_PROJECT_B
    port: int = 8080

    @classmethod
    def from_env(cls) -> BotConfig:
        primary = assert_not_product_cloud(
            _env("VERTEX_PRIMARY_PROJECT", DEFAULT_PROJECT_B) or DEFAULT_PROJECT_B,
            "VERTEX_PRIMARY_PROJECT",
        )
        standby_raw = _env("VERTEX_STANDBY_PROJECT", DEFAULT_STANDBY_PROJECT)
        standby = (
            assert_not_product_cloud(standby_raw, "VERTEX_STANDBY_PROJECT")
            if standby_raw
            else ""
        )
        bucket = assert_not_product_cloud(_env("QA_LOG_GCS_BUCKET"), "QA_LOG_GCS_BUCKET")
        gcs_project = assert_not_product_cloud(
            _env("QA_LOG_GCS_PROJECT", DEFAULT_PROJECT_B) or DEFAULT_PROJECT_B,
            "QA_LOG_GCS_PROJECT",
        )
        try:
            ttl = max(10, int(_env("DOCS_CACHE_TTL_S", "300") or "300"))
        except ValueError:
            ttl = 300
        try:
            port = int(_env("PORT", "8080") or "8080")
        except ValueError:
            port = 8080
        return cls(
            allowed_channel_ids=parse_channel_ids(os.environ.get("ALLOWED_CHANNEL_IDS")),
            docs_repo=_env("DOCS_REPO", DEFAULT_DOCS_REPO) or DEFAULT_DOCS_REPO,
            docs_ref=_env("DOCS_REF", DEFAULT_DOCS_REF) or DEFAULT_DOCS_REF,
            docs_cache_ttl_s=ttl,
            vertex_primary_project=primary,
            vertex_standby_project=standby,
            vertex_model=_env("VERTEX_MODEL", DEFAULT_VERTEX_MODEL) or DEFAULT_VERTEX_MODEL,
            qa_log_gcs_bucket=bucket,
            qa_log_gcs_prefix=_env("QA_LOG_GCS_PREFIX", DEFAULT_QA_LOG_PREFIX) or DEFAULT_QA_LOG_PREFIX,
            qa_log_gcs_project=gcs_project,
            port=port,
        )
