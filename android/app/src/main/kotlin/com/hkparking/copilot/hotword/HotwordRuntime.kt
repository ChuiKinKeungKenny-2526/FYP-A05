package com.hkparking.copilot.hotword

import android.content.Context
import android.content.pm.PackageManager
import android.os.Handler
import android.os.Looper
import com.hkparking.copilot.di.Bindings
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 程序級熱詞長聽管理（app 前台未出發＋行程 FGS 共用一個 AudioRecord，避免爭咪）。
 *
 * - 閘門：pref（"hkparking_copilot".hotwordEnabled）＋ RECORD_AUDIO ＋ 模型已下載（首次啟用下載）；
 *   未出發＝app 前台；行程中＝tripRunning && tripHotwordAllowed（由 FloatingBubbleService 同步）。
 * - 自己 TTS／audio focus 被搶／isClientSilenced → 暫停，恢復自動再聽。
 * - 命中熱詞：
 *   - 行程中：剩餘文字 → emitHotwordCommand 交現有 onUtterance／CommandCodes；冇剩餘 → 系統 recognizer one-shot。
 *   - 未出發：剩餘文字直接抽目的地 → Flutter 填「終點」欄；冇剩餘 → 系統 recognizer one-shot → 填欄；唔自動出發。
 */
object HotwordRuntime {
  interface EventSink {
    fun emit(method: String, args: Map<String, Any?>)
  }

  @Volatile var eventSink: EventSink? = null

  /** 行程中由 DartBridgeRuntime／FloatingBubbleService 設定：將熱詞同句剩餘文字交現有 onUtterance 流程。 */
  @Volatile var tripRemainderSink: ((String) -> Unit)? = null

  @Volatile private var initialized = false
  val isInitialized: Boolean get() = initialized

  private var appContext: Context? = null
  private var modelManager: HotwordModelManager? = null
  private var engine: HotwordListener? = null
  private var coordinator: HotwordCoordinator? = null
  private val mainHandler: Handler by lazy { Handler(Looper.getMainLooper()) }
  private val downloading = AtomicBoolean(false)

  private var prefEnabled = true
  private var micGranted = false
  private var appVisible = false
  private var tripRunning = false
  private var tripHotwordAllowed = false
  private var ttsSpeaking = false
  private var audioFocusLost = false
  private var clientSilenced = false
  private var externalListenerInstalled = false
  @Volatile private var modelStatus: HotwordModelStatus = HotwordModelStatus.Missing
  private var lastStatusFingerprint: String = ""

  fun init(context: Context) {
    if (initialized) return
    synchronized(this) {
      if (initialized) return
      val app = context.applicationContext
      appContext = app
      val manager = HotwordModelManager(
        dir = File(app.filesDir, MODEL_DIR_NAME),
        onStatus = { status -> handleModelStatus(status) },
      )
      modelManager = manager
      val hotwordEngine = SherpaHotwordEngine(app, manager).also { eng ->
        eng.callback = object : HotwordListener.Callback {
          override fun onWake(utterance: String, remainder: String?) {
            mainHandler.post { coordinator?.onHotwordDetected(utterance, remainder) }
          }

          override fun onError(code: String) {
            mainHandler.post {
              runCatching { android.util.Log.w("HotwordRuntime", "engine error=$code") }
              emitEvent("onHotwordError", mapOf("code" to code))
              emitStatus()
            }
          }

          override fun onClientSilenced(silenced: Boolean) {
            mainHandler.post { onClientSilenced(silenced) }
          }
        }
      }
      engine = hotwordEngine
      coordinator = HotwordCoordinator(
        host = coordinatorHost,
        cooldownMs = com.hkparking.copilot.NativeConfig.HOTWORD_COOLDOWN_MS,
        commandTimeoutMs = com.hkparking.copilot.NativeConfig.HOTWORD_COMMAND_TIMEOUT_MS,
        schedule = { delayMs, action ->
          val runnable = Runnable { action() }
          mainHandler.postDelayed(runnable, delayMs)
          ({ mainHandler.removeCallbacks(runnable) })
        },
      )
      modelStatus = if (manager.isReady()) HotwordModelStatus.Ready else HotwordModelStatus.Missing
      initialized = true
      refreshFromSystem()
    }
  }

