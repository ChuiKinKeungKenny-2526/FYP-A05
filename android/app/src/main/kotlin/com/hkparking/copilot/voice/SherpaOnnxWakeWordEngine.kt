package com.hkparking.copilot.voice

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import com.hkparking.copilot.NativeConfig
import java.util.concurrent.atomic.AtomicBoolean

data class SherpaKwsConfig(
  val wakePhrase: String = NativeConfig.WAKE_PHRASE,
  val keywordsScore: Float = NativeConfig.WAKE_SHERPA_DEFAULT_KEYWORDS_SCORE,
  val keywordsThreshold: Float = NativeConfig.WAKE_SHERPA_DEFAULT_KEYWORDS_THRESHOLD,
  val assetsDir: String = NativeConfig.WAKE_SHERPA_ASSETS_DIR,
)

data class SherpaModelFiles(
  val encoder: String,
  val decoder: String,
  val joiner: String,
  val tokens: String,
  val keywordsFile: String? = null,
)

interface SherpaKwsEnvironment {
  fun hasSherpaRuntimeClass(): Boolean
  fun findModelAssets(assetsDir: String): SherpaModelFiles?
  fun hasRecordAudioPermission(): Boolean
  fun startKws(
    config: SherpaKwsConfig,
    modelFiles: SherpaModelFiles,
    onDetected: (score: Double?, detectLatencyMs: Long) -> Unit,
    onError: (String) -> Unit,
  ): Boolean
  fun stopKws()
}

/**
 * Optional reflection-based adapter for Sherpa-ONNX KWS (`sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20`
 * or `gigaspeech-3.3M`). Compiles and passes CI cleanly without committing the ~58 MB `.aar` or `.onnx` weights.
 */
