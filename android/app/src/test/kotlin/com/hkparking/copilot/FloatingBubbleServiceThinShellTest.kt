package com.hkparking.copilot

import com.hkparking.copilot.bridge.BridgeSink
import com.hkparking.copilot.bridge.DartBridgeRuntime
import com.hkparking.copilot.bridge.TripPlatformBridge
import com.hkparking.copilot.bridge.TripPlatformEvents
import com.hkparking.copilot.di.Bindings
import com.hkparking.copilot.di.LocFix
import com.hkparking.copilot.voice.LocaleProbe
import com.hkparking.copilot.voice.SpeechCapabilityProbe
import com.hkparking.copilot.voice.TtsEngine
import com.hkparking.copilot.voice.VoiceCapabilityChecker
import io.flutter.plugin.common.MethodChannel
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/**
 * Unit tests verifying the slimmed [FloatingBubbleService] acts purely as a
 * foreground-service + TTS + [DartBridgeRuntime] thin shell.
 */
class FloatingBubbleServiceThinShellTest {
  private lateinit var sink: ThinShellSink

  @Before
  fun setUp() {
    sink = ThinShellSink()
    TripPlatformEvents.sink = sink
    Bindings.clearPorts()
    TripPlatformBridge.resetForTest()
  }

  @After
  fun tearDown() {
    DartBridgeRuntime.active?.stopTripFgs("TEST_CLEANUP")
    DartBridgeRuntime.active = null
    Bindings.onBridgeStopped()
    Bindings.clearPorts()
    TripPlatformEvents.sink = null
    TripPlatformBridge.resetForTest()
  }

  @Test
  fun bridgeStartSucceedsAndNotifiesForegroundReady() {
    TripPlatformBridge.postDelayed = { _, _ -> { } }
    val result = ThinShellResult()
    TripPlatformBridge.beginStartForTest("A_2", result)

    val service = newService()
    service.enterForegroundGate = { true }
    service.bridgeRuntime.onStartCommand(null)

    assertTrue(service.bridgeRuntime.active)
    assertEquals(1, service.bridgeRuntime.handledStarts)
    assertEquals(1, result.completed)
    assertEquals(true, result.value)
    assertTrue(sink.events.any { it.first == "onNetworkChanged" })
  }

  @Test
  fun bridgeStartFailureNotifiesFalseAndLeavesRuntimeInactive() {
    TripPlatformBridge.postDelayed = { _, _ -> { } }
    val result = ThinShellResult()
    TripPlatformBridge.beginStartForTest("A_2", result)

    val service = newService()
    service.enterForegroundGate = { false }
    service.bridgeRuntime.onStartCommand(null)

    assertFalse(service.bridgeRuntime.active)
    assertNull(DartBridgeRuntime.active)
    assertEquals(1, result.completed)
    assertEquals(false, result.value)
  }

  @Test
  fun nonBridgeOnStartCommandIsIgnored() {
    val service = newService()
    service.enterForegroundGate = { true }
    service.onStartCommand(null, 0, 1)

    assertFalse(service.bridgeRuntime.active)
    assertEquals(0, service.bridgeRuntime.handledStarts)
    assertFalse(service.isFgsRunning)
  }

  @Test
  fun stopTripFgsReleasesForegroundCallsStopSelfAndEmitsEvent() {
    val service = newService()
    service.enterForegroundGate = { true }
    service.bridgeRuntime.onStartCommand(null)

    service.bridgeRuntime.stopTripFgs("USER_STOP")

    assertFalse(service.bridgeRuntime.active)
    assertEquals(listOf("stopForeground", "stopSelf"), service.bridgeRuntime.stopTrace)
    val stopped = sink.events.last { it.first == "onFgsStopped" }.second
    assertEquals("USER_STOP", stopped["reason"])
  }

  @Test
  fun onDestroyReleasesForegroundAndUnwiresListeners() {
    val service = newService()
    service.enterForegroundGate = { true }
    service.bridgeRuntime.onStartCommand(null)

    service.bridgeRuntime.onDestroy()

    assertFalse(service.bridgeRuntime.active)
    assertFalse(service.isFgsRunning)
    assertEquals(listOf("stopForeground"), service.bridgeRuntime.stopTrace)

    val beforeFixes = sink.events.count { it.first == "onFix" }
    Bindings.locationSource.injectFix(LocFix(22.3, 114.1, 5.0, 10.0, 100L))
    assertEquals(beforeFixes, sink.events.count { it.first == "onFix" })
  }

