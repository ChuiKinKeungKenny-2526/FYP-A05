package com.hkparking.copilot.hotword

enum class HotwordPhase {
  IDLE,
  HOTWORD_LISTENING,
  COMMAND_LISTENING,
  COOLDOWN,
}

/**
 * 熱詞長聽閘門（全部 true 先會長聽熱詞；行程中唔用 app 前台，而係用行程熱詞權限）。
 */
data class HotwordGates(
  val prefEnabled: Boolean = true,
  val micGranted: Boolean = true,
  val modelReady: Boolean = false,
  val appVisible: Boolean = false,
  val tripRunning: Boolean = false,
  val tripHotwordAllowed: Boolean = false,
  val ttsSpeaking: Boolean = false,
  val audioFocusLost: Boolean = false,
  val clientSilenced: Boolean = false,
) {
  val inTrip: Boolean get() = tripRunning && tripHotwordAllowed

  /** 可以啟動／維持熱詞長聽。 */
  val canListenHotword: Boolean
    get() = prefEnabled && micGranted && modelReady && !ttsSpeaking && !audioFocusLost && !clientSilenced &&
      (if (tripRunning) tripHotwordAllowed else appVisible)

  /** 可以（繼續）指令收音：收音本身唔受 TTS／focus 影響（可能係 TTS 完之後一過性聽指令）。 */
  val canListenCommand: Boolean
    get() = prefEnabled && micGranted && (if (tripRunning) tripHotwordAllowed else appVisible)
}

/**
 * 熱詞狀態機（純 Kotlin，JVM 單測）：
 * IDLE → HOTWORD_LISTENING → (命中熱詞) → COMMAND_LISTENING → COOLDOWN → IDLE → …
 * - 行程中（inTrip）：命中熱詞後一次過系統辨識 → 交現有 onUtterance 流程。
 * - 未出發：命中後一次過系統辨識 → 填「終點」欄，唔自動出發。
 * - 自己 TTS／audio focus 被搶／被系統靜音（isClientSilenced）→ 暫時停熱詞；恢復就自動再聽。
 */
