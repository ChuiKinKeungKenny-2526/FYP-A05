import '../constants/app_config.dart';
import '../net/voice_intent_models.dart';
import '../utility/utility_models.dart';

/// 兩步輕量繞路確認狀態（10–15 秒自動逾時；逾時或取消不改寫原導航路線）。
class PendingDiversion {
  const PendingDiversion({
    required this.intent,
    required this.targetName,
    required this.targetLat,
    required this.targetLng,
    required this.distanceM,
    required this.spokenCue,
    required this.createdAtMs,
    this.category,
    this.targetId,
    this.targetAddress = '',
    this.ttlSeconds = AppConfig.diversionConfirmDefaultTtlSeconds,
    this.candidate,
    this.sourceLayer = 'offline_utility',
  });

  final String intent;
  final UtilityCategory? category;
  final String? targetId;
  final String targetName;
  final String targetAddress;
  final double targetLat;
  final double targetLng;
  final int distanceM;
  final String spokenCue;
  final int createdAtMs;
  final int ttlSeconds;
  final UtilityCandidate? candidate;
  final String sourceLayer;

  int get effectiveTtlSeconds => ttlSeconds.clamp(
        AppConfig.diversionConfirmMinTtlSeconds,
        AppConfig.diversionConfirmMaxTtlSeconds,
      );

  String get formattedDistance {
    final safe = distanceM < 0 ? 0 : distanceM;
    if (safe >= 1000) return '約 ${(safe / 1000.0).toStringAsFixed(1)} 公里';
    return '約 $safe 米';
  }

  PendingConfirmContextPayload toPendingConfirmPayload(int nowMs) {
    final ageSec = (nowMs - createdAtMs).clamp(0, 3600000) / 1000.0;
    return PendingConfirmContextPayload(
      intent: intent,
      targetName: targetName,
      targetId: targetId,
      targetLat: targetLat,
      targetLng: targetLng,
      createdAt: createdAtMs / 1000.0,
      ageSeconds: ageSec,
      ttlSeconds: effectiveTtlSeconds,
    );
  }
}

/// 單格（1-slot）原本目的地記憶，只存於記憶體，完程即清除，覆蓋較舊紀錄。
class PreviousTripContext {
  const PreviousTripContext({
    required this.destinationName,
    required this.destLat,
    required this.destLng,
    required this.savedAtMs,
    this.destinationPoiId,
  });

  final String destinationName;
  final double? destLat;
  final double? destLng;
  final String? destinationPoiId;
  final int savedAtMs;
}

class VoiceRouteResult {
  const VoiceRouteResult({
    required this.handledCode,
    required this.sourceLayer,
    this.spokenCue,
    this.pendingDiversion,
    this.usedCloud = false,
    this.usedOfflineFallback = false,
  });

  final String handledCode;
  final String sourceLayer;
  final String? spokenCue;
  final PendingDiversion? pendingDiversion;
  final bool usedCloud;
  final bool usedOfflineFallback;
}
