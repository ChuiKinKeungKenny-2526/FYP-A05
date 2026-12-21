package com.hkparking.copilot.hotword

import com.hkparking.copilot.NativeConfig
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL

data class HotwordModelFile(
  val name: String,
  val url: String,
)

sealed class HotwordModelStatus {
  object Missing : HotwordModelStatus()
  data class Downloading(val progress: Double, val downloadedBytes: Long, val totalBytes: Long) : HotwordModelStatus()
  object Ready : HotwordModelStatus()
  data class Error(val message: String) : HotwordModelStatus()
}

/**
 * 熱詞模型（sherpa-onnx streaming 粵語 paraformer int8）：
 * - 首次啟用先下載到 app 私有目錄（filesDir/hotword-model），之後全離線。
 * - 逐個檔寫 .part 再 atomic rename；失敗唔會污染已完成檔案。
 * - 下載器嘅 openStream 可注入，方便 JVM 單測（唔使真上網）。
 */
class HotwordModelManager(
  private val dir: File,
  private val files: List<HotwordModelFile> = defaultFiles(),
  private val openStream: (String) -> InputStream = ::defaultOpenStream,
  private val onStatus: (HotwordModelStatus) -> Unit = {},
  private val expectedBytes: Map<String, Long> = NativeConfig.HOTWORD_MODEL_EXPECTED_BYTES,
) {
  @Volatile private var cancelled = false
  private val lock = Any()

  fun modelDir(): File = dir

  fun encoderFile(): File = File(dir, encoderName())
  fun decoderFile(): File = File(dir, decoderName())
  fun tokensFile(): File = File(dir, "tokens.txt")

  fun isReady(): Boolean = requiredFileNames().all { name ->
    val f = File(dir, name)
    f.isFile && f.length() > 0L
  }

  fun status(): HotwordModelStatus = when {
    isReady() -> HotwordModelStatus.Ready
    else -> HotwordModelStatus.Missing
  }

  /** 同步下載（呼叫者放喺背景執行緒）。成功回 true。 */
  fun downloadBlocking(): Boolean {
    cancelled = false
    val targets = requiredFileNames()
    val totalExpected = expectedBytes.values.sum().coerceAtLeast(1L)
    var completedBytes = 0L
    try {
      dir.mkdirs()
      if (!dir.isDirectory) throw IOException("model_dir_unavailable")
      // 已存在的完整檔案可以跳過（重試唔使由頭下載）。
      for (file in files) {
        if (cancelled) return false
        val target = File(dir, file.name)
        val expected = expectedBytes[file.name] ?: 0L
        if (target.isFile && target.length() > 0L && (expected <= 0L || target.length() == expected)) {
          completedBytes += target.length().coerceAtLeast(if (expected > 0L) 0L else 1L)
          onStatus(HotwordModelStatus.Downloading(progress(completedBytes, totalExpected), completedBytes, totalExpected))
          continue
        }
        runCatching { android.util.Log.i("HotwordModel", "GET ${file.name} (${file.url})") }
        val part = File(dir, "${file.name}.part")
        if (part.exists()) part.delete()
        var downloaded = 0L
        openStream(file.url).use { input ->
          part.outputStream().buffered().use { output ->
            downloaded = copyWithProgress(input, output, completedBytes, totalExpected)
          }
        }
        if (cancelled) {
          runCatching { part.delete() }
          return false
        }
        if (downloaded <= 0L) throw IOException("empty_download:${file.name}")
        if (expected > 0L && downloaded != expected) {
          runCatching { part.delete() }
          throw IOException("size_mismatch:${file.name}:$downloaded!=$expected")
        }
        if (target.exists()) target.delete()
        if (!part.renameTo(target)) throw IOException("rename_failed:${file.name}")
        completedBytes += if (expected > 0L) downloaded else 0L
      }
      if (cancelled) return false
      if (!isReady()) throw IOException("incomplete_model_dir")
      onStatus(HotwordModelStatus.Ready)
      return true
    } catch (e: Throwable) {
      if (cancelled) return false
      runCatching {
        android.util.Log.w("HotwordModel", "download failed reason=${e.javaClass.simpleName} msg=${e.message}", e)
      }
      onStatus(HotwordModelStatus.Error(e.message ?: e.javaClass.simpleName))
      return false
    }
  }

  fun cancel() {
    cancelled = true
  }

  private fun progress(done: Long, total: Long): Double =
    if (total <= 0L) 0.0 else (done.toDouble() / total.toDouble()).coerceIn(0.0, 1.0)

  private fun copyWithProgress(
    input: InputStream,
    output: OutputStream,
    alreadyDone: Long,
    totalExpected: Long,
  ): Long {
    val buf = ByteArray(64 * 1024)
    var downloaded = 0L
    var lastPercent = -1
    while (true) {
      if (cancelled) return downloaded
      val n = input.read(buf)
      if (n < 0) break
      output.write(buf, 0, n)
      downloaded += n
      val done = alreadyDone + downloaded
      val percent = ((done * 100L) / totalExpected).toInt().coerceIn(0, 100)
      if (percent != lastPercent) {
        lastPercent = percent
        onStatus(HotwordModelStatus.Downloading(progress(done, totalExpected), done, totalExpected))
      }
    }
    output.flush()
    return downloaded
  }

  companion object {
    fun encoderName(): String = NativeConfig.HOTWORD_MODEL_ENCODER_FILE
    fun decoderName(): String = NativeConfig.HOTWORD_MODEL_DECODER_FILE
    fun tokensName(): String = "tokens.txt"

    fun requiredFileNames(): List<String> = listOf(encoderName(), decoderName(), tokensName())

    fun defaultFiles(): List<HotwordModelFile> = listOf(
      HotwordModelFile(encoderName(), NativeConfig.HOTWORD_MODEL_BASE_URL + encoderName()),
      HotwordModelFile(decoderName(), NativeConfig.HOTWORD_MODEL_BASE_URL + decoderName()),
      HotwordModelFile(tokensName(), NativeConfig.HOTWORD_MODEL_BASE_URL + tokensName()),
    )

    private fun defaultOpenStream(url: String): InputStream {
      val conn = (URL(url).openConnection() as HttpURLConnection).apply {
        instanceFollowRedirects = true
        connectTimeout = 30_000
        readTimeout = 60_000
        setRequestProperty("User-Agent", "HkParkingCopilot/2.0")
      }
      val code = conn.responseCode
      runCatching { android.util.Log.i("HotwordModel", "HTTP $code ${conn.url} len=${conn.contentLengthLong}") }
      if (code !in 200..299) {
        conn.disconnect()
        throw IOException("http_$code")
      }
      return conn.inputStream
    }
  }
}
