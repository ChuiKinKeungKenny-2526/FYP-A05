package com.hkparking.copilot

/**
 * Minimal native constants required by active FGS, location, voice, and bridge prefs code.
 * Trip/business constants live in Dart `lib/core/constants/native_config.dart` (SoT).
 */
object NativeConfig {
  // --- FGS 啟動握手 ---
  const val FGS_BOOTSTRAP_TIMEOUT_MS = 2000L

  // --- 粵語 STT／語音能力檢查 ---
  const val VOICE_CAPABILITY_CHECK_TIMEOUT_MS = 1500L
  const val SPEECH_LOCALE_DEFAULT = "zh-HK"
  const val STT_CONFIDENCE_THRESHOLD = 0.6

  // --- 距離採樣計時 ---
  const val DISTANCE_TICK_MS = 1000L

  // --- 分級定位採樣 ---
  const val LOC_INTERVAL_FAR_MS = 30000L
  const val LOC_INTERVAL_NEAR_MS = 5000L
  const val LOC_INTERVAL_APPROACH_MS = 1000L
  const val LOC_PRIORITY_FAR = "BALANCED"
  const val LOC_PRIORITY_NEAR = "BALANCED"
  const val LOC_PRIORITY_APPROACH = "HIGH_ACCURACY"

  // --- Bridge SharedPreferences keys ---
  const val TODAY_TRIPS_PREFS_NAME = "hkparking_copilot"
  const val TODAY_TRIPS_JSON_KEY = "today_trips_json"
  const val TODAY_TRIPS_HKT_DATE_KEY = "today_trips_hkt_date"
}
