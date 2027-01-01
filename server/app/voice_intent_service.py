"""Three-layer 'Python Sandwich' Cantonese voice intent router.

Layer 1: Python pre-filter (input/audio validation + high-precision Cantonese rules, 0 AI cost).
Layer 2: Cloud AI router (Gemini Decision 2 Decisions API for active confirmations in
         vertex_ai mode, with generateContent fallback; Gemini 3.1 Flash-Lite for
         free-form utterances/audio). Disabled by default via Settings.voice_cloud_enabled.
Layer 3: Python post-execution (utility dataset lookup + hardcoded risk policy + zh-HK TTS).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from .config import Settings
from .utility_lookup import UtilityLookupService
from .voice_intent_schema import (
    DECISION_2_OPTIONS,
    DEFAULT_CONFIRM_TTL_SECONDS,
    MAX_AUDIO_BYTES,
    MAX_AUDIO_DURATION_SECONDS,
    UTILITY_INTENTS,
    PendingConfirmContext,
    SourceLayer,
    VoiceIntent,
    VoiceIntentRequest,
    VoiceIntentResponse,
    get_intent_policy,
)

logger = logging.getLogger(__name__)

_MAX_BASE64_CHARS = 400_000
_METADATA_ACCESS_TOKEN_URL = (
    "http://metadata.google.internal/computeMetadata/v1/instance/"
    "service-accounts/default/token"
)
_ALLOWED_AUDIO_MIME_PREFIX = "audio/"
_ALLOWED_AUDIO_MIME_TYPES = frozenset(
    {
        "audio/aac",
        "audio/flac",
        "audio/m4a",
        "audio/mp3",
        "audio/mp4",
        "audio/mpeg",
        "audio/ogg",
        "audio/opus",
        "audio/wav",
        "audio/webm",
        "audio/x-m4a",
        "audio/x-wav",
    }
)
# Vertex AI Decisions API (Preview) accepts these audio MIME types on multimodal blocks.
_DECISIONS_AUDIO_MIME_ALIASES = {
    "audio/aac": "audio/x-aac",
    "audio/x-wav": "audio/wav",
    "audio/x-m4a": "audio/m4a",
}
_DECISIONS_SUPPORTED_AUDIO_MIME_TYPES = frozenset(
    {
        "audio/x-aac",
        "audio/flac",
        "audio/mp3",
        "audio/m4a",
        "audio/mpeg",
        "audio/mpga",
        "audio/mp4",
        "audio/ogg",
        "audio/pcm",
        "audio/wav",
        "audio/webm",
    }
)
_VERTEX_DECISIONS_CRITERIA: dict[str, str] = {
    "CONFIRM_YES": "Driver agrees or confirms to divert to the suggested target",
    "CONFIRM_NO": "Driver explicitly declines, refuses to divert, or asks to stay on the original route",
    "NEXT_OPTION": (
        "Driver wants another or the next recommendation, such as switching to a second "
        "car park or looking at other choices"
    ),
    "CANCEL": (
        "Driver wants to cancel the whole operation or request, such as cancelling "
        "everything or saying they no longer need the search"
    ),
    "UNRELATED": (
        "Cabin chitchat, remarks about weather/traffic/traffic lights, background speech, "
        "or anything unrelated to the pending confirmation"
    ),
}


class VoiceIntentValidationError(ValueError):
    """Raised when Layer 1 rejects malformed or oversized request input (HTTP 400)."""


@dataclass(frozen=True)
class Decision2Result:
    choice: str
    confidence: float | None = None


@dataclass(frozen=True)
class FlashLiteResult:
    intent: str
    destination_name: str | None = None
    confidence: float | None = None
    is_chitchat_or_noise: bool = False


class VoiceCloudClient(Protocol):
    def classify_confirmation(
        self,
        *,
        text: str | None,
        audio_base64: str | None,
        audio_mime_type: str,
        pending: PendingConfirmContext,
    ) -> Decision2Result: ...

    def classify_utterance(
        self,
        *,
        text: str | None,
        audio_base64: str | None,
        audio_mime_type: str,
    ) -> FlashLiteResult: ...


def _default_urlopen(request: urllib.request.Request, timeout: float):
    return urllib.request.urlopen(request, timeout=timeout)


class GeminiRestClient:
    """Thin stdlib urllib client for AI Studio and Vertex AI Gemini REST APIs."""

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

    @property
    def _is_vertex_ai(self) -> bool:
        return self._settings.voice_cloud_provider == "vertex_ai"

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

    def _vertex_project_and_location(self) -> tuple[str, str]:
        project_id = (self._settings.project_id or "").strip()
        if not project_id:
            raise ValueError("PROJECT_ID is required when voice_cloud_provider='vertex_ai'")
        location = (self._settings.vertex_ai_location or "global").strip() or "global"
        return project_id, location

    def _vertex_decisions_url(self) -> str:
        """Vertex AI Decisions API URL. Single-region locations route to global."""
        project_id, location = self._vertex_project_and_location()
        if location == "us":
            return (
                f"https://aiplatform.us.rep.googleapis.com/v1beta1/projects/{project_id}"
                "/locations/us/decisions"
            )
        if location == "eu":
            return (
                f"https://aiplatform.eu.rep.googleapis.com/v1beta1/projects/{project_id}"
                "/locations/eu/decisions"
            )
        return (
            f"https://aiplatform.googleapis.com/v1beta1/projects/{project_id}"
            "/locations/global/decisions"
        )

    def _generate_content_url(self, model: str) -> str:
        if self._is_vertex_ai:
            project_id, location = self._vertex_project_and_location()
            if location == "global":
                return (
                    f"https://aiplatform.googleapis.com/v1/projects/{project_id}"
                    f"/locations/global/publishers/google/models/{model}:generateContent"
                )
            return (
                f"https://{location}-aiplatform.googleapis.com/v1/projects/{project_id}"
                f"/locations/{location}/publishers/google/models/{model}:generateContent"
            )
        base_url = self._settings.gemini_api_base_url.rstrip("/")
        return f"{base_url}/models/{model}:generateContent"

    def _build_auth_headers(self) -> dict[str, str]:
        if self._is_vertex_ai:
            return {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._get_vertex_access_token()}",
            }
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self._settings.gemini_api_key,
        }

    def _post_json(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        max_attempts = 2 if self._is_vertex_ai else 1
        raw = ""
        for attempt in range(max_attempts):
            headers = self._build_auth_headers()
            request = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                with self._opener(request, self._settings.voice_cloud_timeout_seconds) as response:
                    raw = response.read().decode("utf-8")
                break
            except urllib.error.HTTPError as error:
                if self._is_vertex_ai and error.code == 401 and attempt == 0:
                    self._invalidate_token()
                    continue
                raise
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("Gemini REST response must be a JSON object")
        return parsed

    @staticmethod
    def _extract_generate_content_json(data: dict[str, Any], *, label: str) -> dict[str, Any]:
        candidates = data.get("candidates") or []
        if not candidates:
            raise ValueError(f"{label} returned no candidates")
        content_parts = (candidates[0].get("content") or {}).get("parts") or []
        if not content_parts or "text" not in content_parts[0]:
            raise ValueError(f"{label} returned empty text part")
        parsed = json.loads(content_parts[0]["text"])
        if not isinstance(parsed, dict):
            raise ValueError(f"{label} JSON output must be an object")
        return parsed

    @staticmethod
    def _parse_optional_confidence(raw_conf: Any) -> float | None:
        if not isinstance(raw_conf, bool) and isinstance(raw_conf, (int, float)):
            return float(raw_conf)
        return None

    @staticmethod
    def _confirmation_context_note(pending: PendingConfirmContext) -> str:
        return (
            "You are a confirmation classifier for a Hong Kong Cantonese driving copilot. "
            f"Pending confirmation intent={pending.intent.value}"
            + (f", target={pending.target_name}" if pending.target_name else "")
            + ". Choose the driver's response to the pending diversion/navigation "
            "confirmation prompt. "
            "Only choose CONFIRM_NO when the driver explicitly declines, refuses to divert, "
            "or asks to stay on the original route (e.g., 唔去、唔要、繼續原路). "
            "Choose NEXT_OPTION when the driver wants another or the next recommendation "
            "(e.g., 換第二個場、睇吓其他選擇). "
            "Choose CANCEL when the driver wants to cancel the whole operation or request "
            "(e.g., 取消晒、唔使搵). "
            "If the utterance is cabin chitchat, remarks about weather/traffic/traffic lights "
            "(e.g., 哇前面紅綠燈塞死晒), background speech, or anything unrelated to the "
            "pending confirmation, you MUST choose UNRELATED."
        )

    @staticmethod
    def _decisions_audio_mime(audio_mime_type: str) -> str | None:
        mime_base = audio_mime_type.split(";", 1)[0].strip().lower() or "audio/webm"
        mapped = _DECISIONS_AUDIO_MIME_ALIASES.get(mime_base, mime_base)
        if mapped in _DECISIONS_SUPPORTED_AUDIO_MIME_TYPES:
            return mapped
        return None

    def _classify_confirmation_generate_content(
        self,
        *,
        text: str | None,
        audio_base64: str | None,
        audio_mime_type: str,
        pending: PendingConfirmContext,
    ) -> Decision2Result:
        url = self._generate_content_url(self._settings.gemini_flash_lite_model)
        context_note = (
            self._confirmation_context_note(pending) + " Only return the strict JSON schema."
        )
        parts: list[dict[str, Any]] = [{"text": context_note}]
        if text:
            parts.append({"text": f"Driver reply: {text}"})
        if audio_base64:
            parts.append(
                {
                    "inlineData": {
                        "mimeType": audio_mime_type,
                        "data": audio_base64,
                    }
                }
            )
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0.0,
                "thinkingConfig": {"thinkingBudget": 0},
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "OBJECT",
                    "properties": {
                        "choice": {
                            "type": "STRING",
                            "enum": list(DECISION_2_OPTIONS),
                        },
                        "confidence": {
                            "type": "NUMBER",
                        },
                    },
                    "required": ["choice"],
                },
            },
        }
        data = self._post_json(url, payload)
        parsed = self._extract_generate_content_json(data, label="Vertex AI confirmation")
        raw_choice = str(parsed.get("choice") or "UNRELATED")
        choice = raw_choice if raw_choice in DECISION_2_OPTIONS else "UNRELATED"
        return Decision2Result(
            choice=choice,
            confidence=self._parse_optional_confidence(parsed.get("confidence")),
        )

    def _classify_confirmation_vertex_decisions(
        self,
        *,
        text: str | None,
        audio_base64: str | None,
        audio_mime_type: str,
        pending: PendingConfirmContext,
    ) -> Decision2Result:
        context_note = self._confirmation_context_note(pending)
        decisions_mime: str | None = None
        if audio_base64:
            decisions_mime = self._decisions_audio_mime(audio_mime_type)
            if decisions_mime is None:
                raise ValueError("audio mime type is not supported by Vertex AI Decisions API")

        # Text-only uses the verified string `input`. Audio uses the official
        # multimodal content-block array (`type`/`text`/`mime_type`/`data`).
        if audio_base64:
            input_payload: str | list[dict[str, Any]] = [{"type": "text", "text": context_note}]
            if text:
                input_payload.append({"type": "text", "text": f"Driver reply: {text}"})
            input_payload.append(
                {
                    "type": "audio",
                    "mime_type": decisions_mime,
                    "data": audio_base64,
                }
            )
        else:
            input_payload = context_note
            if text:
                input_payload = f"{context_note} Driver reply: {text}"

        payload: dict[str, Any] = {
            "model": self._settings.gemini_decision_model,
            "input": input_payload,
            "questions": {
                "confirmation": {
                    "type": "choice",
                    "instructions": context_note,
                    "criteria": dict(_VERTEX_DECISIONS_CRITERIA),
                }
            },
        }
        data = self._post_json(self._vertex_decisions_url(), payload)
        answers = data.get("answers")
        if not isinstance(answers, dict) or not answers:
            raise ValueError("Vertex AI Decisions API returned empty answers")
        answer = answers.get("confirmation")
        if not isinstance(answer, dict):
            raise ValueError("Vertex AI Decisions API returned no confirmation answer")
        raw_choice = str(answer.get("choice") or "")
        if raw_choice not in _VERTEX_DECISIONS_CRITERIA:
            raise ValueError("Vertex AI Decisions API returned an unexpected confirmation choice")
        return Decision2Result(
            choice=raw_choice,
            confidence=self._parse_optional_confidence(answer.get("confidence")),
        )

    def classify_confirmation(
        self,
        *,
        text: str | None,
        audio_base64: str | None,
        audio_mime_type: str,
        pending: PendingConfirmContext,
    ) -> Decision2Result:
        if self._is_vertex_ai:
            can_use_decisions = True
            if audio_base64 and self._decisions_audio_mime(audio_mime_type) is None:
                can_use_decisions = False
                logger.warning(
                    "Vertex AI Decisions API does not support this confirmation audio type; "
                    "falling back to generateContent"
                )
            if can_use_decisions:
                try:
                    return self._classify_confirmation_vertex_decisions(
                        text=text,
                        audio_base64=audio_base64,
                        audio_mime_type=audio_mime_type,
                        pending=pending,
                    )
                except urllib.error.HTTPError as error:
                    logger.warning(
                        "Vertex AI Decisions API confirmation HTTP error: status=%s; "
                        "falling back to generateContent",
                        error.code,
                    )
                except Exception as error:
                    logger.warning(
                        "Vertex AI Decisions API confirmation failed (%s); "
                        "falling back to generateContent",
                        type(error).__name__,
                    )
            return self._classify_confirmation_generate_content(
                text=text,
                audio_base64=audio_base64,
                audio_mime_type=audio_mime_type,
                pending=pending,
            )

        base_url = self._settings.gemini_api_base_url.rstrip("/")
        url = f"{base_url}/decisions"

        input_items: list[dict[str, Any]] = []
        context_note = (
            f"Pending confirmation intent={pending.intent.value}"
            + (f", target={pending.target_name}" if pending.target_name else "")
            + ". Classify the driver's Hong Kong Cantonese reply."
        )
        input_items.append({"type": "text", "text": context_note})
        if text:
            input_items.append({"type": "text", "text": f"Driver reply: {text}"})
        if audio_base64:
            input_items.append(
                {
                    "type": "audio",
                    "mime_type": audio_mime_type,
                    "data": audio_base64,
                }
            )

        payload = {
            "model": self._settings.gemini_decision_model,
            "input": input_items,
            "questions": {
                "confirmation": {
                    "type": "choice",
                    "instructions": (
                        "Choose the driver's response to the pending diversion/navigation "
                        "confirmation prompt."
                    ),
                    "options": list(DECISION_2_OPTIONS),
                }
            },
        }
        data = self._post_json(url, payload)
        answer = (data.get("answers") or {}).get("confirmation") or {}
        choice = str(answer.get("choice") or "UNRELATED")
        raw_conf = answer.get("confidence")
        confidence = (
            float(raw_conf)
            if not isinstance(raw_conf, bool) and isinstance(raw_conf, (int, float))
            else None
        )
        return Decision2Result(choice=choice, confidence=confidence)

    def classify_utterance(
        self,
        *,
        text: str | None,
        audio_base64: str | None,
        audio_mime_type: str,
    ) -> FlashLiteResult:
        url = self._generate_content_url(self._settings.gemini_flash_lite_model)

        parts: list[dict[str, Any]] = [
            {
                "text": (
                    "You are an intent classifier for a Hong Kong Cantonese driving copilot. "
                    "Only return the strict JSON schema. Do not invent places or numbers. "
                    "Mark background conversation, music, or noise as is_chitchat_or_noise=true "
                    "with intent=CHITCHAT_IGNORE."
                )
            }
        ]
        if text:
            parts.append({"text": f"Utterance: {text}"})
        if audio_base64:
            parts.append(
                {
                    "inlineData": {
                        "mimeType": audio_mime_type,
                        "data": audio_base64,
                    }
                }
            )

        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0.0,
                "thinkingConfig": {"thinkingBudget": 0},
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "OBJECT",
                    "properties": {
                        "intent": {
                            "type": "STRING",
                            "enum": [member.value for member in VoiceIntent],
                        },
                        "destination_name": {
                            "type": "STRING",
                            "nullable": True,
                        },
                        "confidence": {
                            "type": "NUMBER",
                        },
                        "is_chitchat_or_noise": {
                            "type": "BOOLEAN",
                        },
                    },
                    "required": ["intent", "is_chitchat_or_noise"],
                },
            },
        }
        data = self._post_json(url, payload)
        parsed = self._extract_generate_content_json(data, label="Gemini Flash-Lite")
        raw_dest = parsed.get("destination_name")
        destination_name = raw_dest.strip() if isinstance(raw_dest, str) and raw_dest.strip() else None
        raw_conf = parsed.get("confidence")
        confidence = (
            float(raw_conf)
            if not isinstance(raw_conf, bool) and isinstance(raw_conf, (int, float))
            else None
        )
        return FlashLiteResult(
            intent=str(parsed.get("intent") or VoiceIntent.UNKNOWN.value),
            destination_name=destination_name,
            confidence=confidence,
            is_chitchat_or_noise=bool(parsed.get("is_chitchat_or_noise")),
        )


# --- Layer 1: Cantonese Rule Matching ---

_TRIM_PUNCTUATION = "。！!？?，,、…；;. "
_WAKE_PREFIX_RE = re.compile(r"^(?:泊車助手|泊得住)[，,、\s]*")
_POLITE_PREFIX_RE = re.compile(r"^(?:唔好意思|唔該|麻煩你|麻煩|請問)[，,、\s]*")

_UNMUTE_NAV_TOKENS = ("開返導航聲", "恢復導航聲", "取消導航靜音", "開導航聲", "導航開聲")
_UNMUTE_COPILOT_TOKENS = ("開返聲", "取消靜音", "恢復語音", "開返副駕聲", "副駕開聲", "開聲")
_MUTE_NAV_TOKENS = ("導航靜音", "熄導航聲", "關導航聲", "熄咗導航聲", "靜音導航")
_MUTE_COPILOT_TOKENS = ("副駕靜音", "靜音", "收聲", "熄副駕聲", "關閉副駕語音")
_RESTORE_TRIP_TOKENS = (
    "恢復上次行程",
    "返去原本目的地",
    "返回原本目的地",
    "繼續原本行程",
    "恢復行程",
    "返去原本",
)

_AE_HOSPITAL_TOKENS = ("急症室", "睇急症", "入急症", "醫院急症", "a&e")
_AED_TEXT_TOKENS = ("心臟起搏器", "心臟去顫器", "自動體外心臟去顫器", "除顫器", "電擊機")
_AED_EN_RE = re.compile(r"(?<![a-z0-9])aed(?![a-z0-9])", re.IGNORECASE)
_TOILET_TOKENS = ("公廁", "廁所", "洗手間", "屙尿", "人有三急", "toilet", "washroom", "restroom")
_EV_TOKENS = ("充電站", "叉電站", "充電位", "叉電位", "充電", "叉電", "快充", "中充", "ev charger")
_LPG_TOKENS = ("石油氣站", "石油氣", "入氣站", "入氣", "加氣站", "加氣", "lpg")
_PETROL_TOKENS = ("油站", "加油站", "入油", "加油", "入電油", "入柴油", "petrol", "gas station")

_CANCEL_CONTAINS_TOKENS = (
    "唔使",
    "唔洗",
    "唔駛",
    "唔要",
    "算啦",
    "算喇",
    "算數",
    "取消",
    "收埋",
    "等等",
    "唔好再講",
    "唔好講",
    "唔好啦",
    "停止導航",
    "停止語音",
    "唔去喇",
    "唔去啦",
    "唔轉喇",
    "唔轉啦",
)
_CANCEL_EXACT_STOP_TOKENS = frozenset({"停", "停低", "停啦", "停喇", "停止"})
_PUNCT_AND_SPACE_RE = re.compile(r"[\s。！!？?，,、…；;.]+")
_METER_TOKENS = ("搵個錶位", "想泊街錶", "泊錶位", "泊街錶", "搵錶位")
_DETAILS_TOKENS = ("詳細啲", "講詳細啲", "睇詳情")
_NEXT_TOKENS = ("有冇第二個", "下一個", "轉場", "換一個", "下一間")
_ON_SITE_PHRASES = ("現場即泊", "附近泊車", "附近搵位", "呢度泊車", "呢度搵位", "而家位置")
_ON_SITE_EXACT = frozenset({"附近", "呢度", "呢度附近"})
_FIND_PARKING_TOKENS = ("我要泊車", "想泊車", "搵停車場", "搵泊車", "搵位", "泊車", "有冇位泊", "出發")

_GO_DESTINATION_RE = re.compile(r"^(?:泊車助手|泊得住)[，,、\s]*去\s*(.+)$")
_DESTINATION_RE = re.compile(r"^目的地\s*(.+)$")
_NATURAL_DESTINATION_RE = re.compile(
    r"^(?:想轉去|幫我轉去|幫我改去|幫我去|帶我去|我想去|轉去|改去|兜去|想去|去)\s*(.+)$"
)
_TRAILING_SUFFIXES = (
    "停車場",
    "停車塲",
    "睇吓",
    "睇下",
    "嗰邊",
    "嗰頭",
    "附近",
    "泊車",
    "搵位",
    "呀",
    "啦",
    "囉",
    "吖",
    "先",
)
_NON_DESTINATION_TOKENS = frozenset(
    {
        "附近",
        "呢度",
        "而家位置",
        "呢個",
        "嗰個",
        "邊度",
        "邊度好",
        "邊到",
        "泊車",
        "搵位",
        "出發",
        "我要泊車",
        "停車場",
        "停車塲",
        "下一個",
        "第二個",
        "轉場",
        "取消",
        "唔使",
        "唔好",
        "收埋",
        "等等",
    }
)

_PENDING_YES_EXACT = frozenset({"好", "好的", "好呀", "確認", "係", "去", "去啦", "去呢個", "就呢個", "yes", "ok"})
_PENDING_NO_EXACT = frozenset({"唔要", "唔去", "唔係", "唔好", "no", "nope"})
_PENDING_NEXT_EXACT = frozenset({"下一個", "有冇第二個", "第二個", "換一個", "轉場", "next"})
_PENDING_CANCEL_EXACT = frozenset({"取消", "唔使", "唔使啦", "唔洗", "唔洗啦", "算啦", "算喇", "cancel"})


@dataclass(frozen=True)
class Layer1Match:
    intent: VoiceIntent
    destination_name: str | None = None


def _strip_prefixes(text: str) -> str:
    current = text.strip().strip(_TRIM_PUNCTUATION)
    changed = True
    while changed and current:
        changed = False
        next_val = _WAKE_PREFIX_RE.sub("", current).strip().strip(_TRIM_PUNCTUATION)
        if next_val != current:
            current = next_val
            changed = True
            continue
        # Strip polite apologies like "唔好意思" so they never trigger CANCEL prefix rules.
        next_val = _POLITE_PREFIX_RE.sub("", current).strip().strip(_TRIM_PUNCTUATION)
        if next_val != current:
            current = next_val
            changed = True
    return current


def _is_cancel(core: str) -> bool:
    if not core:
        return False
    if any(token in core for token in _CANCEL_CONTAINS_TOKENS):
        return True
    if core.startswith("唔好"):
        return True
    compact = _PUNCT_AND_SPACE_RE.sub("", core)
    return compact in _CANCEL_EXACT_STOP_TOKENS


def _clean_destination(raw: str) -> str | None:
    current = raw.strip().strip(_TRIM_PUNCTUATION)
    while current:
        matched_suffix = next((s for s in _TRAILING_SUFFIXES if current.endswith(s)), None)
        if matched_suffix is None:
            break
        current = current[: -len(matched_suffix)].strip().strip(_TRIM_PUNCTUATION)
    if not current or current in _NON_DESTINATION_TOKENS:
        return None
    return current


def _extract_destination(raw_text: str, core: str) -> str | None:
    for pattern, candidate in (
        (_GO_DESTINATION_RE, raw_text.strip()),
        (_DESTINATION_RE, core),
        (_NATURAL_DESTINATION_RE, core),
    ):
        match = pattern.match(candidate)
        if match:
            return _clean_destination(match.group(1))
    return None


def _is_confirm_target(core: str) -> bool:
    lowered = core.casefold()
    if lowered in {"yes", "ok"}:
        return True
    if any(token in core for token in ("去呢個", "就呢個", "好的", "確認")):
        return True
    return core == "好" or core.startswith(("好，", "好,", "好 "))


def match_layer1_rule(text: str, *, pending_active: bool) -> Layer1Match | None:
    core = _strip_prefixes(text)
    if not core:
        return None
    lowered = core.casefold()

    if pending_active:
        if lowered in _PENDING_YES_EXACT:
            return Layer1Match(VoiceIntent.CONFIRM_YES)
        if lowered in _PENDING_NO_EXACT:
            return Layer1Match(VoiceIntent.CONFIRM_NO)
        if lowered in _PENDING_NEXT_EXACT:
            return Layer1Match(VoiceIntent.NEXT_OPTION)
        if lowered in _PENDING_CANCEL_EXACT:
            return Layer1Match(VoiceIntent.CANCEL)
        # Nuanced replies during active confirmation go to Layer 2 (Gemini Decision 2).
        return None

    # 1. Mute / Unmute controls
    if any(token in core for token in _UNMUTE_NAV_TOKENS):
        return Layer1Match(VoiceIntent.UNMUTE_NAV)
    if any(token in core for token in _UNMUTE_COPILOT_TOKENS):
        return Layer1Match(VoiceIntent.UNMUTE_COPILOT)
    if any(token in core for token in _MUTE_NAV_TOKENS):
        return Layer1Match(VoiceIntent.MUTE_NAV)
    if any(token in core for token in _MUTE_COPILOT_TOKENS):
        return Layer1Match(VoiceIntent.MUTE_COPILOT)

    # 2. Restore previous trip
    if any(token in core for token in _RESTORE_TRIP_TOKENS):
        return Layer1Match(VoiceIntent.RESTORE_PREVIOUS_TRIP)

    # 3. P0-P2 public utilities (matched before SET_DESTINATION so "去公廁" hits FIND_TOILET)
    if any(token in lowered for token in _AE_HOSPITAL_TOKENS):
        return Layer1Match(VoiceIntent.FIND_AE_HOSPITAL)
    if _AED_EN_RE.search(core) or any(token in core for token in _AED_TEXT_TOKENS):
        return Layer1Match(VoiceIntent.FIND_AED)
    if any(token in lowered for token in _TOILET_TOKENS):
        return Layer1Match(VoiceIntent.FIND_TOILET)
    if any(token in lowered for token in _EV_TOKENS):
        return Layer1Match(VoiceIntent.FIND_EV_CHARGER)
    if any(token in lowered for token in _LPG_TOKENS):
        return Layer1Match(VoiceIntent.FIND_LPG)
    if any(token in lowered for token in _PETROL_TOKENS):
        return Layer1Match(VoiceIntent.FIND_PETROL)

    # 4. Cancel (natural Cantonese; "唔好意思" was already stripped)
    if _is_cancel(core):
        return Layer1Match(VoiceIntent.CANCEL)

    # 5. Preference override / details / next option
    if any(token in core for token in _METER_TOKENS):
        return Layer1Match(VoiceIntent.METER_PREFERENCE_OVERRIDE)
    if any(token in core for token in _DETAILS_TOKENS):
        return Layer1Match(VoiceIntent.SHOW_DETAILS)
    if any(token in core for token in _NEXT_TOKENS):
        return Layer1Match(VoiceIntent.NEXT_OPTION)

    # 6. Destination extraction
    destination = _extract_destination(text, core)
    if destination is not None:
        return Layer1Match(VoiceIntent.SET_DESTINATION, destination_name=destination)

    # 7. On-site parking / confirm target / find parking
    if core in _ON_SITE_EXACT or any(phrase in core for phrase in _ON_SITE_PHRASES):
        return Layer1Match(VoiceIntent.ON_SITE)
    if _is_confirm_target(core):
        return Layer1Match(VoiceIntent.CONFIRM_TARGET)
    if any(token in core for token in _FIND_PARKING_TOKENS):
        return Layer1Match(VoiceIntent.FIND_PARKING)

    return None


def _format_distance(distance_m: int) -> str:
    if distance_m >= 1000:
        km = distance_m / 1000.0
        return f"約 {km:.1f} 公里"
    return f"約 {distance_m} 米"


def _build_utility_spoken_cue(intent: VoiceIntent, candidate: dict[str, Any]) -> str:
    name = str(candidate.get("name") or "目標地點")
    dist_text = _format_distance(int(candidate.get("distance_m") or 0))

    if intent == VoiceIntent.FIND_TOILET:
        petrol_name = candidate.get("nearest_petrol_name")
        petrol_m = candidate.get("nearest_petrol_m")
        if petrol_name and isinstance(petrol_m, (int, float)):
            return f"附近最近係{name}，距離{dist_text}，隔離 {int(petrol_m)} 米有{petrol_name}。要唔要轉過去？"
        return f"附近最近係{name}，距離{dist_text}。要唔要轉過去？"

    if intent == VoiceIntent.FIND_EV_CHARGER:
        total = candidate.get("total")
        speeds = candidate.get("speeds") or {}
        parts = []
        if isinstance(speeds, dict):
            if speeds.get("quick"):
                parts.append("快充")
            if speeds.get("medium"):
                parts.append("中充")
        speed_hint = f"（{'／'.join(parts)}）" if parts else ""
        total_hint = f"，共 {total} 個位" if isinstance(total, int) and total > 0 else ""
        return f"附近最近充電站係{name}{speed_hint}，距離{dist_text}{total_hint}。要唔要轉過去？"

    if intent == VoiceIntent.FIND_PETROL:
        return f"附近最近油站係{name}，距離{dist_text}。要唔要轉過去？"

    if intent == VoiceIntent.FIND_LPG:
        company = candidate.get("company_tc")
        prefix = f"{company}" if company else ""
        return f"附近最近石油氣站係{prefix}{name}，距離{dist_text}。要唔要轉過去？"

    if intent == VoiceIntent.FIND_AED:
        street_label = "街面" if candidate.get("street_level") else "室內"
        detail = str(candidate.get("detail_location") or "").strip()
        loc_hint = f"{street_label}，{detail}" if detail else street_label
        return f"最近 AED 喺{name}（{loc_hint}），距離{dist_text}。轉過去？"

    if intent == VoiceIntent.FIND_AE_HOSPITAL:
        if candidate.get("wait_time_status") == "ok" and candidate.get("wait_time_summary"):
            wait_text = f"非緊急等候約 {candidate['wait_time_summary']}"
        else:
            wait_text = "等候時間暫時未更新"
        return f"最近急症室係{name}，距離{dist_text}，{wait_text}。轉過去？"

    return f"附近最近係{name}，距離{dist_text}。要唔要轉過去？"


_READ_ONLY_SPOKEN_CUES: dict[VoiceIntent, str] = {
    VoiceIntent.FIND_PARKING: "收到，同你搵附近有位嘅停車場。",
    VoiceIntent.SHOW_DETAILS: "好，同你讀呢個車場詳情。",
    VoiceIntent.NEXT_OPTION: "好，換下一個推薦比你。",
    VoiceIntent.CONFIRM_TARGET: "收到，鎖定呢個目標。",
    VoiceIntent.CANCEL: "好，取消呢個操作。",
    VoiceIntent.ON_SITE: "收到，即刻幫你睇附近泊車位。",
    VoiceIntent.METER_PREFERENCE_OVERRIDE: "收到，今次優先幫你搵街錶位。",
    VoiceIntent.MUTE_NAV: "好，導航聲已靜音。",
    VoiceIntent.UNMUTE_NAV: "好，開返導航聲。",
    VoiceIntent.MUTE_COPILOT: "好，副駕已靜音。",
    VoiceIntent.UNMUTE_COPILOT: "好，開返副駕聲。",
    VoiceIntent.RESTORE_PREVIOUS_TRIP: "好，返去原本目的地繼續行程。",
    VoiceIntent.CONFIRM_YES: "收到，確認轉過去。",
    VoiceIntent.CONFIRM_NO: "好，唔轉過去，繼續原本行程。",
    VoiceIntent.CHITCHAT_IGNORE: "",
    VoiceIntent.UNKNOWN: "唔好意思，聽唔太清楚，可以再講一次嗎？",
}


class VoiceIntentService:
    """Executes the Python Sandwich: Pre-Filter -> Cloud AI Router -> Post-Execution."""

    def __init__(
        self,
        settings: Settings,
        utility_lookup: UtilityLookupService,
        *,
        cloud_client: VoiceCloudClient | None = None,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self._settings = settings
        self._utility_lookup = utility_lookup
        self._injected_client = cloud_client
        self._default_client: GeminiRestClient | None = None
        self._wall_clock = wall_clock

    def _get_cloud_client(self) -> VoiceCloudClient:
        if self._injected_client is not None:
            return self._injected_client
        if self._default_client is None:
            self._default_client = GeminiRestClient(self._settings)
        return self._default_client

    def _validate_request(self, req: VoiceIntentRequest) -> tuple[str | None, str | None, str]:
        text = req.text.strip() if req.text is not None else None
        if text == "":
            text = None

        audio_b64 = req.audio_base64.strip() if req.audio_base64 is not None else None
        if audio_b64 == "":
            audio_b64 = None

        if text is None and audio_b64 is None:
            raise VoiceIntentValidationError("Either text or audio_base64 must be provided")

        if (req.lat is None) != (req.lng is None):
            raise VoiceIntentValidationError("lat and lng must be provided together")

        mime_base = req.audio_mime_type.split(";", 1)[0].strip().lower() or "audio/webm"
        if audio_b64 is not None:
            if (
                req.audio_duration_seconds is not None
                and req.audio_duration_seconds > MAX_AUDIO_DURATION_SECONDS
            ):
                raise VoiceIntentValidationError(
                    f"audio_duration_seconds exceeds maximum of {MAX_AUDIO_DURATION_SECONDS} seconds"
                )
            if not mime_base.startswith(_ALLOWED_AUDIO_MIME_PREFIX) or mime_base not in _ALLOWED_AUDIO_MIME_TYPES:
                raise VoiceIntentValidationError(f"Unsupported audio_mime_type: {mime_base}")
            if len(audio_b64) > _MAX_BASE64_CHARS:
                raise VoiceIntentValidationError("audio_base64 exceeds maximum allowed size (256 KiB)")
            try:
                decoded = base64.b64decode(audio_b64, validate=True)
            except (binascii.Error, ValueError) as error:
                raise VoiceIntentValidationError("audio_base64 is not valid base64") from error
            if not decoded:
                raise VoiceIntentValidationError("audio_base64 decoded to empty bytes")
            if len(decoded) > MAX_AUDIO_BYTES:
                raise VoiceIntentValidationError(
                    f"Decoded audio exceeds maximum of {MAX_AUDIO_BYTES} bytes (256 KiB)"
                )

        return text, audio_b64, mime_base

    def _is_pending_active(self, pending: PendingConfirmContext | None) -> bool:
        if pending is None:
            return False
        effective_ttl = min(pending.ttl_seconds, DEFAULT_CONFIRM_TTL_SECONDS)
        if pending.age_seconds is not None:
            return pending.age_seconds <= effective_ttl
        if pending.created_at is not None:
            age = max(0.0, self._wall_clock() - pending.created_at)
            return age <= effective_ttl
        return True

    async def handle(self, req: VoiceIntentRequest) -> VoiceIntentResponse:
        # Layer 1: Validation + deterministic Cantonese rule matching (zero AI cost).
        text, audio_b64, mime_base = self._validate_request(req)
        pending_active = self._is_pending_active(req.pending_confirm)

        intent: VoiceIntent = VoiceIntent.UNKNOWN
        destination_name: str | None = None
        confidence: float | None = None
        source_layer: SourceLayer = SourceLayer.FALLBACK
        fallback_reason: str | None = None

        rule_match = match_layer1_rule(text, pending_active=pending_active) if text else None
        if rule_match is not None:
            intent = rule_match.intent
            destination_name = rule_match.destination_name
            confidence = 1.0
            source_layer = SourceLayer.PYTHON_RULE
        else:
            # Layer 2: Cloud AI router (safety switch defaults to False).
            (
                intent,
                destination_name,
                confidence,
                source_layer,
                fallback_reason,
            ) = await self._route_layer2(
                text=text,
                audio_b64=audio_b64,
                mime_base=mime_base,
                pending=req.pending_confirm if pending_active else None,
            )

        # Layer 3: Python post-execution, hardcoded risk policy, and fixed Cantonese TTS.
        return await self._execute_layer3(
            intent=intent,
            destination_name=destination_name,
            confidence=confidence,
            source_layer=source_layer,
            fallback_reason=fallback_reason,
            lat=req.lat,
            lng=req.lng,
        )

    async def _route_layer2(
        self,
        *,
        text: str | None,
        audio_b64: str | None,
        mime_base: str,
        pending: PendingConfirmContext | None,
    ) -> tuple[VoiceIntent, str | None, float | None, SourceLayer, str | None]:
        if not self._settings.voice_cloud_enabled:
            return (
                VoiceIntent.UNKNOWN,
                None,
                None,
                SourceLayer.FALLBACK,
                "voice_cloud_disabled",
            )
        if self._injected_client is None:
            if self._settings.voice_cloud_provider == "vertex_ai":
                if not (self._settings.project_id or "").strip():
                    return (
                        VoiceIntent.UNKNOWN,
                        None,
                        None,
                        SourceLayer.FALLBACK,
                        "missing_project_id",
                    )
            elif not self._settings.gemini_api_key:
                return (
                    VoiceIntent.UNKNOWN,
                    None,
                    None,
                    SourceLayer.FALLBACK,
                    "missing_gemini_api_key",
                )

        client = self._get_cloud_client()
        try:
            # Branch A: Active confirmation -> Gemini Decision 2 (zero output tokens).
            if pending is not None:
                decision = await asyncio.to_thread(
                    client.classify_confirmation,
                    text=text,
                    audio_base64=audio_b64,
                    audio_mime_type=mime_base,
                    pending=pending,
                )
                mapped = {
                    "CONFIRM_YES": VoiceIntent.CONFIRM_YES,
                    "CONFIRM_NO": VoiceIntent.CONFIRM_NO,
                    "NEXT_OPTION": VoiceIntent.NEXT_OPTION,
                    "CANCEL": VoiceIntent.CANCEL,
                }.get(decision.choice)
                if mapped is not None:
                    return (
                        mapped,
                        None,
                        decision.confidence,
                        SourceLayer.GEMINI_DECISION_2,
                        None,
                    )
                # UNRELATED escalates to Branch B (Flash-Lite).

            # Branch B: Free-form / complex utterance or audio -> Gemini 3.1 Flash-Lite.
            flash_result = await asyncio.to_thread(
                client.classify_utterance,
                text=text,
                audio_base64=audio_b64,
                audio_mime_type=mime_base,
            )
            if flash_result.is_chitchat_or_noise:
                return (
                    VoiceIntent.CHITCHAT_IGNORE,
                    None,
                    flash_result.confidence,
                    SourceLayer.GEMINI_FLASH_LITE,
                    None,
                )
            try:
                parsed_intent = VoiceIntent(flash_result.intent)
            except ValueError:
                parsed_intent = VoiceIntent.UNKNOWN
            return (
                parsed_intent,
                flash_result.destination_name,
                flash_result.confidence,
                SourceLayer.GEMINI_FLASH_LITE,
                None,
            )
        except TimeoutError:
            logger.warning("Layer 2 cloud voice routing timed out")
            return (
                VoiceIntent.UNKNOWN,
                None,
                None,
                SourceLayer.FALLBACK,
                "cloud_timeout",
            )
        except urllib.error.HTTPError as error:
            logger.warning("Layer 2 cloud voice HTTP error: status=%s", error.code)
            return (
                VoiceIntent.UNKNOWN,
                None,
                None,
                SourceLayer.FALLBACK,
                "cloud_error",
            )
        except urllib.error.URLError as error:
            reason = "cloud_timeout" if isinstance(error.reason, TimeoutError) else "cloud_error"
            logger.warning("Layer 2 cloud voice URL error: %s", type(error.reason).__name__)
            return (
                VoiceIntent.UNKNOWN,
                None,
                None,
                SourceLayer.FALLBACK,
                reason,
            )
        except Exception as error:
            logger.warning("Layer 2 cloud voice routing error: %s", type(error).__name__)
            return (
                VoiceIntent.UNKNOWN,
                None,
                None,
                SourceLayer.FALLBACK,
                "cloud_error",
            )

    async def _execute_layer3(
        self,
        *,
        intent: VoiceIntent,
        destination_name: str | None,
        confidence: float | None,
        source_layer: SourceLayer,
        fallback_reason: str | None,
        lat: float | None,
        lng: float | None,
    ) -> VoiceIntentResponse:
        policy = get_intent_policy(intent)

        if intent in UTILITY_INTENTS:
            candidate: dict[str, Any] | None = None
            if lat is not None and lng is not None:
                candidate = await asyncio.to_thread(
                    self._utility_lookup.lookup_for_intent,
                    intent,
                    lat,
                    lng,
                )
            if candidate is None:
                return VoiceIntentResponse(
                    intent=intent,
                    action_mode=policy.action_mode,
                    needs_confirm=False,
                    confirm_ttl_seconds=0,
                    spoken_cue="暫時搵唔到附近相關地點，請稍後再試。",
                    candidate=None,
                    destination_name=None,
                    confidence=confidence,
                    source_layer=source_layer,
                    fallback_reason=fallback_reason,
                )
            return VoiceIntentResponse(
                intent=intent,
                action_mode=policy.action_mode,
                needs_confirm=policy.needs_confirm,
                confirm_ttl_seconds=policy.confirm_ttl_seconds,
                spoken_cue=_build_utility_spoken_cue(intent, candidate),
                candidate=candidate,
                destination_name=None,
                confidence=confidence,
                source_layer=source_layer,
                fallback_reason=fallback_reason,
            )

        if intent == VoiceIntent.SET_DESTINATION:
            if destination_name:
                return VoiceIntentResponse(
                    intent=intent,
                    action_mode=policy.action_mode,
                    needs_confirm=policy.needs_confirm,
                    confirm_ttl_seconds=policy.confirm_ttl_seconds,
                    spoken_cue=f"收到，係咪轉去{destination_name}？",
                    candidate=None,
                    destination_name=destination_name,
                    confidence=confidence,
                    source_layer=source_layer,
                    fallback_reason=fallback_reason,
                )
            return VoiceIntentResponse(
                intent=intent,
                action_mode=policy.action_mode,
                needs_confirm=False,
                confirm_ttl_seconds=0,
                spoken_cue="想去邊度呀？",
                candidate=None,
                destination_name=None,
                confidence=confidence,
                source_layer=source_layer,
                fallback_reason=fallback_reason,
            )

        return VoiceIntentResponse(
            intent=intent,
            action_mode=policy.action_mode,
            needs_confirm=policy.needs_confirm,
            confirm_ttl_seconds=policy.confirm_ttl_seconds,
            spoken_cue=_READ_ONLY_SPOKEN_CUES.get(intent, _READ_ONLY_SPOKEN_CUES[VoiceIntent.UNKNOWN]),
            candidate=None,
            destination_name=destination_name,
            confidence=confidence,
            source_layer=source_layer,
            fallback_reason=fallback_reason,
        )
