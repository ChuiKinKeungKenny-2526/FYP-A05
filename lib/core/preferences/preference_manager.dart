import 'package:copilot/core/platform/overlay_channel.dart';
import 'package:copilot/core/voice/wake_word_models.dart';

enum DriverPreference {
  indoorOnly('INDOOR_ONLY'),
  smartHybrid('SMART_HYBRID'),
  metersFocus('METERS_FOCUS');

  const DriverPreference(this.code);

  final String code;

  static const DriverPreference defaultPreference = DriverPreference.smartHybrid;
  static const bool defaultHotwordEnabled = true;

  static DriverPreference fromWire(String raw) => switch (raw) {
        'INDOOR_ONLY' => DriverPreference.indoorOnly,
        'SMART_HYBRID' => DriverPreference.smartHybrid,
        'METERS_FOCUS' => DriverPreference.metersFocus,
        _ => throw ArgumentError('Unknown DriverPreference: $raw'),
      };
}

class PreferenceManager {
  DriverPreference preference;
  bool hotwordEnabled;
  WakeWordEngineMode wakeWordMode;

  PreferenceManager({
    this.preference = DriverPreference.defaultPreference,
    this.hotwordEnabled = DriverPreference.defaultHotwordEnabled,
    this.wakeWordMode = WakeWordEngineMode.defaultMode,
  });

  Future<void> setPreference(DriverPreference value) async {
    preference = value;
    await _sync();
  }

  Future<void> setHotwordEnabled(bool enabled) async {
    hotwordEnabled = enabled;
    if (!enabled) {
      wakeWordMode = WakeWordEngineMode.offTapToTalk;
    }
    await _sync();
  }

  Future<void> setWakeWordMode(WakeWordEngineMode mode) async {
    wakeWordMode = mode;
    if (mode.isWakeWordActive) {
      hotwordEnabled = true;
    }
    await OverlayChannel.setPreferences(
      preference: preference.code,
      hotwordEnabled: hotwordEnabled,
      wakeWordMode: mode.wireName,
    );
  }

  Future<void> _sync() {
    return OverlayChannel.setPreferences(
      preference: preference.code,
      hotwordEnabled: hotwordEnabled,
    );
  }
}
