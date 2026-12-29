package com.hkparking.copilot

import com.hkparking.copilot.voice.CapabilityStatus
import com.hkparking.copilot.voice.CommandCode
import com.hkparking.copilot.voice.CommandCodes
import com.hkparking.copilot.voice.LocaleProbe
import com.hkparking.copilot.voice.ParseContext
import com.hkparking.copilot.voice.PendingInvalidation
import com.hkparking.copilot.voice.PendingQuestion
import com.hkparking.copilot.voice.PreferenceOverride
import com.hkparking.copilot.voice.RecommendationCard
import com.hkparking.copilot.voice.SpeechCapabilityProbe
import com.hkparking.copilot.voice.TtsEngine
import com.hkparking.copilot.voice.TtsService
import com.hkparking.copilot.voice.VoiceCapabilityChecker
import com.hkparking.copilot.voice.ZhHkTemplates
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import com.hkparking.copilot.voice.TripVoiceMode as VoiceMode

class VoiceAndTtsTest {
  @Test
  fun capabilityStatusesAndExclusiveModes() {
    val available = usableProbe()
    val checker = VoiceCapabilityChecker(available)
    val full = checker.check(recordAudioGranted = true, hotwordEnabled = true, entry = StartupEntry.A_2)
    assertEquals(CapabilityStatus.AVAILABLE, full.stt)
    assertEquals(CapabilityStatus.AVAILABLE, full.tts)
    assertEquals(VoiceMode.FULL_VOICE, full.mode)
    assertTrue(full.voiceInputEnabled)
    assertEquals(VoiceCapabilityChecker.FGS_LOCATION_MIC, full.fgsType)
    assertFalse(full.blocksFgsStarted)
    assertEquals(NativeConfig.SPEECH_LOCALE_DEFAULT, available.lastLocale)

    val languageOnly = VoiceCapabilityChecker(
      FakeProbe(
        stt = LocaleProbe(setLanguageSucceeded = true, supported = true),
        tts = LocaleProbe(setLanguageSucceeded = true, supported = true),
      ),
    )
    val notInstalled = languageOnly.check(recordAudioGranted = true, allowDownloadPrompt = true)
    assertEquals(CapabilityStatus.SUPPORTED_NOT_INSTALLED, notInstalled.stt)
    assertEquals(CapabilityStatus.SUPPORTED_NOT_INSTALLED, notInstalled.tts)
    assertNotEquals(CapabilityStatus.AVAILABLE, notInstalled.tts)
    assertEquals(VoiceMode.MANUAL_ONLY, notInstalled.mode)
    assertTrue(notInstalled.downloadPrompt)

    val unsupported = VoiceCapabilityChecker(
      FakeProbe(
        stt = LocaleProbe(supported = false),
        tts = LocaleProbe(supported = false),
      ),
    ).check(recordAudioGranted = true, allowDownloadPrompt = false)
    assertEquals(CapabilityStatus.UNSUPPORTED, unsupported.stt)
    assertEquals(CapabilityStatus.UNSUPPORTED, unsupported.tts)
    assertEquals(VoiceMode.MANUAL_ONLY, unsupported.mode)

    val unknown = VoiceCapabilityChecker(FakeProbe(LocaleProbe(), LocaleProbe()))
      .check(recordAudioGranted = true, allowDownloadPrompt = false)
    assertEquals(CapabilityStatus.UNKNOWN, unknown.stt)
    assertEquals(CapabilityStatus.UNKNOWN, unknown.tts)
    assertEquals(VoiceMode.MANUAL_ONLY, unknown.mode)

    val noMicPermission = VoiceCapabilityChecker(usableProbe())
      .check(recordAudioGranted = false, entry = StartupEntry.A_2)
    assertEquals(VoiceMode.ANNOUNCE_MANUAL, noMicPermission.mode)
    assertFalse(noMicPermission.voiceInputEnabled)
    assertEquals(VoiceCapabilityChecker.FGS_LOCATION, noMicPermission.fgsType)
    assertTrue(noMicPermission.ttsUsable)

    val sttMissing = VoiceCapabilityChecker(
      FakeProbe(
        stt = LocaleProbe(supported = false),
        tts = usable(),
      ),
    ).check(recordAudioGranted = true)
    assertEquals(VoiceMode.ANNOUNCE_MANUAL, sttMissing.mode)
    assertEquals(CapabilityStatus.AVAILABLE, sttMissing.tts)

    val micFailed = VoiceCapabilityChecker(usableProbe())
    micFailed.check(recordAudioGranted = true, entry = StartupEntry.A_1)
    micFailed.onMicReadyFailed()
    assertEquals(VoiceMode.ANNOUNCE_MANUAL, micFailed.tripVoiceMode)
    assertFalse(micFailed.voiceInputEnabled)
    assertFalse(micFailed.hotwordActive)
    assertEquals(VoiceCapabilityChecker.FGS_LOCATION, micFailed.fgsType)
    assertEquals(CapabilityStatus.AVAILABLE, micFailed.ttsStatus)
    assertTrue(micFailed.currentSnapshot(timedOut = false).ttsUsable)
    assertFalse(micFailed.blocksFgsStarted)

    val revoked = VoiceCapabilityChecker(usableProbe())
    revoked.check(recordAudioGranted = true)
    revoked.onRecordAudioRevoked()
    assertFalse(revoked.recordAudioGranted)
    assertEquals(VoiceMode.ANNOUNCE_MANUAL, revoked.tripVoiceMode)
    assertFalse(revoked.voiceInputEnabled)
    assertEquals(CapabilityStatus.AVAILABLE, revoked.ttsStatus)
  }

