"""Offline tests for unified Cantonese voice intent schema, utility lookup, and /v1/voice/intent."""

from __future__ import annotations

import base64
import io
import json
import urllib.error
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.models import CarparkSnapshot, RegionSnapshot
from app.utility_lookup import UtilityLookupService, haversine_meters
from app.voice_intent_schema import (
    DECISION_2_OPTIONS,
    DEFAULT_CONFIRM_TTL_SECONDS,
    DIVERSION_CONFIRM_INTENTS,
    INTENT_POLICY_TABLE,
    MAX_AUDIO_BYTES,
    ActionMode,
    PendingConfirmContext,
    SourceLayer,
    VoiceIntent,
    get_intent_policy,
)
from app.voice_intent_service import (
    Decision2Result,
    FlashLiteResult,
    GeminiRestClient,
    VoiceIntentService,
)
from main import create_app


class FakeRepository:
    async def close(self):
        return None


class FakeSnapshots:
    def __init__(self):
        now = datetime.now(UTC).isoformat()
        self.regions = [
            RegionSnapshot(
                region_id="HK",
                source_snapshot_ts=now,
                processed_at=now,
                source_status="ok",
                carparks=[
                    CarparkSnapshot(
                        carpark_id="CP_1",
                        name="測試場",
                        type="INDOOR",
                        lat=22.28,
                        lng=114.18,
                        vacancies=10,
                    )
                ],
            )
        ]

    async def load_regions(self):
        return self.regions


class FakeCloudClient:
    def __init__(
        self,
        *,
        decision: Decision2Result | Exception | None = None,
        flash: FlashLiteResult | Exception | None = None,
    ):
        self.decision = decision or Decision2Result(choice="CONFIRM_YES", confidence=0.95)
        self.flash = flash or FlashLiteResult(
            intent=VoiceIntent.UNKNOWN.value,
            destination_name=None,
            confidence=0.8,
            is_chitchat_or_noise=False,
        )
        self.decision_calls: list[dict[str, Any]] = []
        self.flash_calls: list[dict[str, Any]] = []

    def classify_confirmation(
        self,
        *,
        text: str | None,
        audio_base64: str | None,
        audio_mime_type: str,
        pending: PendingConfirmContext,
    ) -> Decision2Result:
        self.decision_calls.append(
            {
                "text": text,
                "audio_base64": audio_base64,
                "audio_mime_type": audio_mime_type,
                "pending": pending,
            }
        )
        if isinstance(self.decision, Exception):
            raise self.decision
        return self.decision

    def classify_utterance(
        self,
        *,
        text: str | None,
        audio_base64: str | None,
        audio_mime_type: str,
    ) -> FlashLiteResult:
        self.flash_calls.append(
            {
                "text": text,
                "audio_base64": audio_base64,
                "audio_mime_type": audio_mime_type,
            }
        )
        if isinstance(self.flash, Exception):
            raise self.flash
        return self.flash


class FakeClock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


class _FakeHttpResponse:
    def __init__(self, body: dict[str, Any]):
        self._raw = json.dumps(body, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _make_client(
    *,
    settings: Settings | None = None,
    cloud_client: FakeCloudClient | None = None,
    utility_lookup: UtilityLookupService | None = None,
    wall_clock: FakeClock | None = None,
) -> tuple[TestClient, dict[str, str], FakeCloudClient]:
    cfg = settings or Settings(internal_api_key="test-key", gcs_state_bucket="unused")
    lookup = utility_lookup or UtilityLookupService(cfg)
    cloud = cloud_client or FakeCloudClient()
    service = VoiceIntentService(
        cfg,
        lookup,
        cloud_client=cloud,
        wall_clock=wall_clock or FakeClock(),
    )
    app = create_app(
        cfg,
        repository=FakeRepository(),
        snapshots=FakeSnapshots(),
        utility_lookup=lookup,
        voice_intent_service=service,
    )
    client = TestClient(app)
    client.__enter__()
    return client, {"X-Internal-API-Key": cfg.internal_api_key}, cloud


# --- 1. Schema & Hardcoded Python Policy ---


def test_voice_intent_enum_and_policy_table():
    expected = {
        # Existing 13
        "FIND_PARKING",
        "SET_DESTINATION",
        "SHOW_DETAILS",
        "NEXT_OPTION",
        "CONFIRM_TARGET",
        "CANCEL",
        "ON_SITE",
        "METER_PREFERENCE_OVERRIDE",
        "MUTE_NAV",
        "UNMUTE_NAV",
        "MUTE_COPILOT",
        "UNMUTE_COPILOT",
        "RESTORE_PREVIOUS_TRIP",
        # P0-P2 utilities 6
        "FIND_TOILET",
        "FIND_EV_CHARGER",
        "FIND_PETROL",
        "FIND_LPG",
        "FIND_AED",
        "FIND_AE_HOSPITAL",
        # Confirm & fallback 4
        "CONFIRM_YES",
        "CONFIRM_NO",
        "CHITCHAT_IGNORE",
        "UNKNOWN",
    }
    assert {m.value for m in VoiceIntent} == expected
    assert len(VoiceIntent) == 23
    assert set(INTENT_POLICY_TABLE.keys()) == set(VoiceIntent)

    for intent in VoiceIntent:
        policy = get_intent_policy(intent)
        if intent in DIVERSION_CONFIRM_INTENTS:
            assert policy.action_mode == ActionMode.DIVERSION_CONFIRM
            assert policy.needs_confirm is True
            assert policy.confirm_ttl_seconds == DEFAULT_CONFIRM_TTL_SECONDS == 15
        else:
            assert policy.action_mode == ActionMode.READ_ONLY
            assert policy.needs_confirm is False
            assert policy.confirm_ttl_seconds == 0


def test_settings_voice_cloud_defaults_to_false():
    cfg = Settings()
    assert cfg.voice_cloud_enabled is False
    assert cfg.voice_cloud_provider == "ai_studio"
    assert cfg.vertex_ai_location == "global"
    assert cfg.vertex_token_cache_ttl_seconds == 2700
    assert cfg.gemini_api_key == ""
    assert cfg.gemini_decision_model == "gemini-decision-2"
    assert cfg.gemini_flash_lite_model == "gemini-3.1-flash-lite"


# --- 2. Layer 1: Deterministic Cantonese Rules (Zero AI Cost) ---


@pytest.mark.parametrize(
    ("utterance", "expected_intent", "expected_dest"),
    [
        ("唔好意思，去銅鑼灣", VoiceIntent.SET_DESTINATION, "銅鑼灣"),
        ("唔好意思，去旺角停車場", VoiceIntent.SET_DESTINATION, "旺角"),
        ("唔好意思，幫我搵公廁", VoiceIntent.FIND_TOILET, None),
        ("幫我搵附近廁所", VoiceIntent.FIND_TOILET, None),
        ("想搵地方充電", VoiceIntent.FIND_EV_CHARGER, None),
        ("我要叉電", VoiceIntent.FIND_EV_CHARGER, None),
        ("幫我搵油站入油", VoiceIntent.FIND_PETROL, None),
        ("附近邊度入氣", VoiceIntent.FIND_LPG, None),
        ("最近有冇石油氣站", VoiceIntent.FIND_LPG, None),
        ("急搵 AED", VoiceIntent.FIND_AED, None),
        ("心臟起搏器喺邊", VoiceIntent.FIND_AED, None),
        ("去最近急症室", VoiceIntent.FIND_AE_HOSPITAL, None),
        ("唔使啦", VoiceIntent.CANCEL, None),
        ("算啦", VoiceIntent.CANCEL, None),
        ("唔好啦", VoiceIntent.CANCEL, None),
        ("取消", VoiceIntent.CANCEL, None),
        ("停啦", VoiceIntent.CANCEL, None),
        ("幫我搵停車場", VoiceIntent.FIND_PARKING, None),
        ("搵個錶位", VoiceIntent.METER_PREFERENCE_OVERRIDE, None),
        ("詳細啲", VoiceIntent.SHOW_DETAILS, None),
        ("下一個", VoiceIntent.NEXT_OPTION, None),
        ("附近泊車", VoiceIntent.ON_SITE, None),
        ("導航靜音", VoiceIntent.MUTE_NAV, None),
        ("開返導航聲", VoiceIntent.UNMUTE_NAV, None),
        ("副駕靜音", VoiceIntent.MUTE_COPILOT, None),
        ("開返聲", VoiceIntent.UNMUTE_COPILOT, None),
        ("恢復上次行程", VoiceIntent.RESTORE_PREVIOUS_TRIP, None),
    ],
)
def test_layer1_rule_hits_zero_ai_calls(utterance, expected_intent, expected_dest):
    cfg = Settings(
        internal_api_key="test-key",
        gcs_state_bucket="unused",
        voice_cloud_enabled=True,
    )
    client, headers, cloud = _make_client(settings=cfg)
    try:
        resp = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={"text": utterance, "lat": 22.2783, "lng": 114.1747},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == expected_intent.value
        assert body["source_layer"] == SourceLayer.PYTHON_RULE.value
        assert body["fallback_reason"] is None
        assert cloud.decision_calls == []
        assert cloud.flash_calls == []
        if expected_dest is not None:
            assert body["destination_name"] == expected_dest
            assert body["action_mode"] == ActionMode.DIVERSION_CONFIRM.value
            assert body["needs_confirm"] is True
            assert body["confirm_ttl_seconds"] == 15
        if expected_intent in DIVERSION_CONFIRM_INTENTS:
            assert body["action_mode"] == ActionMode.DIVERSION_CONFIRM.value
            assert body["needs_confirm"] is True
            assert body["confirm_ttl_seconds"] == 15
    finally:
        client.__exit__(None, None, None)


def test_standalone_polite_apology_does_not_trigger_cancel():
    cfg = Settings(
        internal_api_key="test-key",
        gcs_state_bucket="unused",
        voice_cloud_enabled=False,
    )
    client, headers, cloud = _make_client(settings=cfg)
    try:
        resp = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={"text": "唔好意思"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == VoiceIntent.UNKNOWN.value
        assert body["intent"] != VoiceIntent.CANCEL.value
        assert body["source_layer"] == SourceLayer.FALLBACK.value
        assert body["fallback_reason"] == "voice_cloud_disabled"
        assert cloud.decision_calls == []
        assert cloud.flash_calls == []
    finally:
        client.__exit__(None, None, None)


# --- 3. Layer 1 Validation (HTTP 400) ---


def test_layer1_validation_rejects_blank_and_oversized_audio():
    client, headers, cloud = _make_client()
    try:
        # Blank request
        r1 = client.post("/v1/voice/intent", headers=headers, json={"text": "   "})
        assert r1.status_code == 400

        # Audio > 256 KiB
        oversized_b64 = base64.b64encode(b"a" * (MAX_AUDIO_BYTES + 1)).decode("ascii")
        r2 = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={
                "audio_base64": oversized_b64,
                "audio_mime_type": "audio/webm",
                "audio_duration_seconds": 3.0,
            },
        )
        assert r2.status_code == 400

        # Duration > 6 seconds
        small_b64 = base64.b64encode(b"RIFF1234").decode("ascii")
        r3 = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={
                "audio_base64": small_b64,
                "audio_mime_type": "audio/webm",
                "audio_duration_seconds": 6.5,
            },
        )
        assert r3.status_code == 400

        # Invalid base64
        r4 = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={"audio_base64": "!!!not-base64!!!", "audio_mime_type": "audio/webm"},
        )
        assert r4.status_code == 400

        # Mismatched lat/lng
        r5 = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={"text": "幫我搵公廁", "lat": 22.28},
        )
        assert r5.status_code == 400

        assert cloud.decision_calls == []
        assert cloud.flash_calls == []
    finally:
        client.__exit__(None, None, None)