class AndroidSherpaKwsEnvironment(
  private val contextProvider: () -> Context?,
) : SherpaKwsEnvironment {
  private val running = AtomicBoolean(false)
  @Volatile private var workerThread: Thread? = null
  @Volatile private var audioRecord: AudioRecord? = null
  @Volatile private var spotterHandle: Any? = null

  override fun hasSherpaRuntimeClass(): Boolean = runCatching {
    Class.forName(SHERPA_SPOTTER_CLASS)
    true
  }.getOrDefault(false)

  override fun findModelAssets(assetsDir: String): SherpaModelFiles? {
    val ctx = contextProvider() ?: return null
    val am = ctx.assets ?: return null
    return runCatching {
      val candidates = mutableListOf(assetsDir)
      val entries = am.list(assetsDir).orEmpty()
      for (entry in entries) {
        val child = "$assetsDir/$entry"
        if (am.list(child)?.isNotEmpty() == true) {
          candidates += child
        }
      }
      for (dir in candidates) {
        val files = am.list(dir).orEmpty()
        val encoder = files.firstOrNull { it.contains("encoder", ignoreCase = true) && it.endsWith(".onnx") }
        val decoder = files.firstOrNull { it.contains("decoder", ignoreCase = true) && it.endsWith(".onnx") }
        val joiner = files.firstOrNull { it.contains("joiner", ignoreCase = true) && it.endsWith(".onnx") }
        val tokens = files.firstOrNull { it.equals("tokens.txt", ignoreCase = true) }
        val keywords = files.firstOrNull { it.equals("keywords.txt", ignoreCase = true) }
        if (encoder != null && decoder != null && joiner != null && tokens != null) {
          return@runCatching SherpaModelFiles(
            encoder = "$dir/$encoder",
            decoder = "$dir/$decoder",
            joiner = "$dir/$joiner",
            tokens = "$dir/$tokens",
            keywordsFile = keywords?.let { "$dir/$it" },
          )
        }
      }
      null
    }.getOrNull()
  }

  override fun hasRecordAudioPermission(): Boolean {
    val ctx = contextProvider() ?: return false
    return runCatching {
      ctx.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
    }.getOrDefault(false)
  }

  @SuppressLint("MissingPermission")
  override fun startKws(
    config: SherpaKwsConfig,
    modelFiles: SherpaModelFiles,
    onDetected: (score: Double?, detectLatencyMs: Long) -> Unit,
    onError: (String) -> Unit,
  ): Boolean {
    val ctx = contextProvider()
    if (ctx == null) {
      onError("MISSING_CONTEXT")
      return false
    }
    if (!hasRecordAudioPermission()) {
      onError("MISSING_RECORD_AUDIO_PERMISSION")
      return false
    }
    stopKws()
    val created = runCatching { createSpotter(ctx, config, modelFiles) }.getOrElse { err ->
      onError("SHERPA_INIT_FAILED:${err.cause?.javaClass?.simpleName ?: err.javaClass.simpleName}")
      return false
    }
    val sampleRate = NativeConfig.WAKE_AUDIO_SAMPLE_RATE_HZ
    val minBuf = AudioRecord.getMinBufferSize(
      sampleRate,
      AudioFormat.CHANNEL_IN_MONO,
      AudioFormat.ENCODING_PCM_16BIT,
    )
    if (minBuf <= 0) {
      releaseSpotter(created)
      onError("SHERPA_AUDIO_BUFFER_INVALID")
      return false
    }
    val recorder = runCatching {
      AudioRecord(
        MediaRecorder.AudioSource.VOICE_RECOGNITION,
        sampleRate,
        AudioFormat.CHANNEL_IN_MONO,
        AudioFormat.ENCODING_PCM_16BIT,
        maxOf(minBuf * 2, sampleRate / 2),
      )
    }.getOrElse { err ->
      releaseSpotter(created)
      onError("SHERPA_AUDIORECORD_FAILED:${err.javaClass.simpleName}")
      return false
    }
    if (recorder.state != AudioRecord.STATE_INITIALIZED) {
      runCatching { recorder.release() }
      releaseSpotter(created)
      onError("SHERPA_AUDIORECORD_UNINITIALIZED")
      return false
    }

    spotterHandle = created
    audioRecord = recorder
    running.set(true)

    val thread = Thread({
      runCatching {
        recorder.startRecording()
        val pcm = ShortArray(sampleRate / 10)
        val floats = FloatArray(pcm.size)
        val stream = created.javaClass.getMethod("createStream", String::class.java).invoke(created, "")
        val acceptWaveform = stream.javaClass.getMethod("acceptWaveform", FloatArray::class.java, Int::class.javaPrimitiveType)
        val isReady = created.javaClass.getMethod("isReady", stream.javaClass)
        val decode = created.javaClass.getMethod("decode", stream.javaClass)
        val getResult = created.javaClass.getMethod("getResult", stream.javaClass)
        val reset = created.javaClass.getMethod("reset", stream.javaClass)

        while (running.get() && !Thread.currentThread().isInterrupted) {
          val read = recorder.read(pcm, 0, pcm.size)
          if (read <= 0) continue
          val frameStartMs = System.nanoTime() / 1_000_000L
          for (i in 0 until read) {
            floats[i] = pcm[i] / 32768.0f
          }
          val chunk = if (read == floats.size) floats else floats.copyOf(read)
          acceptWaveform.invoke(stream, chunk, sampleRate)
          while (running.get() && (isReady.invoke(created, stream) as? Boolean) == true) {
            decode.invoke(created, stream)
            val result = getResult.invoke(created, stream)
            val keyword = result?.javaClass?.getMethod("getKeyword")?.invoke(result) as? String
            if (!keyword.isNullOrBlank()) {
              val latencyMs = maxOf(0L, (System.nanoTime() / 1_000_000L) - frameStartMs)
              reset.invoke(created, stream)
              if (running.compareAndSet(true, false)) {
                onDetected(null, latencyMs)
              }
              break
            }
          }
        }
      }.onFailure { err ->
        if (running.get()) {
          running.set(false)
          onError("SHERPA_LOOP_FAILED:${err.cause?.javaClass?.simpleName ?: err.javaClass.simpleName}")
        }
      }.also {
        releaseAudioAndSpotter()
      }
    }, "hkp-sherpa-kws").apply { isDaemon = true }

    workerThread = thread
    thread.start()
    return true
  }

  override fun stopKws() {
    running.set(false)
    val thread = workerThread
    workerThread = null
    thread?.interrupt()
    releaseAudioAndSpotter()
  }

  private fun releaseAudioAndSpotter() {
    val rec = audioRecord
    audioRecord = null
    if (rec != null) {
      runCatching { rec.stop() }
      runCatching { rec.release() }
    }
    val spotter = spotterHandle
    spotterHandle = null
    if (spotter != null) {
      releaseSpotter(spotter)
    }
  }

  private fun createSpotter(ctx: Context, config: SherpaKwsConfig, modelFiles: SherpaModelFiles): Any {
    val spotterClass = Class.forName(SHERPA_SPOTTER_CLASS)
    val cfgClass = Class.forName(SHERPA_SPOTTER_CONFIG_CLASS)
    val modelCfgClass = Class.forName(SHERPA_MODEL_CONFIG_CLASS)
    val transducerClass = Class.forName(SHERPA_TRANSDUCER_CLASS)

    val transducer = transducerClass.getDeclaredConstructor().newInstance()
    setField(transducer, "encoder", modelFiles.encoder)
    setField(transducer, "decoder", modelFiles.decoder)
    setField(transducer, "joiner", modelFiles.joiner)

    val modelConfig = modelCfgClass.getDeclaredConstructor().newInstance()
    setField(modelConfig, "transducer", transducer)
    setField(modelConfig, "tokens", modelFiles.tokens)
    setField(modelConfig, "numThreads", 2)

    val kwsConfig = cfgClass.getDeclaredConstructor().newInstance()
    setField(kwsConfig, "modelConfig", modelConfig)
    setField(kwsConfig, "keywordsScore", config.keywordsScore)
    setField(kwsConfig, "keywordsThreshold", config.keywordsThreshold)
    if (modelFiles.keywordsFile != null) {
      setField(kwsConfig, "keywordsFile", modelFiles.keywordsFile)
    }

    return spotterClass
      .getDeclaredConstructor(android.content.res.AssetManager::class.java, cfgClass)
      .newInstance(ctx.assets, kwsConfig)
  }

  private fun setField(target: Any, name: String, value: Any) {
    runCatching {
      val field = target.javaClass.getField(name)
      field.set(target, value)
    }.onFailure {
      val setter = "set" + name.replaceFirstChar { it.uppercase() }
      target.javaClass.methods.firstOrNull { it.name == setter && it.parameterCount == 1 }?.invoke(target, value)
    }
  }

  private fun releaseSpotter(handle: Any) {
    runCatching { handle.javaClass.getMethod("release").invoke(handle) }
  }

  companion object {
    const val SHERPA_SPOTTER_CLASS = "com.k2fsa.sherpa.onnx.KeywordSpotter"
    const val SHERPA_SPOTTER_CONFIG_CLASS = "com.k2fsa.sherpa.onnx.KeywordSpotterConfig"
    const val SHERPA_MODEL_CONFIG_CLASS = "com.k2fsa.sherpa.onnx.OnlineModelConfig"
    const val SHERPA_TRANSDUCER_CLASS = "com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig"
  }
}