  private val coordinatorHost = object : HotwordCoordinator.Host {
    override fun startHotwordListening() {
      val started = runCatching { engine?.start() == true }.getOrDefault(false)
      if (!started) {
        // 例如模型檔案喺檢查後被刪／AudioRecord 開唔到；唔好停留喺 HOTWORD_LISTENING。
        mainHandler.post {
          coordinator?.updateGates(coordinator?.currentGates?.copy(modelReady = false) ?: HotwordGates())
        }
      }
      emitStatus()
    }

    override fun stopHotwordListening() {
      runCatching { engine?.stop() }
      emitStatus()
    }

    override fun startCommandListening() {
      val ctx = appContext ?: return
      if (!this@HotwordRuntime.externalListenerInstalled) {
        installPreTripListeners()
      }
      if (ctx.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
        emitEvent("onHotwordError", mapOf("code" to "NO_PERMISSION"))
        coordinator?.onCommandError()
        return
      }
      val outcome = runCatching { Bindings.voiceInput.startListening(hotword = false) }
      if (outcome.isFailure) {
        val code = if (outcome.exceptionOrNull() is SecurityException) "NO_PERMISSION" else "CLIENT"
        emitEvent("onHotwordError", mapOf("code" to code))
        coordinator?.onCommandError()
      }
    }

    override fun stopCommandListening() {
      runCatching { Bindings.voiceInput.stopListening() }
    }

    override fun onWakeRemainder(inTrip: Boolean, remainder: String) {
      runCatching { android.util.Log.i("HotwordRuntime", "wake remainder inTrip=$inTrip text=$remainder") }
      if (inTrip) {
        tripRemainderSink?.invoke(remainder)
      } else {
        val destination = HotwordMatcher.extractDestination(remainder) ?: remainder.trim()
        if (destination.isNotBlank()) {
          emitEvent("onHotwordCommand", mapOf("kind" to "destination", "text" to destination))
        }
      }
    }

    override fun onCommandListeningStarted(inTrip: Boolean) {
      // 狀態會經 onPhaseChanged → onHotwordStatus 通知 Flutter（COMMAND_LISTENING → 聚焦終點欄＋提示）。
      if (inTrip) emitStatus()
    }

    override fun onPhaseChanged(phase: HotwordPhase) {
      runCatching { android.util.Log.i("HotwordRuntime", "phase=$phase trip=$tripRunning/$tripHotwordAllowed visible=$appVisible pref=$prefEnabled mic=$micGranted tts=$ttsSpeaking focusLost=$audioFocusLost") }
      emitStatus()
    }
  }

  private fun installPreTripListeners() {
    runCatching {
      Bindings.voiceInput.setUtteranceListener { text, _ ->
        handlePreTripCommandText(text)
      }
      Bindings.voiceInput.setErrorListener { code ->
        handlePreTripCommandError(code)
      }
    }
  }

  private fun handlePreTripCommandText(text: String) {
    val destination = HotwordMatcher.extractDestination(text) ?: text.trim()
    if (destination.isNotBlank()) {
      emitEvent("onHotwordCommand", mapOf("kind" to "destination", "text" to destination))
    }
    coordinator?.onCommandFinished()
  }

  private fun handlePreTripCommandError(code: String) {
    emitEvent("onHotwordError", mapOf("code" to code))
    coordinator?.onCommandError()
  }

  /** DartBridgeRuntime.wireVoice／FloatingBubbleService.wirePorts 安裝自己 listener 之後通知。 */
  fun onExternalListenerInstalled() {
    externalListenerInstalled = true
  }

  /** DartBridgeRuntime.unwireVoice 清 listener 之後通知；pre-trip 下次需要時會再安裝。 */
  fun onExternalListenerRemoved() {
    externalListenerInstalled = false
    if (coordinator?.phase == HotwordPhase.COMMAND_LISTENING) {
      coordinator?.onCommandFinished()
    }
  }

