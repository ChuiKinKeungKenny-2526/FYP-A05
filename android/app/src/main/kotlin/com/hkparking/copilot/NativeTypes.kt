package com.hkparking.copilot

enum class StartupEntry {
  A_1,
  A_2,
  A_3,
  B_1,
  B_2,
  B_3,
  ON_SITE,
}

enum class SamplingTier(val intervalMs: Long, val priority: String) {
  FAR(NativeConfig.LOC_INTERVAL_FAR_MS, NativeConfig.LOC_PRIORITY_FAR),
  NEAR(NativeConfig.LOC_INTERVAL_NEAR_MS, NativeConfig.LOC_PRIORITY_NEAR),
  APPROACH(NativeConfig.LOC_INTERVAL_APPROACH_MS, NativeConfig.LOC_PRIORITY_APPROACH),
}
