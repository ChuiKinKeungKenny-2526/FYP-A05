package com.hkparking.copilot.hotword

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioRecordingConfiguration
import android.media.MediaRecorder
import com.hkparking.copilot.NativeConfig
import com.k2fsa.sherpa.onnx.OnlineModelConfig
import com.k2fsa.sherpa.onnx.OnlineParaformerModelConfig
import com.k2fsa.sherpa.onnx.OnlineRecognizer
import com.k2fsa.sherpa.onnx.OnlineRecognizerConfig
import com.k2fsa.sherpa.onnx.OnlineStream
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.sqrt

/**
 * 真機熱詞長聽：AudioRecord（16k mono、VOICE_RECOGNITION 非隱私音源）＋ sherpa-onnx
 * streaming 粵語 paraformer（int8）。能量 gate 只將有人聲嘅段餵入 recognizer；
 * 未命中前只保留 3 個 chunk 滾動 buffer，唔存檔、唔上傳。
 *
 * 注意：sherpa native library 只喺真機／Android build 存在；JVM 單測唔會實例化呢個 class。
 */
class SherpaHotwordEngine(
  context: Context,
  private val modelManager: HotwordModelManager,
) : HotwordListener {
  private val appContext: Context = context.applicationContext
  override var callback: HotwordListener.Callback? = null

  private val running = AtomicBoolean(false)
  private val wakeFired = AtomicBoolean(false)
  @Volatile private var worker: Thread? = null
  @Volatile private var record: AudioRecord? = null
  @Volatile private var recognizer: OnlineRecognizer? = null
  private var audioManager: AudioManager? = null
  private var recordingCallback: AudioManager.AudioRecordingCallback? = null
  @Volatile private var silenced: Boolean = false

  override fun start(): Boolean {
    if (running.get()) return true
    if (!modelManager.isReady()) {
      callback?.onError(ERROR_MODEL_MISSING)
      return false
    }
    if (!running.compareAndSet(false, true)) return true
    wakeFired.set(false)
    val thread = Thread({ captureLoop() }, "hkp-hotword")
    thread.isDaemon = true
    worker = thread
    thread.start()
    return true
  }

  override fun stop() {
    running.set(false)
    val rec = record
    if (rec != null) runCatching { rec.stop() }
    val thread = worker
    if (thread != null && thread !== Thread.currentThread()) {
      runCatching { thread.join(600) }
    }
  }

  override fun release() {
    stop()
    runCatching { recognizer?.release() }
    recognizer = null
  }

  private fun ensureRecognizer(): OnlineRecognizer {
    recognizer?.let { return it }
    val config = OnlineRecognizerConfig(
      modelConfig = OnlineModelConfig(
        paraformer = OnlineParaformerModelConfig(
          encoder = modelManager.encoderFile().absolutePath,
          decoder = modelManager.decoderFile().absolutePath,
        ),
        tokens = modelManager.tokensFile().absolutePath,
        numThreads = NativeConfig.HOTWORD_NUM_THREADS,
        provider = "cpu",
        modelType = "paraformer",
      ),
      enableEndpoint = true,
      decodingMethod = "greedy_search",
    )
    val created = OnlineRecognizer(assetManager = null, config = config)
    recognizer = created
    return created
  }

  @SuppressLint("MissingPermission")
  private fun captureLoop() {
    var rec: AudioRecord? = null
    try {
      val recognizer = try {
        ensureRecognizer()
      } catch (e: Throwable) {
        callback?.onError(ERROR_MODEL_LOAD)
        return
      }
      rec = try {
        createRecord()
      } catch (e: SecurityException) {
        callback?.onError(ERROR_NO_PERMISSION)
        return
      } catch (e: Throwable) {
        callback?.onError(ERROR_AUDIO_INIT)
        return
      }
      if (rec == null) {
        callback?.onError(ERROR_AUDIO_INIT)
        return
      }
      record = rec
      registerSilenceCallback(rec.audioSessionId)
      try {
        rec.startRecording()
      } catch (e: Throwable) {
        callback?.onError(ERROR_AUDIO_INIT)
        return
      }
      if (rec.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
        callback?.onError(ERROR_AUDIO_INIT)
        return
      }
      runCatching { android.util.Log.i("HotwordEngine", "listening sampleRate=${NativeConfig.HOTWORD_SAMPLE_RATE} rmsGate=${NativeConfig.HOTWORD_RMS_THRESHOLD}") }
      runLoop(recognizer, rec)
    } catch (e: Throwable) {
      if (running.get()) callback?.onError(ERROR_ENGINE)
    } finally {
      unregisterSilenceCallback()
      if (record === rec) record = null
      if (rec != null) {
        runCatching { rec.stop() }
        runCatching { rec.release() }
      }
      running.set(false)
    }
  }

  @SuppressLint("MissingPermission")
  private fun createRecord(): AudioRecord? {
    val chunkBytes = NativeConfig.HOTWORD_CHUNK_SAMPLES * 2
    val minBuffer = runCatching {
      AudioRecord.getMinBufferSize(
        NativeConfig.HOTWORD_SAMPLE_RATE,
        AudioFormat.CHANNEL_IN_MONO,
        AudioFormat.ENCODING_PCM_16BIT,
      )
    }.getOrDefault(AudioRecord.ERROR)
    val bufferSize = maxOf(if (minBuffer > 0) minBuffer else chunkBytes * 4, chunkBytes * 4)
    val format = AudioFormat.Builder()
      .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
      .setSampleRate(NativeConfig.HOTWORD_SAMPLE_RATE)
      .setChannelMask(AudioFormat.CHANNEL_IN_MONO)
      .build()
    for (source in intArrayOf(MediaRecorder.AudioSource.VOICE_RECOGNITION, MediaRecorder.AudioSource.UNPROCESSED)) {
      val created = runCatching {
        AudioRecord.Builder()
          .setAudioSource(source)
          .setAudioFormat(format)
          .setBufferSizeInBytes(bufferSize)
          .build()
      }.getOrNull()
      if (created != null && created.state == AudioRecord.STATE_INITIALIZED) return created
      if (created != null) runCatching { created.release() }
    }
    return null
  }

  private fun registerSilenceCallback(sessionId: Int) {
    val manager = runCatching { appContext.getSystemService(AudioManager::class.java) }.getOrNull() ?: return
    audioManager = manager
    val callback = object : AudioManager.AudioRecordingCallback() {
      override fun onRecordingConfigChanged(configs: MutableList<AudioRecordingConfiguration>) {
        // 系統靜音（例如其他語音助理用咗隱私收音）：暫停餵 ASR，但保持 AudioRecord 開住，
        // 咁先會收到之後 isClientSilenced=false 恢復；唔好停 engine（否則收唔到恢復通知）。
        silenced = configs.any { it.clientAudioSessionId == sessionId && it.isClientSilenced }
      }
    }
    recordingCallback = callback
    runCatching {
      manager.registerAudioRecordingCallback(callback, android.os.Handler(android.os.Looper.getMainLooper()))
    }
  }

  private fun unregisterSilenceCallback() {
    val manager = audioManager
    val callback = recordingCallback
    if (manager != null && callback != null) {
      runCatching { manager.unregisterAudioRecordingCallback(callback) }
    }
    recordingCallback = null
    silenced = false
  }

  private fun runLoop(recognizer: OnlineRecognizer, rec: AudioRecord) {
    val chunkSize = NativeConfig.HOTWORD_CHUNK_SAMPLES
    val shortBuffer = ShortArray(chunkSize)
    val preRoll = ArrayDeque<ShortArray>()
    val gateRms = NativeConfig.HOTWORD_RMS_THRESHOLD
    val hangoverMs = NativeConfig.HOTWORD_SPEECH_HANGOVER_MS
    val preRollLimit = NativeConfig.HOTWORD_PREROLL_CHUNKS
    var stream: OnlineStream? = null
    var speechActiveUntilMs = 0L
    var lastText = ""
    while (running.get()) {
      val n = runCatching { rec.read(shortBuffer, 0, chunkSize) }.getOrDefault(-1)
      if (n <= 0) {
        if (!running.get()) break
        continue
      }
      if (silenced) {
        // 系統靜音期間唔收音、唔餵 recognizer；保留 AudioRecord 等恢復通知。
        if (stream != null) {
          releaseStream(recognizer, stream, reset = false)
          stream = null
        }
        preRoll.clear()
        lastText = ""
        continue
      }
      val now = android.os.SystemClock.elapsedRealtime()
      val chunk = shortBuffer.copyOf(n)
      val rms = rms(chunk)
      val speech = rms >= gateRms
      if (stream == null) {
        if (!speech) {
          preRoll.addLast(chunk)
          while (preRoll.size > preRollLimit) preRoll.removeFirst()
          continue
        }
        val created = recognizer.createStream()
        while (preRoll.isNotEmpty()) {
          created.acceptWaveform(toFloat(preRoll.removeFirst()), NativeConfig.HOTWORD_SAMPLE_RATE)
        }
        created.acceptWaveform(toFloat(chunk), NativeConfig.HOTWORD_SAMPLE_RATE)
        stream = created
        speechActiveUntilMs = now + hangoverMs
        lastText = ""
        runCatching { android.util.Log.d("HotwordEngine", "speech_start rms=${rms.toInt()}") }
      } else {
        if (speech) speechActiveUntilMs = now + hangoverMs
        stream.acceptWaveform(toFloat(chunk), NativeConfig.HOTWORD_SAMPLE_RATE)
      }
      val active = stream ?: continue
      while (recognizer.isReady(active)) recognizer.decode(active)
      val text = runCatching { recognizer.getResult(active).text }.getOrDefault("")
      if (text.isNotBlank() && text != lastText) {
        lastText = text
        runCatching { android.util.Log.d("HotwordEngine", "asr=$text") }
        val matched = HotwordMatcher.match(text)
        if (matched != null && wakeFired.compareAndSet(false, true)) {
          runCatching { android.util.Log.i("HotwordEngine", "WAKE phrase=${matched.phrase} text=$text remainder=${matched.remainder}") }
          releaseStream(recognizer, active, reset = false)
          stream = null
          running.set(false)
          callback?.onWake(text, matched.remainder)
          return
        }
      }
      if (now > speechActiveUntilMs) {
        releaseStream(recognizer, active, reset = true)
        stream = null
        preRoll.clear()
        lastText = ""
      }
    }
    stream?.let { releaseStream(recognizer, it, reset = false) }
  }

  private fun releaseStream(recognizer: OnlineRecognizer, stream: OnlineStream, reset: Boolean) {
    runCatching { stream.inputFinished() }
    if (reset) runCatching { recognizer.reset(stream) }
    runCatching { stream.release() }
  }

  private fun rms(samples: ShortArray): Double {
    if (samples.isEmpty()) return 0.0
    var sum = 0.0
    for (s in samples) {
      val v = s.toDouble()
      sum += v * v
    }
    return sqrt(sum / samples.size)
  }

  private fun toFloat(samples: ShortArray): FloatArray {
    val out = FloatArray(samples.size)
    for (i in samples.indices) out[i] = samples[i] / 32768.0f
    return out
  }

  companion object {
    const val ERROR_MODEL_MISSING = "HOTWORD_MODEL_MISSING"
    const val ERROR_MODEL_LOAD = "HOTWORD_MODEL_LOAD_FAILED"
    const val ERROR_AUDIO_INIT = "HOTWORD_AUDIO_INIT_FAILED"
    const val ERROR_NO_PERMISSION = "NO_PERMISSION"
    const val ERROR_ENGINE = "HOTWORD_ENGINE_ERROR"
  }
}