  @Test
  fun silentRecheckTimeoutReusesConfirmedOrTreatsUnknownAsUnavailable() {
    val probe = usableProbe()
    val checker = VoiceCapabilityChecker(probe)
    val within = checker.recheckSilently(recordAudioGranted = true)
    assertEquals(VoiceMode.FULL_VOICE, within.mode)
    assertFalse(within.timedOut)
    assertFalse(within.blocksFgsStarted)
    assertFalse(within.downloadPrompt)
    assertEquals(1, probe.calls)

    val hanging = HangAfterFirstProbe(usable(), usable())
    val confirmed = VoiceCapabilityChecker(hanging)
    val first = confirmed.recheckSilently(recordAudioGranted = true)
    assertFalse(first.timedOut)
    hanging.hang = true
    val timedOut = confirmed.recheckSilently(recordAudioGranted = true)
    assertTrue(timedOut.timedOut)
    assertEquals(VoiceMode.FULL_VOICE, timedOut.mode)
    assertEquals(CapabilityStatus.AVAILABLE, timedOut.stt)
    assertEquals(CapabilityStatus.AVAILABLE, timedOut.tts)
    assertFalse(timedOut.blocksFgsStarted)
    assertFalse(timedOut.downloadPrompt)

    val never = VoiceCapabilityChecker(HangAfterFirstProbe(usable(), usable(), hangImmediately = true))
    val unavailable = never.recheckSilently(recordAudioGranted = true)
    assertTrue(unavailable.timedOut)
    assertEquals(VoiceMode.MANUAL_ONLY, unavailable.mode)
    assertNotEquals(CapabilityStatus.AVAILABLE, unavailable.stt)
    assertNotEquals(CapabilityStatus.AVAILABLE, unavailable.tts)
    assertFalse(unavailable.voiceInputEnabled)
    assertFalse(unavailable.blocksFgsStarted)
    assertFalse(unavailable.downloadPrompt)
    assertFalse(never.hasConfirmed)
  }

