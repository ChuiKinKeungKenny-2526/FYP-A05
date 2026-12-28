package com.hkparking.copilot.di

import com.hkparking.copilot.FloatingBubbleService
import com.hkparking.copilot.voice.AndroidSpeechEngine
import com.hkparking.copilot.voice.SpeechVoiceInput

class ConnectivityNetworkStatus : NetworkStatusProvider {
  var context: android.content.Context? = null

  override fun isOnline(): Boolean = safeIsOnline {
    val ctx = context ?: return@safeIsOnline false
    val manager = ctx.getSystemService(android.net.ConnectivityManager::class.java)
      ?: return@safeIsOnline false
    val network = manager.activeNetwork ?: return@safeIsOnline false
    val capabilities = manager.getNetworkCapabilities(network) ?: return@safeIsOnline false
    capabilities.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_INTERNET)
  }
}

object Bindings {
  val voiceInput: VoiceInput = SpeechVoiceInput(
    AndroidSpeechEngine { appContext },
  )
  val locationSource: PlatformLocationSource = PlatformLocationSource()
  val bridgeLocationSource: LocationSource = locationSource
  private var bridgeLocationAttached = false
  val networkStatus: ConnectivityNetworkStatus = ConnectivityNetworkStatus()
  private var appContext: android.content.Context? = null
  val navigation: NavigationPort = IntentNavigationPort { appContext }
  val activeNavigation: NavigationPort get() = navigation
  val useRealNavigation: Boolean = true

  @Volatile var allowFixturePost: Boolean = false

  fun transportUseRealApi(): Boolean = true

  fun onBridgeStarted(service: FloatingBubbleService) {
    val context = service.applicationContext
    if (appContext == null) appContext = context
    networkStatus.context = context
    if (bridgeLocationAttached) return
    bridgeLocationAttached = true
    locationSource.attach(service)
  }

  fun onBridgeStopped() {
    bridgeLocationSource.stop()
    bridgeLocationAttached = false
    networkStatus.context = null
    appContext = null
  }

  fun fixturePostOrNull(path: String, body: String): Map<String, Any?>? = null
}
