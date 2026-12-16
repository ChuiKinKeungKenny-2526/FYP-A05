"""Isolated Cloud Demo scenario payloads and validation helpers (DEC-025).

This module is standalone and performs no network, Firestore, GCS, or BigQuery I/O.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from typing import Any

DEMO_SCENARIOS_COLLECTION = "demo_scenarios"
DEMO_REPORTS_COLLECTION = "demo_reports"
DEFAULT_DEMO_SCENARIO_ID = "default"
SCENARIO_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"
_SCENARIO_ID_RE = re.compile(SCENARIO_ID_PATTERN)


def validate_scenario_id(scenario_id: str) -> str:
    """Validate and return a safe Firestore document ID for ``demo_scenarios``."""
    if (
        not isinstance(scenario_id, str)
        or "/" in scenario_id
        or ".." in scenario_id
        or not _SCENARIO_ID_RE.fullmatch(scenario_id)
    ):
        raise ValueError("scenario_id must match ^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$ without '..' or '/'")
    return scenario_id


def _tag(
    *,
    tier: int,
    code: str,
    label: str,
    severity: str,
    detail: str,
) -> dict[str, Any]:
    return {
        "tier": tier,
        "code": code,
        "label": label,
        "severity": severity,
        "detail": detail,
        "is_demo": True,
    }


_DEFAULT_CARPARK_TAGS: dict[str, list[dict[str, Any]]] = {
    "CP_LANGHAM": [
        _tag(
            tier=1,
            code="DEMO_ENTRANCE_QUEUE",
            label="入口排長龍",
            severity="CRITICAL",
            detail="示範即時警告：近 15 分鐘上海街入口車龍延伸，建議預留排隊時間。",
        ),
        _tag(
            tier=2,
            code="TIGHT_BAYS",
            label="柱位偏窄",
            severity="WARNING",
            detail="示範場地特徵：部分轉角柱位較窄，七人車泊位時請留意兩側距離。",
        ),
        _tag(
            tier=3,
            code="DEMO_FREE_PARKING_2H",
            label="消費免費泊車2小時",
            severity="POSITIVE",
            detail="示範優惠／設施：同日場內電子消費滿指定金額可享 2 小時免費泊車。",
        ),
    ],
}

_DEFAULT_SLOT_TAGS: dict[str, list[dict[str, Any]]] = {
    "slot_0": [
        _tag(
            tier=1,
            code="DEMO_ENTRANCE_QUEUE",
            label="入口排長龍",
            severity="CRITICAL",
            detail="示範即時警告：首選停車場入口現時排隊緩慢。",
        ),
        _tag(
            tier=2,
            code="TIGHT_BAYS",
            label="柱位偏窄",
            severity="WARNING",
            detail="示範場地特徵：場內柱位距離較緊，大車須留神。",
        ),
        _tag(
            tier=3,
            code="DEMO_FREE_PARKING_2H",
            label="消費免費泊車2小時",
            severity="POSITIVE",
            detail="示範優惠／設施：憑場內商戶消費單據享 2 小時免費泊車。",
        ),
    ],
    "slot_1": [
        _tag(
            tier=1,
            code="DEMO_LANE_CONGESTION",
            label="通道擠塞",
            severity="CRITICAL",
            detail="示範即時警告：對開支路車流擠塞，入場時間或略增。",
        ),
        _tag(
            tier=2,
            code="STEEP_OR_NARROW_RAMP",
            label="斜路急彎",
            severity="WARNING",
            detail="示範場地特徵：地庫落斜彎位較急，低底盤車輛請慢駛。",
        ),
        _tag(
            tier=3,
            code="DEMO_EV_CHARGER_PLENTY",
            label="EV充電位充足",
            severity="POSITIVE",
            detail="示範優惠／設施：場內設有多個中速及快速電動車充電位。",
        ),
    ],
    "slot_2": [
        _tag(
            tier=1,
            code="DEMO_SUSPECTED_BLOCKED",
            label="疑似霸位",
            severity="CRITICAL",
            detail="示範即時警告：近期有司機回報部分車位疑被臨時雪糕筒佔用。",
        ),
        _tag(
            tier=2,
            code="LOW_HEIGHT_LIMIT",
            label="限高較低",
            severity="WARNING",
            detail="示範場地特徵：場內淨高約 1.9 米，高身客貨車入場前請先確認。",
        ),
        _tag(
            tier=3,
            code="DEMO_NIGHT_DISCOUNT",
            label="夜泊優惠時段",
            severity="POSITIVE",
            detail="示範優惠／設施：晚上 10 時後入場可享夜泊優惠收費。",
        ),
    ],
}

_DEFAULT_CONTEXT_OVERRIDE: dict[str, Any] = {
    "weather": "RAINING",
    "is_holiday": True,
    "label": "示範情境：雨天假日",
    "is_demo": True,
}


def build_default_demo_scenario(scenario_id: str = DEFAULT_DEMO_SCENARIO_ID) -> dict[str, Any]:
    """Return a fresh deep copy of the built-in 3-tier fallback demo scenario."""
    clean_id = validate_scenario_id(scenario_id)
    return {
        "scenario_id": clean_id,
        "is_demo": True,
        "source": "builtin_fallback",
        "context_override": copy.deepcopy(_DEFAULT_CONTEXT_OVERRIDE),
        "carpark_tags": copy.deepcopy(_DEFAULT_CARPARK_TAGS),
        "slot_tags": copy.deepcopy(_DEFAULT_SLOT_TAGS),
    }


def resolve_demo_scenario(
    scenario_id: str,
    firestore_doc: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Normalize a Firestore ``demo_scenarios`` doc or fall back to built-in 3-tier tags."""
    clean_id = validate_scenario_id(scenario_id)
    if isinstance(firestore_doc, Mapping) and len(firestore_doc) > 0:
        result: dict[str, Any] = copy.deepcopy(dict(firestore_doc))
        if not result.get("scenario_id"):
            result["scenario_id"] = clean_id
        result["is_demo"] = True
        result["source"] = "firestore"
        for group_key in ("carpark_tags", "slot_tags"):
            group = result.get(group_key)
            if isinstance(group, dict):
                for items in group.values():
                    if isinstance(items, list):
                        for item in items:
                            if isinstance(item, dict):
                                item["is_demo"] = True
        return result
    return build_default_demo_scenario(clean_id)