  @Test
  fun commandMappingConfidenceAndQuestionBinding() {
    assertEquals(CommandCode.FIND_PARKING, CommandCodes.parse("我要泊車").code)
    assertEquals(CommandCode.FIND_PARKING, CommandCodes.parse("泊車").code)
    assertEquals(CommandCode.FIND_PARKING, CommandCodes.parse("搵位").code)
    assertEquals(CommandCode.FIND_PARKING, CommandCodes.parse("出發").code)
    assertEquals(CommandCode.SHOW_DETAILS, CommandCodes.parse("詳細啲").code)
    assertEquals(CommandCode.NEXT_OPTION, CommandCodes.parse("有冇第二個").code)
    assertEquals(CommandCode.NEXT_OPTION, CommandCodes.parse("下一個").code)
    assertEquals(CommandCode.NEXT_OPTION, CommandCodes.parse("轉場").code)
    listOf("唔使", "取消", "收埋", "唔好", "等等", "唔好！").forEach { token ->
      val cancel = CommandCodes.parse(token)
      assertEquals(CommandCode.CANCEL, cancel.code)
      assertTrue(cancel.accepted)
    }
    val embedded = CommandCodes.parse("好唔好")
    assertEquals(CommandCode.UNKNOWN, embedded.code)
    assertFalse(embedded.accepted)
    assertFalse(embedded.confirmed)
    val embeddedBound = CommandCodes.parse(
      "好唔好",
      ParseContext(pendingQuestion = PendingQuestion.RECOMMENDATION_CONFIRM),
    )
    assertEquals(CommandCode.UNKNOWN, embeddedBound.code)
    assertFalse(embeddedBound.accepted)
    assertFalse(embeddedBound.confirmed)
    assertNotEquals(CommandCode.CANCEL, embeddedBound.code)
    assertEquals(CommandCode.ON_SITE, CommandCodes.parse("附近").code)
    assertEquals(CommandCode.ON_SITE, CommandCodes.parse("呢度").code)
    assertEquals(CommandCode.ON_SITE, CommandCodes.parse("而家位置").code)
    val meter = CommandCodes.parse("想泊街錶")
    assertEquals(CommandCode.METER_PREFERENCE_OVERRIDE, meter.code)
    assertEquals(PreferenceOverride.METERS_FOCUS, meter.preferenceOverride)
    assertEquals(CommandCode.METER_PREFERENCE_OVERRIDE, CommandCodes.parse("搵個錶位").code)
    val destination = CommandCodes.parse("泊車助手，去朗豪坊")
    assertEquals(CommandCode.SET_DESTINATION, destination.code)
    assertEquals("朗豪坊", destination.destinationName)
    assertEquals("海港城", CommandCodes.parse("泊車助手，目的地海港城").destinationName)

    val low = CommandCodes.parse("詳細啲", ParseContext(confidence = NativeConfig.STT_CONFIDENCE_THRESHOLD - 0.1))
    assertTrue(low.lowConfidence)
    assertFalse(low.accepted)
    assertEquals(ZhHkTemplates.LOW_CONFIDENCE, low.spokenCue)
    assertEquals("太嘈聽唔清，稍後再試", low.spokenCue)
    assertNotEquals(CommandCode.SHOW_DETAILS, low.code)

    val zero = CommandCodes.parse("詳細啲", ParseContext(confidence = 0.0))
    assertTrue(zero.lowConfidence)
    assertNotEquals(CommandCode.SHOW_DETAILS, zero.code)

    val missing = CommandCodes.parse("詳細啲", ParseContext(confidence = null))
    assertEquals(CommandCode.SHOW_DETAILS, missing.code)
    assertTrue(missing.accepted)
    assertTrue(missing.missingConfidenceNotTreatedAsZero)
    assertFalse(missing.lowConfidence)

    val negative = CommandCodes.parse("詳細啲", ParseContext(confidence = -1.0))
    assertEquals(CommandCode.SHOW_DETAILS, negative.code)
    assertTrue(negative.missingConfidenceNotTreatedAsZero)
    assertFalse(negative.lowConfidence)

    val unbound = CommandCodes.parse("好", ParseContext(pendingQuestion = PendingQuestion.NONE))
    assertFalse(unbound.confirmed)
    assertFalse(unbound.accepted)
    val yesUnbound = CommandCodes.parse("Yes", ParseContext())
    assertFalse(yesUnbound.confirmed)

    val bound = CommandCodes.parse(
      "好",
      ParseContext(pendingQuestion = PendingQuestion.RECOMMENDATION_CONFIRM),
    )
    assertTrue(bound.confirmed)
    assertEquals(CommandCode.CONFIRM_TARGET, bound.code)
    assertTrue(CommandCodes.parse("Yes", ParseContext(pendingQuestion = PendingQuestion.SCARCITY_EXPAND)).confirmed)
    assertTrue(CommandCodes.parse("好的", ParseContext(pendingQuestion = PendingQuestion.CLARIFY_DESTINATION)).confirmed)

    val cleared = CommandCodes.invalidatePending(PendingInvalidation.TIMEOUT)
    assertEquals(PendingQuestion.NONE, cleared)
    assertEquals(PendingQuestion.NONE, CommandCodes.invalidatePending(PendingInvalidation.CANCEL))
    assertEquals(PendingQuestion.NONE, CommandCodes.invalidatePending(PendingInvalidation.DESTINATION_OR_CANDIDATE_CHANGED))
    assertEquals(PendingQuestion.NONE, CommandCodes.invalidatePending(PendingInvalidation.DIALOGUE_INTERRUPTED))
    val afterCancel = CommandCodes.parse("好", ParseContext(pendingQuestion = cleared))
    assertFalse(afterCancel.confirmed)

    val whileSpeaking = CommandCodes.parse(
      "好",
      ParseContext(
        pendingQuestion = PendingQuestion.SILENCE_DRIVE_ASK_DEST,
        isTtsSpeaking = true,
      ),
    )
    assertFalse(whileSpeaking.confirmed)
    assertFalse(whileSpeaking.accepted)
    assertTrue(whileSpeaking.blockedAsSelfHearing)
    assertFalse(
      CommandCodes.parse(
        "Yes",
        ParseContext(pendingQuestion = PendingQuestion.RECOMMENDATION_CONFIRM, isMapsSpeaking = true),
      ).confirmed,
    )
    assertFalse(
      CommandCodes.parse(
        "好的",
        ParseContext(pendingQuestion = PendingQuestion.RECOMMENDATION_CONFIRM, isBluetoothSwitching = true),
      ).confirmed,
    )
    assertFalse(
      CommandCodes.parse(
        "去呢個",
        ParseContext(pendingQuestion = PendingQuestion.RECOMMENDATION_CONFIRM, isInCall = true),
      ).confirmed,
    )
  }

