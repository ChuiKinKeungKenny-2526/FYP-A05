package com.hkparking.copilot.voice

import com.hkparking.copilot.NativeConfig

enum class WakeWordTelemetryOutcome(val wireName: String) {
  TRIGGERED("triggered"),
  CHIME_TO_STT_STARTED("chime_to_stt_started"),
  FALLBACK_UNAVAILABLE("fallback_unavailable"),
  ERROR("error"),
}

data class WakeWordTelemetryEvent(
  val mode: WakeWordEngineMode,
  val keyword: String = NativeConfig.WAKE_PHRASE,
  val detectLatencyMs: Long,
  val chimeToSttMs: Long,
  val score: Double?,
  val outcome: WakeWordTelemetryOutcome,
  val timestampMs: Long,
  val detail: String? = null,
) {
  fun toMap(): Map<String, Any?> = mapOf(
    "mode" to mode.wireName,
    "keyword" to keyword,
    "detectLatencyMs" to detectLatencyMs,
    "chimeToSttMs" to chimeToSttMs,
    "score" to score,
    "outcome" to outcome.wireName,
    "timestampMs" to timestampMs,
    "detail" to detail,
  )
}

/**
 * Thread-safe in-memory ring buffer capping wake-word trigger telemetry at [capacity] events.
 */
class WakeWordTelemetryStore(
  private val capacity: Int = NativeConfig.WAKE_TELEMETRY_MAX_EVENTS,
) {
  private val lock = Any()
  private val buffer = ArrayDeque<WakeWordTelemetryEvent>(capacity)

  init {
    require(capacity > 0) { "capacity must be positive" }
  }

  fun record(event: WakeWordTelemetryEvent) {
    synchronized(lock) {
      while (buffer.size >= capacity) {
        buffer.removeFirst()
      }
      buffer.addLast(event)
    }
  }

  /** Returns events ordered newest-first. */
  fun recent(): List<WakeWordTelemetryEvent> = synchronized(lock) {
    buffer.toList().asReversed()
  }

  fun toWireList(): List<Map<String, Any?>> = recent().map { it.toMap() }

  fun clear() {
    synchronized(lock) {
      buffer.clear()
    }
  }

  fun size(): Int = synchronized(lock) { buffer.size }
}
