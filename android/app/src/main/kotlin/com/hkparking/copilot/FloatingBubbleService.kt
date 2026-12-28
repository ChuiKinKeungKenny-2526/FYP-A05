package com.hkparking.copilot

import com.hkparking.copilot.bridge.DartBridgeRuntime
import com.hkparking.copilot.voice.AndroidSpeechProbe
import com.hkparking.copilot.voice.CapabilityStatus
import com.hkparking.copilot.voice.TripVoiceMode
import com.hkparking.copilot.voice.TtsService
import com.hkparking.copilot.voice.VoiceCapabilityChecker
import com.hkparking.copilot.voice.createTtsEngine

data class MicSessionEvent(val isActive: Boolean, val reason: String)

/**
 * Thin foreground-service shell hosting [DartBridgeRuntime], TTS, and voice capability checks.
 * All trip business logic lives in Flutter Dart (`lib/core/...`).
 */
class FloatingBubbleService : android.app.Service {
  val capabilityChecker: VoiceCapabilityChecker
  val ttsService: TtsService
  val bridgeRuntime = DartBridgeRuntime(this)

  constructor() : this(VoiceCapabilityChecker(AndroidSpeechProbe()))

  constructor(capabilityChecker: VoiceCapabilityChecker) : super() {
    this.capabilityChecker = capabilityChecker
    this.ttsService = TtsService(null, capabilityChecker)
    capabilityChecker.attachContext(this)
  }

  inner class LocalBinder : android.os.Binder() {
    val service: FloatingBubbleService
      get() = this@FloatingBubbleService
  }

  override fun onBind(intent: android.content.Intent?): android.os.IBinder = LocalBinder()

  override fun onCreate() {
    super.onCreate()
    if (ttsEngineReady) return
    val engine = createTtsEngine(this, this::onTtsInitFailed)
    if (engine != null && ttsService.attachEngine(engine)) {
      ttsEngineReady = true
    }
  }

  override fun onStartCommand(intent: android.content.Intent?, flags: Int, startId: Int): Int {
    if (intent?.getStringExtra(EXTRA_MODE) == MODE_DART_BRIDGE) {
      return bridgeRuntime.onStartCommand(intent)
    }
    return START_NOT_STICKY
  }

  override fun onDestroy() {
    bridgeRuntime.onDestroy()
    isFgsRunning = false
    super.onDestroy()
  }

  var isFgsRunning: Boolean = false
    private set
  var activeFgsType: String = VoiceCapabilityChecker.FGS_LOCATION
    private set
  var isMicActive: Boolean = false
    private set
  var isAudioRecordRunning: Boolean = false
    private set
  var isAudioRecordPausedByFocus: Boolean = false
    private set
  var persistentNotificationText: String? = null
    private set
  var tripEndedReason: String? = null
    private set
  var bootstrapTimeoutReason: String? = null
    private set
  val micSessionEvents = mutableListOf<MicSessionEvent>()

  internal var enterForegroundGate: (() -> Boolean)? = null
  internal var ttsInitFailed: Boolean = false
    private set

  private var ttsEngineReady: Boolean = false
  private var hasPendingFgsStart: Boolean = false
  private var pendingFgsStartedCallback: (() -> Unit)? = null
  private var voiceApplyEpoch: Int = 0

  fun startInForeground(
    entry: StartupEntry,
    recordAudioGranted: Boolean,
    hotwordEnabled: Boolean = true,
    onFgsStarted: () -> Unit = {},
  ) {
    capabilityChecker.startupSnapshot(recordAudioGranted, hotwordEnabled, entry)
    activeFgsType = if (entry == StartupEntry.B_2) {
      VoiceCapabilityChecker.FGS_LOCATION
    } else {
      capabilityChecker.fgsType
    }
    val epochAtStart = voiceApplyEpoch
    val worker = Thread {
      capabilityChecker.recheckSilently(recordAudioGranted, hotwordEnabled, entry)
      if (epochAtStart != voiceApplyEpoch) return@Thread
      activeFgsType = if (entry == StartupEntry.B_2) {
        VoiceCapabilityChecker.FGS_LOCATION
      } else {
        capabilityChecker.fgsType
      }
      logVoiceCapability("recheck")
    }
    worker.isDaemon = true
    worker.start()
    hasPendingFgsStart = true
    pendingFgsStartedCallback = onFgsStarted
  }