  @Test
  fun cantoneseNaturalDestinationVerbsAndSuffixCleanup() {
    val cases = listOf(
      "轉去狼毫坊呀" to "狼毫坊",
      "兜去圓方睇吓" to "圓方",
      "改去尖沙咀先" to "尖沙咀",
      "帶我去K11" to "K11",
      "泊車助手，去太古城啦" to "太古城",
      "泊得住，改去海港城嗰邊泊車" to "海港城",
      "我想去希慎廣場搵位" to "希慎廣場",
      "想轉去太古廣場停車場" to "太古廣場",
      "幫我去朗豪坊囉" to "朗豪坊",
      "去又一城吖" to "又一城",
      "去時代廣場嗰頭" to "時代廣場",
      "去朗豪坊附近" to "朗豪坊",
    )
    for ((utterance, expected) in cases) {
      val parsed = CommandCodes.parse(utterance)
      assertEquals("utterance=$utterance", CommandCode.SET_DESTINATION, parsed.code)
      assertEquals("utterance=$utterance", expected, parsed.destinationName)
      assertTrue("utterance=$utterance", parsed.accepted)
    }
  }

  @Test
  fun cantoneseDestinationGuardsPreventFalsePositives() {
    assertEquals(CommandCode.ON_SITE, CommandCodes.parse("去附近").code)
    assertEquals(CommandCode.ON_SITE, CommandCodes.parse("去呢度").code)
    assertEquals(CommandCode.ON_SITE, CommandCodes.parse("帶我去而家位置").code)
    assertEquals(CommandCode.ON_SITE, CommandCodes.parse("去附近泊車").code)
    assertEquals(CommandCode.FIND_PARKING, CommandCodes.parse("去搵位").code)
    assertEquals(CommandCode.FIND_PARKING, CommandCodes.parse("去泊車").code)
    assertEquals(CommandCode.FIND_PARKING, CommandCodes.parse("我想去搵位").code)
    assertEquals(CommandCode.CANCEL, CommandCodes.parse("唔使").code)
    assertEquals(CommandCode.CANCEL, CommandCodes.parse("取消").code)
    assertEquals(CommandCode.NEXT_OPTION, CommandCodes.parse("有冇第二個").code)
    assertEquals(CommandCode.NEXT_OPTION, CommandCodes.parse("轉場").code)
    assertEquals(
      CommandCode.CONFIRM_TARGET,
      CommandCodes.parse("去呢個", ParseContext(pendingQuestion = PendingQuestion.RECOMMENDATION_CONFIRM)).code,
    )
    assertEquals(CommandCode.CANCEL, CommandCodes.parse("唔好去朗豪坊").code)
  }

