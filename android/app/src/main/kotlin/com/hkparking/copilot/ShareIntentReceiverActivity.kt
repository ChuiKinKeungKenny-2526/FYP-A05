package com.hkparking.copilot

import com.hkparking.copilot.share.ParsedShare
import com.hkparking.copilot.share.ShareTextParser
import com.hkparking.copilot.voice.ZhHkTemplates

class ShareIntentReceiverActivity : android.app.Activity() {
  override fun onCreate(savedInstanceState: android.os.Bundle?) {
    super.onCreate(savedInstanceState)
    val action = intent?.action
    val type = intent?.type
    val text = intent?.getStringExtra(android.content.Intent.EXTRA_TEXT)
    val subject = intent?.getStringExtra(android.content.Intent.EXTRA_SUBJECT)
    if (action != android.content.Intent.ACTION_SEND || type == null || !type.startsWith("text/plain")) {
      failureReason = SHARE_EMPTY
      isFinished = true
      finish()
      return
    }
    val parsed = ShareTextParser.parse(text, subject)
    lastParsed = parsed
    if (parsed.isEmpty) {
      failureReason = SHARE_EMPTY
      isFinished = true
      finish()
      return
    }
    val permissions = readPermissions()
    if (!acceptBridgeShare(parsed, permissions)) {
      if (permissions.postNotificationsGranted && lastBridgeMissing.isNotEmpty()) {
        postRepairNotification(ZhHkTemplates.permissionRepair(lastBridgeMissing.joinToString("、")))
      }
      finish()
      return
    }
    startActivity(
      android.content.Intent(this, MainActivity::class.java)
        .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK),
    )
    isFinished = true
    finish()
  }

  var isFinished: Boolean = false
    private set
  var failureReason: String? = null
    private set
  var lastPermissionGate: PermissionGateResult? = null
    private set
  var lastParsed: ParsedShare? = null
    private set
  var lastBridgeMissing: List<String> = emptyList()
    private set

  fun acceptBridgeShare(parsed: ParsedShare, permissions: PermissionCheckInput): Boolean {
    val missing = mutableListOf<String>()
    if (!permissions.fineLocationGranted || permissions.coarseLocationOnly) {
      missing += StartupPermissionChecker.FINE_LOCATION
    }
    if (!permissions.postNotificationsGranted) missing += StartupPermissionChecker.NOTIFICATIONS
    lastBridgeMissing = missing
    lastPermissionGate = PermissionGateResult(
      allowedToStartFgs = missing.isEmpty(),
      missingItems = missing,
      activityFinished = missing.isNotEmpty(),
    )
    if (missing.isNotEmpty()) {
      failureReason = MISSING_PERMISSION
      isFinished = true
      com.hkparking.copilot.bridge.TripPlatformEvents.emit(
        MISSING_PERMISSION,
        mapOf("missingItems" to missing),
      )
      return false
    }
    com.hkparking.copilot.bridge.TripPlatformEvents.emit(
      "onShareIntake",
      mapOf("title" to parsed.title, "lat" to parsed.lat, "lng" to parsed.lng, "hasUrl" to parsed.hasUrl),
    )
    return true
  }

  private fun readPermissions(): PermissionCheckInput {
    val fine = granted(android.Manifest.permission.ACCESS_FINE_LOCATION)
    val coarse = granted(android.Manifest.permission.ACCESS_COARSE_LOCATION)
    return PermissionCheckInput(
      mode = OperatingMode.MODE_B,
      fineLocationGranted = fine,
      coarseLocationOnly = !fine && coarse,
      postNotificationsGranted = granted(android.Manifest.permission.POST_NOTIFICATIONS),
      systemAlertWindowGranted = android.provider.Settings.canDrawOverlays(this),
      notificationListenerGranted = notificationListenerEnabled(),
      recordAudioGranted = granted(android.Manifest.permission.RECORD_AUDIO),
    )
  }

  private fun granted(permission: String): Boolean {
    return checkSelfPermission(permission) == android.content.pm.PackageManager.PERMISSION_GRANTED
  }

  private fun notificationListenerEnabled(): Boolean {
    val flat = android.provider.Settings.Secure.getString(
      contentResolver,
      ENABLED_NOTIFICATION_LISTENERS,
    ) ?: return false
    return flat.contains(packageName)
  }

  private fun postRepairNotification(text: String) {
    val manager = getSystemService(android.app.NotificationManager::class.java) ?: return
    val channel = android.app.NotificationChannel(
      FloatingBubbleService.CHANNEL_ID,
      FloatingBubbleService.CHANNEL_NAME,
      android.app.NotificationManager.IMPORTANCE_DEFAULT,
    )
    manager.createNotificationChannel(channel)
    val notification = android.app.Notification.Builder(this, FloatingBubbleService.CHANNEL_ID)
      .setSmallIcon(applicationInfo.icon)
      .setContentTitle(FloatingBubbleService.CHANNEL_NAME)
      .setContentText(text)
      .build()
    manager.notify(REPAIR_NOTIFICATION_ID, notification)
  }

  companion object {
    const val MISSING_PERMISSION = "MISSING_PERMISSION"
    const val SHARE_EMPTY = "SHARE_EMPTY"
    const val REPAIR_NOTIFICATION_ID = 2
    const val ENABLED_NOTIFICATION_LISTENERS = "enabled_notification_listeners"
  }
}