# --- 4. Layer 2: Safety Switch, Decision 2 Confirmation & Flash-Lite ---


def test_layer2_disabled_returns_fallback_without_calling_cloud():
    cfg = Settings(
        internal_api_key="test-key",
        gcs_state_bucket="unused",
        voice_cloud_enabled=False,
    )
    client, headers, cloud = _make_client(settings=cfg)
    try:
        resp = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={"text": "車入面有少少焗，仲有冇乜好介紹"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == VoiceIntent.UNKNOWN.value
        assert body["source_layer"] == SourceLayer.FALLBACK.value
        assert body["fallback_reason"] == "voice_cloud_disabled"
        assert cloud.decision_calls == []
        assert cloud.flash_calls == []
    finally:
        client.__exit__(None, None, None)


def test_layer2_decision2_confirmation_branch_and_unrelated_escalation():
    cfg = Settings(
        internal_api_key="test-key",
        gcs_state_bucket="unused",
        voice_cloud_enabled=True,
    )
    clock = FakeClock(now=2000.0)
    cloud = FakeCloudClient(
        decision=Decision2Result(choice="CONFIRM_YES", confidence=0.92),
        flash=FlashLiteResult(intent=VoiceIntent.FIND_PETROL.value, confidence=0.88),
    )
    client, headers, cloud = _make_client(settings=cfg, cloud_client=cloud, wall_clock=clock)
    try:
        # Active pending_confirm -> Decision 2 handles it without calling Flash-Lite.
        resp = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={
                "text": "得呀順路兜過去啦",
                "pending_confirm": {
                    "intent": "FIND_TOILET",
                    "target_name": "中環公廁",
                    "age_seconds": 5.0,
                    "ttl_seconds": 15,
                },
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == VoiceIntent.CONFIRM_YES.value
        assert body["source_layer"] == SourceLayer.GEMINI_DECISION_2.value
        assert body["needs_confirm"] is False
        assert len(cloud.decision_calls) == 1
        assert len(cloud.flash_calls) == 0

        # Decision 2 UNRELATED -> escalates to Flash-Lite.
        cloud.decision = Decision2Result(choice="UNRELATED", confidence=0.81)
        resp2 = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={
                "text": "其實我仲差唔多冇電",
                "lat": 22.28,
                "lng": 114.18,
                "pending_confirm": {
                    "intent": "FIND_TOILET",
                    "target_name": "中環公廁",
                    "created_at": 1995.0,
                    "ttl_seconds": 15,
                },
            },
        )
        assert resp2.status_code == 200
        body2 = resp2.json()
        assert body2["intent"] == VoiceIntent.FIND_PETROL.value
        assert body2["source_layer"] == SourceLayer.GEMINI_FLASH_LITE.value
        assert body2["action_mode"] == ActionMode.DIVERSION_CONFIRM.value
        assert body2["needs_confirm"] is True
        assert body2["confirm_ttl_seconds"] == 15
        assert body2["candidate"]["kind"] == "petrol"
        assert len(cloud.decision_calls) == 2
        assert len(cloud.flash_calls) == 1
    finally:
        client.__exit__(None, None, None)


def test_layer2_expired_pending_confirm_skips_decision2():
    cfg = Settings(
        internal_api_key="test-key",
        gcs_state_bucket="unused",
        voice_cloud_enabled=True,
    )
    clock = FakeClock(now=2000.0)
    cloud = FakeCloudClient(
        flash=FlashLiteResult(intent=VoiceIntent.SHOW_DETAILS.value, confidence=0.9),
    )
    client, headers, cloud = _make_client(settings=cfg, cloud_client=cloud, wall_clock=clock)
    try:
        # Expired via age_seconds > 15
        r1 = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={
                "text": "頭先嗰個有冇多啲資料",
                "pending_confirm": {
                    "intent": "FIND_TOILET",
                    "age_seconds": 16.0,
                    "ttl_seconds": 15,
                },
            },
        )
        assert r1.status_code == 200
        assert r1.json()["source_layer"] == SourceLayer.GEMINI_FLASH_LITE.value
        assert len(cloud.decision_calls) == 0
        assert len(cloud.flash_calls) == 1

        # Expired via created_at older than 15s
        r2 = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={
                "text": "頭先嗰個有冇多啲資料",
                "pending_confirm": {
                    "intent": "FIND_TOILET",
                    "created_at": 1980.0,
                    "ttl_seconds": 15,
                },
            },
        )
        assert r2.status_code == 200
        assert r2.json()["source_layer"] == SourceLayer.GEMINI_FLASH_LITE.value
        assert len(cloud.decision_calls) == 0
        assert len(cloud.flash_calls) == 2
    finally:
        client.__exit__(None, None, None)