  /** Dart 要求開系統辨識（TTS 完之後等）：先停熱詞引擎再開系統 one-shot。 */
  fun onExternalCommandStart() {
    if (!initialized) return
    coordinator?.onExternalCommandStart()
  }

  /** 系統 one-shot 有文字（發出者已交 onUtterance／onVoiceUtterance）；用嚟解鎖熱詞。 */
  fun onSystemCommandFinished() {
    if (!initialized) return
    coordinator?.onCommandFinished()
  }

  fun onSystemCommandError() {
    if (!initialized) return
    coordinator?.onCommandError()
  }

  /** Dart 自己 stopListening（行程 teardown）：解鎖狀態。 */
  fun onExternalStop() {
    if (!initialized) return
    if (coordinator?.phase == HotwordPhase.COMMAND_LISTENING) coordinator?.onCommandFinished()
  }

  fun updateTripRemainderSink(sink: ((String) -> Unit)?) {
    tripRemainderSink = sink
  }

  // --- Activity / FGS 生命週期 ---

  fun setAppVisible(visible: Boolean) {
    if (!initialized) return
    appVisible = visible
    if (visible) refreshFromSystem()
    pushGates()
    if (visible) maybeStartModelDownload()
  }

  fun setTripGate(running: Boolean, hotwordAllowed: Boolean) {
    // 未 init（例如分享入口冷啟動 FGS）都先記住；之後 MainActivity init 時 pushGates 會照用。
    tripRunning = running
    tripHotwordAllowed = running && hotwordAllowed
    if (!initialized) return
    pushGates()
  }

  fun onTtsSpeakingChanged(speaking: Boolean) {
    if (!initialized) return
    ttsSpeaking = speaking
    pushGates()
  }

  fun onAudioFocusLost(lost: Boolean) {
    if (!initialized) return
    audioFocusLost = lost
    pushGates()
  }

  fun onClientSilenced(silenced: Boolean) {
    if (!initialized) return
    clientSilenced = silenced
    pushGates()
  }

  fun onPrefChanged(enabled: Boolean) {
    if (!initialized) return
    prefEnabled = enabled
    persistPref(enabled)
    pushGates()
    maybeStartModelDownload()
  }

