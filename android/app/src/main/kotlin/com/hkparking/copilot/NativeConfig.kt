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

  // --- Step 3C: Wake-word engine, chime sequencing & telemetry ---
  const val WAKE_PHRASE = "Hey Parking"
  const val WAKE_CHIME_DURATION_MS = 180L
  const val CHIME_TO_STT_DELAY_MS = 200L
  const val WAKE_TELEMETRY_MAX_EVENTS = 20
  const val WAKE_PORCUPINE_ASSET_PATH = "wakeword/hey_parking.ppn"
  const val WAKE_SHERPA_ASSETS_DIR = "wakeword"
  const val WAKE_SHERPA_DEFAULT_KEYWORDS_SCORE = 1.5f
  const val WAKE_SHERPA_DEFAULT_KEYWORDS_THRESHOLD = 0.25f
  const val WAKE_AUDIO_SAMPLE_RATE_HZ = 16000
}