  @Test
  fun step3aPolitePhraseDoesNotTriggerCancel() {
    val destinationCases = listOf(
      "唔好意思，去銅鑼灣" to "銅鑼灣",
      "唔好意思去銅鑼灣" to "銅鑼灣",
      "泊車助手，唔好意思，去銅鑼灣" to "銅鑼灣",
      "唔好意思，幫我去朗豪坊" to "朗豪坊",
    )
    for ((utterance, expected) in destinationCases) {
      val parsed = CommandCodes.parse(utterance)
      assertNotEquals("utterance=$utterance must not be CANCEL", CommandCode.CANCEL, parsed.code)
      assertEquals("utterance=$utterance", CommandCode.SET_DESTINATION, parsed.code)
      assertEquals("utterance=$utterance", expected, parsed.destinationName)
      assertTrue("utterance=$utterance", parsed.accepted)
    }

    // Polite filler alone should not cancel
    val bare = CommandCodes.parse("唔好意思")
    assertNotEquals(CommandCode.CANCEL, bare.code)
    assertEquals(CommandCode.UNKNOWN, bare.code)

    // Polite prefix followed by explicit cancel still cancels
    assertEquals(CommandCode.CANCEL, CommandCodes.parse("唔好意思，取消").code)

    // Existing colloquial CANCEL phrases remain intact
    listOf("唔好", "唔好啦", "唔好再講", "唔好去朗豪坊").forEach { utterance ->
      val parsed = CommandCodes.parse(utterance)
      assertEquals("utterance=$utterance", CommandCode.CANCEL, parsed.code)
      assertTrue("utterance=$utterance", parsed.accepted)
    }
  }

  @Test
  fun step0bRelaxedCancelAndDualMuteCommandsAndPriorities() {
    listOf(
      "唔使",
      "唔使你啦",
      "唔洗",
      "算啦",
      "取消",
      "收埋",
      "唔好",
      "唔好再講",
      "等等",
      "停",
      "停啦",
      "泊車助手，停",
    ).forEach { utterance ->
      val parsed = CommandCodes.parse(utterance)
      assertEquals("utterance=$utterance", CommandCode.CANCEL, parsed.code)
      assertTrue("utterance=$utterance", parsed.accepted)
    }

    // CANCEL always beats destination extraction, meter override, and mute commands
    listOf("唔使去朗豪坊", "算啦去海港城", "取消去圓方", "唔使搵個錶位", "唔使，收聲").forEach { utterance ->
      assertEquals("utterance=$utterance", CommandCode.CANCEL, CommandCodes.parse(utterance).code)
    }

    // Guards against false positives
    assertEquals(CommandCode.UNKNOWN, CommandCodes.parse("好唔好").code)
    val plaza = CommandCodes.parse("想轉去太古廣場停車場")
    assertEquals(CommandCode.SET_DESTINATION, plaza.code)
    assertEquals("太古廣場", plaza.destinationName)
    assertNotEquals(CommandCode.CANCEL, CommandCodes.parse("去停車場").code)

    // Dual mute commands
    listOf("導航靜音", "熄導航聲", "關導航聲", "泊車助手，熄導航聲").forEach { utterance ->
      assertEquals("utterance=$utterance", CommandCode.MUTE_NAV, CommandCodes.parse(utterance).code)
    }
    listOf("開返導航聲", "恢復導航聲", "取消導航靜音", "泊車助手，開返導航聲").forEach { utterance ->
      assertEquals("utterance=$utterance", CommandCode.UNMUTE_NAV, CommandCodes.parse(utterance).code)
    }
    listOf("副駕靜音", "靜音", "收聲").forEach { utterance ->
      assertEquals("utterance=$utterance", CommandCode.MUTE_COPILOT, CommandCodes.parse(utterance).code)
    }
    listOf("開返聲", "取消靜音").forEach { utterance ->
      assertEquals("utterance=$utterance", CommandCode.UNMUTE_COPILOT, CommandCodes.parse(utterance).code)
    }
  }

