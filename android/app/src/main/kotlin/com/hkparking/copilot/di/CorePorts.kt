package com.hkparking.copilot.di

import com.hkparking.copilot.NativeConfig
import com.hkparking.copilot.SamplingTier

fun interface NetworkStatusProvider {
  fun isOnline(): Boolean
}

fun safeIsOnline(query: () -> Boolean): Boolean {
  return runCatching { query() }.getOrElse { false }
}

interface VoiceInput {
  fun setUtteranceListener(listener: ((String, Double?) -> Unit)?)
  fun startListening(hotword: Boolean = false)
  fun stopListening()

  /** 錯誤碼（NO_PERMISSION、NO_RECOGNIZER、LANGUAGE_UNAVAILABLE、NO_MATCH…）；預設唔支援。 */
  fun setErrorListener(listener: ((String) -> Unit)?) {}

  /** 監聽 STT 開／關咪狀態（供喚醒詞引擎自動暫停／恢復，避免搶咪）。 */
  fun setListeningStateListener(listener: ((Boolean) -> Unit)?) {}
}

interface LocationSource {
  fun setLocationListener(listener: ((distanceMeters: Int, speedKmh: Double, fixAgeSeconds: Int) -> Unit)?)
  fun setMotionListener(
    listener: ((distanceMeters: Int, speedKmh: Double, fixAgeSeconds: Int, lowSpeedHoldS: Int, exitHoldS: Int) -> Unit)?,
  ) {}
  fun setFixListener(listener: ((LocFix) -> Unit)?) {}
  fun setTickListener(listener: ((nowMs: Long) -> Unit)?) {}
  fun applySamplingTier(tier: SamplingTier) {}
  fun start()
  fun stop()
}

interface AttachableLocationSource : LocationSource {
  fun attach(context: android.content.Context)
}

data class LocFix(
  val lat: Double,
  val lng: Double,
  val accuracyM: Double,
  val speedKmh: Double,
  val timestampMs: Long,
  val distanceMeters: Int = 0,
  val fixAgeSeconds: Int = 0,
)

class PlatformLocationSource : AttachableLocationSource {
  private var appContext: android.content.Context? = null
  private var locationManager: android.location.LocationManager? = null
  private var distanceListener: ((Int, Double, Int) -> Unit)? = null
  private var motionListener: ((Int, Double, Int, Int, Int) -> Unit)? = null
  private var fixListener: ((LocFix) -> Unit)? = null
  private var tickListener: ((Long) -> Unit)? = null
  private var started = false
  private var currentTier: SamplingTier = SamplingTier.FAR
  private val handler = android.os.Handler(android.os.Looper.getMainLooper())
  private val tickRunnable = object : Runnable {
    override fun run() {
      if (!started) return
      val now = android.os.SystemClock.elapsedRealtime()
      tickListener?.invoke(now)
      handler.postDelayed(this, NativeConfig.DISTANCE_TICK_MS)
    }
  }
  private val locationListener = android.location.LocationListener { location ->
    val speedKmh = if (location.hasSpeed()) location.speed * 3.6 else Double.NaN
    val timestampMs = location.elapsedRealtimeNanos / 1_000_000L
    val fix = LocFix(
      lat = location.latitude,
      lng = location.longitude,
      accuracyM = location.accuracy.toDouble(),
      speedKmh = speedKmh,
      timestampMs = timestampMs,
    )
    fixListener?.invoke(fix)
  }

  override fun attach(context: android.content.Context) {
    appContext = context.applicationContext
    locationManager = runCatching {
      context.applicationContext.getSystemService(android.content.Context.LOCATION_SERVICE) as? android.location.LocationManager
    }.getOrNull()
  }

  fun detach() {
    stopInternal()
    appContext = null
    locationManager = null
    distanceListener = null
    motionListener = null
    fixListener = null
    tickListener = null
  }

  override fun setLocationListener(listener: ((Int, Double, Int) -> Unit)?) {
    distanceListener = listener
  }

  override fun setMotionListener(
    listener: ((distanceMeters: Int, speedKmh: Double, fixAgeSeconds: Int, lowSpeedHoldS: Int, exitHoldS: Int) -> Unit)?,
  ) {
    motionListener = listener
  }

  override fun setFixListener(listener: ((LocFix) -> Unit)?) {
    fixListener = listener
  }

  override fun setTickListener(listener: ((nowMs: Long) -> Unit)?) {
    tickListener = listener
  }

  override fun applySamplingTier(tier: SamplingTier) {
    if (currentTier == tier && started) return
    val changed = currentTier != tier
    currentTier = tier
    if (started && changed) {
      reregister()
    }
  }

  override fun start() {
    if (started) return
    started = true
    reregister()
    handler.removeCallbacksAndMessages(null)
    handler.post(tickRunnable)
  }

  override fun stop() {
    stopInternal()
  }

  private fun stopInternal() {
    started = false
    handler.removeCallbacksAndMessages(null)
    runCatching { locationManager?.removeUpdates(locationListener) }
  }

  private fun reregister() {
    val lm = locationManager ?: return
    runCatching { lm.removeUpdates(locationListener) }
    val provider = when {
      runCatching { lm.allProviders.contains(android.location.LocationManager.FUSED_PROVIDER) }.getOrDefault(false) ->
        android.location.LocationManager.FUSED_PROVIDER
      else -> android.location.LocationManager.GPS_PROVIDER
    }
    val quality = when (currentTier.priority) {
      NativeConfig.LOC_PRIORITY_APPROACH ->
        android.location.LocationRequest.QUALITY_HIGH_ACCURACY
      else -> android.location.LocationRequest.QUALITY_BALANCED_POWER_ACCURACY
    }
    val request = android.location.LocationRequest.Builder(currentTier.intervalMs)
      .setQuality(quality)
      .setMinUpdateIntervalMillis(currentTier.intervalMs)
      .build()
    val ctx = appContext ?: return
    runCatching {
      lm.requestLocationUpdates(provider, request, ctx.mainExecutor, locationListener)
    }.onFailure { err ->
      runCatching {
        android.util.Log.w(
          "PlatformLocationSource",
          "requestLocationUpdates failed reason=${err.javaClass.simpleName}",
        )
      }
    }
  }
}

interface NavigationPort {
  fun launchGateNavigation(carparkName: String, lat: Double? = null, lng: Double? = null): Boolean
}

class IntentNavigationPort(
  private val contextProvider: () -> android.content.Context?,
) : NavigationPort {
  override fun launchGateNavigation(carparkName: String, lat: Double?, lng: Double?): Boolean {
    val ctx = contextProvider() ?: return false
    val query = if (lat != null && lng != null) "$lat,$lng" else carparkName
    val q = java.net.URLEncoder.encode(query, Charsets.UTF_8.name()).replace("+", "%20")
    val uri = android.net.Uri.parse("google.navigation:q=$q&mode=d")
    val intent = android.content.Intent(android.content.Intent.ACTION_VIEW, uri).apply {
      setPackage("com.google.android.apps.maps")
      addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
    }
    return runCatching {
      ctx.startActivity(intent)
      android.util.Log.i("NavigationPort", "launchGateNavigation ok name=$carparkName lat=$lat lng=$lng")
      true
    }.getOrElse { err ->
      runCatching {
        android.util.Log.w(
          "NavigationPort",
          "launchGateNavigation failed name=$carparkName reason=${err.javaClass.simpleName}",
        )
      }
      false
    }
  }
}
