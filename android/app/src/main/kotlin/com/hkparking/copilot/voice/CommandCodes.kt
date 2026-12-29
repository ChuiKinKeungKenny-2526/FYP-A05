package com.hkparking.copilot.voice

import com.hkparking.copilot.NativeConfig

enum class CommandCode {
  FIND_PARKING,
  SHOW_DETAILS,
  NEXT_OPTION,
  CONFIRM_TARGET,
  CANCEL,
  SET_DESTINATION,
  ON_SITE,
  METER_PREFERENCE_OVERRIDE,
  MUTE_NAV,
  UNMUTE_NAV,
  MUTE_COPILOT,
  UNMUTE_COPILOT,
  UNKNOWN,
}

enum class PendingQuestion {
  NONE,
  RECOMMENDATION_CONFIRM,
  SCARCITY_EXPAND,
  CLARIFY_DESTINATION,
  SILENCE_DRIVE_ASK_DEST,
}

enum class PreferenceOverride {
  NONE,
  METERS_FOCUS,
}

enum class PendingInvalidation {
  TIMEOUT,
  CANCEL,
  DESTINATION_OR_CANDIDATE_CHANGED,
  DIALOGUE_INTERRUPTED,
}

data class ParseContext(
  val pendingQuestion: PendingQuestion = PendingQuestion.NONE,
  val isTtsSpeaking: Boolean = false,
  val isMapsSpeaking: Boolean = false,
  val isBluetoothSwitching: Boolean = false,
  val isInCall: Boolean = false,
  val confidence: Double? = null,
)

data class ParseResult(
  val code: CommandCode,
  val destinationName: String? = null,
  val preferenceOverride: PreferenceOverride = PreferenceOverride.NONE,
  val accepted: Boolean = false,
  val confirmed: Boolean = false,
  val spokenCue: String? = null,
  val lowConfidence: Boolean = false,
  val missingConfidenceNotTreatedAsZero: Boolean = false,
  val blockedAsSelfHearing: Boolean = false,
)

object CommandCodes {
  fun invalidatePending(reason: PendingInvalidation): PendingQuestion {
    return PendingQuestion.NONE
  }

  fun parse(text: String, context: ParseContext = ParseContext()): ParseResult {
    val confidence = context.confidence
    val missingConfidence = confidence == null || confidence < 0.0
    if (!missingConfidence && confidence < NativeConfig.STT_CONFIDENCE_THRESHOLD) {
      return ParseResult(
        code = CommandCode.UNKNOWN,
        accepted = false,
        confirmed = false,
        spokenCue = ZhHkTemplates.LOW_CONFIDENCE,
        lowConfidence = true,
        missingConfidenceNotTreatedAsZero = false,
      )
    }
    val mapped = mapUtterance(text.trim())
    if (mapped.code != CommandCode.CONFIRM_TARGET) {
      return mapped.copy(
        accepted = mapped.code != CommandCode.UNKNOWN,
        missingConfidenceNotTreatedAsZero = missingConfidence,
      )
    }
    val selfHearing = context.isTtsSpeaking ||
      context.isMapsSpeaking ||
      context.isBluetoothSwitching ||
      context.isInCall
    val bound = context.pendingQuestion != PendingQuestion.NONE && !selfHearing
    return mapped.copy(
      accepted = bound,
      confirmed = bound,
      blockedAsSelfHearing = selfHearing,
      missingConfidenceNotTreatedAsZero = missingConfidence,
    )
  }

