package com.hkparking.copilot

import com.hkparking.copilot.voice.LocaleProbe
import com.hkparking.copilot.voice.SpeechCapabilityProbe
import com.hkparking.copilot.voice.TripVoiceMode
import com.hkparking.copilot.voice.VoiceCapabilityChecker
import com.hkparking.copilot.voice.ZhHkTemplates
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FgsHandshakeTest {
  @Test
  fun preFgsNotRunningByDefault() {
    val service = service()
    assertFalse(service.isFgsRunning)
  }

  @Test
  fun permissionCheckBlocksCoarseLocationAndMissingPermissionsWithoutDialog() {
    val coarse = StartupPermissionChecker.checkBeforeStart(
      StartupEntry.A_1,
      PermissionCheckInput(coarseLocationOnly = true),
    )
    assertFalse(coarse.allowedToStartFgs)
    assertEquals(listOf(StartupPermissionChecker.FINE_LOCATION), coarse.missingItems)

    val external = StartupPermissionChecker.checkBeforeStart(
      StartupEntry.B_2,
      PermissionCheckInput(systemAlertWindowGranted = false),
    )
    assertTrue(external.activityFinished)
    assertEquals(ZhHkTemplates.permissionRepair(StartupPermissionChecker.OVERLAY), external.repairNotificationText)
    val externalService = service()
    val externalActivity = FgsBootstrapActivity(externalService)
    assertFalse(externalActivity.launchFromEntry(StartupEntry.A_1, PermissionCheckInput(fineLocationGranted = false)))
    assertFalse(externalService.isFgsRunning)
    assertTrue(externalActivity.isFinished)
    assertEquals(FgsBootstrapActivity.MISSING_PERMISSION, externalActivity.failureReason)

    val noNotify = StartupPermissionChecker.checkBeforeStart(
      StartupEntry.A_1,
      PermissionCheckInput(postNotificationsGranted = false, fineLocationGranted = false),
    )
    assertTrue(noNotify.activityFinished)
    assertNull(noNotify.repairNotificationText)

    val internal = StartupPermissionChecker.checkBeforeStart(
      StartupEntry.A_2,
      PermissionCheckInput(fineLocationGranted = false),
    )
    assertTrue(internal.redirectToPermissionBanner)
    assertFalse(internal.activityFinished)
    assertNull(internal.repairNotificationText)
    val internalService = service()
    assertFalse(
      FgsBootstrapActivity(internalService).launchFromEntry(
        StartupEntry.ON_SITE,
        PermissionCheckInput(systemAlertWindowGranted = false),
      ),
    )
    assertFalse(internalService.isFgsRunning)

    val degraded = service()
    degraded.capabilityChecker.check(recordAudioGranted = false)
    val started = FgsBootstrapActivity(degraded).launchFromEntry(
      StartupEntry.A_2,
      PermissionCheckInput(recordAudioGranted = false),
    )
    assertTrue(started)
    degraded.reportFgsStarted()
    assertTrue(degraded.isFgsRunning)
    assertEquals(TripVoiceMode.ANNOUNCE_MANUAL, degraded.capabilityChecker.tripVoiceMode)
    assertEquals(VoiceCapabilityChecker.FGS_LOCATION, degraded.activeFgsType)
  }

  @Test
  fun fgsStartedHandshakeAndTimeout() {
    val service = service()
    val activity = FgsBootstrapActivity(service)
    assertTrue(
      activity.launchFromEntry(
        StartupEntry.A_1,
        PermissionCheckInput(),
      ),
    )
    assertFalse(activity.isFinished)
    assertFalse(activity.fgsStartedReceived)
    service.reportFgsStarted()
    assertTrue(activity.fgsStartedReceived)
    assertTrue(activity.isFinished)
    assertTrue(service.isFgsRunning)

    val slow = service()
    val slowActivity = FgsBootstrapActivity(slow)
    assertTrue(
      slowActivity.launchFromEntry(
        StartupEntry.B_1,
        PermissionCheckInput(),
      ),
    )
    slow.reportFgsStarted()
    assertTrue(slow.isFgsRunning)
    assertTrue(slowActivity.fgsStartedReceived)
    assertFalse(slow.capabilityChecker.downloadPromptRequested)
  }

  @Test
  fun reportFgsStartedIgnoredWithoutPendingStart() {
    val service = service()
    service.reportFgsStarted()
    assertFalse(service.isFgsRunning)
  }

  @Test
  fun fakeClockTimesOutAtBootstrapLimitAndDropsLateCallback() {
    val now = longArrayOf(0L)
    val service = service()
    val activity = FgsBootstrapActivity(service) { now[0] }
    assertTrue(activity.launchFromEntry(StartupEntry.A_3, PermissionCheckInput()))
    now[0] = NativeConfig.FGS_BOOTSTRAP_TIMEOUT_MS - 1
    activity.onHandshakeTick()
    assertFalse(activity.isFinished)
    assertFalse(activity.bootstrapTimedOut)
    assertFalse(activity.fgsStartedReceived)
    assertFalse(service.isFgsRunning)
    now[0] = NativeConfig.FGS_BOOTSTRAP_TIMEOUT_MS
    activity.onHandshakeTick()
    assertTrue(activity.bootstrapTimedOut)
    assertEquals(FgsBootstrapActivity.FGS_BOOTSTRAP_TIMEOUT, activity.failureReason)
    assertTrue(activity.isFinished)
    service.reportFgsStarted()
    assertFalse(activity.fgsStartedReceived)
    assertFalse(service.isFgsRunning)
  }

  @Test
  fun micReadyFailureDegradesWithoutStoppingFgsAndAudioFocusPausesMic() {
    val failed = service()
    failed.capabilityChecker.check(recordAudioGranted = true)
    FgsBootstrapActivity(failed).launchFromEntry(StartupEntry.A_1, PermissionCheckInput())
    failed.reportFgsStarted()
    failed.reportMicReady(succeeded = false)
    assertTrue(failed.isFgsRunning)
    assertEquals(VoiceCapabilityChecker.FGS_LOCATION, failed.activeFgsType)
    assertEquals(TripVoiceMode.ANNOUNCE_MANUAL, failed.capabilityChecker.tripVoiceMode)
    assertEquals(MicSessionEvent(false, FloatingBubbleService.MIC_FAILED), failed.micSessionEvents.last())

    val live = service()
    live.capabilityChecker.check(recordAudioGranted = true)
    FgsBootstrapActivity(live).launchFromEntry(StartupEntry.A_1, PermissionCheckInput())
    live.reportFgsStarted()
    live.reportMicReady(succeeded = true)
    assertEquals(FloatingBubbleService.LISTENING, live.persistentNotificationText)
    assertEquals(VoiceCapabilityChecker.FGS_LOCATION_MIC, live.activeFgsType)
    live.onAudioFocusChanged(true)
    assertTrue(live.isAudioRecordPausedByFocus)
    assertFalse(live.isAudioRecordRunning)
    assertTrue(live.isFgsRunning)
    live.onAudioFocusChanged(false)
    assertFalse(live.isAudioRecordPausedByFocus)
    assertTrue(live.isAudioRecordRunning)

    live.onRuntimePermissionRevoked(FloatingBubbleService.RECORD_AUDIO)
    assertTrue(live.isFgsRunning)
    assertEquals(VoiceCapabilityChecker.FGS_LOCATION, live.activeFgsType)
    assertFalse(live.isMicActive)
    live.onRuntimePermissionRevoked("ACCESS_FINE_LOCATION")
    assertFalse(live.isFgsRunning)
    assertEquals(FloatingBubbleService.PERMISSION_REVOKED, live.tripEndedReason)
  }

  @Test
  fun hangingProbeDoesNotBlockFgsStartedAndKeepsConfirmedMode() {
    val swap = SwappableProbe(ReadyProbe())
    val checker = VoiceCapabilityChecker(swap)
    checker.check(recordAudioGranted = true)
    swap.delegate = HangProbe()
    val service = FloatingBubbleService(checker)
    val activity = FgsBootstrapActivity(service)
    assertTrue(activity.launchFromEntry(StartupEntry.A_1, PermissionCheckInput()))
    service.reportFgsStarted()
    assertTrue(activity.fgsStartedReceived)
    assertTrue(activity.isFinished)
    assertEquals(TripVoiceMode.FULL_VOICE, service.capabilityChecker.tripVoiceMode)
    assertFalse(checker.blocksFgsStarted)
  }

  @Test
  fun timeoutRecheckWithoutRecordAudioIsNotFullVoice() {
    val swap = SwappableProbe(ReadyProbe())
    val checker = VoiceCapabilityChecker(swap)
    checker.check(recordAudioGranted = true)
    swap.delegate = HangProbe()
    val snapshot = checker.recheckSilently(
      recordAudioGranted = false,
      hotwordEnabled = true,
      entry = StartupEntry.A_1,
    )
    assertTrue(snapshot.timedOut)
    assertEquals(com.hkparking.copilot.voice.CapabilityStatus.AVAILABLE, snapshot.stt)
    assertEquals(com.hkparking.copilot.voice.CapabilityStatus.AVAILABLE, snapshot.tts)
    assertEquals(TripVoiceMode.ANNOUNCE_MANUAL, snapshot.mode)
    assertNotEquals(TripVoiceMode.FULL_VOICE, snapshot.mode)
    assertEquals(VoiceCapabilityChecker.FGS_LOCATION, snapshot.fgsType)
    assertFalse(snapshot.voiceInputEnabled)
  }

  private fun service(): FloatingBubbleService = FloatingBubbleService(VoiceCapabilityChecker(ReadyProbe()))

  private class ReadyProbe : SpeechCapabilityProbe {
    override fun probeStt(locale: String): LocaleProbe = ready()
    override fun probeTts(locale: String): LocaleProbe = ready()

    private fun ready(): LocaleProbe = LocaleProbe(
      setLanguageSucceeded = true,
      offlineCantoneseVoiceInstalled = true,
      canRecognizeOrSynthesize = true,
      supported = true,
    )
  }
}

private class SwappableProbe(var delegate: SpeechCapabilityProbe) : SpeechCapabilityProbe {
  override fun probeStt(locale: String): LocaleProbe = delegate.probeStt(locale)
  override fun probeTts(locale: String): LocaleProbe = delegate.probeTts(locale)
}

private class HangProbe : SpeechCapabilityProbe {
  override fun probeStt(locale: String): LocaleProbe = hang()
  override fun probeTts(locale: String): LocaleProbe = hang()

  private fun hang(): LocaleProbe {
    try {
      java.util.concurrent.CountDownLatch(1).await()
    } catch (_: InterruptedException) {
      Thread.currentThread().interrupt()
    }
    return LocaleProbe()
  }
}