class HotwordCoordinator(
  private val host: Host,
  private val cooldownMs: Long = DEFAULT_COOLDOWN_MS,
  private val commandTimeoutMs: Long = DEFAULT_COMMAND_TIMEOUT_MS,
  private val schedule: (delayMs: Long, action: () -> Unit) -> () -> Unit = { _, _ -> {} },
) {
  interface Host {
    fun startHotwordListening()
    fun stopHotwordListening()

    /** 由熱詞交接：開系統 one-shot 語音辨識。 */
    fun startCommandListening()

    /** 停止系統 one-shot 語音辨識（未開始就 no-op）。 */
    fun stopCommandListening()

    /** 同一句熱詞後面已經有指令／目的地（例如「泊車助手，去朗豪坊」）。 */
    fun onWakeRemainder(inTrip: Boolean, remainder: String)

    /** 熱詞命中、將會開系統辨識聽指令（未出發時 UI 可以聚焦終點欄＋提示）。 */
    fun onCommandListeningStarted(inTrip: Boolean)

    fun onPhaseChanged(phase: HotwordPhase)
  }

  var phase: HotwordPhase = HotwordPhase.IDLE
    private set

  private var gates = HotwordGates()
  private var cancelCooldown: (() -> Unit)? = null
  private var cancelCommandTimeout: (() -> Unit)? = null

  val currentGates: HotwordGates get() = gates

  fun updateGates(next: HotwordGates) {
    val previous = gates
    gates = next
    when (phase) {
      HotwordPhase.IDLE, HotwordPhase.HOTWORD_LISTENING -> evaluate()
      HotwordPhase.COMMAND_LISTENING -> {
        if (!next.canListenCommand) {
          cancelCommandTimeout?.invoke()
          cancelCommandTimeout = null
          host.stopCommandListening()
          setPhase(HotwordPhase.IDLE)
          evaluate()
        }
      }
      HotwordPhase.COOLDOWN -> {
        if (!next.canListenHotword) {
          cancelCooldown?.invoke()
          cancelCooldown = null
          setPhase(HotwordPhase.IDLE)
        }
      }
    }
    if (previous.inTrip != gates.inTrip && phase == HotwordPhase.HOTWORD_LISTENING) {
      // 只係 inTrip 變咗：長聽可以照舊，唔使重開引擎（命中時用當時 gates.inTrip）。
    }
  }

  private fun evaluate() {
    val allowed = gates.canListenHotword
    if (phase == HotwordPhase.IDLE && allowed) {
      setPhase(HotwordPhase.HOTWORD_LISTENING)
      host.startHotwordListening()
    } else if (phase == HotwordPhase.HOTWORD_LISTENING && !allowed) {
      host.stopHotwordListening()
      setPhase(HotwordPhase.IDLE)
    }
  }

  /** 外部（Dart 要求／舊路徑）開系統辨識：先停熱詞引擎，避免爭咪。 */
  fun onExternalCommandStart() {
    if (phase == HotwordPhase.HOTWORD_LISTENING) {
      host.stopHotwordListening()
    }
    cancelCooldown?.invoke()
    cancelCooldown = null
    cancelCommandTimeout?.invoke()
    cancelCommandTimeout = null
    setPhase(HotwordPhase.COMMAND_LISTENING)
    cancelCommandTimeout = schedule(commandTimeoutMs) {
      // 外部辨識冇回報（極少數）都要解鎖返熱詞
      if (phase == HotwordPhase.COMMAND_LISTENING) {
        cancelCommandTimeout = null
        host.stopCommandListening()
        enterCooldown()
      }
    }
  }

  /**
   * 本地熱詞命中（engine callback）。
   * @param remainder 同一句熱詞之後嘅文字（冇就 null）
   */
  fun onHotwordDetected(utterance: String?, remainder: String?) {
    if (phase != HotwordPhase.HOTWORD_LISTENING) return
    val inTripNow = gates.inTrip
    host.stopHotwordListening()
    val rest = remainder?.trim()?.takeIf { it.isNotBlank() }
    if (rest != null) {
      host.onWakeRemainder(inTripNow, rest)
      enterCooldown()
      return
    }
    setPhase(HotwordPhase.COMMAND_LISTENING)
    host.onCommandListeningStarted(inTripNow)
    host.startCommandListening()
    cancelCommandTimeout?.invoke()
    cancelCommandTimeout = schedule(commandTimeoutMs) {
      if (phase == HotwordPhase.COMMAND_LISTENING) {
        cancelCommandTimeout = null
        host.stopCommandListening()
        enterCooldown()
      }
    }
  }

  /** 一次過系統辨識有文字（現有 listener 已負責派發；呢度只轉狀態）。 */
  fun onCommandFinished() {
    if (phase != HotwordPhase.COMMAND_LISTENING) return
    enterCooldown()
  }

  /** 一次過系統辨識錯誤（NO_MATCH／SPEECH_TIMEOUT…）。 */
  fun onCommandError() {
    if (phase != HotwordPhase.COMMAND_LISTENING) return
    enterCooldown()
  }

  /** App／FGS 中止（行程結束、Activity 銷毀）：即停並返 IDLE。 */
  fun shutdown() {
    cancelCooldown?.invoke()
    cancelCooldown = null
    cancelCommandTimeout?.invoke()
    cancelCommandTimeout = null
    if (phase == HotwordPhase.HOTWORD_LISTENING) host.stopHotwordListening()
    if (phase == HotwordPhase.COMMAND_LISTENING) host.stopCommandListening()
    setPhase(HotwordPhase.IDLE)
  }

  private fun enterCooldown() {
    cancelCommandTimeout?.invoke()
    cancelCommandTimeout = null
    setPhase(HotwordPhase.COOLDOWN)
    cancelCooldown?.invoke()
    cancelCooldown = schedule(cooldownMs) {
      cancelCooldown = null
      if (phase == HotwordPhase.COOLDOWN) {
        setPhase(HotwordPhase.IDLE)
        evaluate()
      }
    }
  }

  private fun setPhase(next: HotwordPhase) {
    if (phase == next) return
    phase = next
    host.onPhaseChanged(next)
  }

  companion object {
    const val DEFAULT_COOLDOWN_MS = 800L
    const val DEFAULT_COMMAND_TIMEOUT_MS = 12000L
  }
}