class SherpaOnnxWakeWordEngine(
  private val env: SherpaKwsEnvironment,
  val config: SherpaKwsConfig = SherpaKwsConfig(),
  private val clockMs: () -> Long = { System.currentTimeMillis() },
) : WakeWordEngine {
  override val mode: WakeWordEngineMode = WakeWordEngineMode.SHERPA_ONNX_KWS

  @Volatile override var isRunning: Boolean = false
    private set

  override fun checkAvailability(): WakeWordAvailability {
    if (!env.hasSherpaRuntimeClass()) {
      return WakeWordAvailability(
        ready = false,
        unavailableReason = "MISSING_SHERPA_AAR: 未放入 sherpa-onnx .aar（android/app/libs/）",
      )
    }
    if (env.findModelAssets(config.assetsDir) == null) {
      return WakeWordAvailability(
        ready = false,
        unavailableReason = "MISSING_SHERPA_MODEL: 未喺 assets/${config.assetsDir}/ 找到 .onnx 模型與 tokens.txt",
      )
    }
    return WakeWordAvailability(ready = true)
  }

  override fun start(
    onDetected: (WakeWordDetection) -> Unit,
    onError: (String) -> Unit,
  ): Boolean {
    if (isRunning) return true
    val availability = checkAvailability()
    if (!availability.ready) {
      onError(availability.unavailableReason ?: "SHERPA_UNAVAILABLE")
      return false
    }
    val modelFiles = env.findModelAssets(config.assetsDir)
    if (modelFiles == null) {
      onError("MISSING_SHERPA_MODEL: 未喺 assets/${config.assetsDir}/ 找到 .onnx 模型與 tokens.txt")
      return false
    }
    if (!env.hasRecordAudioPermission()) {
      onError("MISSING_RECORD_AUDIO_PERMISSION")
      return false
    }
    val ok = env.startKws(
      config = config,
      modelFiles = modelFiles,
      onDetected = { score, latencyMs ->
        if (!isRunning) return@startKws
        onDetected(
          WakeWordDetection(
            mode = mode,
            keyword = config.wakePhrase,
            score = score,
            detectLatencyMs = latencyMs,
            detectedAtMs = clockMs(),
          ),
        )
      },
      onError = { err ->
        isRunning = false
        onError(err)
      },
    )
    isRunning = ok
    return ok
  }

  override fun stop() {
    isRunning = false
    runCatching { env.stopKws() }
  }
}