  fun onBootstrapTimedOut() {
    hasPendingFgsStart = false
    pendingFgsStartedCallback = null
    bootstrapTimeoutReason = "FGS_STARTED_TIMEOUT_${NativeConfig.FGS_BOOTSTRAP_TIMEOUT_MS}"
  }

  fun reportFgsStarted(onFgsStarted: () -> Unit = {}) {
    if (!hasPendingFgsStart && !isFgsRunning) return
    val saved = pendingFgsStartedCallback
    hasPendingFgsStart = false
    pendingFgsStartedCallback = null
    isFgsRunning = true
    if (saved != null && saved !== onFgsStarted) saved.invoke()
    onFgsStarted()
    dispatchFgsStarted(this)
  }

  internal fun enterForeground(): Boolean {
    enterForegroundGate?.let { return it() }
    val posted = runCatching {
      val manager = getSystemService(android.app.NotificationManager::class.java) ?: return false
      val channel = android.app.NotificationChannel(
        CHANNEL_ID,
        CHANNEL_NAME,
        android.app.NotificationManager.IMPORTANCE_LOW,
      )
      manager.createNotificationChannel(channel)
      val listening = activeFgsType == VoiceCapabilityChecker.FGS_LOCATION_MIC
      val body = if (listening) LISTENING else CHANNEL_NAME
      persistentNotificationText = body
      val notification = android.app.Notification.Builder(this, CHANNEL_ID)
        .setSmallIcon(applicationInfo.icon)
        .setContentTitle(CHANNEL_NAME)
        .setContentText(body)
        .build()
      var fgType = android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION
      if (listening) {
        fgType = fgType or android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
      }
      try {
        startForeground(NOTIFICATION_ID, notification, fgType)
      } catch (e: SecurityException) {
        // Android 14+：冇 RECORD_AUDIO 或 App 喺背景時唔可以要 microphone 類型；退返淨位置類型。
        if (fgType == android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION) throw e
        startForeground(
          NOTIFICATION_ID,
          notification,
          android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION,
        )
      }
    }
    return posted.isSuccess
  }

  /**
   * Dart bridge 行程中，語音能力由 Flutter 側確認；若原生 TTS init 失敗過就唔覆蓋。
   */
  fun syncBridgeTtsAvailable(): Boolean {
    if (ttsInitFailed) return false
    if (capabilityChecker.ttsStatus == CapabilityStatus.AVAILABLE) return true
    val current = capabilityChecker.currentSnapshot(timedOut = false)
    capabilityChecker.applyExternalSnapshot(
      current.copy(
        tts = CapabilityStatus.AVAILABLE,
        mode = if (current.mode == TripVoiceMode.MANUAL_ONLY) TripVoiceMode.ANNOUNCE_MANUAL else current.mode,
        ttsUsable = true,
      ),
    )
    runCatching { android.util.Log.i("TtsService", "bridge tts capability synced") }
    return true
  }

  fun onTtsInitFailed(reason: String) {
    ttsEngineReady = false
    ttsInitFailed = true
    runCatching {
      android.util.Log.i("TtsService", "tts init failed reason=$reason")
    }
    val current = capabilityChecker.currentSnapshot(timedOut = false)
    capabilityChecker.applyExternalSnapshot(
      current.copy(
        tts = CapabilityStatus.UNKNOWN,
        mode = TripVoiceMode.MANUAL_ONLY,
        voiceInputEnabled = false,
        hotwordActive = false,
        fgsType = VoiceCapabilityChecker.FGS_LOCATION,
        ttsUsable = false,
      ),
    )
  }

