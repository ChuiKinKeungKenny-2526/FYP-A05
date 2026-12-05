"""Programmatic high-risk path screening (HARNESS.md §6, PACK.md hard rule 1).

A hit forces high-risk. A miss does not mean ordinary: the AI may still upgrade.
This module never writes official memory or the product cloud.
"""

from __future__ import annotations

import re

from parking_review.models import HighRiskResult

# Examples from HARNESS §6 mapped onto common paths and keywords.
# This is not a second high-risk list; it implements the official categories.
RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "資料攝取／排程",
        re.compile(
            r"(ingestion\.tf|parking-data-ingest|ingestion_enabled|"
            r"ingest(ion)?[_-]?(schedule|image|sa|service.?account)?|"
            r"擷取|攝取)",
            re.I,
        ),
    ),
    (
        "密鑰",
        re.compile(
            r"(secret.?manager|backend_secret_reload_ts|\.tfvars|"
            r"local\.properties|api[_-]?key|service.?account.?key|"
            r"密鑰|密碼|token\.json)",
            re.I,
        ),
    ),
    (
        "Artifact Registry hkparking／正式服務映像",
        re.compile(
            r"(hkparking|artifact.?registry|映像庫|映像釘值|image.?digest|"
            r"backend.?image)",
            re.I,
        ),
    ),
    (
        "正式 Cloud Run 映像、流量或修訂",
        re.compile(
            r"(cloud.?run|gcloud run|run\.googleapis|traffic|revision|"
            r"Ready\s*=\s*False|正式.?修訂)",
            re.I,
        ),
    ),
    (
        "公開 API 或已拍板架構契約",
        re.compile(
            r"(openapi|swagger|docs/api|公開.?API|api.?契約|破壞.?契約)",
            re.I,
        ),
    ),
    (
        "密鑰抹除類",
        re.compile(r"(密鑰抹除|外殼被刪|映像庫被重建|secret.?recreat)", re.I),
    ),
    (
        "Terraform 可能拆掉擷取或重建高風險資源",
        re.compile(
            r"(ingestion_enabled\s*=\s*false|prevent_destroy|force.?destroy|"
            r"terraform destroy|拆掉擷取)",
            re.I,
        ),
    ),
]


# Assurances such as「唔改密鑰」must not themselves trip the 密鑰/密碼 keyword.
# Pattern: negation + optional 會 + optional 改/郁/動/涉及/觸及 + 密鑰/密碼,
# including close variants (唔好/不好, 沒有/冇, simplified forms).
_SECRET_NEGATION_RE = re.compile(
    r"(?:並不|並非|并不|并非|没有|沒有|并未|並未|唔好|不好|唔使|不必|"
    r"[唔不没沒冇勿別别])"
    r"(?:會|会)?"
    r"(?:改|更改|更動|更动|郁|動|动|涉及|觸及|触及|觸碰|触碰|碰到)?"
    r"(?:任何|所有|呢啲|這些|这些)?"
    r"(?:密鑰|密钥|密碼|密码)"
)


def _mask_negated_secret_mentions(text: str) -> str:
    return _SECRET_NEGATION_RE.sub(" ", text)


def screen_paths(
    paths: list[str] | None = None,
    diff_text: str = "",
    extra_text: str = "",
) -> HighRiskResult:
    corpus_parts = list(paths or [])
    if diff_text:
        corpus_parts.append(diff_text)
    if extra_text:
        corpus_parts.append(extra_text)
    corpus = "\n".join(corpus_parts)
    if not corpus.strip():
        return HighRiskResult(forced=False)

    # Only the 密鑰 keyword rule searches the masked corpus. Technical hits
    # such as secret-manager or token.json remain visible after masking.
    secret_corpus = _mask_negated_secret_mentions(corpus)
    reasons: list[str] = []
    hits: list[str] = []
    lowered_paths = [p.strip() for p in (paths or []) if p and p.strip()]
    for label, pattern in RULES:
        search_text = secret_corpus if label == "密鑰" else corpus
        if pattern.search(search_text):
            reasons.append(label)
            for p in lowered_paths:
                path_text = _mask_negated_secret_mentions(p) if label == "密鑰" else p
                if pattern.search(path_text):
                    hits.append(p)
    # unique, stable order
    dedup_reasons = list(dict.fromkeys(reasons))
    dedup_hits = list(dict.fromkeys(hits))
    return HighRiskResult(
        forced=bool(dedup_reasons),
        reasons=dedup_reasons,
        paths_hit=dedup_hits,
    )