  @Test
  fun retainedZhHkTemplatesMatchContract() {
    assertEquals(NativeConfig.SPEECH_LOCALE_DEFAULT, ZhHkTemplates.speechLocale)
    assertEquals("附近可能有咪錶，資料暫時未更新", ZhHkTemplates.METER_STALE_SPOKEN)
    assertEquals("太嘈聽唔清，稍後再試", ZhHkTemplates.LOW_CONFIDENCE)
    assertEquals(
      "泊車副駕需要補授權：位置。請泊好車後再處理。",
      ZhHkTemplates.permissionRepair("位置"),
    )
  }

  @Test
  fun ttsSpeaksOnlyFirstChoiceAndInterrupts() {
    val engine = FakeEngine()
    val tts = TtsService(engine, availableChecker())
    assertEquals(NativeConfig.SPEECH_LOCALE_DEFAULT, engine.boundLocale)
    val first = card("a", "前方首選甲場，剩十二個位", vacancies = 12)
    val second = card("b", "第二個乙場，剩三個位", vacancies = 3)
    val spoken = tts.speakFirstChoice(
      cards = listOf(first, second),
      sourceStatus = "ok",
      voiceMode = VoiceMode.FULL_VOICE,
      isApproachMuted = false,
    )
    assertEquals(first.spokenCue, spoken)
    assertEquals(listOf(first.spokenCue), engine.spoken)
    assertFalse(engine.spoken.contains(second.spokenCue))
    assertTrue(tts.isSpeaking)
    assertEquals(1, tts.pendingCount())

    tts.interrupt()
    assertFalse(tts.isSpeaking)
    assertEquals(0, tts.pendingCount())
    assertEquals(1, engine.stopCount)

    val staleEngine = FakeEngine()
    val staleTts = TtsService(staleEngine, availableChecker())
    val meter = card("m", "咪錶剩8個位", type = "METER", vacancies = 8, isStale = true)
    val staleSpoken = staleTts.speakFirstChoice(
      cards = listOf(meter, second),
      sourceStatus = "ok",
      voiceMode = VoiceMode.ANNOUNCE_MANUAL,
      isApproachMuted = false,
    )
    assertEquals(ZhHkTemplates.METER_STALE_SPOKEN, staleSpoken)
    assertFalse(staleSpoken!!.contains("8"))
    assertFalse(staleSpoken.contains(meter.vacancies.toString()))
    assertEquals(listOf(ZhHkTemplates.METER_STALE_SPOKEN), staleEngine.spoken)

    val degraded = TtsService(FakeEngine(), availableChecker())
    val freshMeter = card("m2", "咪錶剩9個位", type = "METER", vacancies = 9, isStale = false)
    val degradedSpoken = degraded.speakFirstChoice(
      cards = listOf(freshMeter),
      sourceStatus = "degraded",
      voiceMode = VoiceMode.FULL_VOICE,
      isApproachMuted = false,
    )
    assertEquals(ZhHkTemplates.METER_STALE_SPOKEN, degradedSpoken)
    assertFalse(degradedSpoken!!.contains("9"))

    val muted = TtsService(FakeEngine(), availableChecker())
    assertNull(
      muted.speakFirstChoice(
        cards = listOf(first),
        sourceStatus = "ok",
        voiceMode = VoiceMode.FULL_VOICE,
        isApproachMuted = true,
      ),
    )
    assertNull(
      TtsService(FakeEngine(), availableChecker()).speakFirstChoice(
        cards = listOf(first),
        sourceStatus = "ok",
        voiceMode = VoiceMode.MANUAL_ONLY,
        isApproachMuted = false,
      ),
    )

    tts.interrupt()
    engine.finish()
    assertFalse(tts.isSpeaking)
    assertEquals(0, tts.pendingCount())
  }

