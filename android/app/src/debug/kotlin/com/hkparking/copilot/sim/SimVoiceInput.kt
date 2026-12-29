package com.hkparking.copilot.sim

import com.hkparking.copilot.di.VoiceInput
import com.hkparking.copilot.voice.CommandCodes
import com.hkparking.copilot.voice.ParseContext
import com.hkparking.copilot.voice.ParseResult

// SIM: debug source set only
class SimVoiceInput : VoiceInput {
  private var listener: ((String, Double?) -> Unit)? = null
  private var controlListener: ((String, Int?, String?) -> Unit)? = null
  var isListening: Boolean = false
    private set
  var isHotwordStandby: Boolean = false
    private set
  var lastParseResult: ParseResult? = null
    private set

  private var errorListener: ((String) -> Unit)? = null
  private var listeningStateListener: ((Boolean) -> Unit)? = null

  override fun setUtteranceListener(listener: ((String, Double?) -> Unit)?) {
    this.listener = listener
    if (listener == null) {
      val wasListening = isListening
      isListening = false
      isHotwordStandby = false
      if (wasListening) listeningStateListener?.invoke(false)
    }
  }

  override fun setErrorListener(listener: ((String) -> Unit)?) {
    errorListener = listener
  }

  override fun setListeningStateListener(listener: ((Boolean) -> Unit)?) {
    listeningStateListener = listener
  }

  /** SIM：模擬原生辨識錯誤（唔代表真咪）。 */
  fun injectError(code: String) {
    errorListener?.invoke(code)
  }

  fun setSimControlListener(listener: ((event: String, intValue: Int?, stringValue: String?) -> Unit)?) {
    controlListener = listener
  }

  override fun startListening(hotword: Boolean) {
    val wasListening = isListening
    isListening = true
    if (hotword) isHotwordStandby = true
    if (!wasListening && !hotword) listeningStateListener?.invoke(true)
  }

  override fun stopListening() {
    val wasListening = isListening
    isListening = false
    if (wasListening) listeningStateListener?.invoke(false)
  }

  fun injectUtterance(text: String, confidence: Double? = null) {
    lastParseResult = CommandCodes.parse(text, ParseContext(confidence = confidence))
    if (!isListening && !isHotwordStandby) {
      runCatching { android.util.Log.i("SimEventReceiver", "Utterance dropped: not listening") }
      return
    }
    listener?.invoke(text, confidence)
  }

  fun emitSimControl(event: String, intValue: Int? = null, stringValue: String? = null) {
    controlListener?.invoke(event, intValue, stringValue)
  }

  fun recordParse(result: ParseResult) {
    lastParseResult = result
  }
}
