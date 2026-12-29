package com.hkparking.copilot.voice

import android.media.AudioManager
import android.media.ToneGenerator
import android.os.Handler
import android.os.Looper
import com.hkparking.copilot.NativeConfig

interface WakeChimePlayer {
  fun playChime(): Boolean
  fun release() {}
}

class AndroidWakeChimePlayer(
  private val durationMs: Int = NativeConfig.WAKE_CHIME_DURATION_MS.toInt(),
) : WakeChimePlayer {
  @Volatile private var toneGenerator: ToneGenerator? = null

  override fun playChime(): Boolean = runCatching {
    val gen = toneGenerator ?: ToneGenerator(AudioManager.STREAM_NOTIFICATION, 75).also {
      toneGenerator = it
    }
    gen.startTone(ToneGenerator.TONE_PROP_ACK, durationMs)
  }.getOrDefault(false)

  override fun release() {
    val gen = toneGenerator ?: return
    toneGenerator = null
    runCatching { gen.release() }
  }
}

interface WakeScheduler {
  fun postDelayed(delayMs: Long, action: () -> Unit): () -> Unit
}

class AndroidWakeScheduler : WakeScheduler {
  override fun postDelayed(delayMs: Long, action: () -> Unit): () -> Unit {
    val main = runCatching { Looper.getMainLooper() }.getOrNull()
    if (main == null) {
      action()
      return {}
    }
    val handler = Handler(main)
    val runnable = Runnable { action() }
    handler.postDelayed(runnable, delayMs)
    return { handler.removeCallbacks(runnable) }
  }
}