  fun reportMicReady(succeeded: Boolean, reasonOnSuccess: String = NOTIFICATION_TAP) {
    if (succeeded && capabilityChecker.tripVoiceMode == TripVoiceMode.FULL_VOICE) {
      isMicActive = true
      isAudioRecordRunning = true
      activeFgsType = VoiceCapabilityChecker.FGS_LOCATION_MIC
      persistentNotificationText = LISTENING
      micSessionEvents += MicSessionEvent(isActive = true, reason = reasonOnSuccess)
      return
    }
    if (!succeeded) {
      capabilityChecker.onMicReadyFailed()
      isMicActive = false
      isAudioRecordRunning = false
      activeFgsType = VoiceCapabilityChecker.FGS_LOCATION
      micSessionEvents += MicSessionEvent(isActive = false, reason = MIC_FAILED)
    }
  }

  fun onAudioFocusChanged(focusLostToMapsOrCall: Boolean) {
    if (!isMicActive) return
    if (focusLostToMapsOrCall) {
      isAudioRecordPausedByFocus = true
      isAudioRecordRunning = false
      return
    }
    isAudioRecordPausedByFocus = false
    isAudioRecordRunning = true
  }

  fun onRuntimePermissionRevoked(revokedPermission: String) {
    if (revokedPermission == RECORD_AUDIO) {
      capabilityChecker.onRecordAudioRevoked()
      isMicActive = false
      isAudioRecordRunning = false
      activeFgsType = VoiceCapabilityChecker.FGS_LOCATION
      return
    }
    isFgsRunning = false
    isMicActive = false
    isAudioRecordRunning = false
    tripEndedReason = PERMISSION_REVOKED
  }

  private fun logVoiceCapability(reason: String) {
    val snapshot = capabilityChecker.currentSnapshot(timedOut = false)
    runCatching {
      android.util.Log.i(
        "VoiceCapability",
        "mode=${snapshot.mode} stt=${snapshot.stt} tts=${snapshot.tts} ttsUsable=${snapshot.ttsUsable} reason=$reason",
      )
    }
  }

  companion object {
    const val NOTIFICATION_TAP = "NOTIFICATION_TAP"
    const val MIC_FAILED = "MIC_FAILED"
    const val LISTENING = "正在聽"
    const val RECORD_AUDIO = "RECORD_AUDIO"
    const val PERMISSION_REVOKED = "PERMISSION_REVOKED"
    const val BUBBLE_TAP = "BUBBLE_TAP"
    const val EXTRA_MODE = "mode"
    const val MODE_DART_BRIDGE = "dart_bridge"
    const val EXTRA_ENTRY = "entry"
    const val EXTRA_HOTWORD = "hotwordEnabled"
    const val EXTRA_SHARE_TITLE = "shareTitle"
    const val EXTRA_SHARE_LAT = "shareLat"
    const val EXTRA_SHARE_LNG = "shareLng"
    const val EXTRA_SHARE_HAS_URL = "shareHasUrl"
    const val CHANNEL_ID = "hkparking_copilot_fgs"
    const val CHANNEL_NAME = "泊車副駕"
    const val NOTIFICATION_ID = 1

    private val fgsStartedListeners = mutableListOf<(FloatingBubbleService) -> Unit>()
    private val bootstrapTimeoutListeners = mutableListOf<() -> Unit>()

    fun addFgsStartedListener(listener: (FloatingBubbleService) -> Unit) {
      synchronized(fgsStartedListeners) { fgsStartedListeners += listener }
    }

    fun removeFgsStartedListener(listener: (FloatingBubbleService) -> Unit) {
      synchronized(fgsStartedListeners) { fgsStartedListeners -= listener }
    }

    internal fun addBootstrapTimeoutListener(listener: () -> Unit) {
      synchronized(bootstrapTimeoutListeners) { bootstrapTimeoutListeners += listener }
    }

    internal fun removeBootstrapTimeoutListener(listener: () -> Unit) {
      synchronized(bootstrapTimeoutListeners) { bootstrapTimeoutListeners -= listener }
    }

    internal fun fireBootstrapTimeout(): Int {
      val snapshot = synchronized(bootstrapTimeoutListeners) { bootstrapTimeoutListeners.toList() }
      snapshot.forEach { it() }
      return snapshot.size
    }

    fun dispatchFgsStarted(service: FloatingBubbleService) {
      val snapshot = synchronized(fgsStartedListeners) { fgsStartedListeners.toList() }
      snapshot.forEach { it(service) }
    }
  }
}