  private fun mapUtterance(text: String): ParseResult {
    val core = stripWakeAndPunctuation(text)
    if (UNMUTE_NAV_TOKENS.any { core.contains(it) }) {
      return ParseResult(code = CommandCode.UNMUTE_NAV)
    }
    if (UNMUTE_COPILOT_TOKENS.any { core.contains(it) }) {
      return ParseResult(code = CommandCode.UNMUTE_COPILOT)
    }
    if (isCancel(core)) {
      return ParseResult(code = CommandCode.CANCEL)
    }
    if (MUTE_NAV_TOKENS.any { core.contains(it) }) {
      return ParseResult(code = CommandCode.MUTE_NAV)
    }
    if (MUTE_COPILOT_TOKENS.any { core.contains(it) }) {
      return ParseResult(code = CommandCode.MUTE_COPILOT)
    }
    if (text.contains("搵個錶位") || text.contains("想泊街錶")) {
      return ParseResult(
        code = CommandCode.METER_PREFERENCE_OVERRIDE,
        preferenceOverride = PreferenceOverride.METERS_FOCUS,
      )
    }
    if (text.contains("詳細啲")) {
      return ParseResult(code = CommandCode.SHOW_DETAILS)
    }
    if (NEXT_TOKENS.any { text.contains(it) }) {
      return ParseResult(code = CommandCode.NEXT_OPTION)
    }
    val destination = extractDestination(text)
    if (destination != null) {
      return ParseResult(code = CommandCode.SET_DESTINATION, destinationName = destination)
    }
    if (ON_SITE_TOKENS.any { text.contains(it) }) {
      return ParseResult(code = CommandCode.ON_SITE)
    }
    if (isConfirm(text)) {
      return ParseResult(code = CommandCode.CONFIRM_TARGET)
    }
    if (FIND_TOKENS.any { text.contains(it) }) {
      return ParseResult(code = CommandCode.FIND_PARKING)
    }
    return ParseResult(code = CommandCode.UNKNOWN)
  }

  private fun stripWakeAndPunctuation(text: String): String {
    var current = text.trim().trim(*TRIM_PUNCTUATION)
    current = WAKE_PREFIX.replace(current, "").trim().trim(*TRIM_PUNCTUATION)
    return current
  }

  private fun stripPolitePrefix(text: String): String {
    var current = text.trim().trim(*TRIM_PUNCTUATION)
    while (true) {
      val next = POLITE_PREFIX.replace(current, "").trim().trim(*TRIM_PUNCTUATION)
      if (next == current) break
      current = next
    }
    return current
  }

  private fun isCancel(core: String): Boolean {
    val normalized = stripPolitePrefix(core)
    if (normalized.isEmpty()) return false
    if (CANCEL_CONTAINS_TOKENS.any { normalized.contains(it) }) return true
    if (CANCEL_PREFIX_TOKENS.any { normalized.startsWith(it) }) return true
    val withoutParkingTerms = normalized.replace("停車", "").replace("停泊", "")
    return withoutParkingTerms.contains("停")
  }

  private fun extractDestination(text: String): String? {
    val go = GO_DESTINATION.find(text)
    if (go != null) {
      return cleanName(go.groupValues[1])
    }
    val dest = DESTINATION.find(text)
    if (dest != null) {
      return cleanName(dest.groupValues[1])
    }
    var stripped = text.trim().trim(*TRIM_PUNCTUATION)
    while (true) {
      val afterWake = WAKE_PREFIX.replace(stripped, "").trim().trim(*TRIM_PUNCTUATION)
      val afterPolite = POLITE_PREFIX.replace(afterWake, "").trim().trim(*TRIM_PUNCTUATION)
      if (afterPolite == stripped) break
      stripped = afterPolite
    }
    val natural = NATURAL_DESTINATION.find(stripped)
    if (natural != null) {
      return cleanName(natural.groupValues[1])
    }
    return null
  }

  private fun cleanName(raw: String): String? {
    var current = raw.trim().trimEnd(*TRAILING_PUNCTUATION)
    while (current.isNotEmpty()) {
      val suffix = TRAILING_SUFFIXES.firstOrNull { current.endsWith(it) }
      if (suffix != null) {
        current = current.dropLast(suffix.length).trim().trimEnd(*TRAILING_PUNCTUATION)
        continue
      }
      break
    }
    if (current.isEmpty() || current in NON_DESTINATION_TOKENS) {
      return null
    }
    return current
  }

