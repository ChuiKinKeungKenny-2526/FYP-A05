"""Unified Cantonese voice intent enum, hardcoded risk policy, and Pydantic models."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class VoiceIntent(StrEnum):
    # Existing parking & control intents (13)
    FIND_PARKING = "FIND_PARKING"
    SET_DESTINATION = "SET_DESTINATION"
    SHOW_DETAILS = "SHOW_DETAILS"
    NEXT_OPTION = "NEXT_OPTION"
    CONFIRM_TARGET = "CONFIRM_TARGET"
    CANCEL = "CANCEL"
    ON_SITE = "ON_SITE"
    METER_PREFERENCE_OVERRIDE = "METER_PREFERENCE_OVERRIDE"
    MUTE_NAV = "MUTE_NAV"
    UNMUTE_NAV = "UNMUTE_NAV"
    MUTE_COPILOT = "MUTE_COPILOT"
    UNMUTE_COPILOT = "UNMUTE_COPILOT"
    RESTORE_PREVIOUS_TRIP = "RESTORE_PREVIOUS_TRIP"

    # P0-P2 public utility intents (6)
    FIND_TOILET = "FIND_TOILET"
    FIND_EV_CHARGER = "FIND_EV_CHARGER"
    FIND_PETROL = "FIND_PETROL"
    FIND_LPG = "FIND_LPG"
    FIND_AED = "FIND_AED"
    FIND_AE_HOSPITAL = "FIND_AE_HOSPITAL"

    # Confirmation & fallback intents (4)
    CONFIRM_YES = "CONFIRM_YES"
    CONFIRM_NO = "CONFIRM_NO"
    CHITCHAT_IGNORE = "CHITCHAT_IGNORE"
    UNKNOWN = "UNKNOWN"


class ActionMode(StrEnum):
    READ_ONLY = "READ_ONLY"
    DIVERSION_CONFIRM = "DIVERSION_CONFIRM"


class SourceLayer(StrEnum):
    PYTHON_RULE = "python_rule"
    GEMINI_DECISION_2 = "gemini_decision_2"
    GEMINI_FLASH_LITE = "gemini_flash_lite"
    FALLBACK = "fallback"


DEFAULT_CONFIRM_TTL_SECONDS = 15
MAX_AUDIO_BYTES = 256 * 1024
MAX_AUDIO_DURATION_SECONDS = 6.0
HK_LAT_MIN = 22.10
HK_LAT_MAX = 22.60
HK_LNG_MIN = 113.80
HK_LNG_MAX = 114.50
DECISION_2_OPTIONS = (
    "CONFIRM_YES",
    "CONFIRM_NO",
    "NEXT_OPTION",
    "CANCEL",
    "UNRELATED",
)

UTILITY_INTENTS = frozenset(
    {
        VoiceIntent.FIND_TOILET,
        VoiceIntent.FIND_EV_CHARGER,
        VoiceIntent.FIND_PETROL,
        VoiceIntent.FIND_LPG,
        VoiceIntent.FIND_AED,
        VoiceIntent.FIND_AE_HOSPITAL,
    }
)

DIVERSION_CONFIRM_INTENTS = UTILITY_INTENTS | {VoiceIntent.SET_DESTINATION}


@dataclass(frozen=True)
class IntentPolicy:
    action_mode: ActionMode
    needs_confirm: bool
    confirm_ttl_seconds: int


_DIVERSION_POLICY = IntentPolicy(
    action_mode=ActionMode.DIVERSION_CONFIRM,
    needs_confirm=True,
    confirm_ttl_seconds=DEFAULT_CONFIRM_TTL_SECONDS,
)
_READ_ONLY_POLICY = IntentPolicy(
    action_mode=ActionMode.READ_ONLY,
    needs_confirm=False,
    confirm_ttl_seconds=0,
)

# Risk classification and confirmation policy are strictly owned by Python, never by AI.
INTENT_POLICY_TABLE: dict[VoiceIntent, IntentPolicy] = {
    intent: (_DIVERSION_POLICY if intent in DIVERSION_CONFIRM_INTENTS else _READ_ONLY_POLICY)
    for intent in VoiceIntent
}


def get_intent_policy(intent: VoiceIntent) -> IntentPolicy:
    return INTENT_POLICY_TABLE.get(intent, _READ_ONLY_POLICY)


class PendingConfirmContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: VoiceIntent
    target_name: str | None = Field(default=None, max_length=200)
    target_id: str | None = Field(default=None, max_length=128)
    target_lat: float | None = Field(default=None, ge=-90, le=90)
    target_lng: float | None = Field(default=None, ge=-180, le=180)
    created_at: float | None = None
    age_seconds: float | None = Field(default=None, ge=0)
    ttl_seconds: int = Field(default=DEFAULT_CONFIRM_TTL_SECONDS, ge=1, le=60)


class VoiceIntentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"^[^/]+$")
    text: str | None = Field(default=None, max_length=500)
    # Size, base64 validity, and duration <= 6s are validated in Layer 1 so violations return HTTP 400.
    audio_base64: str | None = None
    audio_mime_type: str = Field(default="audio/webm", max_length=64)
    audio_duration_seconds: float | None = Field(default=None, ge=0)
    lat: float | None = Field(default=None, ge=HK_LAT_MIN, le=HK_LAT_MAX)
    lng: float | None = Field(default=None, ge=HK_LNG_MIN, le=HK_LNG_MAX)
    speech_locale: str = Field(default="zh-HK", max_length=35)
    pending_confirm: PendingConfirmContext | None = None


class VoiceIntentResponse(BaseModel):
    intent: VoiceIntent
    action_mode: ActionMode
    needs_confirm: bool
    confirm_ttl_seconds: int
    spoken_cue: str
    candidate: dict[str, Any] | None = None
    destination_name: str | None = None
    confidence: float | None = None
    source_layer: SourceLayer
    fallback_reason: str | None = None