  @Test
  fun ttsSpeakCompletionInterruptAndInitFailureGuard() {
    val engine = ControlledTtsEngine()
    val service = newService()
    assertTrue(service.ttsService.attachEngine(engine))
    service.enterForegroundGate = { true }
    service.bridgeRuntime.onStartCommand(null)

    service.bridgeRuntime.speak("前方有車位", "utt-1")
    assertEquals(listOf("前方有車位"), engine.spoken)
    assertTrue(sink.events.none { it.first == "onSpeechDone" })

    engine.finishLast()
    val done = sink.events.single { it.first == "onSpeechDone" }.second
    assertEquals("utt-1", done["utteranceId"])
    assertEquals(true, done["played"])

    service.bridgeRuntime.speak("第二句", "utt-2")
    service.bridgeRuntime.interruptSpeech()
    assertEquals(1, engine.stopCalls)
    val interrupted = sink.events.last { it.first == "onSpeechDone" }.second
    assertEquals("utt-2", interrupted["utteranceId"])
    assertEquals(false, interrupted["played"])

    service.onTtsInitFailed("status=-1")
    assertTrue(service.ttsInitFailed)
    assertFalse(service.syncBridgeTtsAvailable())
    service.bridgeRuntime.speak("唔應該講", "utt-3")
    assertEquals(2, engine.spoken.size)
    val failed = sink.events.last { it.first == "onSpeechDone" }.second
    assertEquals("utt-3", failed["utteranceId"])
    assertEquals(false, failed["played"])
  }

  @Test
  fun bridgeForwardsFixTickEngineSignalsSamplingTierAndNavigation() {
    val service = newService()
    service.enterForegroundGate = { true }
    service.bridgeRuntime.onStartCommand(null)

    Bindings.locationSource.injectFix(LocFix(22.318, 114.168, 6.0, 24.0, 500L))
    val fix = sink.events.last { it.first == "onFix" }.second
    assertEquals(22.318, fix["lat"])
    assertEquals(114.168, fix["lng"])
    assertEquals(24.0, fix["speedKmh"])

    Bindings.locationSource.injectTick(999L)
    val tick = sink.events.last { it.first == "onTick" }.second
    assertEquals(999L, tick["nowMs"])

    service.bridgeRuntime.engineReceiver!!.handleAction("android.intent.action.ACTION_POWER_DISCONNECTED", false)
    val powerEvent = sink.events.last { it.first == "onEngineSignal" }.second
    assertEquals("POWER", powerEvent["signal"])
    assertEquals(true, powerEvent["disconnected"])

    service.bridgeRuntime.engineReceiver!!.handleAction("android.bluetooth.device.action.ACL_DISCONNECTED", true)
    val btEvent = sink.events.last { it.first == "onEngineSignal" }.second
    assertEquals("BT_CAR", btEvent["signal"])
    assertEquals(true, btEvent["disconnected"])

    service.bridgeRuntime.applySamplingTier("APPROACH")
    assertEquals(SamplingTier.APPROACH, Bindings.locationSource.appliedTiers.last())

    service.bridgeRuntime.launchGateNavigation("朗豪坊", 22.318, 114.168)
    assertEquals(listOf("朗豪坊"), Bindings.navigation.launchedTargets)
    assertEquals("google.navigation:q=22.318%2C114.168&mode=d", Bindings.navigation.lastUri)
  }

  private fun newService(): FloatingBubbleService {
    return FloatingBubbleService(VoiceCapabilityChecker(AlwaysReadyProbe()))
  }
}

private class ControlledTtsEngine : TtsEngine {
  val spoken = mutableListOf<String>()
  var stopCalls = 0
  private var onDone: () -> Unit = {}

  override fun bindLocale(locale: String): Boolean = true

  override fun speak(text: String, onDone: () -> Unit, onError: () -> Unit) {
    spoken += text
    this.onDone = onDone
  }

  override fun stop() {
    stopCalls += 1
  }

  fun finishLast() = onDone()
}

private class ThinShellSink : BridgeSink {
  override var channelMounted: Boolean = true
  val events = mutableListOf<Pair<String, Map<String, Any?>>>()

  override fun emit(method: String, args: Map<String, Any?>) {
    events += method to args
  }
}

private class ThinShellResult : MethodChannel.Result {
  var value: Any? = null
  var error: String? = null
  var completed = 0

  override fun success(result: Any?) {
    completed += 1
    value = result
  }

  override fun error(errorCode: String, errorMessage: String?, errorDetails: Any?) {
    completed += 1
    error = errorCode
  }

  override fun notImplemented() {}
}

private class AlwaysReadyProbe : SpeechCapabilityProbe {
  override fun probeStt(locale: String): LocaleProbe = ready()
  override fun probeTts(locale: String): LocaleProbe = ready()
  private fun ready() = LocaleProbe(
    setLanguageSucceeded = true,
    offlineCantoneseVoiceInstalled = true,
    canRecognizeOrSynthesize = true,
    supported = true,
  )
}
