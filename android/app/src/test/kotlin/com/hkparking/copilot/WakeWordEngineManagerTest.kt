package com.hkparking.copilot

import com.hkparking.copilot.bridge.MemoryPrefsPort
import com.hkparking.copilot.bridge.TripPlatformBridge
import com.hkparking.copilot.voice.OffTapToTalkWakeWordEngine
import com.hkparking.copilot.voice.PorcupineEnvironment
import com.hkparking.copilot.voice.PorcupineWakeWordEngine
import com.hkparking.copilot.voice.SherpaKwsConfig
import com.hkparking.copilot.voice.SherpaKwsEnvironment
import com.hkparking.copilot.voice.SherpaModelFiles
import com.hkparking.copilot.voice.SherpaOnnxWakeWordEngine
import com.hkparking.copilot.voice.WakeChimePlayer
import com.hkparking.copilot.voice.WakeScheduler
import com.hkparking.copilot.voice.WakeWordAvailability
import com.hkparking.copilot.voice.WakeWordDetection
import com.hkparking.copilot.voice.WakeWordEngine
import com.hkparking.copilot.voice.WakeWordEngineManager
import com.hkparking.copilot.voice.WakeWordEngineMode
import com.hkparking.copilot.voice.WakeWordTelemetryEvent
import com.hkparking.copilot.voice.WakeWordTelemetryOutcome
import com.hkparking.copilot.voice.WakeWordTelemetryStore
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class WakeWordEngineManagerTest {
  @After
  fun tearDown() {
    TripPlatformBridge.resetForTest()
  }

  private class FakeClock(var nowMs: Long = 1000L) {
    fun now(): Long = nowMs
    fun advance(ms: Long) {
      nowMs += ms
    }
  }

  private class FakeScheduler(private val clock: FakeClock) : WakeScheduler {
    private data class Task(val dueMs: Long, val action: () -> Unit, var cancelled: Boolean = false)
    private val tasks = mutableListOf<Task>()

    val pendingCount: Int get() = tasks.count { !it.cancelled }

    override fun postDelayed(delayMs: Long, action: () -> Unit): () -> Unit {
      val task = Task(dueMs = clock.nowMs + delayMs, action = action)
      tasks += task
      return { task.cancelled = true }
    }

    fun advanceAndRun(ms: Long) {
      clock.advance(ms)
      val due = tasks.filter { !it.cancelled && it.dueMs <= clock.nowMs }.toList()
      for (task in due) {
        if (!task.cancelled) {
          task.cancelled = true
          task.action()
        }
      }
    }
  }

  private class RecordingChime(private val log: MutableList<String>, var ok: Boolean = true) : WakeChimePlayer {
    var playCount = 0
    override fun playChime(): Boolean {
      playCount += 1
      log += "chime.play"
      return ok
    }
  }

  private class FakeWakeEngine(
    override val mode: WakeWordEngineMode,
    private val log: MutableList<String>,
    var availability: WakeWordAvailability = WakeWordAvailability(ready = true),
    var startSucceeds: Boolean = true,
  ) : WakeWordEngine {
    override var isRunning: Boolean = false
    var startCount = 0
    var stopCount = 0
    private var onDetectedCallback: ((WakeWordDetection) -> Unit)? = null
    private var onErrorCallback: ((String) -> Unit)? = null

    override fun checkAvailability(): WakeWordAvailability = availability

    override fun start(
      onDetected: (WakeWordDetection) -> Unit,
      onError: (String) -> Unit,
    ): Boolean {
      startCount += 1
      log += "${mode.wireName}.start"
      if (!startSucceeds) {
        onError("SIMULATED_START_FAILURE")
        return false
      }
      isRunning = true
      onDetectedCallback = onDetected
      onErrorCallback = onError
      return true
    }

    override fun stop() {
      stopCount += 1
      isRunning = false
      log += "${mode.wireName}.stop"
    }

    fun trigger(score: Double? = 0.92, detectLatencyMs: Long = 18L) {
      onDetectedCallback?.invoke(
        WakeWordDetection(
          mode = mode,
          keyword = NativeConfig.WAKE_PHRASE,
          score = score,
          detectLatencyMs = detectLatencyMs,
          detectedAtMs = 1000L,
        ),
      )
    }

    fun fail(reason: String) {
      onErrorCallback?.invoke(reason)
    }
  }

  private class FakePorcupineEnv(
    var key: String = "",
    var hasAsset: Boolean = false,
    var hasSdk: Boolean = false,
    var hasPerm: Boolean = true,
  ) : PorcupineEnvironment {
    var stopped = 0
    override fun accessKey(): String = key
    override fun hasKeywordAsset(assetPath: String): Boolean = hasAsset
    override fun hasPorcupineRuntimeClass(): Boolean = hasSdk
    override fun hasRecordAudioPermission(): Boolean = hasPerm
    override fun startPorcupine(
      accessKey: String,
      assetPath: String,
      onDetected: (Double?, Long) -> Unit,
      onError: (String) -> Unit,
    ): Boolean = true
    override fun stopPorcupine() {
      stopped += 1
    }
  }

  private class FakeSherpaEnv(
    var hasSdk: Boolean = false,
    var model: SherpaModelFiles? = null,
    var hasPerm: Boolean = true,
  ) : SherpaKwsEnvironment {
    var stopped = 0
    override fun hasSherpaRuntimeClass(): Boolean = hasSdk
    override fun findModelAssets(assetsDir: String): SherpaModelFiles? = model
    override fun hasRecordAudioPermission(): Boolean = hasPerm
    override fun startKws(
      config: SherpaKwsConfig,
      modelFiles: SherpaModelFiles,
      onDetected: (Double?, Long) -> Unit,
      onError: (String) -> Unit,
    ): Boolean = true
    override fun stopKws() {
      stopped += 1
    }
  }

  @Test
  fun mutualExclusion_oldEngineAlwaysStoppedBeforeNewEngineStarts() {
    val log = mutableListOf<String>()
    val clock = FakeClock()
    val scheduler = FakeScheduler(clock)
    val porcupine = FakeWakeEngine(WakeWordEngineMode.PICOVOICE_PORCUPINE, log)
    val sherpa = FakeWakeEngine(WakeWordEngineMode.SHERPA_ONNX_KWS, log)
    val manager = WakeWordEngineManager(
      engines = mapOf(
        WakeWordEngineMode.OFF_TAP_TO_TALK to OffTapToTalkWakeWordEngine(),
        WakeWordEngineMode.PICOVOICE_PORCUPINE to porcupine,
        WakeWordEngineMode.SHERPA_ONNX_KWS to sherpa,
      ),
      chimePlayer = RecordingChime(log),
      scheduler = scheduler,
      clockMs = clock::now,
    )

    manager.setTripActive(true)
    assertFalse(porcupine.isRunning)
    assertFalse(sherpa.isRunning)

    manager.setMode(WakeWordEngineMode.PICOVOICE_PORCUPINE)
    assertTrue(porcupine.isRunning)
    assertFalse(sherpa.isRunning)

    manager.setMode(WakeWordEngineMode.SHERPA_ONNX_KWS)
    assertFalse(porcupine.isRunning)
    assertTrue(sherpa.isRunning)
    val porcupineStopIdx = log.indexOf("porcupine.stop")
    val sherpaStartIdx = log.indexOf("sherpa_onnx.start")
    assertTrue("porcupine must stop strictly before sherpa starts", porcupineStopIdx in 0 until sherpaStartIdx)

    manager.setMode(WakeWordEngineMode.OFF_TAP_TO_TALK)
    assertFalse(porcupine.isRunning)
    assertFalse(sherpa.isRunning)
    assertEquals(1, sherpa.stopCount)
  }

  @Test
  fun autoPauseAndResume_aroundSttAndTts() {
    val log = mutableListOf<String>()
    val clock = FakeClock()
    val scheduler = FakeScheduler(clock)
    val porcupine = FakeWakeEngine(WakeWordEngineMode.PICOVOICE_PORCUPINE, log)
    val manager = WakeWordEngineManager(
      engines = mapOf(
        WakeWordEngineMode.OFF_TAP_TO_TALK to OffTapToTalkWakeWordEngine(),
        WakeWordEngineMode.PICOVOICE_PORCUPINE to porcupine,
        WakeWordEngineMode.SHERPA_ONNX_KWS to FakeWakeEngine(WakeWordEngineMode.SHERPA_ONNX_KWS, log),
      ),
      chimePlayer = RecordingChime(log),
      scheduler = scheduler,
      clockMs = clock::now,
    )

    // Trip inactive: setting mode does not start mic.
    manager.setMode(WakeWordEngineMode.PICOVOICE_PORCUPINE)
    assertFalse(porcupine.isRunning)

    // Trip active: engine starts.
    manager.setTripActive(true)
    assertTrue(porcupine.isRunning)
    assertEquals(1, porcupine.startCount)

    // STT listening pauses wake engine.
    manager.onSttStateChanged(true)
    assertFalse(porcupine.isRunning)
    assertTrue(manager.status().pausedByStt)

    // TTS starts while STT still active: stays paused.
    manager.onTtsStateChanged(true)
    assertFalse(porcupine.isRunning)
    assertTrue(manager.status().pausedByTts)

    // STT finishes, TTS still speaking: MUST stay paused.
    manager.onSttStateChanged(false)
    assertFalse(porcupine.isRunning)

    // TTS finishes: both idle -> resumes automatically.
    manager.onTtsStateChanged(false)
    assertTrue(porcupine.isRunning)
    assertEquals(2, porcupine.startCount)

    // Trip stops: engine stops and does not resume when STT/TTS toggle.
    manager.setTripActive(false)
    assertFalse(porcupine.isRunning)
    manager.onTtsStateChanged(true)
    manager.onTtsStateChanged(false)
    assertFalse(porcupine.isRunning)
  }

  @Test
  fun chimeSequencing_stopsWakePlaysChimeWaits200msThenStartsStt() {
    val log = mutableListOf<String>()
    val clock = FakeClock(nowMs = 5000L)
    val scheduler = FakeScheduler(clock)
    val chime = RecordingChime(log)
    val sherpa = FakeWakeEngine(WakeWordEngineMode.SHERPA_ONNX_KWS, log)
    val manager = WakeWordEngineManager(
      engines = mapOf(
        WakeWordEngineMode.OFF_TAP_TO_TALK to OffTapToTalkWakeWordEngine(),
        WakeWordEngineMode.PICOVOICE_PORCUPINE to FakeWakeEngine(WakeWordEngineMode.PICOVOICE_PORCUPINE, log),
        WakeWordEngineMode.SHERPA_ONNX_KWS to sherpa,
      ),
      chimePlayer = chime,
      scheduler = scheduler,
      clockMs = clock::now,
      chimeDelayMs = NativeConfig.CHIME_TO_STT_DELAY_MS,
      onStartStt = {
        log += "stt.start"
        true
      },
    )

    manager.setTripActive(true)
    manager.setMode(WakeWordEngineMode.SHERPA_ONNX_KWS)
    log.clear()

    sherpa.trigger(score = 0.87, detectLatencyMs = 42L)
    assertFalse("wake engine must stop immediately on trigger", sherpa.isRunning)
    assertEquals(listOf("sherpa_onnx.stop", "chime.play"), log)

    // At 199ms STT MUST NOT start yet.
    scheduler.advanceAndRun(199L)
    assertEquals(listOf("sherpa_onnx.stop", "chime.play"), log)

    // At 200ms STT starts cleanly.
    scheduler.advanceAndRun(1L)
    assertEquals(listOf("sherpa_onnx.stop", "chime.play", "stt.start"), log)

    val events = manager.telemetryEvents()
    assertEquals(2, events.size)
    assertEquals(WakeWordTelemetryOutcome.CHIME_TO_STT_STARTED, events[0].outcome)
    assertEquals(200L, events[0].chimeToSttMs)
    assertEquals(WakeWordTelemetryOutcome.TRIGGERED, events[1].outcome)
    assertEquals(42L, events[1].detectLatencyMs)
    assertEquals(0.87, events[1].score!!, 0.001)
    assertEquals(NativeConfig.WAKE_PHRASE, events[1].keyword)
  }

  @Test
  fun ttsInterruptingPendingChimeCancelsSttStart() {
    val log = mutableListOf<String>()
    val clock = FakeClock(nowMs = 2000L)
    val scheduler = FakeScheduler(clock)
    val porcupine = FakeWakeEngine(WakeWordEngineMode.PICOVOICE_PORCUPINE, log)
    val manager = WakeWordEngineManager(
      engines = mapOf(
        WakeWordEngineMode.OFF_TAP_TO_TALK to OffTapToTalkWakeWordEngine(),
        WakeWordEngineMode.PICOVOICE_PORCUPINE to porcupine,
        WakeWordEngineMode.SHERPA_ONNX_KWS to FakeWakeEngine(WakeWordEngineMode.SHERPA_ONNX_KWS, log),
      ),
      chimePlayer = RecordingChime(log),
      scheduler = scheduler,
      clockMs = clock::now,
      onStartStt = {
        log += "stt.start"
        true
      },
    )

    manager.setTripActive(true)
    manager.setMode(WakeWordEngineMode.PICOVOICE_PORCUPINE)
    log.clear()

    porcupine.trigger()
    assertEquals(1, scheduler.pendingCount)
    manager.onTtsStateChanged(true)
    assertEquals(0, scheduler.pendingCount)
    scheduler.advanceAndRun(300L)
    assertFalse("STT must not open when TTS interrupted chime", log.contains("stt.start"))
  }

  @Test
  fun gracefulFallback_reportsUnavailableReasonForMissingPorcupineAndSherpaAssets() {
    val porcupineEnv = FakePorcupineEnv(key = "", hasAsset = false, hasSdk = false)
    val sherpaEnv = FakeSherpaEnv(hasSdk = false, model = null)
    val porcupine = PorcupineWakeWordEngine(porcupineEnv)
    val sherpa = SherpaOnnxWakeWordEngine(sherpaEnv)
    val log = mutableListOf<String>()

    // Verify step-by-step Porcupine unavailability messages.
    assertTrue(porcupine.checkAvailability().unavailableReason!!.contains("MISSING_ACCESS_KEY"))
    porcupineEnv.key = "test-key"
    assertTrue(porcupine.checkAvailability().unavailableReason!!.contains("MISSING_KEYWORD_ASSET"))
    porcupineEnv.hasAsset = true
    assertTrue(porcupine.checkAvailability().unavailableReason!!.contains("MISSING_PORCUPINE_SDK"))

    // Reset to missing key and test manager fallback.
    porcupineEnv.key = ""
    porcupineEnv.hasAsset = false
    val manager = WakeWordEngineManager(
      engines = mapOf(
        WakeWordEngineMode.OFF_TAP_TO_TALK to OffTapToTalkWakeWordEngine(),
        WakeWordEngineMode.PICOVOICE_PORCUPINE to porcupine,
        WakeWordEngineMode.SHERPA_ONNX_KWS to sherpa,
      ),
      chimePlayer = RecordingChime(log),
      scheduler = FakeScheduler(FakeClock()),
    )

    val pStatus = manager.setMode(WakeWordEngineMode.PICOVOICE_PORCUPINE)
    assertEquals(WakeWordEngineMode.OFF_TAP_TO_TALK, pStatus.activeMode)
    assertEquals(WakeWordEngineMode.PICOVOICE_PORCUPINE, pStatus.configuredMode)
    assertFalse(pStatus.porcupineReady)
    assertNotNull(pStatus.unavailableReasons["porcupine"])

    val sStatus = manager.setMode(WakeWordEngineMode.SHERPA_ONNX_KWS)
    assertEquals(WakeWordEngineMode.OFF_TAP_TO_TALK, sStatus.activeMode)
    assertEquals(WakeWordEngineMode.SHERPA_ONNX_KWS, sStatus.configuredMode)
    assertFalse(sStatus.sherpaReady)
    assertTrue(sStatus.unavailableReasons["sherpa_onnx"]!!.contains("MISSING_SHERPA_AAR"))

    // SDK present but model missing -> reports MISSING_SHERPA_MODEL.
    sherpaEnv.hasSdk = true
    assertTrue(sherpa.checkAvailability().unavailableReason!!.contains("MISSING_SHERPA_MODEL"))

    val fallbackEvents = manager.telemetryEvents()
    assertEquals(2, fallbackEvents.size)
    assertEquals(WakeWordTelemetryOutcome.FALLBACK_UNAVAILABLE, fallbackEvents[0].outcome)
    assertEquals(WakeWordTelemetryOutcome.FALLBACK_UNAVAILABLE, fallbackEvents[1].outcome)
  }

  @Test
  fun telemetryRingBuffer_capsAt20AndSerializesCleanly() {
    val store = WakeWordTelemetryStore(capacity = NativeConfig.WAKE_TELEMETRY_MAX_EVENTS)
    for (i in 1..25) {
      store.record(
        WakeWordTelemetryEvent(
          mode = WakeWordEngineMode.SHERPA_ONNX_KWS,
          keyword = NativeConfig.WAKE_PHRASE,
          detectLatencyMs = i.toLong(),
          chimeToSttMs = 200L,
          score = i / 100.0,
          outcome = WakeWordTelemetryOutcome.TRIGGERED,
          timestampMs = 1000L + i,
          detail = "evt-$i",
        ),
      )
    }

    assertEquals(20, store.size())
    val recent = store.recent()
    assertEquals(25L, recent.first().detectLatencyMs)
    assertEquals(6L, recent.last().detectLatencyMs)

    val wire = store.toWireList().first()
    assertEquals("sherpa_onnx", wire["mode"])
    assertEquals("Hey Parking", wire["keyword"])
    assertEquals(25L, wire["detectLatencyMs"])
    assertEquals(200L, wire["chimeToSttMs"])
    assertEquals(0.25, wire["score"])
    assertEquals("triggered", wire["outcome"])
    assertEquals(1025L, wire["timestampMs"])
    assertEquals("evt-25", wire["detail"])

    store.clear()
    assertEquals(0, store.size())
    assertTrue(store.recent().isEmpty())
  }

  @Test
  fun bridgeHandlers_persistModeAndExposeStatusAndTelemetry() {
    val mem = MemoryPrefsPort()
    TripPlatformBridge.prefsOverride = mem

    val putMode = TripPlatformBridge.handleForTest(
      "prefsPut",
      mapOf("key" to TripPlatformBridge.WAKE_WORD_MODE_PREFS_KEY, "value" to "sherpa_onnx"),
    )
    assertTrue(putMode.ok)
    @Suppress("UNCHECKED_CAST")
    val loaded = TripPlatformBridge.handleForTest("prefsLoad", emptyMap()).value as Map<String, String?>
    assertEquals("sherpa_onnx", loaded[TripPlatformBridge.WAKE_WORD_MODE_PREFS_KEY])

    val setMode = TripPlatformBridge.handleForTest("setWakeWordMode", mapOf("mode" to "porcupine"))
    assertTrue(setMode.ok)
    @Suppress("UNCHECKED_CAST")
    val statusMap = setMode.value as Map<String, Any?>
    assertEquals("off_tap", statusMap["activeMode"])
    assertEquals("porcupine", statusMap["configuredMode"])
    assertEquals(false, statusMap["porcupineReady"])
    assertEquals(false, statusMap["sherpaReady"])

    val statusRes = TripPlatformBridge.handleForTest("getWakeWordStatus", emptyMap())
    assertTrue(statusRes.ok)

    val telemetryRes = TripPlatformBridge.handleForTest("getWakeWordTelemetry", emptyMap())
    assertTrue(telemetryRes.ok)
    assertTrue((telemetryRes.value as List<*>).isNotEmpty())

    assertTrue(TripPlatformBridge.handleForTest("clearWakeWordTelemetry", emptyMap()).ok)
    val cleared = TripPlatformBridge.handleForTest("getWakeWordTelemetry", emptyMap()).value as List<*>
    assertTrue(cleared.isEmpty())
  }
}