def test_layer2_decision2_timeout_and_flash_chitchat_ignore():
    cfg = Settings(
        internal_api_key="test-key",
        gcs_state_bucket="unused",
        voice_cloud_enabled=True,
    )
    cloud = FakeCloudClient(decision=TimeoutError("upstream timed out"))
    client, headers, cloud = _make_client(settings=cfg, cloud_client=cloud)
    try:
        r_timeout = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={
                "text": "得呀順路去啦",
                "pending_confirm": {"intent": "FIND_TOILET", "age_seconds": 3.0},
            },
        )
        assert r_timeout.status_code == 200
        body_timeout = r_timeout.json()
        assert body_timeout["intent"] == VoiceIntent.UNKNOWN.value
        assert body_timeout["source_layer"] == SourceLayer.FALLBACK.value
        assert body_timeout["fallback_reason"] == "cloud_timeout"

        # Flash-Lite chitchat/noise returns silent CHITCHAT_IGNORE
        cloud.flash = FlashLiteResult(
            intent=VoiceIntent.FIND_PARKING.value,
            confidence=0.91,
            is_chitchat_or_noise=True,
        )
        audio_b64 = base64.b64encode(b"fake-audio-bytes").decode("ascii")
        r_noise = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={
                "audio_base64": audio_b64,
                "audio_mime_type": "audio/webm",
                "audio_duration_seconds": 2.1,
            },
        )
        assert r_noise.status_code == 200
        body_noise = r_noise.json()
        assert body_noise["intent"] == VoiceIntent.CHITCHAT_IGNORE.value
        assert body_noise["source_layer"] == SourceLayer.GEMINI_FLASH_LITE.value
        assert body_noise["spoken_cue"] == ""
        assert body_noise["needs_confirm"] is False
    finally:
        client.__exit__(None, None, None)


def test_gemini_rest_client_request_payload_contracts():
    captured: list[tuple[str, dict[str, str], dict[str, Any], float]] = []

    def fake_opener(request, timeout):
        payload = json.loads(request.data.decode("utf-8"))
        headers = {k.lower(): v for k, v in request.header_items()}
        captured.append((request.full_url, headers, payload, timeout))
        if request.full_url.endswith("/decisions"):
            return _FakeHttpResponse(
                {
                    "answers": {
                        "confirmation": {
                            "type": "choice",
                            "choice": "CONFIRM_NO",
                            "confidence": 0.93,
                        }
                    }
                }
            )
        return _FakeHttpResponse(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "intent": "FIND_AED",
                                            "destination_name": None,
                                            "confidence": 0.97,
                                            "is_chitchat_or_noise": False,
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            }
        )

    cfg = Settings(
        gemini_api_key="unit-test-key",
        voice_cloud_enabled=True,
        voice_cloud_timeout_seconds=3.5,
    )
    client = GeminiRestClient(cfg, opener=fake_opener)
    audio_b64 = base64.b64encode(b"audio-data").decode("ascii")

    d_res = client.classify_confirmation(
        text="唔好啦",
        audio_base64=audio_b64,
        audio_mime_type="audio/webm",
        pending=PendingConfirmContext(intent=VoiceIntent.FIND_TOILET, target_name="測試公廁"),
    )
    assert d_res.choice == "CONFIRM_NO"
    assert d_res.confidence == pytest.approx(0.93)

    url0, hdr0, pay0, t0 = captured[0]
    assert url0.endswith("/decisions")
    assert hdr0["x-goog-api-key"] == "unit-test-key"
    assert pay0["model"] == "gemini-decision-2"
    assert pay0["questions"]["confirmation"]["options"] == [
        "CONFIRM_YES",
        "CONFIRM_NO",
        "NEXT_OPTION",
        "CANCEL",
        "UNRELATED",
    ]
    assert t0 == pytest.approx(3.5)

    f_res = client.classify_utterance(
        text=None,
        audio_base64=audio_b64,
        audio_mime_type="audio/ogg",
    )
    assert f_res.intent == "FIND_AED"
    assert f_res.is_chitchat_or_noise is False

    url1, hdr1, pay1, _ = captured[1]
    assert "gemini-3.1-flash-lite:generateContent" in url1
    assert hdr1["x-goog-api-key"] == "unit-test-key"
    gen_cfg = pay1["generationConfig"]
    assert gen_cfg["thinkingConfig"]["thinkingBudget"] == 0
    assert gen_cfg["responseMimeType"] == "application/json"
    assert gen_cfg["responseSchema"]["required"] == ["intent", "is_chitchat_or_noise"]
    assert any(p.get("inlineData", {}).get("mimeType") == "audio/ogg" for p in pay1["contents"][0]["parts"])


