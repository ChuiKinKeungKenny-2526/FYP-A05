package com.hkparking.copilot.sim

data class FixtureHttpResult(
  val statusCode: Int = 200,
  val bodyJson: String = "",
  val timedOut: Boolean = false,
  val networkError: Boolean = false,
  val retryAfterSeconds: Long? = null,
)

// SIM: debug source set only
class FixtureApiTransport(
  fixtureLoader: (String) -> String? = { name -> loadMockFile(name) },
) {
  private var fixtureLoader: (String) -> String? = fixtureLoader
  var fixtureName: String = DEFAULT_FIXTURE
    private set
  var delayMs: suspend (Long) -> Unit = {}
  var postCount: Int = 0
    private set
  var lastPath: String = ""
    private set
  internal val recommendBodies = mutableListOf<String>()
  internal val postBodies = mutableListOf<Pair<String, String>>()
  private var networkFail = false
  private var remaining429Count: Int = 0
  private var recommendOverride: String? = null
  private var lockFullArmed: Boolean = false
  private var scarcityArmed: Boolean = false
  private var scarcityExpandFixture: String? = null
  private var tripReportUnconfirmedArmed: Boolean = false
  private var fixtureLockRevision: Long = 0

  fun setFixtureName(name: String) {
    fixtureName = name
  }

  internal var customFixtureLoader: Boolean = false

  fun setFixtureLoader(loader: (String) -> String?) {
    customFixtureLoader = true
    val fallback = fixtureLoader
    fixtureLoader = { name -> loader(name) ?: fallback(name) }
  }

  fun setNetworkFail(failed: Boolean) {
    networkFail = failed
  }

  fun forceRateLimit(count: Int = 1) {
    remaining429Count = if (count > 0) count else 0
    if (remaining429Count > 0) fixtureName = RATE_LIMIT_FIXTURE
  }

  fun armRecommendFixture(name: String) {
    recommendOverride = name
    scarcityArmed = false
    scarcityExpandFixture = null
    fixtureName = name
  }

  fun armScarcity(expandFixture: String) {
    recommendOverride = null
    scarcityArmed = true
    scarcityExpandFixture = expandFixture
    fixtureName = SCARCITY_AWAIT_FIXTURE
  }

  fun armLockFull() {
    lockFullArmed = true
    fixtureName = LOCK_FULL_FIXTURE
  }

  fun armTripReportUnconfirmed() {
    tripReportUnconfirmedArmed = true
  }

  fun reset() {
    fixtureName = DEFAULT_FIXTURE
    networkFail = false
    remaining429Count = 0
    postCount = 0
    lastPath = ""
    recommendOverride = null
    lockFullArmed = false
    scarcityArmed = false
    scarcityExpandFixture = null
    tripReportUnconfirmedArmed = false
    fixtureLockRevision = 0
    recommendBodies.clear()
    postBodies.clear()
    delayMs = {}
  }

  fun postSync(path: String, bodyJson: String): FixtureHttpResult {
    postCount += 1
    lastPath = path
    postBodies += path to bodyJson
    if (path.contains("recommend")) recommendBodies += bodyJson
    if (networkFail) {
      return FixtureHttpResult(statusCode = 0, timedOut = true, networkError = true)
    }
    if (remaining429Count > 0) {
      remaining429Count -= 1
      val raw = fixtureLoader(RATE_LIMIT_FIXTURE)
      val body = raw ?: RATE_LIMIT_BODY
      return FixtureHttpResult(
        statusCode = 429,
        bodyJson = body,
        retryAfterSeconds = parseRetryAfterSeconds(body),
      )
    }
    if (lockFullArmed && path.contains("commit")) {
      lockFullArmed = false
      val raw = fixtureLoader(LOCK_FULL_FIXTURE).orEmpty()
      return FixtureHttpResult(statusCode = 409, bodyJson = raw)
    }
    val override = recommendOverride
    if (override != null && path.contains("recommend")) {
      recommendOverride = null
      fixtureName = DEFAULT_FIXTURE
      return FixtureHttpResult(statusCode = 200, bodyJson = fixtureLoader(override).orEmpty())
    }
    if (scarcityArmed && path.contains("recommend")) {
      if (!bodyJson.contains("\"expand_scarcity\":true")) {
        return FixtureHttpResult(statusCode = 200, bodyJson = fixtureLoader(SCARCITY_AWAIT_FIXTURE).orEmpty())
      }
      val expandFixture = scarcityExpandFixture ?: SCARCITY_EMPTY_FIXTURE
      scarcityArmed = false
      scarcityExpandFixture = null
      fixtureName = DEFAULT_FIXTURE
      return FixtureHttpResult(statusCode = 200, bodyJson = fixtureLoader(expandFixture).orEmpty())
    }
    if (path.contains("session/commit")) {
      fixtureLockRevision += 1
      val epoch = intField(bodyJson, "destination_epoch") ?: 0
      val session = stringField(bodyJson, "session_id").orEmpty()
      return FixtureHttpResult(
        statusCode = 200,
        bodyJson = "{\"status\":\"COMMITTED\",\"session_id\":\"$session\",\"contract_version\":2," +
          "\"destination_epoch\":$epoch,\"lock_revision\":$fixtureLockRevision,\"lock_id\":\"fx_$fixtureLockRevision\"}",
      )
    }
    if (path.contains("session/release")) {
      val reason = stringField(bodyJson, "reason").orEmpty()
      val status = if (reason == "DESTINATION_CHANGED") "ACTIVE" else reason
      return FixtureHttpResult(statusCode = 200, bodyJson = "{\"status\":\"$status\",\"released\":true}")
    }
    if (path.contains("sync/outbox") || path.contains("/sync/")) {
      val raw = fixtureLoader(SYNC_CONFIRMED_FIXTURE) ?: """{"status":"OK","ratable":true}"""
      return FixtureHttpResult(statusCode = 200, bodyJson = raw)
    }
    if (path.contains("trip-report")) {
      if (tripReportUnconfirmedArmed) {
        tripReportUnconfirmedArmed = false
        val raw = fixtureLoader(TRIP_REPORT_409_FIXTURE)
          ?: """{"status":"CONFLICT","reason":"NOT_RATABLE"}"""
        return FixtureHttpResult(statusCode = 409, bodyJson = raw)
      }
      val raw = fixtureLoader(TRIP_REPORT_OK_FIXTURE) ?: """{"status":"OK"}"""
      return FixtureHttpResult(statusCode = 200, bodyJson = raw)
    }
    val raw = fixtureLoader(fixtureName)
    return FixtureHttpResult(statusCode = 200, bodyJson = raw ?: LANGHAM_BODY)
  }

  companion object {
    const val DEFAULT_FIXTURE = "recommend_success_langham.json"
    const val RATE_LIMIT_FIXTURE = "recommend_rate_limited_429.json"
    const val STALE_FIXTURE = "recommend_meter_stale.json"
    const val DEGRADED_FIXTURE = "recommend_source_degraded.json"
    const val LOW_WATERMARK_FIXTURE = "recommend_low_watermark.json"
    const val CROWD_FLAG_FIXTURE = "recommend_crowd_yellow_flag.json"
    const val SCARCITY_AWAIT_FIXTURE = "recommend_scarcity_await_reply.json"
    const val SCARCITY_EXPANDED_FIXTURE = "recommend_scarcity_expanded.json"
    const val SCARCITY_EMPTY_FIXTURE = "recommend_empty_expand.json"
    const val LOCK_FULL_FIXTURE = "commit_lock_full_409.json"
    const val SYNC_CONFIRMED_FIXTURE = "sync_driver_confirmed.json"
    const val TRIP_REPORT_409_FIXTURE = "trip_report_409_unconfirmed.json"
    const val TRIP_REPORT_OK_FIXTURE = "sync_driver_confirmed.json"
    const val TWO_INDOOR_FIXTURE = "recommend_success_two_indoor.json"
    private const val RATE_LIMIT_BODY = "{\"status\":\"RATE_LIMITED\"}"
    private const val LANGHAM_BODY =
      "{\"status\":\"SUCCESS\",\"cards\":[{\"carpark_id\":\"langham\",\"name\":\"朗豪坊\",\"spoken_cue\":\"前方首選朗豪坊停車場\"}]}"
    private val RETRY_AFTER_PATTERN = Regex("\"retry_after_seconds\"\\s*:\\s*(\\d+)")

    fun parseRetryAfterSeconds(body: String): Long? {
      return RETRY_AFTER_PATTERN.find(body)?.groupValues?.get(1)?.toLongOrNull()
    }

    fun loadMockFile(name: String): String? {
      val candidates = listOf(
        java.io.File("src/debug/assets/mock/$name"),
        java.io.File("app/src/debug/assets/mock/$name"),
        java.io.File("android/app/src/debug/assets/mock/$name"),
      )
      return candidates.firstOrNull { it.isFile }?.readText()
    }

    fun stringField(json: String, key: String): String? {
      return Regex(""""$key"\s*:\s*"([^"]*)"""").find(json)?.groupValues?.get(1)
    }

    fun intField(json: String, key: String): Int? {
      return Regex(""""$key"\s*:\s*(-?\d+)""").find(json)?.groupValues?.get(1)?.toIntOrNull()
    }
  }
}
