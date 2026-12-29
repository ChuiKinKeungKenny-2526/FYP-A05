package com.hkparking.copilot.voice

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import com.hkparking.copilot.BuildConfig
import com.hkparking.copilot.NativeConfig
import java.lang.reflect.Proxy

interface PorcupineEnvironment {
  fun accessKey(): String
  fun hasKeywordAsset(assetPath: String): Boolean
  fun hasPorcupineRuntimeClass(): Boolean
  fun hasRecordAudioPermission(): Boolean
  fun startPorcupine(
    accessKey: String,
    assetPath: String,
    onDetected: (score: Double?, detectLatencyMs: Long) -> Unit,
    onError: (String) -> Unit,
  ): Boolean
  fun stopPorcupine()
}

/**
 * Optional reflection-based adapter for Picovoice Porcupine so the project compiles and passes
 * unit tests in CI without bundling proprietary `.aar`, `.ppn` files, or AccessKeys.
 */
class AndroidPorcupineEnvironment(
  private val contextProvider: () -> Context?,
  private val runtimeKeyProvider: () -> String = { "" },
  private val buildConfigKeyProvider: () -> String = { BuildConfig.PICOVOICE_ACCESS_KEY },
) : PorcupineEnvironment {
  @Volatile private var managerHandle: Any? = null

  override fun accessKey(): String {
    val runtimeKey = runtimeKeyProvider().trim()
    if (runtimeKey.isNotEmpty()) return runtimeKey
    return runCatching { buildConfigKeyProvider().trim() }.getOrDefault("")
  }

  override fun hasKeywordAsset(assetPath: String): Boolean {
    val ctx = contextProvider() ?: return false
    return runCatching {
      ctx.assets.open(assetPath).use { true }
    }.getOrDefault(false)
  }

  override fun hasPorcupineRuntimeClass(): Boolean = runCatching {
    Class.forName(PORCUPINE_MANAGER_CLASS)
    true
  }.getOrDefault(false)

  override fun hasRecordAudioPermission(): Boolean {
    val ctx = contextProvider() ?: return false
    return runCatching {
      ctx.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
    }.getOrDefault(false)
  }

  override fun startPorcupine(
    accessKey: String,
    assetPath: String,
    onDetected: (score: Double?, detectLatencyMs: Long) -> Unit,
    onError: (String) -> Unit,
  ): Boolean {
    val ctx = contextProvider()
    if (ctx == null) {
      onError("MISSING_CONTEXT")
      return false
    }
    stopPorcupine()
    return runCatching {
      val managerClass = Class.forName(PORCUPINE_MANAGER_CLASS)
      val builderClass = Class.forName(PORCUPINE_BUILDER_CLASS)
      val callbackClass = Class.forName(PORCUPINE_CALLBACK_CLASS)
      val builder = builderClass.getDeclaredConstructor().newInstance()
      builderClass.getMethod("setAccessKey", String::class.java).invoke(builder, accessKey)
      builderClass.getMethod("setKeywordPath", String::class.java).invoke(builder, assetPath)
      val callback = Proxy.newProxyInstance(
        callbackClass.classLoader,
        arrayOf(callbackClass),
      ) { _, method, args ->
        if (method.name == "invoke") {
          val keywordIndex = (args?.firstOrNull() as? Number)?.toInt() ?: -1
          if (keywordIndex >= 0) {
            onDetected(1.0, 0L)
          }
        }
        null
      }
      val manager = builderClass
        .getMethod("build", Context::class.java, callbackClass)
        .invoke(builder, ctx.applicationContext ?: ctx, callback)
      managerClass.getMethod("start").invoke(manager)
      managerHandle = manager
      true
    }.getOrElse { err ->
      managerHandle = null
      onError("PORCUPINE_START_FAILED:${err.cause?.javaClass?.simpleName ?: err.javaClass.simpleName}")
      false
    }
  }

  override fun stopPorcupine() {
    val handle = managerHandle ?: return
    managerHandle = null
    runCatching { handle.javaClass.getMethod("stop").invoke(handle) }
    runCatching { handle.javaClass.getMethod("delete").invoke(handle) }
  }

  companion object {
    const val PORCUPINE_MANAGER_CLASS = "ai.picovoice.porcupine.PorcupineManager"
    const val PORCUPINE_BUILDER_CLASS = "ai.picovoice.porcupine.PorcupineManager\$Builder"
    const val PORCUPINE_CALLBACK_CLASS = "ai.picovoice.porcupine.PorcupineManagerCallback"
  }
}

class PorcupineWakeWordEngine(
  private val env: PorcupineEnvironment,
  private val assetPath: String = NativeConfig.WAKE_PORCUPINE_ASSET_PATH,
  private val clockMs: () -> Long = { System.currentTimeMillis() },
) : WakeWordEngine {
  override val mode: WakeWordEngineMode = WakeWordEngineMode.PICOVOICE_PORCUPINE

  @Volatile override var isRunning: Boolean = false
    private set

  override fun checkAvailability(): WakeWordAvailability {
    if (env.accessKey().isBlank()) {
      return WakeWordAvailability(
        ready = false,
        unavailableReason = "MISSING_ACCESS_KEY: 未設定 PICOVOICE_ACCESS_KEY（android/local.properties）",
      )
    }
    if (!env.hasKeywordAsset(assetPath)) {
      return WakeWordAvailability(
        ready = false,
        unavailableReason = "MISSING_KEYWORD_ASSET: 未找到 $assetPath",
      )
    }
    if (!env.hasPorcupineRuntimeClass()) {
      return WakeWordAvailability(
        ready = false,
        unavailableReason = "MISSING_PORCUPINE_SDK: 未放入 Picovoice Porcupine .aar",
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
      onError(availability.unavailableReason ?: "PORCUPINE_UNAVAILABLE")
      return false
    }
    if (!env.hasRecordAudioPermission()) {
      onError("MISSING_RECORD_AUDIO_PERMISSION")
      return false
    }
    val ok = env.startPorcupine(
      accessKey = env.accessKey(),
      assetPath = assetPath,
      onDetected = { score, latencyMs ->
        if (!isRunning) return@startPorcupine
        onDetected(
          WakeWordDetection(
            mode = mode,
            keyword = NativeConfig.WAKE_PHRASE,
            score = score ?: 1.0,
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
    runCatching { env.stopPorcupine() }
  }
}
