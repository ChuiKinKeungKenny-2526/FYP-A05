package com.hkparking.copilot.hotword

import com.hkparking.copilot.NativeConfig

data class HotwordMatch(
  /** 命中嘅熱詞（正體 canonical）。 */
  val phrase: String,
  /** 原本 ASR 文字。 */
  val utterance: String,
  /** 熱詞後面嘅文字（已去頭尾標點）；冇就 null。 */
  val remainder: String?,
)

/**
 * 熱詞比對（純 Kotlin，唔依賴 Android／sherpa；JVM 單測）。
 * 正體／簡體、全半角、空白／標點都容忍；「泊車助手」等熱詞後面可以跟指令或目的地。
 */
object HotwordMatcher {
  private val SIMPLIFIED_TO_TRADITIONAL: Map<Char, Char> = mapOf(
    '车' to '車',
    '驾' to '駕',
    '驻' to '駐',
    '驶' to '駛',
    '这' to '這',
    '个' to '個',
    '请' to '請',
    '帮' to '幫',
    '带' to '帶',
  )

  private val IGNORABLE = charArrayOf(
    ' ', '\t', '\n', '\r', '，', ',', '。', '.', '！', '!', '？', '?', '、', '；', ';', '：', ':', '…', '～', '~', '「', '」', '『', '』', '（', '）', '(', ')', '"', '\'', '“', '”', '‘', '’'
  )

  private val PHRASES: List<String> = NativeConfig.HOTWORD_PHRASES
    .map { canonicalize(it) }
    .filter { it.isNotBlank() }
    .distinct()

  /** 比對會忽略嘅字元（正規化後會移除）。 */
  fun isIgnorable(c: Char): Boolean = c in IGNORABLE

  /** 簡→繁、全形數字／英文→半形；長度不變（逐字替換）。 */
  fun canonicalize(raw: String): String {
    val out = StringBuilder(raw.length)
    for (c in raw) {
      val mapped = SIMPLIFIED_TO_TRADITIONAL[c] ?: c
      out.append(when {
        mapped in '０'..'９' -> '0' + (mapped - '０')
        mapped in 'Ａ'..'Ｚ' -> 'A' + (mapped - 'Ａ')
        mapped in 'ａ'..'ｚ' -> 'a' + (mapped - 'ａ')
        else -> mapped
      })
    }
    return out.toString()
  }

  /** 正規化並保留每個認可字元喺原文嘅 index（用嚟切返原本文字）。 */
  private fun normalizedWithSource(text: String): Pair<String, IntArray> {
    val canonical = canonicalize(text)
    val sb = StringBuilder(canonical.length)
    val source = IntArray(canonical.length)
    var count = 0
    for (i in canonical.indices) {
      val c = canonical[i]
      if (isIgnorable(c)) continue
      sb.append(c)
      source[count] = i
      count += 1
    }
    return sb.toString() to source.copyOf(count)
  }

  fun match(text: String): HotwordMatch? {
    if (text.isBlank()) return null
    val canonical = canonicalize(text)
    val (normalized, source) = normalizedWithSource(canonical)
    if (normalized.isEmpty()) return null
    var bestIndex = -1
    var bestPhrase: String? = null
    for (phrase in PHRASES) {
      val idx = normalized.indexOf(phrase)
      if (idx < 0) continue
      if (bestIndex < 0 || idx < bestIndex || (idx == bestIndex && phrase.length > bestPhrase!!.length)) {
        bestIndex = idx
        bestPhrase = phrase
      }
    }
    val phrase = bestPhrase ?: return null
    val endNorm = bestIndex + phrase.length - 1
    val originalEnd = source[endNorm] + 1
    val remainder = stripWrapping(canonical.substring(originalEnd))
    return HotwordMatch(phrase = phrase, utterance = text, remainder = remainder.ifBlank { null })
  }

  fun containsWakeWord(text: String): Boolean = match(text) != null

  /**
   * 由指令／熱詞後文字抽出目的地：去「去／我想去／帶我去／唔該」等前綴同尾標點。
   * 空白、純語氣／指令字（泊車、搵位、取消…）→ null。
   */
  fun extractDestination(text: String): String? {
    var current = stripWrapping(canonicalize(text))
    if (current.isBlank()) return null
    while (true) {
      val prefix = LEADING_FILLERS.firstOrNull { current.startsWith(it) } ?: break
      val next = stripWrapping(current.drop(prefix.length))
      if (next == current) break
      current = next
      if (current.isBlank()) return null
    }
    current = stripTrailingParticles(current)
    if (current.isBlank() || current in NON_DESTINATION_TOKENS) return null
    return current
  }

  fun cleanDestinationOrNull(text: String): String? = extractDestination(text)

  private fun stripWrapping(raw: String): String {
    var start = 0
    var end = raw.length
    while (start < end && (isIgnorable(raw[start]) || raw[start].isWhitespace())) start += 1
    while (end > start && (isIgnorable(raw[end - 1]) || raw[end - 1].isWhitespace())) end -= 1
    return raw.substring(start, end)
  }

  private fun stripTrailingParticles(raw: String): String {
    var current = raw
    while (current.isNotEmpty()) {
      val suffix = TRAILING_PARTICLES.firstOrNull { current.endsWith(it) } ?: break
      if (current.length <= suffix.length) break
      current = current.dropLast(suffix.length)
    }
    return current
  }

  private val LEADING_FILLERS = listOf(
    "唔該晒", "唔該", "麻煩晒", "麻煩", "我想去", "我想", "我要去", "我要", "帶我去", "帶我", "幫我去", "幫我",
    "想去", "想", "請", "去", "到", "過去", "過",
  )

  private val TRAILING_PARTICLES = listOf("呀", "啦", "囉", "吖", "先", "吓", "下")

  private val NON_DESTINATION_TOKENS = setOf(
    "附近", "呢度", "而家位置", "呢個", "嗰個", "邊度", "邊度好", "邊到",
    "泊車", "搵位", "出發", "我要泊車", "停車場", "停車塲",
    "下一個", "第二個", "轉場", "取消", "唔使", "唔好", "收埋", "等等",
    "好", "係", "得", "冇", "唔知", "no", "yes",
  )
}
