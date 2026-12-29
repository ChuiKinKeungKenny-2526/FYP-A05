package com.hkparking.copilot.voice

import com.hkparking.copilot.NativeConfig

data class WakeWordStatusSnapshot(
  val activeMode: WakeWordEngineMode,
  val configuredMode: WakeWordEngineMode,
  val wakePhrase: String = NativeConfig.WAKE_PHRASE,
  val porcupineReady: Boolean,
  val sherpaReady: Boolean,
  val unavailableReasons: Map<String, String>,
  val engineRunning: Boolean,
  val pausedByStt: Boolean,
  val pausedByTts: Boolean,
) {
  fun toMap(): Map<String, Any?> = mapOf(
    "activeMode" to activeMode.wireName,
    "configuredMode" to configuredMode.wireName,
    "wakePhrase" to wakePhrase,
    "porcupineReady" to porcupineReady,
    "sherpaReady" to sherpaReady,
    "unavailableReasons" to unavailableReasons,
    "engineRunning" to engineRunning,
    "pausedByStt" to pausedByStt,
    "pausedByTts" to pausedByTts,
  )
}

/**
 * Coordinates the mutually-exclusive 3-way [WakeWordEngine] lifecycle, automatic pause/resume
 * around STT & TTS, deterministic 200ms pre-STT chime sequencing, and telemetry recording.
 */
