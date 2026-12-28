package com.hkparking.copilot.di

import com.hkparking.copilot.BuildConfig
import com.hkparking.copilot.FloatingBubbleService
import com.hkparking.copilot.bridge.TripPlatformEvents
import com.hkparking.copilot.sim.FixtureApiTransport
import com.hkparking.copilot.sim.FixtureNetworkStatus
import com.hkparking.copilot.sim.SimEventReceiver
import com.hkparking.copilot.sim.SimLocationSource
import com.hkparking.copilot.sim.SimNavigationLauncher
import com.hkparking.copilot.sim.SimVoiceInput

object Bindings {
  val voiceInput: SimVoiceInput = SimVoiceInput()
  val locationSource: SimLocationSource = SimLocationSource()
  // Bridge location: default false = PlatformLocationSource (emulator/device GPS).
  // HKP_USE_SIM_LOCATION=true shares SimLocationSource. JVM unit tests force true.
  @Volatile var useSimLocation: Boolean = if (jvmHost()) true else BuildConfig.HKP_USE_SIM_LOCATION
    private set
  private val platformBridgeLocation: PlatformLocationSource by lazy { PlatformLocationSource() }
  internal var bridgeLocationOverride: LocationSource? = null
  val bridgeLocationSource: LocationSource
    get() = bridgeLocationOverride ?: if (useSimLocation) locationSource else platformBridgeLocation
  private var bridgeLocationAttached = false

  val apiTransport: FixtureApiTransport = FixtureApiTransport()
  @Volatile var useRealApi: Boolean = BuildConfig.HKP_USE_REAL_API
    private set
  val networkStatus: FixtureNetworkStatus = FixtureNetworkStatus()

  val navigation: SimNavigationLauncher = SimNavigationLauncher()
  @Volatile var useRealNavigation: Boolean = BuildConfig.HKP_USE_REAL_NAVIGATION
    private set
  private var activeContext: android.content.Context? = null
  val realNavigation: IntentNavigationPort by lazy {
    IntentNavigationPort { activeContext }
  }
  internal fun selectNavigation(useReal: Boolean): NavigationPort = if (useReal) realNavigation else navigation
  val activeNavigation: NavigationPort get() = selectNavigation(useRealNavigation)

  /** Test-only helper: simulate BuildConfig real switches; clearPorts resets to false. */
  internal fun simulateBuildConfigRealSwitchesForTest(api: Boolean, navigation: Boolean) {
    useRealApi = api
    useRealNavigation = navigation
  }

  var activeReceiver: SimEventReceiver? = null
  internal var receiverRegistered = false
  @Volatile var allowFixturePost: Boolean = true

  fun transportUseRealApi(): Boolean = useRealApi

  fun onBridgeStarted(service: FloatingBubbleService) {
    val jvmUnitTest = runCatching { service.baseContext }.getOrNull() == null
    useSimLocation = if (jvmUnitTest) true else BuildConfig.HKP_USE_SIM_LOCATION
    activeContext = runCatching { service.applicationContext }.getOrNull()
    if (!bridgeLocationAttached) {
      val source = bridgeLocationSource
      if (source is AttachableLocationSource) source.attach(service)
      bridgeLocationAttached = true
    }
    ensureBridgeSimReceiver(service)
    apiTransport.setFixtureLoader { name ->
      runCatching {
        service.assets.open("mock/$name").bufferedReader().use { it.readText() }
      }.getOrNull()
    }
    voiceInput.setSimControlListener { event, _, _ ->
      when (event) {
        "ENGINE_SHUTDOWN" -> TripPlatformEvents.emit(
          "onEngineSignal",
          mapOf("signal" to "POWER", "disconnected" to true),
        )
        "NETWORK_FAIL" -> {
          networkStatus.online = false
          TripPlatformEvents.emit("onNetworkChanged", mapOf("online" to false))
        }
        "NETWORK_OK" -> {
          networkStatus.online = true
          TripPlatformEvents.emit("onNetworkChanged", mapOf("online" to true))
        }
      }
    }
  }

  fun onBridgeStopped() {
    voiceInput.setSimControlListener(null)
    bridgeLocationSource.stop()
    bridgeLocationAttached = false
    activeContext = null
  }

  fun clearPorts() {
    useRealApi = false
    useRealNavigation = false
    useSimLocation = true
    bridgeLocationAttached = false
    bridgeLocationOverride = null
    activeContext = null
    locationSource.setLocationListener(null)
    locationSource.setMotionListener(null)
    locationSource.setFixListener(null)
    locationSource.setTickListener(null)
    voiceInput.setUtteranceListener(null)
    navigation.reset()
  }

  fun fixturePostOrNull(path: String, body: String): Map<String, Any?>? {
    if (!allowFixturePost) return null
    val result = apiTransport.postSync(path, body)
    return mapOf(
      "statusCode" to result.statusCode,
      "body" to result.bodyJson,
      "timedOut" to result.timedOut,
      "networkError" to result.networkError,
      "retryAfterS" to result.retryAfterSeconds,
    )
  }

  private fun jvmHost(): Boolean = runCatching { android.os.Looper.getMainLooper() }.getOrNull() == null

  private fun ensureBridgeSimReceiver(service: FloatingBubbleService) {
    if (activeReceiver == null) {
      activeReceiver = SimEventReceiver()
    }
    if (receiverRegistered) return
    val appContext = runCatching { service.applicationContext }.getOrNull() ?: service
    val receiver = activeReceiver ?: return
    val result = runCatching { SimEventReceiver.register(appContext, receiver) }
    if (result.isSuccess) {
      receiverRegistered = true
    } else {
      runCatching {
        android.util.Log.w(
          "SimEventReceiver",
          "register failed reason=${result.exceptionOrNull()?.javaClass?.simpleName}",
        )
      }
    }
  }
}
