"""Interim guidance while a suggestion is pending (HARNESS.md §5, DEC-011).

The long can-do / copy-list now lives in the citation index
（暫行限制-高風險 / 暫行限制-普通，版本跟索引最新版）. Discord replies only keep the
required first-line header when a complete suggestion has entered pending.
This module does not weaken high-risk gates.
"""

from __future__ import annotations

from parking_review.high_risk import HighRiskResult
from parking_review.models import Suggestion

# Tests and schema still require this exact line on pending suggestion drafts.
HEADER = "呢個係暫行指引，官方記憶未改、尚未確認。"


def render(
    suggestion: Suggestion,
    risk: HighRiskResult,
    status_item_ref: str = "",
) -> str:
    """Return only the required header. Long AI copy-lists belong in the index."""
    del suggestion, risk, status_item_ref
    return HEADER
