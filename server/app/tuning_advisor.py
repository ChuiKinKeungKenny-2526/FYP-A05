"""Vertex AI tuning proposal advisor (strict Human-in-the-Loop).

Consumes the current ``ScoringConfigDocument``, a ``CanaryEvaluationResult``,
and hard governance bounds (``PARAM_BOUNDS`` / ``OVERLAY_DELTA_BOUNDS``), and
returns a validated ``TuningProposalReport``.

Safety guarantees:
1. This module NEVER holds a ``ScoringConfigStore`` or mutates live config.
2. ``TuningProposalReport.auto_applied`` is hardcoded to ``Literal[False]``.
3. Every AI-proposed weight delta and overlay delta is validated and clamped
   (or filtered out) against ``PARAM_BOUNDS`` / ``OVERLAY_DELTA_BOUNDS``, with
   every adjustment recorded in ``bounds_adjustments``.
4. When Vertex AI is disabled or fails, the advisor degrades cleanly to a
   deterministic heuristic proposal engine with zero crashes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from .config import Settings
from .scoring_config import (
    OVERLAY_DELTA_BOUNDS,
    PARAM_BOUNDS,
    ContextOverlayRule,
    ScoringConfigDocument,
    ScoringWeights,
)
from .tuning_scorecard import CanaryEvaluationResult

logger = logging.getLogger(__name__)

_METADATA_ACCESS_TOKEN_URL = (
    "http://metadata.google.internal/computeMetadata/v1/instance/"
    "service-accounts/default/token"
)
_RULE_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
_TIME_WINDOW_RE = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")
_VALID_RISK_LEVELS = frozenset({"LOW", "MEDIUM", "HIGH"})
_VALID_MATCHER_KEYS = ("district", "grid_id", "time_window", "weather_tag", "perk_mode")


class TuningProposalReport(BaseModel):
    """Structured Human-in-the-Loop tuning proposal report."""

    model_config = ConfigDict(extra="forbid")

    proposal_id: str = Field(min_length=1, max_length=64)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: Literal["vertex_ai", "heuristic_fallback"]
    summary_zh_hk: str = Field(min_length=1)
    proposed_weight_deltas: dict[str, float] = Field(default_factory=dict)
    proposed_overlays: list[ContextOverlayRule] = Field(default_factory=list)
    expected_impact: str = Field(min_length=1)
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    bounds_validated: bool = True
    bounds_adjustments: list[str] = Field(default_factory=list)
    auto_applied: Literal[False] = False
    based_on_verdict: Literal["PASS", "HOLD_INSUFFICIENT_DATA", "FAIL_AUTO_ROLLBACK"]
    active_version: str = Field(min_length=1, max_length=64)
    canary_version: str | None = Field(default=None, max_length=64)
    fallback_reason: str | None = Field(default=None, max_length=300)


class TuningAdvisorClient(Protocol):
    """Injectable client protocol for generating raw JSON tuning proposals."""

    def generate_proposal(self, prompt_payload: dict[str, Any]) -> dict[str, Any]: ...


def _default_urlopen(request: urllib.request.Request, timeout: float):
    return urllib.request.urlopen(request, timeout=timeout)


class VertexTuningAdvisorClient:
    """Vertex AI REST client matching ``voice_intent_service.GeminiRestClient``."""

    def __init__(
        self,
        settings: Settings,
        *,
        opener: Callable[[urllib.request.Request, float], Any] | None = None,
        token_provider: Callable[[], str] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._opener = opener if opener is not None else _default_urlopen
        self._token_provider = token_provider
        self._clock = clock
        self._token_lock = threading.Lock()
        self._cached_token: str | None = None
        self._token_expires_at: float = 0.0

    def _invalidate_token(self) -> None:
        with self._token_lock:
            self._cached_token = None
            self._token_expires_at = 0.0

    def _fetch_metadata_access_token(self) -> tuple[str, float]:
        request = urllib.request.Request(
            _METADATA_ACCESS_TOKEN_URL,
            headers={"Metadata-Flavor": "Google"},
            method="GET",
        )
        timeout = min(2.0, self._settings.voice_cloud_timeout_seconds)
        with self._opener(request, timeout) as response:
            raw = response.read().decode("utf-8")
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("GCP metadata token response must be a JSON object")
        raw_token = parsed.get("access_token")
        token = raw_token.strip() if isinstance(raw_token, str) else ""
        if not token:
            raise ValueError("GCP metadata server returned an empty access token")
        ttl = float(self._settings.vertex_token_cache_ttl_seconds)
        raw_expires_in = parsed.get("expires_in")
        if (
            not isinstance(raw_expires_in, bool)
            and isinstance(raw_expires_in, (int, float))
            and raw_expires_in > 0
        ):
            ttl = min(ttl, max(1.0, float(raw_expires_in) - 60.0))
        return token, ttl

    def _get_vertex_access_token(self) -> str:
        now = self._clock()
        with self._token_lock:
            if self._cached_token is not None and now < self._token_expires_at:
                return self._cached_token

        if self._token_provider is not None:
            raw_token = self._token_provider()
            token = raw_token.strip() if isinstance(raw_token, str) else ""
            if not token:
                raise RuntimeError("Vertex AI token_provider returned an empty token")
            ttl = float(self._settings.vertex_token_cache_ttl_seconds)
        else:
            token, ttl = self._fetch_metadata_access_token()

        with self._token_lock:
            self._cached_token = token
            self._token_expires_at = self._clock() + ttl
        return token

    def _generate_content_url(self) -> str:
        project_id = (self._settings.project_id or "").strip()
        if not project_id:
            raise ValueError("PROJECT_ID is required for Vertex AI tuning advisor")
        location = (self._settings.vertex_ai_location or "global").strip() or "global"
        model = self._settings.gemini_flash_lite_model
        if location == "global":
            return (
                f"https://aiplatform.googleapis.com/v1/projects/{project_id}"
                f"/locations/global/publishers/google/models/{model}:generateContent"
            )
        return (
            f"https://{location}-aiplatform.googleapis.com/v1/projects/{project_id}"
            f"/locations/{location}/publishers/google/models/{model}:generateContent"
        )

    def _post_json(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        raw = ""
        for attempt in range(2):
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._get_vertex_access_token()}",
            }
            request = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                with self._opener(request, self._settings.voice_cloud_timeout_seconds) as response:
                    raw = response.read().decode("utf-8")
                break
            except urllib.error.HTTPError as error:
                if error.code == 401 and attempt == 0:
                    self._invalidate_token()
                    continue
                raise
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("Vertex AI REST response must be a JSON object")
        return parsed

    def generate_proposal(self, prompt_payload: dict[str, Any]) -> dict[str, Any]:
        url = self._generate_content_url()
        instruction = (
            "You are a Hong Kong parking scoring-parameter tuning advisor. "
            "Analyze the active vs. canary 3-layer scorecard and current weights, then "
            "propose conservative, bounded adjustments for HUMAN REVIEW ONLY. "
            "Never suggest auto-applying changes. Output ONLY a JSON object with keys: "
            "summary_zh_hk (Traditional Chinese / HK Cantonese concise summary), "
            "proposed_weight_deltas (object mapping parameter name to numeric delta), "
            "proposed_overlays (array of overlay rules with rule_id, description, "
            "optional district/grid_id/time_window/weather_tag/perk_mode, deltas), "
            "expected_impact (string), and risk_level ('LOW'|'MEDIUM'|'HIGH'). "
            "Respect param_bounds and overlay_delta_bounds strictly."
        )
        payload: dict[str, Any] = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": instruction},
                        {"text": json.dumps(prompt_payload, ensure_ascii=False)},
                    ],
                }
            ],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }
        data = self._post_json(url, payload)
        candidates = data.get("candidates") or []
        if not candidates:
            raise ValueError("Vertex AI tuning advisor returned no candidates")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        if not parts or "text" not in parts[0]:
            raise ValueError("Vertex AI tuning advisor returned empty text part")
        parsed = json.loads(parts[0]["text"])
        if not isinstance(parsed, dict):
            raise ValueError("Vertex AI tuning advisor JSON output must be an object")
        return parsed


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(value)))


def _is_valid_time_window(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    match = _TIME_WINDOW_RE.fullmatch(value.strip())
    if not match:
        return False
    start_h, start_m, end_h, end_m = (int(part) for part in match.groups())
    return 0 <= start_h <= 23 and 0 <= start_m <= 59 and 0 <= end_h <= 23 and 0 <= end_m <= 59


def _sanitize_weight_deltas(
    raw_deltas: Any,
    active_weights: ScoringWeights,
    param_bounds: Mapping[str, tuple[float, float]],
    overlay_delta_bounds: Mapping[str, tuple[float, float]],
    adjustments: list[str],
) -> dict[str, float]:
    if not isinstance(raw_deltas, Mapping):
        if raw_deltas is not None:
            adjustments.append("Dropped non-object proposed_weight_deltas.")
        return {}

    active_map = active_weights.model_dump()
    candidate_values = dict(active_map)
    sanitized: dict[str, float] = {}

    for key, raw_value in raw_deltas.items():
        if not isinstance(key, str) or key not in param_bounds or key not in overlay_delta_bounds:
            adjustments.append(f"Dropped unknown weight parameter {key!r}.")
            continue
        if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
            adjustments.append(f"Dropped non-numeric delta for {key!r}.")
            continue
        delta = float(raw_value)
        if not math.isfinite(delta):
            adjustments.append(f"Dropped non-finite delta for {key!r}.")
            continue

        d_lo, d_hi = overlay_delta_bounds[key]
        step_clamped = _clamp(delta, d_lo, d_hi)
        if step_clamped != delta:
            adjustments.append(
                f"Clamped weight delta {key} from {delta} to {step_clamped} "
                f"(delta bounds [{d_lo}, {d_hi}])."
            )

        p_lo, p_hi = param_bounds[key]
        active_val = float(active_map[key])
        target_raw = active_val + step_clamped
        target_clamped = _clamp(target_raw, p_lo, p_hi)
        if target_clamped != target_raw:
            adjustments.append(
                f"Clamped target weight {key} from {target_raw} to {target_clamped} "
                f"(param bounds [{p_lo}, {p_hi}])."
            )

        final_delta = round(target_clamped - active_val, 4)
        candidate_values[key] = active_val + final_delta
        if final_delta != 0.0:
            sanitized[key] = final_delta

    # Preserve ordering invariant: stale_tier2_minutes >= stale_tier1_minutes.
    if candidate_values["stale_tier2_minutes"] < candidate_values["stale_tier1_minutes"]:
        lo2, hi2 = param_bounds["stale_tier2_minutes"]
        adjusted_t2 = _clamp(candidate_values["stale_tier1_minutes"], lo2, hi2)
        if adjusted_t2 < candidate_values["stale_tier1_minutes"]:
            candidate_values["stale_tier1_minutes"] = adjusted_t2
            sanitized["stale_tier1_minutes"] = round(
                adjusted_t2 - float(active_map["stale_tier1_minutes"]), 4
            )
            if sanitized["stale_tier1_minutes"] == 0.0:
                sanitized.pop("stale_tier1_minutes", None)
        candidate_values["stale_tier2_minutes"] = adjusted_t2
        sanitized["stale_tier2_minutes"] = round(
            adjusted_t2 - float(active_map["stale_tier2_minutes"]), 4
        )
        if sanitized["stale_tier2_minutes"] == 0.0:
            sanitized.pop("stale_tier2_minutes", None)
        adjustments.append(
            "Adjusted stale_tier1_minutes/stale_tier2_minutes to preserve tier2 >= tier1."
        )

    # Final validation guarantee via ScoringWeights.
    ScoringWeights.model_validate(candidate_values)
    return sanitized


def _sanitize_overlays(
    raw_overlays: Any,
    param_bounds: Mapping[str, tuple[float, float]],
    overlay_delta_bounds: Mapping[str, tuple[float, float]],
    adjustments: list[str],
) -> list[ContextOverlayRule]:
    if not isinstance(raw_overlays, list):
        if raw_overlays is not None:
            adjustments.append("Dropped non-list proposed_overlays.")
        return []

    seen_ids: set[str] = set()
    valid_rules: list[ContextOverlayRule] = []

    for idx, item in enumerate(raw_overlays):
        if not isinstance(item, Mapping):
            adjustments.append(f"Dropped non-object overlay at index {idx}.")
            continue

        rule_id = item.get("rule_id")
        if (
            not isinstance(rule_id, str)
            or not rule_id.strip()
            or len(rule_id.strip()) > 64
            or not _RULE_ID_RE.fullmatch(rule_id.strip())
        ):
            adjustments.append(f"Dropped overlay at index {idx} due to invalid rule_id.")
            continue
        clean_rule_id = rule_id.strip()
        if clean_rule_id in seen_ids:
            adjustments.append(f"Dropped duplicate overlay rule_id {clean_rule_id!r}.")
            continue

        matchers: dict[str, str] = {}
        for key in _VALID_MATCHER_KEYS:
            val = item.get(key)
            if val is None:
                continue
            if not isinstance(val, str) or not val.strip():
                adjustments.append(
                    f"Dropped invalid matcher {key!r} on overlay {clean_rule_id!r}."
                )
                continue
            stripped = val.strip()
            if key == "time_window" and not _is_valid_time_window(stripped):
                adjustments.append(
                    f"Dropped invalid time_window {stripped!r} on overlay {clean_rule_id!r}."
                )
                continue
            matchers[key] = stripped

        if not matchers:
            adjustments.append(
                f"Dropped overlay {clean_rule_id!r} because no valid matchers remained."
            )
            continue

        raw_deltas = item.get("deltas")
        if not isinstance(raw_deltas, Mapping):
            adjustments.append(
                f"Dropped overlay {clean_rule_id!r} because deltas is not an object."
            )
            continue

        cleaned_deltas: dict[str, float] = {}
        for key, raw_delta in raw_deltas.items():
            if not isinstance(key, str) or key not in param_bounds or key not in overlay_delta_bounds:
                adjustments.append(
                    f"Dropped unknown overlay delta key {key!r} on {clean_rule_id!r}."
                )
                continue
            if isinstance(raw_delta, bool) or not isinstance(raw_delta, (int, float)):
                adjustments.append(
                    f"Dropped non-numeric overlay delta {key!r} on {clean_rule_id!r}."
                )
                continue
            delta = float(raw_delta)
            if not math.isfinite(delta):
                adjustments.append(
                    f"Dropped non-finite overlay delta {key!r} on {clean_rule_id!r}."
                )
                continue
            d_lo, d_hi = overlay_delta_bounds[key]
            clamped = _clamp(delta, d_lo, d_hi)
            if clamped != delta:
                adjustments.append(
                    f"Clamped overlay {clean_rule_id}.{key} from {delta} to {clamped} "
                    f"(delta bounds [{d_lo}, {d_hi}])."
                )
            rounded = round(clamped, 4)
            if rounded != 0.0:
                cleaned_deltas[key] = rounded

        if not cleaned_deltas:
            adjustments.append(
                f"Dropped overlay {clean_rule_id!r} because no valid non-zero deltas remained."
            )
            continue

        description = item.get("description")
        clean_desc = str(description).strip()[:200] if isinstance(description, str) else ""
        enabled = bool(item.get("enabled", True)) if isinstance(item.get("enabled", True), bool) else True

        try:
            rule = ContextOverlayRule.model_validate(
                {
                    "rule_id": clean_rule_id,
                    "description": clean_desc,
                    "enabled": enabled,
                    **matchers,
                    "deltas": cleaned_deltas,
                }
            )
        except Exception as error:  # noqa: BLE001 - filter out any residual invalid rule
            adjustments.append(f"Dropped overlay {clean_rule_id!r}: {error}")
            continue

        seen_ids.add(clean_rule_id)
        valid_rules.append(rule)

    return valid_rules


def sanitize_proposal_payload(
    raw: Mapping[str, Any],
    *,
    active_weights: ScoringWeights,
    param_bounds: Mapping[str, tuple[float, float]] = PARAM_BOUNDS,
    overlay_delta_bounds: Mapping[str, tuple[float, float]] = OVERLAY_DELTA_BOUNDS,
) -> tuple[dict[str, float], list[ContextOverlayRule], str, str, Literal["LOW", "MEDIUM", "HIGH"], list[str]]:
    """Validate and clamp an untrusted proposal dict against hard bounds."""
    adjustments: list[str] = []

    deltas = _sanitize_weight_deltas(
        raw.get("proposed_weight_deltas"),
        active_weights,
        param_bounds,
        overlay_delta_bounds,
        adjustments,
    )
    overlays = _sanitize_overlays(
        raw.get("proposed_overlays"),
        param_bounds,
        overlay_delta_bounds,
        adjustments,
    )

    raw_summary = raw.get("summary_zh_hk")
    summary = (
        raw_summary.strip()
        if isinstance(raw_summary, str) and raw_summary.strip()
        else "已產生經邊界檢查嘅調參建議，請人工審閱後再決定是否更新。"
    )

    raw_impact = raw.get("expected_impact")
    impact = (
        raw_impact.strip()
        if isinstance(raw_impact, str) and raw_impact.strip()
        else "Conservative bounded parameter adjustment awaiting human review."
    )

    raw_risk = str(raw.get("risk_level") or "MEDIUM").strip().upper()
    risk_level: Literal["LOW", "MEDIUM", "HIGH"] = (
        raw_risk if raw_risk in _VALID_RISK_LEVELS else "MEDIUM"  # type: ignore[assignment]
    )
    if raw_risk not in _VALID_RISK_LEVELS and raw.get("risk_level") is not None:
        adjustments.append(
            f"Normalized unrecognized risk_level {raw.get('risk_level')!r} to 'MEDIUM'."
        )

    return deltas, overlays, summary, impact, risk_level, adjustments


def build_heuristic_proposal(
    *,
    config_doc: ScoringConfigDocument,
    evaluation: CanaryEvaluationResult,
) -> dict[str, Any]:
    """Deterministic rule-based fallback proposal engine (zero external calls)."""
    verdict = evaluation.verdict
    deltas = evaluation.deltas
    codes = {violation.code for violation in evaluation.triggered_guardrails}

    if verdict == "HOLD_INSUFFICIENT_DATA":
        return {
            "summary_zh_hk": (
                "目前對照組或實驗組樣本數不足（或未接通 BigQuery 評分卡數據），"
                "建議先維持現行參數，繼續收集足夠行程數據後再評估。"
            ),
            "proposed_weight_deltas": {},
            "proposed_overlays": [],
            "expected_impact": "No parameter change recommended until minimum sample size is reached.",
            "risk_level": "LOW",
        }

    if verdict == "PASS":
        return {
            "summary_zh_hk": (
                f"Canary 版本（{evaluation.canary_metrics.config_version if evaluation.canary_metrics else 'canary'}）"
                "已通過全部三層護欄！建議人工覆核後才小步擴大流量或提升為正式版本。"
            ),
            "proposed_weight_deltas": {},
            "proposed_overlays": [],
            "expected_impact": (
                "Current Canary shows healthier post-hoc vacancy hit rate and lower reroute/bad rates; "
                "safe for manual promotion review."
            ),
            "risk_level": "LOW",
        }

    # FAIL_AUTO_ROLLBACK: derive conservative corrective deltas from triggered guardrails.
    proposed_deltas: dict[str, float] = {}
    proposed_overlays: list[dict[str, Any]] = []

    if (
        "POST_HOC_VACANCY_HIT_DROP" in codes
        or "CROWD_FULL_RATE_SPIKE" in codes
        or "BAD_RATE_REGRESSION" in codes
    ):
        proposed_deltas["w_vac"] = 5.0
        proposed_deltas["crowd_report_single_penalty"] = 5.0
        proposed_deltas["stale_tier1_minutes"] = -2.0

    if "MID_TRIP_REROUTE_SPIKE" in codes or "RANK1_ACCEPTANCE_DROP" in codes:
        proposed_deltas["w_dist"] = 5.0
        proposed_deltas["detour_penalty_per_minute"] = 1.5

    if deltas is not None and deltas.perk_invalid_rate_delta > 0.03:
        proposed_deltas["perk_bonus_points"] = -3.0

    if "POST_HOC_VACANCY_HIT_DROP" in codes or "CROWD_FULL_RATE_SPIKE" in codes:
        proposed_overlays.append(
            {
                "rule_id": "peak_vacancy_guard",
                "description": "繁忙時間加強空位權重同過時資料懲罰（建議人工審核）",
                "time_window": "17:30-20:00",
                "deltas": {
                    "w_vac": 5.0,
                    "crowd_report_single_penalty": 5.0,
                },
            }
        )

    triggered_text = "、".join(sorted(codes)) if codes else "多項指標轉差"
    return {
        "summary_zh_hk": (
            f"Canary 觸發護欄（{triggered_text}），建議即時關閉 Canary 並回退至 {config_doc.active_version}。"
            "下方已列出保守嘅修正建議（純提案、唔會自動套用），請人工審核後再重新開小流量測試。"
        ),
        "proposed_weight_deltas": proposed_deltas,
        "proposed_overlays": proposed_overlays,
        "expected_impact": (
            "Prioritizes real-time vacancy reliability, penalizes stale/crowded carparks sooner, "
            "and reins in excessive detours to restore bad_rate and post-hoc vacancy hit rate."
        ),
        "risk_level": "HIGH",
    }


def _build_prompt_payload(
    *,
    config_doc: ScoringConfigDocument,
    evaluation: CanaryEvaluationResult,
    param_bounds: Mapping[str, tuple[float, float]],
    overlay_delta_bounds: Mapping[str, tuple[float, float]],
) -> dict[str, Any]:
    return {
        "active_version": config_doc.active_version,
        "canary_version": config_doc.canary_version,
        "active_weights": config_doc.active_weights.model_dump(),
        "active_overlays": [rule.model_dump() for rule in config_doc.overlays],
        "scorecard_evaluation": evaluation.model_dump(mode="json"),
        "param_bounds": {k: {"min": lo, "max": hi} for k, (lo, hi) in param_bounds.items()},
        "overlay_delta_bounds": {
            k: {"min": lo, "max": hi} for k, (lo, hi) in overlay_delta_bounds.items()
        },
    }


class TuningAdvisor:
    """Read-only tuning proposal engine with Vertex AI + safe heuristic fallback."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: TuningAdvisorClient | None = None,
        vertex_enabled: bool | None = None,
        param_bounds: Mapping[str, tuple[float, float]] = PARAM_BOUNDS,
        overlay_delta_bounds: Mapping[str, tuple[float, float]] = OVERLAY_DELTA_BOUNDS,
    ) -> None:
        self._settings = settings
        self._client = client
        self._param_bounds = dict(param_bounds)
        self._overlay_delta_bounds = dict(overlay_delta_bounds)
        if vertex_enabled is not None:
            self._vertex_enabled = vertex_enabled
        elif client is not None:
            self._vertex_enabled = True
        else:
            self._vertex_enabled = (
                settings.voice_cloud_enabled
                and settings.voice_cloud_provider == "vertex_ai"
                and bool((settings.project_id or "").strip())
            )

    def _get_client(self) -> TuningAdvisorClient:
        if self._client is not None:
            return self._client
        return VertexTuningAdvisorClient(self._settings)

    async def propose(
        self,
        *,
        config_doc: ScoringConfigDocument,
        evaluation: CanaryEvaluationResult,
    ) -> TuningProposalReport:
        proposal_id = f"prop-{uuid.uuid4().hex[:12]}"
        source: Literal["vertex_ai", "heuristic_fallback"] = "heuristic_fallback"
        fallback_reason: str | None = None
        raw_payload: Mapping[str, Any]

        if self._vertex_enabled:
            prompt_payload = _build_prompt_payload(
                config_doc=config_doc,
                evaluation=evaluation,
                param_bounds=self._param_bounds,
                overlay_delta_bounds=self._overlay_delta_bounds,
            )
            try:
                client = self._get_client()
                raw_result = await asyncio.to_thread(client.generate_proposal, prompt_payload)
                if not isinstance(raw_result, Mapping):
                    raise ValueError("Tuning advisor client returned a non-object payload")
                raw_payload = raw_result
                source = "vertex_ai"
            except Exception as error:  # noqa: BLE001 - graceful fallback required
                logger.warning("Vertex AI tuning advisor failed; falling back to heuristic: %s", error)
                fallback_reason = f"{type(error).__name__}: {error}"[:300]
                raw_payload = build_heuristic_proposal(
                    config_doc=config_doc, evaluation=evaluation
                )
        else:
            fallback_reason = "vertex_ai_disabled"
            raw_payload = build_heuristic_proposal(
                config_doc=config_doc, evaluation=evaluation
            )

        deltas, overlays, summary, impact, risk_level, adjustments = sanitize_proposal_payload(
            raw_payload,
            active_weights=config_doc.active_weights,
            param_bounds=self._param_bounds,
            overlay_delta_bounds=self._overlay_delta_bounds,
        )

        return TuningProposalReport(
            proposal_id=proposal_id,
            generated_at=datetime.now(UTC),
            source=source,
            summary_zh_hk=summary,
            proposed_weight_deltas=deltas,
            proposed_overlays=overlays,
            expected_impact=impact,
            risk_level=risk_level,
            bounds_validated=True,
            bounds_adjustments=adjustments,
            auto_applied=False,
            based_on_verdict=evaluation.verdict,
            active_version=config_doc.active_version,
            canary_version=config_doc.canary_version,
            fallback_reason=fallback_reason,
        )
