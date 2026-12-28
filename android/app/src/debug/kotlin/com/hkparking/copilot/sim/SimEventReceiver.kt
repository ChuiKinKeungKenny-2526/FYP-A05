package com.hkparking.copilot.sim

import androidx.core.content.ContextCompat
import com.hkparking.copilot.bridge.DartBridgeRuntime
import com.hkparking.copilot.bridge.TripPlatformEvents
import com.hkparking.copilot.di.Bindings

class SimEventReceiver(
  private val logger: (String) -> Unit = {},
  private val onEventHandled: () -> Unit = {},
) : android.content.BroadcastReceiver() {
  fun dispatchEvent(
    event: String?,
    intValue: Int? = null,
    stringValue: String? = null,
    context: android.content.Context? = null,
  ): Boolean {
    runCatching {
      android.util.Log.i(
        "SimEventReceiver",
        "SimEvent received: event=$event, intValue=$intValue, stringValue=$stringValue",
      )
    }
    val handled = when (event) {
      PAUSE -> {
        Bindings.locationSource.pause()
        true
      }
      RESUME -> {
        Bindings.locationSource.resume()
        true
      }
      ENGINE_SHUTDOWN -> engineShutdown(event, intValue, stringValue)
      NETWORK_FAIL -> {
        Bindings.apiTransport.setNetworkFail(true)
        Bindings.networkStatus.online = false
        emit(event, intValue, stringValue)
      }
      NETWORK_OK -> {
        Bindings.apiTransport.setNetworkFail(false)
        Bindings.apiTransport.forceRateLimit(0)
        Bindings.networkStatus.online = true
        emit(event, intValue, stringValue)
      }
      INJECT_UTTERANCE -> injectUtterance(event, stringValue)
      FIX -> emitFix(stringValue)
      FORCE_STALE -> armRecommend(FixtureApiTransport.STALE_FIXTURE)
      FORCE_DEGRADED -> armRecommend(FixtureApiTransport.DEGRADED_FIXTURE)
      FORCE_RATE_LIMIT -> forceRateLimit(event, intValue, stringValue)
      FORCE_LOCK_FULL -> {
        Bindings.apiTransport.armLockFull()
        true
      }
      FORCE_LOW_WATERMARK -> armRecommend(FixtureApiTransport.LOW_WATERMARK_FIXTURE)
      FORCE_CROWD_FLAG -> armRecommend(FixtureApiTransport.CROWD_FLAG_FIXTURE)
      FORCE_SCARCITY -> forceScarcity(event, intValue, stringValue)
      FORCE_TWO_INDOOR -> armRecommend(FixtureApiTransport.TWO_INDOOR_FIXTURE)
      else -> ignore(event)
    }
    if (handled) onEventHandled()
    return handled
  }

  override fun onReceive(context: android.content.Context?, intent: android.content.Intent?) {
    if (intent?.action != ACTION_SIM_EVENT) return
    val event = intent.getStringExtra(EXTRA_EVENT)
    val raw = intent.extras?.get(EXTRA_VALUE)
    dispatchEvent(event, raw as? Int, raw as? String, context)
  }

  private fun forceRateLimit(event: String, intValue: Int?, stringValue: String?): Boolean {
    val count = intValue ?: stringValue?.trim()?.toIntOrNull() ?: 1
    if (count <= 0) return ignore(event)
    Bindings.apiTransport.forceRateLimit(count)
    return true
  }

  private fun injectUtterance(event: String, stringValue: String?): Boolean {
    val utterance = stringValue?.trim()
    if (utterance.isNullOrEmpty()) return ignore(event)
    Bindings.voiceInput.injectUtterance(utterance)
    return true
  }

  private fun engineShutdown(event: String, intValue: Int?, stringValue: String?): Boolean {
    if (intValue == null && stringValue.isNullOrBlank()) return emit(event, null, null)
    val flag = intValue ?: stringValue?.trim()?.toIntOrNull()
    if (flag != 0 && flag != 1) return ignore(event)
    return emit(event, flag, null)
  }

  private fun forceScarcity(event: String, intValue: Int?, stringValue: String?): Boolean {
    if (!stringValue.isNullOrEmpty()) return ignore(event)
    if (intValue != null && intValue != 0 && intValue != 1) return ignore(event)
    val expandFixture = if (intValue == 0) {
      FixtureApiTransport.SCARCITY_EMPTY_FIXTURE
    } else {
      FixtureApiTransport.SCARCITY_EXPANDED_FIXTURE
    }
    Bindings.apiTransport.armScarcity(expandFixture)
    return true
  }

  private fun emitFix(stringValue: String?): Boolean {
    val parsed = parseFix(stringValue) ?: return ignore(FIX)
    if (DartBridgeRuntime.active == null) return ignore(FIX)
    val timestampMs = runCatching { android.os.SystemClock.elapsedRealtime() }.getOrElse { 0L }
    TripPlatformEvents.emit(
      "onFix",
      mapOf(
        "lat" to parsed.lat,
        "lng" to parsed.lng,
        "accuracyM" to (parsed.accuracyM ?: 10.0),
        "speedKmh" to parsed.speedKmh,
        "timestampMs" to timestampMs,
      ),
    )
    return true
  }

  private data class FixParts(val lat: Double, val lng: Double, val speedKmh: Double?, val accuracyM: Double?)

  private fun parseFix(raw: String?): FixParts? {
    val parts = raw?.split(',')?.map { it.trim() } ?: return null
    if (parts.size !in 2..4) return null
    val lat = parts[0].toDoubleOrNull() ?: return null
    val lng = parts[1].toDoubleOrNull() ?: return null
    val speed = if (parts.size >= 3) parts[2].toDoubleOrNull() ?: return null else null
    val accuracy = if (parts.size >= 4) parts[3].toDoubleOrNull() ?: return null else null
    return FixParts(lat, lng, speed, accuracy)
  }

  private fun armRecommend(name: String): Boolean {
    Bindings.apiTransport.armRecommendFixture(name)
    return true
  }

  private fun emit(event: String, intValue: Int?, stringValue: String?): Boolean {
    Bindings.voiceInput.emitSimControl(event, intValue, stringValue)
    return true
  }

  private fun ignore(event: String?): Boolean {
    logger("Ignored unknown or invalid sim event: $event")
    return false
  }

  companion object {
    const val ACTION_SIM_EVENT = "com.hkparking.copilot.SIM_EVENT"
    const val EXTRA_EVENT = "event"
    const val EXTRA_VALUE = "value"
    private const val PAUSE = "PAUSE"
    private const val RESUME = "RESUME"
    private const val ENGINE_SHUTDOWN = "ENGINE_SHUTDOWN"
    private const val NETWORK_FAIL = "NETWORK_FAIL"
    private const val NETWORK_OK = "NETWORK_OK"
    private const val INJECT_UTTERANCE = "INJECT_UTTERANCE"
    private const val FIX = "FIX"
    private const val FORCE_STALE = "FORCE_STALE"
    private const val FORCE_DEGRADED = "FORCE_DEGRADED"
    private const val FORCE_RATE_LIMIT = "FORCE_RATE_LIMIT"
    private const val FORCE_LOCK_FULL = "FORCE_LOCK_FULL"
    private const val FORCE_LOW_WATERMARK = "FORCE_LOW_WATERMARK"
    private const val FORCE_CROWD_FLAG = "FORCE_CROWD_FLAG"
    private const val FORCE_SCARCITY = "FORCE_SCARCITY"
    private const val FORCE_TWO_INDOOR = "FORCE_TWO_INDOOR"

    internal fun interface ReceiverRegistrar {
      fun register(
        context: android.content.Context,
        receiver: android.content.BroadcastReceiver,
        action: String,
        flags: Int,
      )
    }

    internal var registrar: ReceiverRegistrar = ReceiverRegistrar { context, receiver, action, flags ->
      val filter = android.content.IntentFilter(action)
      ContextCompat.registerReceiver(context, receiver, filter, flags)
    }

    fun register(context: android.content.Context, receiver: SimEventReceiver) {
      registrar.register(context, receiver, ACTION_SIM_EVENT, ContextCompat.RECEIVER_EXPORTED)
    }

    internal fun swapRegistrarForTest(block: () -> Unit): () -> Unit {
      val previous = registrar
      registrar = ReceiverRegistrar { _, _, _, _ -> block() }
      return { registrar = previous }
    }
  }
}
