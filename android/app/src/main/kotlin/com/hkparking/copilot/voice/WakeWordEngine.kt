package com.hkparking.copilot.voice

import com.hkparking.copilot.NativeConfig

/**
 * Mutually-exclusive wake-word engine modes for English [NativeConfig.WAKE_PHRASE] ("Hey Parking").
 */
enum class WakeWordEngineMode(val wireName: String) {
  OFF_TAP_TO_TALK("off_tap"),
  PICOVOICE_PORCUPINE("porcupine"),
  SHERPA_ONNX_KWS("sherpa_onnx");

  companion object {
    fun fromWire(raw: String?): WakeWordEngineMode {
      val normalized = raw?.trim()?.lowercase() ?: return OFF_TAP_TO_TALK
      return entries.firstOrNull {
        it.wireName.lowercase() == normalized || it.name.lowercase() == normalized
      } ?: OFF_TAP_TO_TALK
    }
  }
}

data class WakeWordDetection(
  val mode: WakeWordEngineMode,
  val keyword: String = NativeConfig.WAKE_PHRASE,
  val score: Double? = null,
  val detectLatencyMs: Long = 0L,
  val detectedAtMs: Long = 0L,
)

data class WakeWordAvailability(
  val ready: Boolean,
  val unavailableReason: String? = null,
)

interface WakeWordEngine {
  val mode: WakeWordEngineMode
  val isRunning: Boolean
  fun checkAvailability(): WakeWordAvailability
  fun start(
    onDetected: (WakeWordDetection) -> Unit,
    onError: (String) -> Unit,
  ): Boolean
  fun stop()
  fun release() = stop()
}

/**
 * Default mode: zero background microphone usage; driver uses tap-to-talk.
 */
class OffTapToTalkWakeWordEngine : WakeWordEngine {
  override val mode: WakeWordEngineMode = WakeWordEngineMode.OFF_TAP_TO_TALK
  override val isRunning: Boolean = false

  override fun checkAvailability(): WakeWordAvailability = WakeWordAvailability(ready = true)

  override fun start(
    onDetected: (WakeWordDetection) -> Unit,
    onError: (String) -> Unit,
  ): Boolean = true

  override fun stop() = Unit
}