  @Test
  fun utteranceCallbacksBlockSelfHearingUntilDoneOrError() {
    val doneEngine = FakeEngine()
    val doneTts = TtsService(doneEngine, availableChecker())
    val cue = card("a", "前方首選甲場")
    assertEquals(
      cue.spokenCue,
      doneTts.speakFirstChoice(
        cards = listOf(cue),
        sourceStatus = "ok",
        voiceMode = VoiceMode.FULL_VOICE,
        isApproachMuted = false,
      ),
    )
    assertTrue(doneTts.isSpeaking)
    assertEquals(1, doneTts.pendingCount())
    val blocked = CommandCodes.parse(
      "好",
      ParseContext(
        pendingQuestion = PendingQuestion.RECOMMENDATION_CONFIRM,
        isTtsSpeaking = doneTts.isSpeaking,
      ),
    )
    assertFalse(blocked.confirmed)
    assertTrue(blocked.blockedAsSelfHearing)
    doneEngine.finish()
    assertEquals(0, doneTts.pendingCount())
    assertFalse(doneTts.isSpeaking)
    val confirmed = CommandCodes.parse(
      "好",
      ParseContext(
        pendingQuestion = PendingQuestion.RECOMMENDATION_CONFIRM,
        isTtsSpeaking = doneTts.isSpeaking,
      ),
    )
    assertTrue(confirmed.confirmed)

    val errorEngine = FakeEngine()
    val errorTts = TtsService(errorEngine, availableChecker())
    errorTts.speakFirstChoice(
      cards = listOf(cue),
      sourceStatus = "ok",
      voiceMode = VoiceMode.ANNOUNCE_MANUAL,
      isApproachMuted = false,
    )
    assertTrue(errorTts.isSpeaking)
    assertEquals(1, errorTts.pendingCount())
    assertTrue(
      CommandCodes.parse(
        "好",
        ParseContext(
          pendingQuestion = PendingQuestion.RECOMMENDATION_CONFIRM,
          isTtsSpeaking = errorTts.isSpeaking,
        ),
      ).blockedAsSelfHearing,
    )
    errorEngine.fail()
    assertEquals(0, errorTts.pendingCount())
    assertFalse(errorTts.isSpeaking)
    assertTrue(
      CommandCodes.parse(
        "好",
        ParseContext(
          pendingQuestion = PendingQuestion.RECOMMENDATION_CONFIRM,
          isTtsSpeaking = errorTts.isSpeaking,
        ),
      ).confirmed,
    )
  }

