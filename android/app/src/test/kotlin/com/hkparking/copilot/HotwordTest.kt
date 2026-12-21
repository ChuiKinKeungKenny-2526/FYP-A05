package com.hkparking.copilot

import com.hkparking.copilot.hotword.HotwordCoordinator
import com.hkparking.copilot.hotword.HotwordGates
import com.hkparking.copilot.hotword.HotwordMatcher
import com.hkparking.copilot.hotword.HotwordModelFile
import com.hkparking.copilot.hotword.HotwordModelManager
import com.hkparking.copilot.hotword.HotwordModelStatus
import com.hkparking.copilot.hotword.HotwordPhase
import java.io.ByteArrayInputStream
import java.io.File
import java.nio.file.Files
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class HotwordTest {
  // --- Matcher ---

  @Test
  fun matcherMatchesTraditionalSimplifiedAndPunctuation() {
    assertNotNull(HotwordMatcher.match("泊車助手"))
    assertNotNull(HotwordMatcher.match("泊车助手"))
    assertNotNull(HotwordMatcher.match(" 泊車 助手 "))
    assertNotNull(HotwordMatcher.match("泊車副駕"))
    assertNotNull(HotwordMatcher.match("泊车副驾"))
    assertNotNull(HotwordMatcher.match("泊得住"))
    assertNotNull(HotwordMatcher.match("嗯，泊車助手！"))
    assertNull(HotwordMatcher.match("泊車"))
    assertNull(HotwordMatcher.match("我想泊車"))
    assertNull(HotwordMatcher.match(""))
  }

  @Test
  fun matcherSplitsRemainderAfterWakeWord() {
    val m = HotwordMatcher.match("泊車助手，去朗豪坊")
    assertNotNull(m)
    assertEquals("泊車助手", m.phrase)
    assertEquals("去朗豪坊", m.remainder)
    assertEquals("朗豪坊", HotwordMatcher.extractDestination(m.remainder!!))

    val simplified = HotwordMatcher.match("泊车助手 去旺角")
    assertNotNull(simplified)
    assertEquals("去旺角", simplified.remainder)

    val none = HotwordMatcher.match("泊車助手，")
    assertNotNull(none)
    assertNull(none.remainder)
  }

  @Test
  fun matcherExtractsDestinationWithFillers() {
    assertEquals("朗豪坊", HotwordMatcher.extractDestination("去朗豪坊"))
    assertEquals("朗豪坊", HotwordMatcher.extractDestination("唔該，我想去朗豪坊。"))
    assertEquals("海港城", HotwordMatcher.extractDestination("帶我去海港城啦"))
    assertEquals("旺角", HotwordMatcher.extractDestination("旺角"))
    assertNull(HotwordMatcher.extractDestination("泊車"))
    assertNull(HotwordMatcher.extractDestination(""))
    assertNull(HotwordMatcher.extractDestination("唔該"))
    assertNull(HotwordMatcher.extractDestination("去"))
  }

  // --- Coordinator ---

  private class FakeHost : HotwordCoordinator.Host {
    val calls = mutableListOf<String>()
    override fun startHotwordListening() { calls += "startHotword" }
    override fun stopHotwordListening() { calls += "stopHotword" }
    override fun startCommandListening() { calls += "startCommand" }
    override fun stopCommandListening() { calls += "stopCommand" }
    override fun onWakeRemainder(inTrip: Boolean, remainder: String) { calls += "remainder:$inTrip:$remainder" }
    override fun onCommandListeningStarted(inTrip: Boolean) { calls += "commandStarted:$inTrip" }
    override fun onPhaseChanged(phase: HotwordPhase) { calls += "phase:${phase.name}" }
  }

  private class FakeScheduler {
    data class Task(val delayMs: Long, val action: () -> Unit, var cancelled: Boolean = false)
    val tasks = mutableListOf<Task>()
    fun schedule(delayMs: Long, action: () -> Unit): () -> Unit {
      val t = Task(delayMs, action)
      tasks += t
      return { t.cancelled = true }
    }
    fun fireLast() {
      val t = tasks.last()
      if (!t.cancelled) {
        t.cancelled = true
        t.action()
      }
    }
    fun fireAll() {
      for (t in tasks.toList()) {
        if (!t.cancelled) {
          t.cancelled = true
          t.action()
        }
      }
    }
  }

  private fun readyGates() = HotwordGates(
    prefEnabled = true,
    micGranted = true,
    modelReady = true,
    appVisible = true,
    tripRunning = false,
    tripHotwordAllowed = false,
  )

  @Test
  fun coordinatorStartsHotwordWhenGatesAllowAndStopsWhenNot() {
    val host = FakeHost()
    val c = HotwordCoordinator(host)
    c.updateGates(readyGates().copy(modelReady = false))
    assertEquals(HotwordPhase.IDLE, c.phase)
    c.updateGates(readyGates())
    assertEquals(HotwordPhase.HOTWORD_LISTENING, c.phase)
    assertTrue(host.calls.contains("startHotword"))
    c.updateGates(readyGates().copy(appVisible = false))
    assertEquals(HotwordPhase.IDLE, c.phase)
    assertTrue(host.calls.contains("stopHotword"))
  }

  @Test
  fun coordinatorPreTripWakeWithoutRemainderStartsCommandAndFillsThenCooldown() {
    val host = FakeHost()
    val sched = FakeScheduler()
    val c = HotwordCoordinator(host, cooldownMs = 800, commandTimeoutMs = 12000, schedule = sched::schedule)
    c.updateGates(readyGates())
    host.calls.clear()

    c.onHotwordDetected("泊車助手", null)
    assertEquals(HotwordPhase.COMMAND_LISTENING, c.phase)
    assertEquals(listOf("stopHotword", "phase:COMMAND_LISTENING", "commandStarted:false", "startCommand"), host.calls)

    // 系統辨識返嚟文字 → listener 交結果；呢度只轉狀態
    c.onCommandFinished()
    assertEquals(HotwordPhase.COOLDOWN, c.phase)
    // cooldown 完自動返熱詞
    sched.fireLast()
    assertEquals(HotwordPhase.HOTWORD_LISTENING, c.phase)
    assertEquals("startHotword", host.calls.last())
  }

  @Test
  fun coordinatorWakeWithSameUtteranceRemainderSkipsRecognizer() {
    val host = FakeHost()
    val sched = FakeScheduler()
    val c = HotwordCoordinator(host, schedule = sched::schedule)
    c.updateGates(readyGates())
    host.calls.clear()
    c.onHotwordDetected("泊車助手，去朗豪坊", "去朗豪坊")
    assertEquals(HotwordPhase.COOLDOWN, c.phase)
    assertEquals(listOf("stopHotword", "remainder:false:去朗豪坊", "phase:COOLDOWN"), host.calls)
    assertFalse(host.calls.contains("startCommand"))
    sched.fireLast()
    assertEquals(HotwordPhase.HOTWORD_LISTENING, c.phase)
  }

  @Test
  fun coordinatorInTripUsesTripGateNotForeground() {
    val host = FakeHost()
    val c = HotwordCoordinator(host)
    // 行程中、app 轉背景：照聽（FGS）
    c.updateGates(readyGates().copy(appVisible = false, tripRunning = true, tripHotwordAllowed = true))
    assertEquals(HotwordPhase.HOTWORD_LISTENING, c.phase)
    // 行程中但唔准熱詞 → 停
    c.updateGates(readyGates().copy(appVisible = true, tripRunning = true, tripHotwordAllowed = false))
    assertEquals(HotwordPhase.IDLE, c.phase)
    // 未出發、app 背景 → 唔聽
    c.updateGates(readyGates().copy(appVisible = false))
    assertEquals(HotwordPhase.IDLE, c.phase)
  }

  @Test
  fun coordinatorPausesDuringTtsAndSilenceThenResumes() {
    val host = FakeHost()
    val c = HotwordCoordinator(host)
    c.updateGates(readyGates())
    assertEquals(HotwordPhase.HOTWORD_LISTENING, c.phase)
    c.updateGates(readyGates().copy(ttsSpeaking = true))
    assertEquals(HotwordPhase.IDLE, c.phase)
    c.updateGates(readyGates().copy(ttsSpeaking = false))
    assertEquals(HotwordPhase.HOTWORD_LISTENING, c.phase)
    c.updateGates(readyGates().copy(clientSilenced = true))
    assertEquals(HotwordPhase.IDLE, c.phase)
    c.updateGates(readyGates().copy(clientSilenced = false))
    assertEquals(HotwordPhase.HOTWORD_LISTENING, c.phase)
    c.updateGates(readyGates().copy(audioFocusLost = true))
    assertEquals(HotwordPhase.IDLE, c.phase)
  }

  @Test
  fun coordinatorExternalCommandStartPausesHotwordAndResumesAfterResult() {
    val host = FakeHost()
    val sched = FakeScheduler()
    val c = HotwordCoordinator(host, schedule = sched::schedule)
    c.updateGates(readyGates())
    host.calls.clear()
    c.onExternalCommandStart()
    assertEquals(HotwordPhase.COMMAND_LISTENING, c.phase)
    assertEquals(listOf("stopHotword", "phase:COMMAND_LISTENING"), host.calls)
    c.onCommandFinished()
    assertEquals(HotwordPhase.COOLDOWN, c.phase)
    sched.fireLast()
    assertEquals(HotwordPhase.HOTWORD_LISTENING, c.phase)
  }

  @Test
  fun coordinatorCommandTimeoutRecoversToCooldown() {
    val host = FakeHost()
    val sched = FakeScheduler()
    val c = HotwordCoordinator(host, commandTimeoutMs = 1000, schedule = sched::schedule)
    c.updateGates(readyGates())
    c.onHotwordDetected("泊車助手", null)
    assertEquals(HotwordPhase.COMMAND_LISTENING, c.phase)
    // 第一個 scheduled task 係 command timeout
    val timeout = sched.tasks.first()
    assertEquals(1000L, timeout.delayMs)
    timeout.action()
    assertEquals(HotwordPhase.COOLDOWN, c.phase)
    assertTrue(host.calls.contains("stopCommand"))
    // 再 fire cooldown task → 返熱詞
    sched.fireLast()
    assertEquals(HotwordPhase.HOTWORD_LISTENING, c.phase)
  }

  @Test
  fun coordinatorAppBackgroundAbortsPreTripCommand() {
    val host = FakeHost()
    val c = HotwordCoordinator(host)
    c.updateGates(readyGates())
    c.onHotwordDetected("泊車助手", null)
    assertEquals(HotwordPhase.COMMAND_LISTENING, c.phase)
    c.updateGates(readyGates().copy(appVisible = false))
    assertEquals(HotwordPhase.IDLE, c.phase)
    assertTrue(host.calls.contains("stopCommand"))
  }

  // --- Model manager ---

  @Test
  fun modelManagerDownloadsFilesAndBecomesReady() {
    val dir = Files.createTempDirectory("hotword-model-test").toFile()
    try {
      val payloads = mapOf(
        "encoder.int8.onnx" to ByteArray(128) { 1 },
        "decoder.int8.onnx" to ByteArray(64) { 2 },
        "tokens.txt" to "tok\n".toByteArray(),
      )
      val files = payloads.map { (name, data) -> HotwordModelFile(name, "https://example.invalid/$name") }
      val requested = mutableListOf<String>()
      val statuses = mutableListOf<HotwordModelStatus>()
      val manager = HotwordModelManager(
        dir = dir,
        files = files,
        openStream = { url ->
          requested += url
          ByteArrayInputStream(payloads.getValue(url.substringAfterLast('/')))
        },
        onStatus = { statuses += it },
        expectedBytes = mapOf("encoder.int8.onnx" to 128L, "decoder.int8.onnx" to 64L),
      )
      assertFalse(manager.isReady())
      assertTrue(manager.downloadBlocking())
      assertTrue(manager.isReady())
      assertEquals(3, requested.size)
      assertTrue(statuses.last() is HotwordModelStatus.Ready)
      assertFalse(File(dir, "encoder.int8.onnx.part").exists())
      // 已齊 → 再 call 唔會再下載
      requested.clear()
      assertTrue(manager.downloadBlocking())
      assertTrue(requested.isEmpty())
    } finally {
      dir.deleteRecursively()
    }
  }

  @Test
  fun modelManagerReportsErrorOnSizeMismatchAndKeepsIncomplete() {
    val dir = Files.createTempDirectory("hotword-model-bad").toFile()
    try {
      val files = listOf(
        HotwordModelFile("encoder.int8.onnx", "https://example.invalid/encoder.int8.onnx"),
        HotwordModelFile("decoder.int8.onnx", "https://example.invalid/decoder.int8.onnx"),
        HotwordModelFile("tokens.txt", "https://example.invalid/tokens.txt"),
      )
      var errors = 0
      val manager = HotwordModelManager(
        dir = dir,
        files = files,
        openStream = { ByteArrayInputStream(ByteArray(10) { 1 }) },
        onStatus = { if (it is HotwordModelStatus.Error) errors += 1 },
        expectedBytes = mapOf("encoder.int8.onnx" to 999L),
      )
      assertFalse(manager.downloadBlocking())
      assertFalse(manager.isReady())
      assertEquals(1, errors)
      assertFalse(File(dir, "encoder.int8.onnx").exists())
      assertFalse(File(dir, "encoder.int8.onnx.part").exists())
    } finally {
      dir.deleteRecursively()
    }
  }
}