def test_vertex_ai_client_global_and_regional_urls_and_schemas():
    captured: list[tuple[str, dict[str, str], dict[str, Any], float]] = []

    def fake_opener(request, timeout):
        payload = json.loads(request.data.decode("utf-8"))
        headers = {k.lower(): v for k, v in request.header_items()}
        captured.append((request.full_url, headers, payload, timeout))
        if request.full_url.endswith("/decisions"):
            return _FakeHttpResponse(
                {
                    "answers": {
                        "confirmation": {
                            "type": "choice",
                            "choice": "CONFIRM_YES",
                            "confidence": 0.91,
                            "probabilities": {
                                "CONFIRM_YES": 0.91,
                                "CONFIRM_NO": 0.05,
                                "UNRELATED": 0.04,
                            },
                        }
                    },
                    "usage": {"total_output_tokens": 0},
                }
            )
        return _FakeHttpResponse(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "intent": "FIND_EV_CHARGER",
                                            "destination_name": None,
                                            "confidence": 0.94,
                                            "is_chitchat_or_noise": False,
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            }
        )

    cfg = Settings(
        project_id="demo-proj",
        voice_cloud_enabled=True,
        voice_cloud_provider="vertex_ai",
        vertex_ai_location="global",
        gemini_api_key="",
        voice_cloud_timeout_seconds=4.0,
    )
    client = GeminiRestClient(
        cfg,
        opener=fake_opener,
        token_provider=lambda: "mock-oauth-token",
    )
    audio_b64 = base64.b64encode(b"audio-data").decode("ascii")

    f_res = client.classify_utterance(
        text="搵快充",
        audio_base64=audio_b64,
        audio_mime_type="audio/webm",
    )
    assert f_res.intent == "FIND_EV_CHARGER"
    assert f_res.confidence == pytest.approx(0.94)
    assert f_res.is_chitchat_or_noise is False

    url0, hdr0, pay0, t0 = captured[0]
    assert url0 == (
        "https://aiplatform.googleapis.com/v1/projects/demo-proj"
        "/locations/global/publishers/google/models/gemini-3.1-flash-lite:generateContent"
    )
    assert hdr0["authorization"] == "Bearer mock-oauth-token"
    assert "x-goog-api-key" not in hdr0
    assert pay0["contents"][0]["role"] == "user"
    assert pay0["generationConfig"]["responseSchema"]["required"] == [
        "intent",
        "is_chitchat_or_noise",
    ]
    assert any(p.get("inlineData", {}).get("mimeType") == "audio/webm" for p in pay0["contents"][0]["parts"])
    assert t0 == pytest.approx(4.0)

    d_res = client.classify_confirmation(
        text="得呀轉過去",
        audio_base64=audio_b64,
        audio_mime_type="audio/ogg",
        pending=PendingConfirmContext(intent=VoiceIntent.FIND_TOILET, target_name="中環公廁"),
    )
    assert d_res.choice == "CONFIRM_YES"
    assert d_res.confidence == pytest.approx(0.91)

    url1, hdr1, pay1, _ = captured[1]
    assert url1 == (
        "https://aiplatform.googleapis.com/v1beta1/projects/demo-proj"
        "/locations/global/decisions"
    )
    assert hdr1["authorization"] == "Bearer mock-oauth-token"
    assert "x-goog-api-key" not in hdr1
    assert pay1["model"] == "gemini-decision-2"
    assert "options" not in pay1["questions"]["confirmation"]
    assert pay1["questions"]["confirmation"]["criteria"] == {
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
    assert set(pay1["questions"]["confirmation"]["criteria"]) == set(DECISION_2_OPTIONS)
    assert isinstance(pay1["input"], list)
    assert any(
        block.get("type") == "audio" and block.get("mime_type") == "audio/ogg"
        for block in pay1["input"]
    )

    # Non-global generateContent location uses regional host prefix.
    regional_cfg = Settings(
        project_id="demo-proj",
        voice_cloud_enabled=True,
        voice_cloud_provider="vertex_ai",
        vertex_ai_location="us-central1",
        gemini_api_key="",
    )
    regional_client = GeminiRestClient(
        regional_cfg,
        opener=fake_opener,
        token_provider=lambda: "mock-regional-token",
    )
    regional_client.classify_utterance(text="搵油站", audio_base64=None, audio_mime_type="audio/webm")
    url2, hdr2, _, _ = captured[2]
    assert url2 == (
        "https://us-central1-aiplatform.googleapis.com/v1/projects/demo-proj"
        "/locations/us-central1/publishers/google/models/gemini-3.1-flash-lite:generateContent"
    )
    assert hdr2["authorization"] == "Bearer mock-regional-token"

    # Decisions API has no single-region endpoint; asia-east2 / us-central1 route to global.
    regional_client.classify_confirmation(
        text="得呀轉過去",
        audio_base64=None,
        audio_mime_type="audio/webm",
        pending=PendingConfirmContext(intent=VoiceIntent.FIND_TOILET, target_name="中環公廁"),
    )
    url3, _, pay3, _ = captured[3]
    assert url3 == (
        "https://aiplatform.googleapis.com/v1beta1/projects/demo-proj"
        "/locations/global/decisions"
    )
    assert isinstance(pay3["input"], str)
    assert "options" not in pay3["questions"]["confirmation"]


def test_vertex_ai_metadata_token_cache_and_401_single_retry(caplog):
    clock = FakeClock(now=100.0)
    metadata_calls = 0
    vertex_auth_headers: list[str] = []
    vertex_attempts = 0
    force_401_mode = {"always": False, "once": True}

    def fake_opener(request, timeout):
        nonlocal metadata_calls, vertex_attempts
        headers = {k.lower(): v for k, v in request.header_items()}
        if request.full_url.startswith("http://metadata.google.internal/"):
            assert headers.get("metadata-flavor") == "Google"
            metadata_calls += 1
            tok = f"tok-{metadata_calls}"
            return _FakeHttpResponse({"access_token": tok, "expires_in": 3600})

        vertex_attempts += 1
        auth = headers.get("authorization", "")
        vertex_auth_headers.append(auth)
        if force_401_mode["always"] or (force_401_mode["once"] and vertex_attempts == 2):
            raise urllib.error.HTTPError(
                request.full_url,
                401,
                "Unauthorized",
                hdrs=None,
                fp=io.BytesIO(b""),
            )
        return _FakeHttpResponse(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "intent": "FIND_PETROL",
                                            "confidence": 0.85,
                                            "is_chitchat_or_noise": False,
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            }
        )

    cfg = Settings(
        project_id="demo-proj",
        voice_cloud_enabled=True,
        voice_cloud_provider="vertex_ai",
        vertex_ai_location="global",
        vertex_token_cache_ttl_seconds=2700,
    )
    client = GeminiRestClient(cfg, opener=fake_opener, clock=clock)

    with caplog.at_level("WARNING"):
        # First call fetches tok-1.
        res1 = client.classify_utterance(text="搵油", audio_base64=None, audio_mime_type="audio/webm")
        assert res1.intent == "FIND_PETROL"
        assert metadata_calls == 1
        assert vertex_auth_headers == ["Bearer tok-1"]

        # Second call gets 401 with cached tok-1 -> clears cache, fetches tok-2, retries once and succeeds.
        res2 = client.classify_utterance(text="搵油", audio_base64=None, audio_mime_type="audio/webm")
        assert res2.intent == "FIND_PETROL"
        assert metadata_calls == 2
        assert vertex_auth_headers == ["Bearer tok-1", "Bearer tok-1", "Bearer tok-2"]

        # Third call within TTL reuses cached tok-2.
        clock.now += 600.0
        res3 = client.classify_utterance(text="搵油", audio_base64=None, audio_mime_type="audio/webm")
        assert res3.intent == "FIND_PETROL"
        assert metadata_calls == 2
        assert vertex_auth_headers[-1] == "Bearer tok-2"

        # Fourth call past TTL refreshes to tok-3.
        clock.now += 2500.0
        res4 = client.classify_utterance(text="搵油", audio_base64=None, audio_mime_type="audio/webm")
        assert res4.intent == "FIND_PETROL"
        assert metadata_calls == 3
        assert vertex_auth_headers[-1] == "Bearer tok-3"

        # Repeated 401 stops after 1 retry (2 total attempts) and raises HTTPError.
        force_401_mode["always"] = True
        attempts_before = vertex_attempts
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            client.classify_utterance(text="搵油", audio_base64=None, audio_mime_type="audio/webm")
        assert exc_info.value.code == 401
        assert vertex_attempts - attempts_before == 2

    assert "tok-1" not in caplog.text
    assert "tok-2" not in caplog.text
    assert "tok-3" not in caplog.text