  private fun persistPref(enabled: Boolean) {
    val ctx = appContext ?: return
    runCatching {
      ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE).edit()
        .putBoolean(PREF_HOTWORD_KEY, enabled)
        .putString(PREF_HOTWORD_KEY_DART, enabled.toString())
        .apply()
    }
  }

  fun refreshFromSystem() {
    if (!initialized) return
    val ctx = appContext ?: return
    val prefs = runCatching {
      ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    }.getOrNull()
    if (prefs != null) {
      prefEnabled = if (prefs.contains(PREF_HOTWORD_KEY_DART)) {
        prefs.getString(PREF_HOTWORD_KEY_DART, "true") != "false"
      } else {
        prefs.getBoolean(PREF_HOTWORD_KEY, true)
      }
    }
    micGranted = runCatching {
      ctx.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
    }.getOrDefault(false)
    if (modelManager?.isReady() == true) {
      modelStatus = HotwordModelStatus.Ready
    } else if (modelStatus !is HotwordModelStatus.Downloading && modelStatus !is HotwordModelStatus.Error) {
      modelStatus = HotwordModelStatus.Missing
    }
    pushGates()
    if (appVisible) maybeStartModelDownload()
  }

  fun retryModelDownload() {
    if (!initialized) return
    refreshFromSystem()
    if (modelStatus is HotwordModelStatus.Error || modelStatus is HotwordModelStatus.Missing) {
      modelStatus = HotwordModelStatus.Missing
      startModelDownload()
    }
  }

  private fun pushGates() {
    val coord = coordinator ?: return
    val manager = modelManager ?: return
    if (manager.isReady() && modelStatus !is HotwordModelStatus.Ready) {
      modelStatus = HotwordModelStatus.Ready
    }
    coord.updateGates(
      HotwordGates(
        prefEnabled = prefEnabled,
        micGranted = micGranted,
        modelReady = manager.isReady(),
        appVisible = appVisible,
        tripRunning = tripRunning,
        tripHotwordAllowed = tripHotwordAllowed,
        ttsSpeaking = ttsSpeaking,
        audioFocusLost = audioFocusLost,
        clientSilenced = clientSilenced,
      )
    )
    emitStatus()
  }

  private fun maybeStartModelDownload() {
    if (!initialized) return
    val manager = modelManager ?: return
    if (manager.isReady()) return
    if (modelStatus is HotwordModelStatus.Error) return
    if (!appVisible || !prefEnabled || !micGranted) return
    startModelDownload()
  }

  private fun startModelDownload() {
    val manager = modelManager ?: return
    if (manager.isReady()) {
      modelStatus = HotwordModelStatus.Ready
      pushGates()
      return
    }
    if (!downloading.compareAndSet(false, true)) return
    modelStatus = HotwordModelStatus.Downloading(0.0, 0L, 0L)
    runCatching { android.util.Log.i("HotwordRuntime", "start model download dir=${manager.modelDir()}") }
    emitStatus()
    Thread({
      val ok = manager.downloadBlocking()
      downloading.set(false)
      if (ok) {
        modelStatus = HotwordModelStatus.Ready
      } else if (modelStatus !is HotwordModelStatus.Error) {
        modelStatus = HotwordModelStatus.Error("download_failed")
      }
      mainHandler.post {
        pushGates()
        emitStatus()
      }
    }, "hkp-hotword-dl").apply { isDaemon = true }.start()
  }

  private fun handleModelStatus(status: HotwordModelStatus) {
    if (!initialized) {
      modelStatus = status
      return
    }
    modelStatus = status
    if (status !is HotwordModelStatus.Downloading) {
      runCatching { android.util.Log.i("HotwordRuntime", "model status=${status.javaClass.simpleName}") }
    }
    if (status is HotwordModelStatus.Error) downloading.set(false)
    mainHandler.post {
      pushGates()
      emitStatus()
    }
  }

  fun statusMap(): Map<String, Any?> {
    val coord = coordinator
    val status = modelStatus
    val (modelName, progress, downloaded, total, error) = when (status) {
      is HotwordModelStatus.Ready -> StatusParts("READY", 1.0, 0L, 0L, null)
      is HotwordModelStatus.Downloading -> StatusParts("DOWNLOADING", status.progress, status.downloadedBytes, status.totalBytes, null)
      is HotwordModelStatus.Error -> StatusParts("ERROR", 0.0, 0L, 0L, status.message)
      else -> StatusParts("MISSING", 0.0, 0L, 0L, null)
    }
    return mapOf(
      "phase" to (coord?.phase?.name ?: HotwordPhase.IDLE.name),
      "model" to modelName,
      "progress" to progress,
      "downloadedBytes" to downloaded,
      "totalBytes" to total,
      "error" to error,
      "prefEnabled" to prefEnabled,
      "micGranted" to micGranted,
      "appVisible" to appVisible,
      "tripRunning" to tripRunning,
      "tripHotwordAllowed" to tripHotwordAllowed,
      "ttsSpeaking" to ttsSpeaking,
      "clientSilenced" to clientSilenced,
      "downloading" to downloading.get(),
    )
  }

  private data class StatusParts(
    val model: String,
    val progress: Double,
    val downloaded: Long,
    val total: Long,
    val error: String?,
  )

  private fun emitStatus() {
    val map = statusMap()
    val fingerprint = "${map["phase"]}|${map["model"]}|${map["progress"]}|${map["error"]}|${map["micGranted"]}|${map["prefEnabled"]}"
    if (fingerprint == lastStatusFingerprint) return
    lastStatusFingerprint = fingerprint
    emitEvent("onHotwordStatus", map)
  }

  private fun emitEvent(method: String, args: Map<String, Any?>) {
    val sink = eventSink ?: return
    runCatching { sink.emit(method, args) }
  }

  const val MODEL_DIR_NAME = "hotword-model"
  const val PREFS_NAME = "hkparking_copilot"
  const val PREF_HOTWORD_KEY = "hotwordEnabled"
  const val PREF_HOTWORD_KEY_DART = "hkp_hotword_enabled"
}