  private fun isConfirm(text: String): Boolean {
    if (text.contains("好的") || text.contains("去呢個")) {
      return true
    }
    if (text.equals("Yes", ignoreCase = true)) {
      return true
    }
    return text == "好" || text.startsWith("好，") || text.startsWith("好,") || text.startsWith("好 ")
  }

  private val UNMUTE_NAV_TOKENS = listOf("開返導航聲", "恢復導航聲", "取消導航靜音", "開導航聲", "導航開聲")
  private val UNMUTE_COPILOT_TOKENS = listOf("開返聲", "取消靜音", "恢復語音", "開返副駕聲", "副駕開聲", "開聲")
  private val MUTE_NAV_TOKENS = listOf("導航靜音", "熄導航聲", "關導航聲", "熄咗導航聲", "靜音導航")
  private val MUTE_COPILOT_TOKENS = listOf("副駕靜音", "靜音", "收聲", "熄副駕聲", "關閉副駕語音")
  private val CANCEL_CONTAINS_TOKENS = listOf("唔使", "唔洗", "算啦", "取消", "收埋", "等等", "唔好再講", "唔好講", "唔好啦")
  private val CANCEL_PREFIX_TOKENS = listOf("唔好")
  private val WAKE_PREFIX = Regex("""^(?:泊車助手|泊得住)[，,、\s]*""")
  private val POLITE_PREFIX = Regex("""^(?:唔好意思)[，,、\s]*""")
  private val TRIM_PUNCTUATION = charArrayOf('。', '！', '!', '？', '?', '，', ',', '、', '…')
  private val NEXT_TOKENS = listOf("有冇第二個", "下一個", "轉場")
  private val ON_SITE_TOKENS = listOf("附近", "呢度", "而家位置")
  private val FIND_TOKENS = listOf("我要泊車", "泊車", "搵位", "出發")
  private val GO_DESTINATION = Regex("""泊車助手[，,]\s*去\s*(.+)""")
  private val DESTINATION = Regex("""目的地\s*(.+)""")
  private val NATURAL_DESTINATION = Regex(
    """^(?:(?:泊車助手|泊得住)[，,、\s]*)?(?:想轉去|幫我轉去|幫我改去|幫我去|帶我去|我想去|轉去|改去|兜去|想去|去)\s*(.+)$""",
  )
  private val TRAILING_PUNCTUATION = charArrayOf('。', '！', '!', '？', '?', '，', ',', '、', '…')
  private val TRAILING_SUFFIXES = listOf(
    "停車場", "停車塲", "睇吓", "睇下", "嗰邊", "嗰頭", "附近", "泊車", "搵位", "呀", "啦", "囉", "吖", "先",
  )
  private val NON_DESTINATION_TOKENS = setOf(
    "附近", "呢度", "而家位置", "呢個", "嗰個", "邊度", "邊度好", "邊到",
    "泊車", "搵位", "出發", "我要泊車", "停車場", "停車塲",
    "下一個", "第二個", "轉場", "取消", "唔使", "唔好", "收埋", "等等",
  )
}

/**
 * Minimal zh-HK templates required by active Kotlin modules (CommandCodes, TtsService,
 * FgsBootstrapActivity, ShareIntentReceiverActivity, MainActivity).
 * Full template SoT lives in Dart `lib/core/voice/zh_hk_templates.dart`.
 */
object ZhHkTemplates {
  val speechLocale: String = NativeConfig.SPEECH_LOCALE_DEFAULT

  const val METER_STALE_SPOKEN = "附近可能有咪錶，資料暫時未更新"
  const val LOW_CONFIDENCE = "太嘈聽唔清，稍後再試"

  fun permissionRepair(missing: String): String {
    return "泊車副駕需要補授權：$missing。請泊好車後再處理。"
  }
}