def test_voice_intent_service_vertex_ai_qualification_and_safe_fallback(monkeypatch, caplog):
    # 1. Missing project_id in vertex_ai mode falls back cleanly.
    missing_proj_cfg = Settings(
        internal_api_key="test-key",
        gcs_state_bucket="unused",
        voice_cloud_enabled=True,
        voice_cloud_provider="vertex_ai",
        project_id=None,
        gemini_api_key="",
    )
    lookup = UtilityLookupService(missing_proj_cfg)
    svc_missing = VoiceIntentService(missing_proj_cfg, lookup)
    app_missing = create_app(
        missing_proj_cfg,
        repository=FakeRepository(),
        snapshots=FakeSnapshots(),
        utility_lookup=lookup,
        voice_intent_service=svc_missing,
    )
    with TestClient(app_missing) as client:
        resp = client.post(
            "/v1/voice/intent",
            headers={"X-Internal-API-Key": "test-key"},
            json={"text": "差唔多冇晒電點算好"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == VoiceIntent.UNKNOWN.value
        assert body["source_layer"] == SourceLayer.FALLBACK.value
        assert body["fallback_reason"] == "missing_project_id"

    # 2. Default client path (no injected cloud_client) works without GEMINI_API_KEY.
    def fake_urlopen(request, timeout):
        if request.full_url.startswith("http://metadata.google.internal/"):
            return _FakeHttpResponse({"access_token": "secret-token-xyz", "expires_in": 3600})
        payload = json.loads(request.data.decode("utf-8"))
        if request.full_url.endswith("/decisions"):
            return _FakeHttpResponse(
                {
                    "answers": {
                        "confirmation": {
                            "type": "choice",
                            "choice": "CONFIRM_YES",
                            "confidence": 0.9,
                        }
                    }
                }
            )
        return _FakeHttpResponse(
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "intent": "FIND_TOILET",
                                            "confidence": 0.92,
                                            "is_chitchat_or_noise": False,
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr("app.voice_intent_service._default_urlopen", fake_urlopen)
    vertex_cfg = Settings(
        internal_api_key="test-key",
        gcs_state_bucket="unused",
        project_id="demo-proj",
        voice_cloud_enabled=True,
        voice_cloud_provider="vertex_ai",
        vertex_ai_location="global",
        gemini_api_key="",
    )
    svc_ok = VoiceIntentService(vertex_cfg, lookup)
    app_ok = create_app(
        vertex_cfg,
        repository=FakeRepository(),
        snapshots=FakeSnapshots(),
        utility_lookup=lookup,
        voice_intent_service=svc_ok,
    )
    with TestClient(app_ok) as client, caplog.at_level("WARNING"):
        r_utt = client.post(
            "/v1/voice/intent",
            headers={"X-Internal-API-Key": "test-key"},
            json={"text": "忍唔住好急呀", "lat": 22.27631, "lng": 114.13422},
        )
        assert r_utt.status_code == 200
        b_utt = r_utt.json()
        assert b_utt["intent"] == VoiceIntent.FIND_TOILET.value
        assert b_utt["source_layer"] == SourceLayer.GEMINI_FLASH_LITE.value
        assert b_utt["needs_confirm"] is True

        r_cfm = client.post(
            "/v1/voice/intent",
            headers={"X-Internal-API-Key": "test-key"},
            json={
                "text": "好呀順路兜去啦",
                "pending_confirm": {"intent": "FIND_TOILET", "age_seconds": 3.0},
            },
        )
        assert r_cfm.status_code == 200
        b_cfm = r_cfm.json()
        assert b_cfm["intent"] == VoiceIntent.CONFIRM_YES.value
        assert b_cfm["source_layer"] == SourceLayer.GEMINI_DECISION_2.value
    assert "secret-token-xyz" not in caplog.text

    # 3. Token provider failures degrade safely without leaking secrets.
    for error, expected_reason in (
        (urllib.error.URLError("metadata down secret-tok"), "cloud_error"),
        (RuntimeError("empty token secret-tok"), "cloud_error"),
        (TimeoutError("metadata timeout"), "cloud_timeout"),
    ):
        def failing_token_provider(err=error):
            raise err

        failing_client = GeminiRestClient(vertex_cfg, token_provider=failing_token_provider)
        svc_fail = VoiceIntentService(vertex_cfg, lookup, cloud_client=failing_client)
        app_fail = create_app(
            vertex_cfg,
            repository=FakeRepository(),
            snapshots=FakeSnapshots(),
            utility_lookup=lookup,
            voice_intent_service=svc_fail,
        )
        with TestClient(app_fail) as client, caplog.at_level("WARNING"):
            resp = client.post(
                "/v1/voice/intent",
                headers={"X-Internal-API-Key": "test-key"},
                json={"text": "差唔多冇晒電點算好"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["intent"] == VoiceIntent.UNKNOWN.value
            assert body["source_layer"] == SourceLayer.FALLBACK.value
            assert body["fallback_reason"] == expected_reason
        assert "secret-tok" not in caplog.text


# --- 5. Utility Lookup: Real 7 Datasets + AED Street Priority + HA A&E Cache/Degradation ---


def test_real_utility_datasets_all_categories():
    cfg = Settings(internal_api_key="test-key", gcs_state_bucket="unused")
    lookup = UtilityLookupService(cfg, ha_fetcher=lambda url, timeout, headers: {"waitTime": []})
    counts = lookup.dataset_counts()
    assert all(count > 0 for count in counts.values()), f"Expected all 7 datasets loaded: {counts}"

    # Pok Fu Lam paired toilet (has nearest_petrol_name within 500m in real dataset)
    toilet = lookup.find_nearest_toilet(22.27631, 114.13422)
    assert toilet is not None
    assert toilet["kind"] == "toilet"
    assert toilet["nearest_petrol_name"]
    assert toilet["nearest_petrol_m"] <= 500

    # AED
    aed = lookup.find_nearest_aed(22.2774, 114.17623)
    assert aed is not None
    assert aed["kind"] == "aed"
    assert "detail_location" in aed

    # EV charger
    ev = lookup.find_nearest_ev_charger(22.29228, 114.20841)
    assert ev is not None
    assert ev["kind"] == "ev_charger"
    assert isinstance(ev["speeds"], dict)
    assert isinstance(ev["plugs"], list)

    # Petrol station
    petrol = lookup.find_nearest_petrol(22.33746, 114.14627)
    assert petrol is not None
    assert petrol["kind"] == "petrol"
    assert petrol["brand"]

    # LPG station
    lpg = lookup.find_nearest_lpg(22.27505, 114.13)
    assert lpg is not None
    assert lpg["kind"] == "lpg"
    assert lpg["company_tc"]

    # GPA carpark
    gpa = lookup.find_nearest_gpa_carpark(22.26322, 114.24024)
    assert gpa is not None
    assert gpa["kind"] == "gpa_carpark"
    assert gpa["height_limit_m"] is not None

    # HA hospital (gracefully degraded because feed is empty)
    hosp = lookup.find_nearest_ae_hospital(22.27591, 114.17529)
    assert hosp is not None
    assert hosp["kind"] == "ae_hospital"
    assert hosp["code"] == "RH"
    assert hosp["wait_time_status"] == "unavailable"


def test_toilet_spoken_cue_includes_paired_petrol():
    cfg = Settings(internal_api_key="test-key", gcs_state_bucket="unused")
    client, headers, _ = _make_client(settings=cfg)
    try:
        resp = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={"text": "搵公廁", "lat": 22.27631, "lng": 114.13422},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == VoiceIntent.FIND_TOILET.value
        assert body["needs_confirm"] is True
        assert body["confirm_ttl_seconds"] == 15
        assert body["candidate"]["nearest_petrol_name"] in body["spoken_cue"]
        assert str(body["candidate"]["nearest_petrol_m"]) in body["spoken_cue"]
    finally:
        client.__exit__(None, None, None)


def test_aed_prefers_street_level_within_same_distance_band(tmp_path: Path):
    aeds = [
        {
            "id": "aed:indoor",
            "name_tc": "室內商場三樓",
            "address_tc": "灣仔道1號",
            "detail_location": "三樓走廊",
            "lat": 22.27800,
            "lng": 114.17400,
            "street_level": False,
        },
        {
            "id": "aed:street",
            "name_tc": "街面便利店",
            "address_tc": "灣仔道5號",
            "detail_location": "地下正門左邊",
            "lat": 22.27850,  # ~55m farther, inside 150m band
            "lng": 114.17400,
            "street_level": True,
        },
    ]
    (tmp_path / "aed_locations.json").write_text(json.dumps(aeds, ensure_ascii=False), encoding="utf-8")
    assert haversine_meters(22.27800, 114.17400, 22.27850, 114.17400) < 150

    cfg = Settings(utility_assets_dir=str(tmp_path))
    lookup = UtilityLookupService(cfg)
    result = lookup.find_nearest_aed(22.27800, 114.17400)
    assert result is not None
    assert result["id"] == "aed:street"
    assert result["street_level"] is True
    assert result["detail_location"] == "地下正門左邊"


def test_ha_ae_wait_time_cache_user_agent_and_403_degradation(tmp_path: Path):
    hospitals = [
        {
            "id": "ha:RH",
            "code": "RH",
            "name_tc": "律敦治醫院",
            "name_en": "Ruttonjee Hospital",
            "district": "灣仔區",
            "cluster_tc": "香港島醫院聯網",
            "address_tc": "香港灣仔皇后大道東266號",
            "lat": 22.27591,
            "lng": 114.17529,
        }
    ]
    (tmp_path / "ha_ae_hospitals.json").write_text(
        json.dumps(hospitals, ensure_ascii=False),
        encoding="utf-8",
    )

    clock = FakeClock(now=5000.0)
    calls: list[dict[str, str]] = []
    mode = {"state": "ok"}

    def fake_ha_fetcher(url: str, timeout: float, headers: dict[str, str]):
        calls.append(headers)
        if mode["state"] == "403":
            raise urllib.error.HTTPError(url, 403, "Forbidden", hdrs=None, fp=io.BytesIO(b""))
        if mode["state"] == "timeout":
            raise TimeoutError("timed out")
        return {
            "waitTime": [
                {
                    "hospName": "律敦治醫院",
                    "t3p50": "15 分鐘",
                    "t45p50": "2.0 小時",
                    "t45p95": "3.5 小時",
                    "updateTime": "2026-12-29 01:00",
                }
            ]
        }

    cfg = Settings(
        internal_api_key="test-key",
        utility_assets_dir=str(tmp_path),
        ha_ae_cache_ttl_seconds=300,
    )
    lookup = UtilityLookupService(cfg, ha_fetcher=fake_ha_fetcher, clock=clock)

    # First fetch hits upstream with browser User-Agent.
    h1 = lookup.find_nearest_ae_hospital(22.27591, 114.17529)
    assert h1 is not None
    assert h1["wait_time_status"] == "ok"
    assert h1["wait_time_summary"] == "2.0 小時"
    assert len(calls) == 1
    assert "Mozilla/5.0" in calls[0]["User-Agent"]

    # Within 5 minutes -> served from cache.
    clock.now += 120.0
    h2 = lookup.find_nearest_ae_hospital(22.27591, 114.17529)
    assert h2 is not None and h2["wait_time_summary"] == "2.0 小時"
    assert len(calls) == 1

    # After 5 minutes + HTTP 403 -> gracefully degraded.
    clock.now += 200.0
    mode["state"] = "403"
    client, headers, _ = _make_client(settings=cfg, utility_lookup=lookup)
    try:
        resp = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={"text": "去急症室", "lat": 22.27591, "lng": 114.17529},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == VoiceIntent.FIND_AE_HOSPITAL.value
        assert body["candidate"]["wait_time_status"] == "unavailable"
        assert body["candidate"]["wait_time_error"] == "http_403"
        assert "等候時間暫時未更新" in body["spoken_cue"]
        assert "律敦治醫院" in body["spoken_cue"]
        assert len(calls) == 2

        # Transient error was NOT cached -> timeout test also hits fetcher cleanly.
        mode["state"] = "timeout"
        h4 = lookup.find_nearest_ae_hospital(22.27591, 114.17529)
        assert h4 is not None
        assert h4["wait_time_error"] == "timeout"
        assert len(calls) == 3
    finally:
        client.__exit__(None, None, None)


# --- 6. API Auth & Response Contract ---


def test_voice_intent_endpoint_requires_api_key():
    client, headers, _ = _make_client()
    try:
        no_key = client.post("/v1/voice/intent", json={"text": "搵公廁"})
        assert no_key.status_code == 401

        bad_key = client.post(
            "/v1/voice/intent",
            headers={"X-Internal-API-Key": "wrong-key"},
            json={"text": "搵公廁"},
        )
        assert bad_key.status_code == 401

        ok = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={"text": "搵公廁", "lat": 22.27631, "lng": 114.13422},
        )
        assert ok.status_code == 200
        keys = set(ok.json().keys())
        assert {
            "intent",
            "action_mode",
            "needs_confirm",
            "confirm_ttl_seconds",
            "spoken_cue",
            "candidate",
            "source_layer",
            "fallback_reason",
        }.issubset(keys)
    finally:
        client.__exit__(None, None, None)


# --- 7. Live E2E Edge-Case Regression Tests ---


def test_cancel_rule_allows_long_sentence_with_stop_word_and_matches_explicit_cancels():
    cfg = Settings(
        internal_api_key="test-key",
        gcs_state_bucket="unused",
        voice_cloud_enabled=True,
    )
    cloud = FakeCloudClient(
        flash=FlashLiteResult(intent=VoiceIntent.FIND_TOILET.value, confidence=0.92),
    )
    client, headers, cloud = _make_client(settings=cfg, cloud_client=cloud)
    try:
        resp = client.post(
            "/v1/voice/intent",
            headers=headers,
            json={
                "text": "個小朋友話肚痛忍唔住啦，快啲睇下邊度停低解決",
                "lat": 22.27631,
                "lng": 114.13422,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == VoiceIntent.FIND_TOILET.value
        assert body["source_layer"] == SourceLayer.GEMINI_FLASH_LITE.value
        assert len(cloud.flash_calls) == 1

        flash_calls_before = len(cloud.flash_calls)
        for cancel_text in (
            "停",
            "停低",
            "停啦",
            "停低！",
            "泊車助手，停低。",
            "唔要",
            "算數",
            "停止導航",
            "停止語音",
            "唔去喇",
            "唔轉喇",
        ):
            r_cancel = client.post(
                "/v1/voice/intent",
                headers=headers,
                json={"text": cancel_text, "lat": 22.27631, "lng": 114.13422},
            )
            assert r_cancel.status_code == 200, f"failed for {cancel_text}"
            b_cancel = r_cancel.json()
            assert b_cancel["intent"] == VoiceIntent.CANCEL.value, f"failed for {cancel_text}"
            assert b_cancel["source_layer"] == SourceLayer.PYTHON_RULE.value, f"failed for {cancel_text}"
        assert len(cloud.flash_calls) == flash_calls_before
    finally:
        client.__exit__(None, None, None)


def test_voice_intent_rejects_zero_and_out_of_hk_coordinates():
    cfg = Settings(
        internal_api_key="test-key",
        gcs_state_bucket="unused",
        voice_cloud_enabled=True,
    )
    client, headers, cloud = _make_client(settings=cfg)
    try:
        for lat, lng in (
            (0.0, 0.0),
            (35.6762, 139.6503),
            (22.09, 114.17),
            (22.61, 114.17),
            (22.28, 113.79),
            (22.28, 114.51),
        ):
            resp = client.post(
                "/v1/voice/intent",
                headers=headers,
                json={"text": "搵公廁", "lat": lat, "lng": lng},
            )
            assert resp.status_code == 422, f"expected 422 for ({lat}, {lng}), got {resp.status_code}"
        assert cloud.decision_calls == []
        assert cloud.flash_calls == []

        for lat, lng in ((22.10, 113.80), (22.60, 114.50)):
            resp_ok = client.post(
                "/v1/voice/intent",
                headers=headers,
                json={"text": "搵公廁", "lat": lat, "lng": lng},
            )
            assert resp_ok.status_code == 200, f"expected 200 for ({lat}, {lng}), got {resp_ok.status_code}"
    finally:
        client.__exit__(None, None, None)


def test_vertex_ai_classify_confirmation_prompt_guides_unrelated_vs_confirm_no():
    captured_payloads: list[dict[str, Any]] = []

    def fake_opener(request, timeout):
        captured_payloads.append(json.loads(request.data.decode("utf-8")))
        return _FakeHttpResponse(
            {
                "answers": {
                    "confirmation": {
                        "type": "choice",
                        "choice": "UNRELATED",
                        "confidence": 0.94,
                    }
                }
            }
        )

    cfg = Settings(
        project_id="demo-proj",
        voice_cloud_enabled=True,
        voice_cloud_provider="vertex_ai",
        vertex_ai_location="global",
        gemini_api_key="",
    )
    client = GeminiRestClient(
        cfg,
        opener=fake_opener,
        token_provider=lambda: "mock-token",
    )
    result = client.classify_confirmation(
        text="哇前面紅綠燈塞死晒",
        audio_base64=None,
        audio_mime_type="audio/webm",
        pending=PendingConfirmContext(intent=VoiceIntent.FIND_TOILET, target_name="中環公廁"),
    )
    assert result.choice == "UNRELATED"
    assert result.confidence == pytest.approx(0.94)
    assert len(captured_payloads) == 1
    payload = captured_payloads[0]
    prompt_text = payload["questions"]["confirmation"]["instructions"]
    assert "CONFIRM_NO" in prompt_text
    assert "NEXT_OPTION" in prompt_text
    assert "CANCEL" in prompt_text
    assert "UNRELATED" in prompt_text
    assert "chitchat" in prompt_text.lower()
    assert "traffic" in prompt_text.lower()
    assert "哇前面紅綠燈塞死晒" in payload["input"]
    assert "options" not in payload["questions"]["confirmation"]
    assert set(payload["questions"]["confirmation"]["criteria"]) == set(DECISION_2_OPTIONS)


def _vertex_settings(**overrides: Any) -> Settings:
    values = {
        "project_id": "demo-proj",
        "voice_cloud_enabled": True,
        "voice_cloud_provider": "vertex_ai",
        "vertex_ai_location": "global",
        "gemini_api_key": "",
        "internal_api_key": "test-key",
        "gcs_state_bucket": "unused",
    }
    values.update(overrides)
    return Settings(**values)


def _pending_toilet() -> PendingConfirmContext:
    return PendingConfirmContext(intent=VoiceIntent.FIND_TOILET, target_name="中環公廁")


def _decisions_answer(choice: str, confidence: float = 0.9815) -> dict[str, Any]:
    return {
        "answers": {
            "confirmation": {
                "type": "choice",
                "choice": choice,
                "confidence": confidence,
                "probabilities": {
                    option: (0.9815 if choice == option else 0.004625)
                    for option in DECISION_2_OPTIONS
                },
            }
        },
        "usage": {"total_output_tokens": 0},
    }


def _generate_content_choice(choice: str, confidence: float = 0.88) -> dict[str, Any]:
    return {
        "candidates": [
            {
                "content": {
                    "parts": [{"text": json.dumps({"choice": choice, "confidence": confidence})}]
                }
            }
        ]
    }


@pytest.mark.parametrize(
    ("location", "expected_url"),
    [
        (
            "global",
            "https://aiplatform.googleapis.com/v1beta1/projects/demo-proj/locations/global/decisions",
        ),
        (
            "us",
            "https://aiplatform.us.rep.googleapis.com/v1beta1/projects/demo-proj/locations/us/decisions",
        ),
        (
            "eu",
            "https://aiplatform.eu.rep.googleapis.com/v1beta1/projects/demo-proj/locations/eu/decisions",
        ),
        (
            "asia-east2",
            "https://aiplatform.googleapis.com/v1beta1/projects/demo-proj/locations/global/decisions",
        ),
    ],
)
def test_vertex_ai_decisions_api_urls_for_global_us_eu_and_regional_fallback(location, expected_url):
    captured: list[str] = []

    def fake_opener(request, timeout):
        captured.append(request.full_url)
        return _FakeHttpResponse(_decisions_answer("CONFIRM_YES"))

    client = GeminiRestClient(
        _vertex_settings(vertex_ai_location=location),
        opener=fake_opener,
        token_provider=lambda: "mock-oauth-token",
    )
    result = client.classify_confirmation(
        text="得呀轉過去",
        audio_base64=None,
        audio_mime_type="audio/webm",
        pending=_pending_toilet(),
    )
    assert result.choice == "CONFIRM_YES"
    assert captured == [expected_url]


def test_vertex_ai_decisions_payload_uses_criteria_and_never_sends_options():
    captured: list[dict[str, Any]] = []

    def fake_opener(request, timeout):
        payload = json.loads(request.data.decode("utf-8"))
        captured.append(payload)
        headers = {k.lower(): v for k, v in request.header_items()}
        assert headers["authorization"] == "Bearer mock-oauth-token"
        assert headers["content-type"] == "application/json"
        return _FakeHttpResponse(_decisions_answer("CONFIRM_NO", 0.93))

    client = GeminiRestClient(
        _vertex_settings(),
        opener=fake_opener,
        token_provider=lambda: "mock-oauth-token",
    )
    result = client.classify_confirmation(
        text="唔好轉過去",
        audio_base64=None,
        audio_mime_type="audio/webm",
        pending=_pending_toilet(),
    )
    assert result.choice == "CONFIRM_NO"
    assert result.confidence == pytest.approx(0.93)
    payload = captured[0]
    question = payload["questions"]["confirmation"]
    assert payload["model"] == "gemini-decision-2"
    assert isinstance(payload["input"], str)
    assert "唔好轉過去" in payload["input"]
    assert question["type"] == "choice"
    assert "options" not in question
    assert "options" not in payload
    assert question["criteria"]["CONFIRM_YES"]
    assert question["criteria"]["CONFIRM_NO"]
    assert question["criteria"]["NEXT_OPTION"]
    assert question["criteria"]["CANCEL"]
    assert question["criteria"]["UNRELATED"]
    assert set(question["criteria"]) == set(DECISION_2_OPTIONS)


@pytest.mark.parametrize("choice", list(DECISION_2_OPTIONS))
def test_vertex_ai_decisions_parses_choice_and_confidence(choice):
    def fake_opener(request, timeout):
        return _FakeHttpResponse(_decisions_answer(choice, 0.9815))

    client = GeminiRestClient(
        _vertex_settings(),
        opener=fake_opener,
        token_provider=lambda: "mock-oauth-token",
    )
    result = client.classify_confirmation(
        text="得呀",
        audio_base64=None,
        audio_mime_type="audio/webm",
        pending=_pending_toilet(),
    )
    assert result.choice == choice
    assert result.confidence == pytest.approx(0.9815)


def test_vertex_ai_decisions_audio_uses_multimodal_blocks_and_text_absent_path():
    captured: list[dict[str, Any]] = []

    def fake_opener(request, timeout):
        captured.append(json.loads(request.data.decode("utf-8")))
        return _FakeHttpResponse(_decisions_answer("CONFIRM_YES", 0.9))

    client = GeminiRestClient(
        _vertex_settings(),
        opener=fake_opener,
        token_provider=lambda: "mock-oauth-token",
    )
    audio_b64 = base64.b64encode(b"confirm-audio").decode("ascii")
    result = client.classify_confirmation(
        text=None,
        audio_base64=audio_b64,
        audio_mime_type="audio/webm",
        pending=_pending_toilet(),
    )
    assert result.choice == "CONFIRM_YES"
    payload = captured[0]
    assert isinstance(payload["input"], list)
    assert payload["input"][0]["type"] == "text"
    audio_block = payload["input"][-1]
    assert audio_block == {"type": "audio", "mime_type": "audio/webm", "data": audio_b64}
    assert "options" not in payload["questions"]["confirmation"]


def test_vertex_ai_unsupported_confirmation_audio_falls_back_to_generate_content():
    captured_urls: list[str] = []

    def fake_opener(request, timeout):
        captured_urls.append(request.full_url)
        payload = json.loads(request.data.decode("utf-8"))
        assert "generationConfig" in payload
        return _FakeHttpResponse(_generate_content_choice("CONFIRM_NO", 0.87))

    client = GeminiRestClient(
        _vertex_settings(),
        opener=fake_opener,
        token_provider=lambda: "mock-oauth-token",
    )
    audio_b64 = base64.b64encode(b"opus-audio").decode("ascii")
    result = client.classify_confirmation(
        text=None,
        audio_base64=audio_b64,
        audio_mime_type="audio/opus",
        pending=_pending_toilet(),
    )
    assert result.choice == "CONFIRM_NO"
    assert len(captured_urls) == 1
    assert captured_urls[0].endswith("gemini-3.1-flash-lite:generateContent")
    assert not captured_urls[0].endswith("/decisions")


def test_vertex_ai_decisions_401_refreshes_token_once(caplog):
    metadata_calls = 0
    decisions_auths: list[str] = []
    decisions_attempts = 0

    def fake_opener(request, timeout):
        nonlocal metadata_calls, decisions_attempts
        headers = {k.lower(): v for k, v in request.header_items()}
        if request.full_url.startswith("http://metadata.google.internal/"):
            metadata_calls += 1
            return _FakeHttpResponse(
                {"access_token": f"secret-decision-tok-{metadata_calls}", "expires_in": 3600}
            )
        decisions_attempts += 1
        decisions_auths.append(headers.get("authorization", ""))
        if decisions_attempts == 1:
            raise urllib.error.HTTPError(
                request.full_url,
                401,
                "Unauthorized secret-decision-tok-1",
                hdrs=None,
                fp=io.BytesIO(b""),
            )
        return _FakeHttpResponse(_decisions_answer("CONFIRM_YES", 0.95))

    client = GeminiRestClient(_vertex_settings(), opener=fake_opener)
    with caplog.at_level("WARNING"):
        result = client.classify_confirmation(
            text="得呀轉過去",
            audio_base64=None,
            audio_mime_type="audio/webm",
            pending=_pending_toilet(),
        )
    assert result.choice == "CONFIRM_YES"
    assert metadata_calls == 2
    assert decisions_auths == [
        "Bearer secret-decision-tok-1",
        "Bearer secret-decision-tok-2",
    ]
    assert "secret-decision-tok-1" not in caplog.text
    assert "secret-decision-tok-2" not in caplog.text


@pytest.mark.parametrize("failure_kind", ["http", "url", "timeout", "parse"])
def test_vertex_ai_decisions_failure_falls_back_to_flash_lite(failure_kind, caplog):
    captured_urls: list[str] = []

    def fake_opener(request, timeout):
        captured_urls.append(request.full_url)
        if request.full_url.endswith("/decisions"):
            if failure_kind == "http":
                raise urllib.error.HTTPError(
                    request.full_url,
                    503,
                    "unavailable secret-decision-token",
                    hdrs=None,
                    fp=io.BytesIO(b""),
                )
            if failure_kind == "url":
                raise urllib.error.URLError("network down secret-decision-token")
            if failure_kind == "timeout":
                raise TimeoutError("decisions timeout secret-decision-token")
            raise ValueError("not-json secret-decision-token")
        payload = json.loads(request.data.decode("utf-8"))
        assert payload["generationConfig"]["responseSchema"]["required"] == ["choice"]
        return _FakeHttpResponse(_generate_content_choice("CONFIRM_YES", 0.86))

    client = GeminiRestClient(
        _vertex_settings(),
        opener=fake_opener,
        token_provider=lambda: "secret-decision-token",
    )
    with caplog.at_level("WARNING"):
        result = client.classify_confirmation(
            text="得呀轉過去",
            audio_base64=None,
            audio_mime_type="audio/webm",
            pending=_pending_toilet(),
        )
    assert result.choice == "CONFIRM_YES"
    assert result.confidence == pytest.approx(0.86)
    assert captured_urls[0].endswith("/locations/global/decisions")
    assert captured_urls[1].endswith("gemini-3.1-flash-lite:generateContent")
    assert "falling back to generateContent" in caplog.text
    assert "secret-decision-token" not in caplog.text
    assert "network down" not in caplog.text
    assert "decisions timeout" not in caplog.text


def test_vertex_ai_confirmation_success_reports_gemini_decision_2_source_layer():
    def fake_opener(request, timeout):
        if request.full_url.endswith("/decisions"):
            return _FakeHttpResponse(_decisions_answer("CONFIRM_YES", 0.9815))
        raise AssertionError(f"unexpected URL {request.full_url}")

    cfg = _vertex_settings()
    lookup = UtilityLookupService(cfg)
    cloud = GeminiRestClient(
        cfg,
        opener=fake_opener,
        token_provider=lambda: "secret-layer-token",
    )
    service = VoiceIntentService(cfg, lookup, cloud_client=cloud)
    app = create_app(
        cfg,
        repository=FakeRepository(),
        snapshots=FakeSnapshots(),
        utility_lookup=lookup,
        voice_intent_service=service,
    )
    with TestClient(app) as client:
        resp = client.post(
            "/v1/voice/intent",
            headers={"X-Internal-API-Key": "test-key"},
            json={
                "text": "好呀順路兜去啦",
                "pending_confirm": {"intent": "FIND_TOILET", "age_seconds": 3.0},
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == VoiceIntent.CONFIRM_YES.value
        assert body["source_layer"] == SourceLayer.GEMINI_DECISION_2.value
        assert body["confidence"] == pytest.approx(0.9815)


@pytest.mark.parametrize(
    ("choice", "expected_intent"),
    [
        ("NEXT_OPTION", VoiceIntent.NEXT_OPTION),
        ("CANCEL", VoiceIntent.CANCEL),
    ],
)
def test_vertex_ai_pending_confirm_maps_next_option_and_cancel(choice, expected_intent):
    def fake_opener(request, timeout):
        if request.full_url.endswith("/decisions"):
            return _FakeHttpResponse(_decisions_answer(choice, 0.94))
        raise AssertionError(f"unexpected URL {request.full_url}")

    cfg = _vertex_settings()
    lookup = UtilityLookupService(cfg)
    cloud = GeminiRestClient(
        cfg,
        opener=fake_opener,
        token_provider=lambda: "secret-layer-token",
    )
    service = VoiceIntentService(cfg, lookup, cloud_client=cloud)
    app = create_app(
        cfg,
        repository=FakeRepository(),
        snapshots=FakeSnapshots(),
        utility_lookup=lookup,
        voice_intent_service=service,
    )
    with TestClient(app) as client:
        resp = client.post(
            "/v1/voice/intent",
            headers={"X-Internal-API-Key": "test-key"},
            json={
                "text": "換第二個場" if choice == "NEXT_OPTION" else "取消晒唔使搵",
                "pending_confirm": {"intent": "FIND_TOILET", "age_seconds": 3.0},
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["intent"] == expected_intent.value
        assert body["source_layer"] == SourceLayer.GEMINI_DECISION_2.value
        assert body["confidence"] == pytest.approx(0.94)


def test_ai_studio_confirmation_path_still_uses_options_payload():
    captured: list[dict[str, Any]] = []

    def fake_opener(request, timeout):
        captured.append(
            {
                "url": request.full_url,
                "payload": json.loads(request.data.decode("utf-8")),
            }
        )
        return _FakeHttpResponse(_decisions_answer("CONFIRM_YES", 0.9))

    cfg = Settings(
        gemini_api_key="unit-test-key",
        voice_cloud_enabled=True,
        voice_cloud_provider="ai_studio",
    )
    client = GeminiRestClient(cfg, opener=fake_opener)
    result = client.classify_confirmation(
        text="得呀",
        audio_base64=None,
        audio_mime_type="audio/webm",
        pending=_pending_toilet(),
    )
    assert result.choice == "CONFIRM_YES"
    assert captured[0]["url"].endswith("/decisions")
    question = captured[0]["payload"]["questions"]["confirmation"]
    assert question["options"] == [
        "CONFIRM_YES",
        "CONFIRM_NO",
        "NEXT_OPTION",
        "CANCEL",
        "UNRELATED",
    ]
    assert "criteria" not in question