class WakeWordEngineManager(
  private val engines: Map<WakeWordEngineMode, WakeWordEngine>,
  private val chimePlayer: WakeChimePlayer,
  val telemetry: WakeWordTelemetryStore = WakeWordTelemetryStore(),
  private val scheduler: WakeScheduler = AndroidWakeScheduler(),
  private val clockMs: () -> Long = { System.currentTimeMillis() },
  private val chimeDelayMs: Long = NativeConfig.CHIME_TO_STT_DELAY_MS,
  private val onStartStt: () -> Boolean = { false },
  private val onStatusChanged: (WakeWordStatusSnapshot) -> Unit = {},
  private val onTelemetryRecorded: (WakeWordTelemetryEvent) -> Unit = {},
) {
  private val lock = Any()
  private var configuredMode: WakeWordEngineMode = WakeWordEngineMode.OFF_TAP_TO_TALK
  private var activeMode: WakeWordEngineMode = WakeWordEngineMode.OFF_TAP_TO_TALK
  private var activeEngine: WakeWordEngine? = null
  private var tripActive: Boolean = false
  private var sttListening: Boolean = false
  private var ttsSpeaking: Boolean = false
  private var chimePending: Boolean = false
  private var cancelPendingChime: (() -> Unit)? = null
  private var sequenceEpoch: Long = 0L

  fun setMode(mode: WakeWordEngineMode): WakeWordStatusSnapshot {
    val eventsToEmit = mutableListOf<WakeWordTelemetryEvent>()
    val snapshot: WakeWordStatusSnapshot
    synchronized(lock) {
      cancelChimeLocked()
      // Strict mutual exclusion: always stop and release the previous engine before inspecting/starting the next.
      stopActiveEngineLocked()
      configuredMode = mode

      if (mode == WakeWordEngineMode.OFF_TAP_TO_TALK) {
        activeMode = WakeWordEngineMode.OFF_TAP_TO_TALK
        activeEngine = engines[WakeWordEngineMode.OFF_TAP_TO_TALK]
      } else {
        val candidate = engines[mode]
        val availability = candidate?.checkAvailability()
          ?: WakeWordAvailability(ready = false, unavailableReason = "ENGINE_NOT_REGISTERED")
        if (!availability.ready) {
          activeMode = WakeWordEngineMode.OFF_TAP_TO_TALK
          activeEngine = engines[WakeWordEngineMode.OFF_TAP_TO_TALK]
          eventsToEmit += recordTelemetryLocked(
            mode = mode,
            detectLatencyMs = 0L,
            chimeToSttMs = 0L,
            score = null,
            outcome = WakeWordTelemetryOutcome.FALLBACK_UNAVAILABLE,
            detail = availability.unavailableReason,
          )
        } else {
          activeMode = mode
          activeEngine = candidate
          if (shouldRunLocked()) {
            val started = startActiveEngineLocked(eventsToEmit)
            if (!started) {
              activeMode = WakeWordEngineMode.OFF_TAP_TO_TALK
              activeEngine = engines[WakeWordEngineMode.OFF_TAP_TO_TALK]
            }
          }
        }
      }
      snapshot = buildStatusLocked()
    }
    eventsToEmit.forEach(onTelemetryRecorded)
    onStatusChanged(snapshot)
    return snapshot
  }

  fun setTripActive(active: Boolean) {
    val eventsToEmit = mutableListOf<WakeWordTelemetryEvent>()
    val snapshot: WakeWordStatusSnapshot
    synchronized(lock) {
      if (tripActive == active) return
      tripActive = active
      if (!active) {
        cancelChimeLocked()
        stopActiveEngineLocked()
      } else if (shouldRunLocked()) {
        if (!startActiveEngineLocked(eventsToEmit)) {
          activeMode = WakeWordEngineMode.OFF_TAP_TO_TALK
          activeEngine = engines[WakeWordEngineMode.OFF_TAP_TO_TALK]
        }
      }
      snapshot = buildStatusLocked()
    }
    eventsToEmit.forEach(onTelemetryRecorded)
    onStatusChanged(snapshot)
  }

  fun onSttStateChanged(listening: Boolean) {
    val eventsToEmit = mutableListOf<WakeWordTelemetryEvent>()
    val snapshot: WakeWordStatusSnapshot
    synchronized(lock) {
      if (sttListening == listening) return
      sttListening = listening
      if (listening) {
        stopActiveEngineLocked()
      } else if (shouldRunLocked()) {
        if (!startActiveEngineLocked(eventsToEmit)) {
          activeMode = WakeWordEngineMode.OFF_TAP_TO_TALK
          activeEngine = engines[WakeWordEngineMode.OFF_TAP_TO_TALK]
        }
      }
      snapshot = buildStatusLocked()
    }
    eventsToEmit.forEach(onTelemetryRecorded)
    onStatusChanged(snapshot)
  }

  fun onTtsStateChanged(speaking: Boolean) {
    val eventsToEmit = mutableListOf<WakeWordTelemetryEvent>()
    val snapshot: WakeWordStatusSnapshot
    synchronized(lock) {
      if (ttsSpeaking == speaking) return
      ttsSpeaking = speaking
      if (speaking) {
        cancelChimeLocked()
        stopActiveEngineLocked()
      } else if (shouldRunLocked()) {
        if (!startActiveEngineLocked(eventsToEmit)) {
          activeMode = WakeWordEngineMode.OFF_TAP_TO_TALK
          activeEngine = engines[WakeWordEngineMode.OFF_TAP_TO_TALK]
        }
      }
      snapshot = buildStatusLocked()
    }
    eventsToEmit.forEach(onTelemetryRecorded)
    onStatusChanged(snapshot)
  }

  /**
   * Optional tap-to-talk entry using the same stop-wake -> play chime -> 200ms delay -> STT start order.
   */
  fun triggerTapToTalkWithChime(): Boolean {
    val triggerStartMs = clockMs()
    val epoch: Long
    val modeAtTrigger: WakeWordEngineMode
    val snapshot: WakeWordStatusSnapshot
    synchronized(lock) {
      if (!tripActive || ttsSpeaking) return false
      cancelChimeLocked()
      stopActiveEngineLocked()
      epoch = ++sequenceEpoch
      chimePending = true
      modeAtTrigger = activeMode
      snapshot = buildStatusLocked()
    }
    onStatusChanged(snapshot)
    playChimeAndScheduleStt(epoch, triggerStartMs, modeAtTrigger)
    return true
  }

  fun status(): WakeWordStatusSnapshot = synchronized(lock) { buildStatusLocked() }

  fun telemetryEvents(): List<WakeWordTelemetryEvent> = telemetry.recent()

  fun clearTelemetry() {
    telemetry.clear()
  }

  fun release() {
    synchronized(lock) {
      cancelChimeLocked()
      stopActiveEngineLocked()
      engines.values.forEach { runCatching { it.release() } }
    }
    runCatching { chimePlayer.release() }
  }

  private fun handleWakeDetected(detection: WakeWordDetection) {
    val triggerStartMs = clockMs()
    val epoch: Long
    val triggeredEvent: WakeWordTelemetryEvent
    val snapshot: WakeWordStatusSnapshot
    synchronized(lock) {
      if (!tripActive || ttsSpeaking || sttListening || chimePending) return
      // Step 1: immediately stop/release wake-word AudioRecord so it never captures the chime or blocks STT.
      stopActiveEngineLocked()
      epoch = ++sequenceEpoch
      chimePending = true
      triggeredEvent = recordTelemetryLocked(
        mode = detection.mode,
        detectLatencyMs = detection.detectLatencyMs,
        chimeToSttMs = 0L,
        score = detection.score,
        outcome = WakeWordTelemetryOutcome.TRIGGERED,
      )
      snapshot = buildStatusLocked()
    }
    onTelemetryRecorded(triggeredEvent)
    onStatusChanged(snapshot)
    playChimeAndScheduleStt(epoch, triggerStartMs, detection.mode)
  }

  private fun playChimeAndScheduleStt(
    epoch: Long,
    triggerStartMs: Long,
    modeAtTrigger: WakeWordEngineMode,
  ) {
    // Step 2: play short (~180ms) chime.
    runCatching { chimePlayer.playChime() }

    // Step 3: wait chimeDelayMs (200ms) so the chime tail clears completely before opening STT.
    val cancel = scheduler.postDelayed(chimeDelayMs) {
      val shouldStartStt: Boolean
      synchronized(lock) {
        if (epoch != sequenceEpoch || !tripActive || ttsSpeaking) {
          if (epoch == sequenceEpoch) chimePending = false
          return@postDelayed
        }
        chimePending = false
        cancelPendingChime = null
        sttListening = true
        shouldStartStt = true
      }
      if (!shouldStartStt) return@postDelayed

      // Step 4: open Android SpeechRecognizer.
      val sttStarted = runCatching { onStartStt() }.getOrDefault(false)
      val elapsedMs = maxOf(0L, clockMs() - triggerStartMs)
      val eventsToEmit = mutableListOf<WakeWordTelemetryEvent>()
      val snapshot: WakeWordStatusSnapshot
      synchronized(lock) {
        if (sttStarted) {
          eventsToEmit += recordTelemetryLocked(
            mode = modeAtTrigger,
            detectLatencyMs = 0L,
            chimeToSttMs = elapsedMs,
            score = null,
            outcome = WakeWordTelemetryOutcome.CHIME_TO_STT_STARTED,
          )
        } else {
          sttListening = false
          eventsToEmit += recordTelemetryLocked(
            mode = modeAtTrigger,
            detectLatencyMs = 0L,
            chimeToSttMs = elapsedMs,
            score = null,
            outcome = WakeWordTelemetryOutcome.ERROR,
            detail = "STT_START_FAILED",
          )
          if (shouldRunLocked()) {
            if (!startActiveEngineLocked(eventsToEmit)) {
              activeMode = WakeWordEngineMode.OFF_TAP_TO_TALK
              activeEngine = engines[WakeWordEngineMode.OFF_TAP_TO_TALK]
            }
          }
        }
        snapshot = buildStatusLocked()
      }
      eventsToEmit.forEach(onTelemetryRecorded)
      onStatusChanged(snapshot)
    }

    synchronized(lock) {
      if (epoch == sequenceEpoch && chimePending) {
        cancelPendingChime = cancel
      } else {
        cancel()
      }
    }
  }

  private fun shouldRunLocked(): Boolean =
    tripActive &&
      activeMode != WakeWordEngineMode.OFF_TAP_TO_TALK &&
      !sttListening &&
      !ttsSpeaking &&
      !chimePending

  private fun startActiveEngineLocked(eventsToEmit: MutableList<WakeWordTelemetryEvent>): Boolean {
    val engine = activeEngine ?: return false
    if (engine.mode == WakeWordEngineMode.OFF_TAP_TO_TALK) return true
    if (engine.isRunning) return true
    var startError: String? = null
    val ok = runCatching {
      engine.start(
        onDetected = { detection -> handleWakeDetected(detection) },
        onError = { err ->
          startError = err
          handleEngineRuntimeError(engine.mode, err)
        },
      )
    }.getOrElse { err ->
      startError = err.javaClass.simpleName
      false
    }
    if (!ok) {
      eventsToEmit += recordTelemetryLocked(
        mode = engine.mode,
        detectLatencyMs = 0L,
        chimeToSttMs = 0L,
        score = null,
        outcome = WakeWordTelemetryOutcome.FALLBACK_UNAVAILABLE,
        detail = startError ?: "ENGINE_START_FAILED",
      )
    }
    return ok
  }

  private fun handleEngineRuntimeError(mode: WakeWordEngineMode, error: String) {
    val event: WakeWordTelemetryEvent
    val snapshot: WakeWordStatusSnapshot
    synchronized(lock) {
      if (activeMode != mode) return
      stopActiveEngineLocked()
      activeMode = WakeWordEngineMode.OFF_TAP_TO_TALK
      activeEngine = engines[WakeWordEngineMode.OFF_TAP_TO_TALK]
      event = recordTelemetryLocked(
        mode = mode,
        detectLatencyMs = 0L,
        chimeToSttMs = 0L,
        score = null,
        outcome = WakeWordTelemetryOutcome.ERROR,
        detail = error,
      )
      snapshot = buildStatusLocked()
    }
    onTelemetryRecorded(event)
    onStatusChanged(snapshot)
  }

  private fun stopActiveEngineLocked() {
    engines.values.forEach { engine ->
      if (engine.isRunning) {
        runCatching { engine.stop() }
      }
    }
  }

  private fun cancelChimeLocked() {
    sequenceEpoch += 1
    chimePending = false
    val cancel = cancelPendingChime
    cancelPendingChime = null
    cancel?.invoke()
  }

  private fun recordTelemetryLocked(
    mode: WakeWordEngineMode,
    detectLatencyMs: Long,
    chimeToSttMs: Long,
    score: Double?,
    outcome: WakeWordTelemetryOutcome,
    detail: String? = null,
  ): WakeWordTelemetryEvent {
    val event = WakeWordTelemetryEvent(
      mode = mode,
      keyword = NativeConfig.WAKE_PHRASE,
      detectLatencyMs = detectLatencyMs,
      chimeToSttMs = chimeToSttMs,
      score = score,
      outcome = outcome,
      timestampMs = clockMs(),
      detail = detail,
    )
    telemetry.record(event)
    return event
  }

  private fun buildStatusLocked(): WakeWordStatusSnapshot {
    val porcupineAvail = engines[WakeWordEngineMode.PICOVOICE_PORCUPINE]?.checkAvailability()
      ?: WakeWordAvailability(ready = false, unavailableReason = "ENGINE_NOT_REGISTERED")
    val sherpaAvail = engines[WakeWordEngineMode.SHERPA_ONNX_KWS]?.checkAvailability()
      ?: WakeWordAvailability(ready = false, unavailableReason = "ENGINE_NOT_REGISTERED")
    val reasons = linkedMapOf<String, String>()
    if (!porcupineAvail.ready && !porcupineAvail.unavailableReason.isNullOrBlank()) {
      reasons[WakeWordEngineMode.PICOVOICE_PORCUPINE.wireName] = porcupineAvail.unavailableReason
    }
    if (!sherpaAvail.ready && !sherpaAvail.unavailableReason.isNullOrBlank()) {
      reasons[WakeWordEngineMode.SHERPA_ONNX_KWS.wireName] = sherpaAvail.unavailableReason
    }
    return WakeWordStatusSnapshot(
      activeMode = activeMode,
      configuredMode = configuredMode,
      wakePhrase = NativeConfig.WAKE_PHRASE,
      porcupineReady = porcupineAvail.ready,
      sherpaReady = sherpaAvail.ready,
      unavailableReasons = reasons,
      engineRunning = activeEngine?.isRunning == true,
      pausedByStt = sttListening && activeMode != WakeWordEngineMode.OFF_TAP_TO_TALK,
      pausedByTts = ttsSpeaking && activeMode != WakeWordEngineMode.OFF_TAP_TO_TALK,
    )
  }
}
