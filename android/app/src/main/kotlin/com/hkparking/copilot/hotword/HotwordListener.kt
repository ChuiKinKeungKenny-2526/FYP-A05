package com.hkparking.copilot.hotword

/** 本地熱詞偵測器介面（真機用 [SherpaHotwordEngine]；coordinator／runtime 唔直接依賴 sherpa）。 */
interface HotwordListener {
  interface Callback {
    fun onWake(utterance: String, remainder: String?)

    /** HOTWORD_MODEL_MISSING / HOTWORD_AUDIO_INIT_FAILED / HOTWORD_ENGINE_ERROR… */
    fun onError(code: String)

    /** Android isClientSilenced：被系統靜音（例如其他 app 開咗隱私收音／助理 UI）。 */
    fun onClientSilenced(silenced: Boolean)
  }

  var callback: Callback?

  fun start(): Boolean

  fun stop()

  fun release()
}
