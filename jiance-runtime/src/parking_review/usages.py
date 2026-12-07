"""Forum tag enum from DEC-007 / DISCORD_USAGE.md.

Discord is for chat. There is no current classmate forum usage.
Collect/confirm stays a confirmer action.

QUERY, FEASIBILITY, SUGGESTION, REVIEW_PR and EXPLAIN_CI stay on the enum
only so a leftover Discord tag can be redirected. They are not classmate
usages and must not be listed as current tags.
"""

from __future__ import annotations

from enum import Enum


class Usage(str, Enum):
    QUERY = "查詢／齋討論"
    FEASIBILITY = "可行性初探"
    SUGGESTION = "提交改動建議"
    REVIEW_PR = "請審查、準備入 main"
    EXPLAIN_CI = "解釋檢查失敗"


# No current classmate forum usage. Retired tags stay on the enum for leftover routing.
CLASSMATE_USAGES: tuple[Usage, ...] = ()
ALL_USAGES: tuple[Usage, ...] = CLASSMATE_USAGES
RETIRED_USAGES: tuple[Usage, ...] = (
    Usage.QUERY,
    Usage.FEASIBILITY,
    Usage.SUGGESTION,
    Usage.REVIEW_PR,
    Usage.EXPLAIN_CI,
)

# Official tag strings as they should appear on the forum.
TAG_ALIASES = {
    "查詢／齋討論": Usage.QUERY,
    "查詢/齋討論": Usage.QUERY,
    "查詢": Usage.QUERY,
    "齋討論": Usage.QUERY,
    "可行性初探": Usage.FEASIBILITY,
    "可行性": Usage.FEASIBILITY,
    "提交改動建議": Usage.SUGGESTION,
    "改動建議": Usage.SUGGESTION,
    "請審查、準備入 main": Usage.REVIEW_PR,
    "請審查、準備入main": Usage.REVIEW_PR,
    "請審查": Usage.REVIEW_PR,
    "解釋檢查失敗": Usage.EXPLAIN_CI,
    "解釋失敗": Usage.EXPLAIN_CI,
}


def parse_usage(raw: str | None) -> Usage | None:
    if not raw:
        return None
    text = raw.strip()
    if text in TAG_ALIASES:
        return TAG_ALIASES[text]
    for alias, usage in TAG_ALIASES.items():
        if alias in text:
            return usage
    return None
