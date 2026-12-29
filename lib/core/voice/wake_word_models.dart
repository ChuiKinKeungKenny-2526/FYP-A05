import 'package:copilot/core/constants/native_config.dart';

/// Mutually-exclusive 3-way wake-word engine selector for English `"Hey Parking"`.
enum WakeWordEngineMode {
  offTapToTalk('off_tap', '關閉／撳掣'),
  picovoicePorcupine('porcupine', 'Porcupine'),
  sherpaOnnxKws('sherpa_onnx', 'Sherpa-ONNX');

  const WakeWordEngineMode(this.wireName, this.label);

  final String wireName;
  final String label;

  static const WakeWordEngineMode defaultMode = WakeWordEngineMode.offTapToTalk;

  bool get isWakeWordActive => this != WakeWordEngineMode.offTapToTalk;

  static WakeWordEngineMode fromWire(String? raw) {
    final normalized = raw?.trim().toLowerCase();
    if (normalized == null || normalized.isEmpty) return defaultMode;
    for (final mode in WakeWordEngineMode.values) {
      if (mode.wireName.toLowerCase() == normalized || mode.name.toLowerCase() == normalized) {
        return mode;
      }
    }
    return defaultMode;
  }
}

class WakeWordStatus {
  const WakeWordStatus({
    required this.activeMode,
    required this.configuredMode,
    required this.wakePhrase,
    required this.porcupineReady,
    required this.sherpaReady,
    required this.unavailableReasons,
    required this.engineRunning,
    required this.pausedByStt,
    required this.pausedByTts,
  });

  final WakeWordEngineMode activeMode;
  final WakeWordEngineMode configuredMode;
  final String wakePhrase;
  final bool porcupineReady;
  final bool sherpaReady;
  final Map<String, String> unavailableReasons;
  final bool engineRunning;
  final bool pausedByStt;
  final bool pausedByTts;

  bool get fellBackToOff => configuredMode.isWakeWordActive && activeMode == WakeWordEngineMode.offTapToTalk;

  String? reasonFor(WakeWordEngineMode mode) => unavailableReasons[mode.wireName];

  factory WakeWordStatus.initial({
    WakeWordEngineMode configuredMode = WakeWordEngineMode.defaultMode,
  }) =>
      WakeWordStatus(
        activeMode: WakeWordEngineMode.defaultMode,
        configuredMode: configuredMode,
        wakePhrase: NativeConfig.WAKE_PHRASE,
        porcupineReady: false,
        sherpaReady: false,
        unavailableReasons: const {},
        engineRunning: false,
        pausedByStt: false,
        pausedByTts: false,
      );

  factory WakeWordStatus.fromMap(Map<Object?, Object?> raw) {
    final reasons = <String, String>{};
    final rawReasons = raw['unavailableReasons'];
    if (rawReasons is Map) {
      for (final entry in rawReasons.entries) {
        final key = entry.key?.toString();
        final value = entry.value?.toString();
        if (key != null && value != null && value.isNotEmpty) {
          reasons[key] = value;
        }
      }
    }
    return WakeWordStatus(
      activeMode: WakeWordEngineMode.fromWire(raw['activeMode'] as String?),
      configuredMode: WakeWordEngineMode.fromWire(raw['configuredMode'] as String?),
      wakePhrase: raw['wakePhrase'] as String? ?? NativeConfig.WAKE_PHRASE,
      porcupineReady: raw['porcupineReady'] == true,
      sherpaReady: raw['sherpaReady'] == true,
      unavailableReasons: reasons,
      engineRunning: raw['engineRunning'] == true,
      pausedByStt: raw['pausedByStt'] == true,
      pausedByTts: raw['pausedByTts'] == true,
    );
  }
}

class WakeWordTelemetryEntry {
  const WakeWordTelemetryEntry({
    required this.mode,
    required this.keyword,
    required this.detectLatencyMs,
    required this.chimeToSttMs,
    required this.score,
    required this.outcome,
    required this.timestampMs,
    this.detail,
  });

  final WakeWordEngineMode mode;
  final String keyword;
  final int detectLatencyMs;
  final int chimeToSttMs;
  final double? score;
  final String outcome;
  final int timestampMs;
  final String? detail;

  factory WakeWordTelemetryEntry.fromMap(Map<Object?, Object?> raw) => WakeWordTelemetryEntry(
        mode: WakeWordEngineMode.fromWire(raw['mode'] as String?),
        keyword: raw['keyword'] as String? ?? NativeConfig.WAKE_PHRASE,
        detectLatencyMs: (raw['detectLatencyMs'] as num?)?.toInt() ?? 0,
        chimeToSttMs: (raw['chimeToSttMs'] as num?)?.toInt() ?? 0,
        score: (raw['score'] as num?)?.toDouble(),
        outcome: raw['outcome'] as String? ?? 'unknown',
        timestampMs: (raw['timestampMs'] as num?)?.toInt() ?? 0,
        detail: raw['detail'] as String?,
      );
}
