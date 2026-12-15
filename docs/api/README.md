# docs/api — 客戶端 REST 範例（Step 3.5／SC-018）

呢個目錄係**畀雲端組同 stub server 用嘅範例**，唔係 App 讀嘅 fixture。
App debug 版 fixture 仍然喺 `android/app/src/debug/assets/mock/`（Step22b 鎖死 14 個檔，所以範例唔放嗰度）。

- 現況以 repo 為準。請求／回應以 Dart `lib/core/net/api_client.dart`（送出）同 `lib/core/net/api_responses.dart`（解析）為準。Kotlin `android/app/src/main/kotlin/com/hkparking/copilot/net/ApiClient.kt` 只係原生殘留。
- Response 範例盡量直接抄 debug mock；mock 冇嘅，就用 `FixtureApiTransport` 嘅預設 body `{"status":"OK"}`，並標明 **OPEN QUESTION**。
- 機讀版本：`openapi.yaml`（最少限度，只寫 App 真係用到嘅嘢）。

## 共通

| 項目 | 值 |
|------|----|
| Method | 全部 `POST` |
| Header | `X-Internal-API-Key: <key>`、`Content-Type: application/json`、`Accept: application/json` |
| Base URL | 建置設定 `HKP_API_BASE_URL`（必須 `https://`；debug 只准 `http://localhost`／`127.0.0.1`／`10.0.2.2`） |
| 成功 | App 視 **HTTP 200..299** 為成功（`ApiClient.isOk`，RT-7／SC-018）。recommend-and-route 成功仍須可解析 JSON body。**請伺服器優選回 200**（201／204 亦可）。 |
| 逾時 | 每次請求總時限 `API_TIMEOUT_MS` = 2500 ms |
| 重定向 | App 唔跟 3xx，當失敗 |

## 端點同範例檔

| 端點 | Request | Response | App 讀咩 |
|------|---------|----------|----------|
| `/v1/recommend-and-route` | `recommend-and-route.request.json` | `recommend-and-route.response.200.json`（= `recommend_success_langham.json`）；`recommend-and-route.response.429.json`（= `recommend_rate_limited_429.json`） | 完整 body（見 03 §2.1） |
| `/v1/session/commit` | `session-commit.request.json` | `session-commit.response.200.json`（合約 v2；見下面備註）；`session-commit.response.409.json`（= `commit_lock_full_409.json`） | 200 讀 `lock_revision`（冇就當舊後端）；409 讀頂層 `spoken_cue` |
| `/v1/session/release` | `session-release.request.json` | `session-release.response.200.json`（跟 `server/main.py` 同 `lock_policy._release_result`） | HTTP 成功即成功；body 欄位見備註 |
| `/v1/sync/outbox` | `sync-outbox.request.json` | `sync-outbox.response.200.json`（= `sync_driver_confirmed.json`） | 只睇 status code |
| `/v1/feedback/crowd-report` | `crowd-report.request.json` | `crowd-report.response.200.json`（**OPEN QUESTION**） | 只睇 status code |
| `/v1/feedback/trip-report` | `trip-report.request.json` | `trip-report.response.200.json`（= `sync_driver_confirmed.json`，fixture 共用）；`trip-report.response.409.json`（= `trip_report_409_unconfirmed.json`） | 只睇 status code；404／409 靜默 |

## 備註

- `timestamp`／`client_timestamp`／`trip_timestamp`：Unix **秒**（整數）。
- recommend 回應嘅 `source_snapshot_ts`／`processed_at`／`server_now`：spec 03 寫 int（Unix 秒），但 mock 同 App parser 用 ISO-8601 字串（`+08:00`）。App 收到 int 唔會死，只係當空字串。**OPEN QUESTION**。
- `crowd-report.request.json` 嘅 `report_type`：global §10.7 只有一個例子 `BLOCKED_OCCUPIED`，完整值集未定義；App 而家亦冇任何地方會送 crowd-report；範例用 `OPEN_QUESTION_REPORT_TYPE` 佔位。**OPEN QUESTION**。
- `trip-report` HTTP body 只得 `session_id`、`trip_timestamp`、`feedback`。`feedback` 內 `rating_tag` 取 `GOOD`／`OK`／`BAD`，`perk_status_tag` 取 `VALID`／`INVALID`／`NONE`，`perk_notes` 最多 140。呢三項由 App 送出前檢查。`carpark_id` 唔入 body，雲端亦唔會當佢係已核對身份。`photo_url` 冇呼叫方；若呼叫方傳入，App 拒絕送出，唔會靜默丟棄。反饋失敗唔會自動補送。`main` 嘅 `submit_trip_report` 會驗證 feedback 內容，並拒絕同一 session 重複提交。官方映像 pin `dest-15aab20`（commit `15aab20`）未有呢兩項檢查。香港午夜截止仍然未做。本輪冇打 GCP，唔宣稱正在跑嘅 revision 已經係 `main` tip。
- `preference`：`INDOOR_ONLY`／`SMART_HYBRID`／`METERS_FOCUS`（App 必送；雲端缺省 `SMART_HYBRID`，其他值 422）。評分數值以 cloud `server/app/scoring.py` 為準。卡欄 `availability`／`commit_allowed`／`is_fallback` 由 `api_responses.dart` 讀取（見 openapi `Card`）。
- recommend 請求（`recommendAndRoute`）必送 `session_id`、`origin_lat`、`origin_lng`、`dest_lat`、`dest_lng`、`dest_name`、`preference`、`expand_scarcity`、`speech_locale`。`destination_epoch`、`session_started_at` 只喺有值時先入 body。回應解析讀頂層 `status`、`cards`、`spoken_cue`、`speech_locale`、`speech_locale_fallback`、`source_status`、`source_snapshot_ts`、`processed_at`、`server_now`、`data_age_seconds`、`await_voice_reply`。每張卡讀 `carpark_id`、`name`、`type`、`vacancies`、`distance_meters`、`fee_summary`、`spoken_cue`、`is_stale`、`availability`、`commit_allowed`、`is_fallback`，以及 `gate_lat`／`gate_lng`（冇就用 `lat`／`lng`）。`crowd_warning`、`rank_capped`、`lock_revision` 唔喺呢個解析器。
- 範例 `session_id` 只係示範字串。
- `session/commit` 同 `session/release` 範例跟 `docs/specs/03` 同 `server/`（`CommitRequest`／`ReleaseRequest`、`server/main.py`、`lock_policy.py`）。`destination_epoch` 用同目錄 `recommend-and-route.request.json` 嘅 `3`。`idempotency_key` 用 App 公式 `c{epoch}-{carpark}` → `c3-CP_LANGHAM`。commit 成功 body：`status`＝`COMMITTED`，`contract_version`＝`2`，`lock_revision` 用第一次加一後嘅 `1`，`lock_id`＝`{session_id}:{lock_revision}`，`replayed`＝`false`（非重播）。release 範例係 `PARKED_CONFIRMED`，所以帶 `lock_revision`，唔帶 `new_destination_epoch`；回應冇 `lock_id`。`openapi.yaml` 文件版 `0.3.5` 冇改；佢唔係 API 產品版（產品字串係 `server/main.py` 嘅 `2.11.0`）。
