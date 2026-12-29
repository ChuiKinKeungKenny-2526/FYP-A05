import 'dart:convert';

import '../constants/native_config.dart';
import '../utility/utility_models.dart';

/// 對應 `server/app/voice_intent_schema.py` 嘅 `PendingConfirmContext`。
/// 後端使用 `ConfigDict(extra="forbid")`，只序列化精確契約欄位。
class PendingConfirmContextPayload {
  const PendingConfirmContextPayload({
    required this.intent,
    this.targetName,
    this.targetId,
    this.targetLat,
    this.targetLng,
    this.createdAt,
    this.ageSeconds,
    this.ttlSeconds = 15,
  });

  final String intent;
  final String? targetName;
  final String? targetId;
  final double? targetLat;
  final double? targetLng;
  final double? createdAt;
  final double? ageSeconds;
  final int ttlSeconds;

  Map<String, Object?> toJson() {
    final safeTtl = ttlSeconds.clamp(1, 60);
    return {
      'intent': intent,
      if (targetName != null && targetName!.isNotEmpty)
        'target_name': targetName!.length > 200
            ? targetName!.substring(0, 200)
            : targetName,
      if (targetId != null && targetId!.isNotEmpty)
        'target_id':
            targetId!.length > 128 ? targetId!.substring(0, 128) : targetId,
      if (targetLat != null && targetLng != null) 'target_lat': targetLat,
      if (targetLat != null && targetLng != null) 'target_lng': targetLng,
      'created_at': ?createdAt,
      if (ageSeconds != null && ageSeconds! >= 0) 'age_seconds': ageSeconds,
      'ttl_seconds': safeTtl,
    };
  }
}

/// 對應 `server/app/voice_intent_schema.py` 嘅 `VoiceIntentRequest`。
/// 後端使用 `ConfigDict(extra="forbid")`，只序列化精確契約欄位。
class VoiceIntentRequestPayload {
  const VoiceIntentRequestPayload({
    this.sessionId,
    this.text,
    this.audioBase64,
    this.audioMimeType = 'audio/webm',
    this.audioDurationSeconds,
    this.lat,
    this.lng,
    this.speechLocale = NativeConfig.SPEECH_LOCALE_DEFAULT,
    this.pendingConfirm,
  });

  final String? sessionId;
  final String? text;
  final String? audioBase64;
  final String audioMimeType;
  final double? audioDurationSeconds;
  final double? lat;
  final double? lng;
  final String speechLocale;
  final PendingConfirmContextPayload? pendingConfirm;

  bool get hasPairedCoords => (lat == null) == (lng == null);

  bool get hasInput {
    final trimmedText = text?.trim() ?? '';
    final trimmedAudio = audioBase64?.trim() ?? '';
    return trimmedText.isNotEmpty || trimmedAudio.isNotEmpty;
  }

  Map<String, Object?> toJson() {
    final trimmedSession = sessionId?.trim();
    final safeSession = trimmedSession != null &&
            trimmedSession.isNotEmpty &&
            !trimmedSession.contains('/')
        ? (trimmedSession.length > 128
            ? trimmedSession.substring(0, 128)
            : trimmedSession)
        : null;
    final trimmedText = text?.trim();
    final safeText = trimmedText != null && trimmedText.isNotEmpty
        ? (trimmedText.length > 500 ? trimmedText.substring(0, 500) : trimmedText)
        : null;
    final trimmedAudio = audioBase64?.trim();
    final safeAudio =
        trimmedAudio != null && trimmedAudio.isNotEmpty ? trimmedAudio : null;
    final pairedCoords = lat != null && lng != null;

    return {
      'session_id': ?safeSession,
      'text': ?safeText,
      'audio_base64': ?safeAudio,
      if (safeAudio != null) 'audio_mime_type': audioMimeType,
      if (safeAudio != null) 'audio_duration_seconds': ?audioDurationSeconds,
      if (pairedCoords) 'lat': lat,
      if (pairedCoords) 'lng': lng,
      'speech_locale': speechLocale,
      if (pendingConfirm != null) 'pending_confirm': pendingConfirm!.toJson(),
    };
  }
}

/// 對應 `server/app/voice_intent_schema.py` 嘅 `VoiceIntentResponse`。
class VoiceIntentResponseData {
  const VoiceIntentResponseData({
    required this.intent,
    required this.actionMode,
    required this.needsConfirm,
    required this.confirmTtlSeconds,
    required this.spokenCue,
    required this.sourceLayer,
    this.candidate,
    this.rawCandidate,
    this.destinationName,
    this.confidence,
    this.fallbackReason,
  });

  final String intent;
  final String actionMode;
  final bool needsConfirm;
  final int confirmTtlSeconds;
  final String spokenCue;
  final UtilityCandidate? candidate;
  final Map<String, Object?>? rawCandidate;
  final String? destinationName;
  final double? confidence;
  final String sourceLayer;
  final String? fallbackReason;

  bool get isDiversionConfirm => actionMode == 'DIVERSION_CONFIRM';

  bool get isFallback => sourceLayer == 'fallback';

  static VoiceIntentResponseData? fromJson(String bodyJson) {
    if (bodyJson.trim().isEmpty) return null;
    final Object? decoded;
    try {
      decoded = jsonDecode(bodyJson);
    } catch (_) {
      return null;
    }
    if (decoded is! Map) return null;
    final map = Map<String, Object?>.from(decoded);
    final intent = map['intent'];
    final actionMode = map['action_mode'];
    final sourceLayer = map['source_layer'];
    final spokenCue = map['spoken_cue'];
    if (intent is! String ||
        intent.trim().isEmpty ||
        actionMode is! String ||
        sourceLayer is! String ||
        spokenCue is! String) {
      return null;
    }
    final rawCandidateObj = map['candidate'];
    Map<String, Object?>? rawCandidate;
    UtilityCandidate? candidate;
    if (rawCandidateObj is Map) {
      rawCandidate = Map<String, Object?>.from(rawCandidateObj);
      candidate = UtilityCandidate.fromJson(rawCandidate);
    }
    final rawConf = map['confidence'];
    final confidence =
        rawConf is num && rawConf.isFinite ? rawConf.toDouble() : null;
    final rawDest = map['destination_name'];
    final destinationName =
        rawDest is String && rawDest.trim().isNotEmpty ? rawDest.trim() : null;
    final rawFallback = map['fallback_reason'];
    final fallbackReason = rawFallback is String && rawFallback.trim().isNotEmpty
        ? rawFallback.trim()
        : null;
    return VoiceIntentResponseData(
      intent: intent.trim(),
      actionMode: actionMode.trim(),
      needsConfirm: map['needs_confirm'] == true,
      confirmTtlSeconds: (map['confirm_ttl_seconds'] as num?)?.toInt() ?? 0,
      spokenCue: spokenCue,
      candidate: candidate,
      rawCandidate: rawCandidate,
      destinationName: destinationName,
      confidence: confidence,
      sourceLayer: sourceLayer.trim(),
      fallbackReason: fallbackReason,
    );
  }
}

class VoiceIntentCallResult {
  const VoiceIntentCallResult({
    required this.succeeded,
    required this.httpStatus,
    this.response,
    this.timedOut = false,
    this.networkError = false,
    this.shouldFallbackLocally = false,
  });

  final bool succeeded;
  final int? httpStatus;
  final VoiceIntentResponseData? response;
  final bool timedOut;
  final bool networkError;
  final bool shouldFallbackLocally;
}