  @Test
  fun speakRequiresCapabilityCheckerNotBindLocale() {
    val notInstalledProbe = LocaleProbe(
      setLanguageSucceeded = true,
      offlineCantoneseVoiceInstalled = false,
    )
    val blockedChecker = VoiceCapabilityChecker(FakeProbe(notInstalledProbe, notInstalledProbe))
    val blockedSnapshot = blockedChecker.check(recordAudioGranted = true)
    assertEquals(CapabilityStatus.SUPPORTED_NOT_INSTALLED, blockedChecker.ttsStatus)
    assertEquals(CapabilityStatus.SUPPORTED_NOT_INSTALLED, blockedSnapshot.tts)
    assertEquals(VoiceMode.MANUAL_ONLY, blockedChecker.tripVoiceMode)
    val blockedEngine = FakeEngine(bindResult = true)
    val blocked = TtsService(blockedEngine, blockedChecker)
    assertEquals(NativeConfig.SPEECH_LOCALE_DEFAULT, blockedEngine.boundLocale)
    assertNull(
      blocked.speakFirstChoice(
        cards = listOf(card("a", "前方首選甲場")),
        sourceStatus = "ok",
        voiceMode = VoiceMode.FULL_VOICE,
        isApproachMuted = false,
      ),
    )
    assertTrue(blockedEngine.spoken.isEmpty())
    assertFalse(blocked.isSpeaking)

    val readyChecker = VoiceCapabilityChecker(usableProbe())
    readyChecker.check(recordAudioGranted = true)
    assertEquals(CapabilityStatus.AVAILABLE, readyChecker.ttsStatus)
    val readyEngine = FakeEngine(bindResult = true)
    val ready = TtsService(readyEngine, readyChecker)
    val spoken = ready.speakFirstChoice(
      cards = listOf(card("a", "前方首選甲場")),
      sourceStatus = "ok",
      voiceMode = VoiceMode.FULL_VOICE,
      isApproachMuted = false,
    )
    assertEquals("前方首選甲場", spoken)
    assertEquals(listOf("前方首選甲場"), readyEngine.spoken)
  }

  private fun availableChecker(): VoiceCapabilityChecker {
    return VoiceCapabilityChecker(usableProbe()).also { it.check(recordAudioGranted = true) }
  }

  private fun usable(): LocaleProbe {
    return LocaleProbe(
      setLanguageSucceeded = true,
      offlineCantoneseVoiceInstalled = true,
      canRecognizeOrSynthesize = true,
      supported = true,
    )
  }

  private fun usableProbe(): FakeProbe = FakeProbe(usable(), usable())

  private fun card(
    id: String,
    cue: String,
    type: String = "INDOOR",
    vacancies: Int = 1,
    isStale: Boolean = false,
  ): RecommendationCard {
    return RecommendationCard(
      carparkId = id,
      name = id,
      type = type,
      vacancies = vacancies,
      distanceMeters = 180,
      feeSummary = "首小時三十二蚊",
      spokenCue = cue,
      isStale = isStale,
    )
  }
}

private class HangAfterFirstProbe(
  private val stt: LocaleProbe,
  private val tts: LocaleProbe,
  hangImmediately: Boolean = false,
) : SpeechCapabilityProbe {
  var hang: Boolean = hangImmediately

  override fun probeStt(locale: String): LocaleProbe {
    if (hang) {
      try {
        java.util.concurrent.CountDownLatch(1).await()
      } catch (_: InterruptedException) {
        Thread.currentThread().interrupt()
      }
      return LocaleProbe()
    }
    return stt
  }

  override fun probeTts(locale: String): LocaleProbe = tts
}

private class FakeProbe(
  var stt: LocaleProbe,
  var tts: LocaleProbe,
) : SpeechCapabilityProbe {
  var calls: Int = 0
  var lastLocale: String? = null

  override fun probeStt(locale: String): LocaleProbe {
    calls += 1
    lastLocale = locale
    return stt
  }

  override fun probeTts(locale: String): LocaleProbe {
    lastLocale = locale
    return tts
  }
}

private class FakeEngine(
  private val bindResult: Boolean = true,
) : TtsEngine {
  var boundLocale: String? = null
  val spoken = mutableListOf<String>()
  var stopCount: Int = 0

  override fun bindLocale(locale: String): Boolean {
    boundLocale = locale
    return bindResult
  }

  private var onDone: () -> Unit = {}
  private var onError: () -> Unit = {}

  override fun speak(text: String, onDone: () -> Unit, onError: () -> Unit) {
    spoken.add(text)
    this.onDone = onDone
    this.onError = onError
  }

  override fun stop() {
    stopCount += 1
  }

  fun finish() {
    onDone()
  }

  fun fail() {
    onError()
  }
}
