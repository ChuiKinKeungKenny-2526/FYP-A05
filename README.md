# FYP-A05 泊車副駕

This repository contains both the Flutter / Android parking copilot app and the
cloud infrastructure plus FastAPI backend.

- App: Flutter UI and Android native services. See the App section below.
- Cloud / API: Terraform and the FastAPI service in [`server/`](./server/). See the Cloud section below.

呢個統一版本嘅起點說明，同有意保留嘅已知差距，見 [`docs/UNIFIED_BASELINE.md`](docs/UNIFIED_BASELINE.md)。官方現況同完整度見 [`docs/OFFICIAL_STATUS.md`](docs/OFFICIAL_STATUS.md)。而家用家見到同用到嘅功能，見 [`docs/USER_FUNCTIONS.md`](docs/USER_FUNCTIONS.md)。官方 apply 後備同密鑰還原見 [`docs/OFFICIAL_HANDOFF.md`](docs/OFFICIAL_HANDOFF.md)。舊分支 `完整app` 同 `feature/scheduler` 只作歷史參考。

---

# 泊車副駕

香港用車時嘅泊車副駕 App。Flutter 負責畫面同行程狀態；Android 原生 Kotlin 負責前台服務、定位、語音同平台橋。

官方交接基準係分支 `main`。2026-11-09 喺 `完整app` 做過嘅行程反饋修正、舊入口停用同文件整理已經併入官方樹；`完整app` 唔再當現況。

舊「project kit／context package」說明（`hk_parking_client_context`、`hk_parking_project_kit_v291`、`git init`、Pi／Gemini、Google Doc v2.9.1）已搬去 [`docs/archive/README_project_kit_v291.md`](docs/archive/README_project_kit_v291.md)。

## 開 App

需要 Flutter、Android SDK、Java 17。路徑同開關放喺 `android/local.properties`（gitignore），經 `android/app/build.gradle.kts` 嘅 `hkpSetting()` 讀取：Gradle `-P`，然後 `local.properties`，然後環境變數。首次設定可複製 `android/local.properties.example` 為 `android/local.properties` 再填入本機路徑同自己嘅 API Key（真檔已被 `.gitignore` 忽略，唔會上 Git）。下面只係欄位名，唔好寫真值。

- SDK：`sdk.dir`、`flutter.sdk`、`flutter.buildMode`、`flutter.versionName`、`flutter.versionCode`
- API／地圖：`HKP_API_BASE_URL`、`HKP_API_KEY`、`MAPS_API_KEY`
- 開關：`HKP_USE_REAL_API`、`HKP_USE_REAL_NAVIGATION`、`HKP_USE_SIM_LOCATION`（值用 `true` 或留空，唔好抄真 URL 或 key）
- 可選：`HKP_ACCEPTANCE_TAG`、`HKP_ACCEPTANCE_LABEL`

```text
flutter pub get
flutter run
```

debug APK：`flutter build apk --debug`。覆蓋安裝用 `adb install -r`，唔卸載、唔清資料。

## 模式

- 正常：模擬器或手機 GPS，加上 `HKP_USE_REAL_API`、`HKP_USE_REAL_NAVIGATION`。畫面標「正常｜即時數據｜Google 導航」。
- DEMO：只限 debug。本地 fixture 加真 Google 地圖重播，唔打雲端鎖位。畫面標「DEMO｜示範數據（fixture）｜Google 導航」。release 唔可以入 DEMO。

## 而家點行

行程嘅唯一真實狀態喺 Dart `TripRuntime`（`lib/app/trip_runtime.dart`、`lib/core/trip/`）。Step 0A–0B（PR #178–#179）已將 `FloatingBubbleService.kt` 瘦身為精簡 FGS + `DartBridgeRuntime` 外殼，並移除舊凍結 Kotlin 重複層（含原 `TripStateMachine.kt`、`DistanceTracker.kt`、`FloatingCardView.kt`、`ApiClient.kt`、`LocalPoiTrie.kt`、`TodayTripStore.kt` 等）；同時同步 Kotlin↔Flutter 語音／雙靜音契約（`navMuted` / `copilotMuted` SoT、自然粵語 `CANCEL`、最多 1 次重試優雅退出）。`getTodayTrips`、`confirmParkedCandidate`、`submitTripReport` 已停用，回 `LEGACY_ENTRY_DISABLED`／「舊入口已停用」。定位、語音、前台服務冇停。

2026-12-29 客戶端已合入 Step 3A–3C（PR #184–#186）以下功能（尚未通過實機／實車驗收嘅項目統一標註（待實測確認））：

- `P` 掣外框狀態與斷網自動恢復 UI 表現（PR #184：琥珀呼吸＝重試／429、灰＝離線／未就緒、綠／黃／紅實線＝新鮮空位，`onNetworkChanged(true)` 由灰自動重試）（待實測確認）。
- 推薦卡 3-Slot 高對比標籤、`+N` 抽屜與 1.5x 大字體適配（PR #184–#185：`Tier 1 Red > Tier 3 Green > Tier 2 Yellow`，最多 3 個＋`+N` 詳情抽屜；`ParkingDeck` `textScaler` 修正；另含禮貌詞排除「唔好意思」與 23 組粵語 STT 同音校正）（待實測確認）。
- 離線公共設施資料集（`assets/utility/`，7 類共 7,062 筆，`UtilityDatasetStore`）與 5 個 Demo 情境實機表現（PR #181、#185）（待實測確認）。
- 雲端語音意圖（`/v1/voice/intent`）、純雲端測試開關、兩步輕量繞路（`PENDING_CONFIRM` 10–15 秒 TTL）與 1-Slot 原目的地還原（`previousTripContext` 按鈕及語音指令）（PR #185）（待實測確認）。
- 英文 `"Hey Parking"` 3 選 1 喚醒詞（Porcupine vs Sherpa-ONNX 實機對比）與 0.2 秒開咪提示音（PR #186：互斥 `WakeWordEngineManager` 三模式 `OFF_TAP_TO_TALK`／`PICOVOICE_PORCUPINE`／`SHERPA_ONNX_KWS`，零二進制／零金鑰入倉，設定見 [`docs/wakeword_local_setup.md`](docs/wakeword_local_setup.md)；STT／TTS 期間自動暫停＋20 筆觸發遙測環形緩衝）（待實測確認）。

行程反饋 HTTP 只送：

```json
{
  "session_id": "sess-demo-0001",
  "trip_timestamp": 1792995600,
  "feedback": {
    "rating_tag": "GOOD",
    "perk_status_tag": "VALID",
    "perk_notes": ""
  }
}
```

`rating_tag` 係 `GOOD`／`OK`／`BAD`。`perk_status_tag` 係 `VALID`／`INVALID`／`NONE`。`carpark_id` 唔入呢條 body。

## 已知限制

- 行程反饋：`main` 嘅 `submit_trip_report` 會驗證 feedback 內容，並拒絕同一 session 重複提交。日常 serving 映像由 `Deploy Backend` workflow（`.github/workflows/deploy-backend.yml`）部署，見 [`docs/CICD_DESIGN.md`](docs/CICD_DESIGN.md)；`variables.tf` 嘅 legacy bootstrap pin `dest-ea9a7d6` 只係建立新環境時用，唔代表線上 revision。trip-report 仍然冇香港時間午夜截止，body 亦冇 `target_carpark_id`。
- 導航 SDK 轉彎語音跟裝置語言，App 控制唔到。App 自己嘅口播先係粵語。SDK 粵語未驗。
- release 而家用 debug 簽名（`android/app/build.gradle.kts` 嘅 release `signingConfig`）。
- `ParkingDeck` 標籤列字體縮放修正（`textScaler`）已於 PR #185 合入（推薦卡 3-Slot 高對比標籤、`+N` 抽屜與 1.5x 大字體適配（待實測確認））；其餘底欄留白及一般版面微調交 UI。
- Step 0–4 端到端 UI／實機驗收項目已統一標註（待實測確認）；BigQuery J2／J3 分析及 `DEC-027` 商場泊車優惠維持由組員負責，架構圖重繪刻意順延至 UI／實機驗收完成後處理。
- 第三次唔同停車場要明確確認。等待、逾時、殺 App 都唔會偷偷轉線；明確確認後只 commit／轉線一次。畫面確認已驗；真咪「好／唔好」未驗。
- 冇 `canListen` 時唔可以叫人開口答，改用畫面確認／取消。
- 手動結束唔等於泊妥。冇藍牙就唔會自動判斷「可能已泊入」，係已知缺口。
- 升級前已同步但未交反饋、而且冇 `confirmSyncSent` 嘅舊列，可能不能再提交。

## 文件

AI 預設先讀：

- 用家功能同狀態機邊界：`docs/USER_FUNCTIONS.md`
- 官方現況同完整度：`docs/OFFICIAL_STATUS.md`
- 統一起點：`docs/UNIFIED_BASELINE.md`
- 目標設計藍圖（只作目標設計對照、唔係現況）：[`docs/TARGET_ARCHITECTURE.md`](docs/TARGET_ARCHITECTURE.md)
- 目標同現況對照（只作目標設計對照、唔係現況）：[`docs/TARGET_VS_CURRENT.md`](docs/TARGET_VS_CURRENT.md)
- 目標組件同連線（只作目標設計對照、唔係現況）：[`docs/TARGET_ARCHITECTURE_COMPONENTS.md`](docs/TARGET_ARCHITECTURE_COMPONENTS.md)
- 英文 `"Hey Parking"` 本機喚醒詞設定（零二進制／零金鑰入倉）：[`docs/wakeword_local_setup.md`](docs/wakeword_local_setup.md)

以下三份只作歷史參考，唔再列入 AI 預設讀檔清單。檔案保留，唔刪：

- `docs/HANDOFF_SHORT.md`
- `docs/REAL_MODE_HANDOFF.md`
- `docs/CODE_MAP.md`

- API 樣本：`docs/api/`
- 規格：`docs/specs/`（v2.9.1 正文保留，文首或相關段有 2026-11-09 更正）

---

# FYP-A05

Cloud infrastructure and the core FastAPI service for the Hong Kong parking
voice copilot.

## Backend API

The API source is in [`server/`](./server/). It implements:

- `POST /v1/recommend-and-route`
- `POST /v1/session/commit`
- `POST /v1/session/release`
- `POST /v1/sync/outbox`
- `POST /v1/feedback/crowd-report`
- `POST /v1/feedback/trip-report`
- `POST /v1/voice/intent` (Step 2, PR #182–#183: "Python Sandwich" router — Layer 1 deterministic Cantonese rules → Layer 2 Gemini Decision 2 / 3.1 Flash-Lite → Layer 3 utility lookup from staged `assets/utility/` + on-demand HA A&E wait time with 300s cache + fixed Cantonese TTS templates; Docker build stages `assets/utility/`)

Step 4 (PR #187–#189) integrates `OsrmClient` against the private Hong Kong OSRM Cloud Run service (`osrm-hk-service`), with Haversine fallback and `distance_source`. Live status: `backend-ai-service`（`OSRM_ENABLED=true` 與 `VOICE_CLOUD_ENABLED=true` 已啟用，端到端實車／實機表現）（待實測確認）.

All API routes require `X-Internal-API-Key`. The key is a client identifier,
not a security boundary. The service uses Cloud Run's public `run.app` URL and
does not have Cloud Armor rate limiting; `/health` is intentionally
unauthenticated for the Cloud Run health check.

Firestore collections, fields, indexes, TTL policies, and access controls are
documented in [DATABASE.md](./DATABASE.md). The collection creation plan is
in [DATABASE_TABLE_PLAN.md](./DATABASE_TABLE_PLAN.md), with a collection and
relationship reference in [database_table.txt](./database_table.txt).

### Local development

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r server/requirements.txt
export INTERNAL_API_KEY=local-development-key
export PROJECT_ID=your-gcp-project
export GCS_STATE_BUCKET=your-snapshot-bucket
uvicorn main:app --app-dir server --reload
```

Local Firestore/GCS access uses Application Default Credentials. Do not put
credentials or API keys in source files or `.tfvars`.

### Snapshot and POI data required

The API expects `manifest.json` in the configured state bucket:

```json
{
  "regions": {
    "KE": { "object": "regions/KE/snapshot.json" }
  }
}
```

Each referenced snapshot must contain `region_id`, timezone-aware
`source_snapshot_ts`, timezone-aware `processed_at`, `source_status` (`ok` or
`degraded`), and a `carparks` array. Each carpark has `carpark_id`, `name`,
`type`, `lat`, `lng`, `vacancies` (`-1` means unknown), and optional
`fee_summary`, `is_open`, and `region_id`.

`server/assets/hk_poi_master.json` currently contains no POIs because the
specified Hong Kong POI master was not included. Supply records with
`poi_id`, `name`, `aliases`, `lat`, and `lng` before enabling name-only
destination resolution. Scheduled ingestion (`parking-data-ingest --with-history --with-context`) covers TD car parks, TD parking meters, history snapshots, and context signals. Step 1 (PR #181) adds a monthly GitHub Actions workflow (`update-utility-datasets.yml`) generating 7 HK utility datasets under `assets/utility/` (7,062 records: EV chargers, public toilets with petrol pairing ≤500m, petrol stations, LPG stations, GPA carparks, CARE AED with `street_level` priority, HA A&E hospitals) plus `manifest.json`. The API does not fabricate data
when the manifest is missing and returns `503` instead.
Name-only destination requests also return `503` until the POI file is seeded.
The commit endpoint reads the latest GCS vacancy value before opening the
Firestore transaction because Firestore cannot transact on GCS objects; the
transaction then checks active Firestore locks and writes the session lock.

### Real vacancy ingest (TD)

`server/app/ingest/td_carpark.py` turns the Transport Department open-data
car park feeds into one citywide region snapshot. It uses no AI and needs no API key.

- Sources (env-overridable `TD_VACANCY_URL` / `TD_INFO_URL`):
  `https://resource.data.one.gov.hk/td/carpark/vacancy_all.json` (≈1 min updates, ETag)
  and `https://resource.data.one.gov.hk/td/carpark/basic_info_all.json` (names, WGS84 coords).
- Mapping: `carpark_id=park_id`, `name=name_tc`, lat/lng from basic info (rows outside the
  HK bbox are dropped). Private car (`P`) + `HOURLY` only: type `A` → count, `B` with 0 → 0,
  otherwise `-1`; `C` → `is_open=false`, `-1`; per-carpark `lastupdate` older than 30 min → `-1`.
  Per-carpark `region_id` = district (e.g. `KWUN_TONG`); the snapshot region is `HK_TD`, and
  `source_snapshot_ts` = the feed's `Last-Modified`. `source_status` is `degraded` when fewer
  than 300 car parks map, or after 3 consecutive fetch failures (the last snapshot is kept, and
  the API marks it stale after 600 s anyway).
- Writes: immutable `regions/HK_TD/snapshots/*.json` objects and a shared `manifest.json`
  containing the current region pointers, ETags, failure counts and refresh lease.
  A 304 or unchanged body keeps the existing region object; the manifest's check time still advances.
  The CLI uses the same generation-guarded publication protocol as the API's on-demand refresh.
  `INCLUDE_DEMO_REGION=1` adds `MK_DEMO` when its seed object exists.
- Run:

```sh
cd server && python -m app.ingest.td_carpark --dry-run --out /tmp/s.json   # no GCS
bash scripts/run_ingest_once.sh [gs://bucket]                             # writes + lists bucket
```

  `scripts/upload_demo_seed.sh` no longer replaces a real (`is_demo: false`) manifest unless
  `FORCE_DEMO=1`. Without that flag it refreshes only `regions/MK_DEMO/snapshot.json`.
- Scheduled ingestion is opt-in; see the next section. Without scheduling or enabled on-demand
  refresh, data becomes stale after the last manual run.

### Scheduled downloads: car parks and parking meters

`ingestion.tf` defines **two Cloud Scheduler triggers and one Cloud Run Job**, running both
sources on these non-overlapping schedules in `Asia/Hong_Kong`:

| Time window | Interval | Cron |
|---|---|---|
| 07:00-23:45 | Every 15 minutes | `*/15 7-23 * * *` |
| 00:00-06:00 | Every 60 minutes on the hour | `0 0-6 * * *` |

The overnight trigger runs at 00:00, 01:00, …, 06:00; the daytime trigger runs
every 15 minutes from 07:00 to 23:45. Total: 75 executions per day (68 daytime
and 7 overnight) in `Asia/Hong_Kong`. A separate scheduler
(`hkparking-secret-backup`) runs daily at 02:00 for secret backups.
These schedules control the ingestion job only; enabled API on-demand refresh can still
fetch more frequently, including overnight.

The job reuses the
`server/` image, overriding its API startup command with
`python -m app.ingest.td_carpark --with-history --with-context` and
`METER_REFRESH_ENABLED=true`. Raw feed archiving (`--archive-raw`) is disabled
in the current job. It uses dedicated service accounts: the job can read/write
the snapshot bucket, while the scheduler can only invoke this job. No API key or
application secrets are needed.

Each execution downloads these four complete feeds without conditional requests
and feeds them into the history and context snapshot processors. The current
job does not pass `--archive-raw`, so it does not write raw feed copies; the
table shows where archived copies would go if raw archiving were enabled (run
IDs contain a UTC timestamp and a random suffix):

| Feed | URL | GCS object |
|---|---|---|
| Car park vacancies | https://resource.data.one.gov.hk/td/carpark/vacancy_all.json | `raw/td_carpark/<run-id>/vacancy_all.json` |
| Car park basic information | https://resource.data.one.gov.hk/td/carpark/basic_info_all.json | `raw/td_carpark/<run-id>/basic_info_all.json` |
| Meter occupancy | https://resource.data.one.gov.hk/td/psiparkingspaces/occupancystatus/occupancystatus.csv | `raw/td_meters/<run-id>/occupancystatus.csv` |
| Meter spaces | https://resource.data.one.gov.hk/td/psiparkingspaces/spaceinfo/parkingspaces.csv | `raw/td_meters/<run-id>/parkingspaces.csv` |

The same downloaded responses feed the existing snapshot processor, without downloading twice:

- Processed objects: `regions/HK_TD/snapshots/*.json` and `regions/HK_TD_METERS/snapshots/*.json`.
- `manifest.json` points to the latest published objects; do not assume fixed snapshot filenames.
- Existing immutable metadata caches remain under `static/td_info/` and `static/td_meter_spaces/`.
- Unchanged dynamic feeds do not create new processed snapshots.
- If raw archiving is enabled in a future image, it happens before the shared refresh
  lease/backoff checks, so another writer can cause snapshot publication to be skipped even
  after this execution archives its raw feeds.
- Download failures are included in structured logs and produce a nonzero job exit code.
  Other successfully downloaded feeds are retained and independent sources can still publish.
  Failed storage writes fail the job. When raw archiving is enabled, raw data is saved before
  parsing, including malformed feeds.
- Neither Scheduler nor the job retries failed executions automatically; the next scheduled run
  tries again. Scheduler success means execution was requested, not that ingestion succeeded:
  check Cloud Run Job execution status and logs.

**Historical bootstrap deployment (manual; the current job is already live):**

For the shared project, ingestion is already enabled in `ci/terraform-ci.tfvars`
(`ingestion_enabled = true` with a pinned `ingestion_image`); changes go through
the official `apply.yml` flow described below. The steps here are only for
standing up a separate project:

1. Complete the existing-resource import first, keeping `ingestion_enabled = false`.
   Follow [the live-sync procedure](docs/TERRAFORM_LIVE_SYNC.md); do not apply a fresh-create
   plan against the existing project.
2. Build the updated `server/` image using `gcloud builds submit` (see below). Record its
   Artifact Registry digest; the old live backend image does not include raw archiving.
3. Set `ingestion_enabled = true` and `ingestion_image = "<new image URI, preferably @sha256:...>"`
   in your private `terraform.tfvars`. This image setting is independent of `backend_image`,
   so enabling ingestion does not deploy a new API image or change API traffic.
4. Run `terraform plan`, review the new job, scheduler, service accounts and IAM bindings,
   then `terraform apply`. The deployer needs permission to create those resources and
   act as the scheduler/job service accounts. The Cloud Scheduler API must be enabled.
5. Test immediately with `gcloud run jobs execute parking-data-ingest --region=asia-east2 --wait`
   (use your configured region), inspect execution logs, and check the processed snapshots
   and `manifest.json`.

The schedules start after apply. Expect 75 executions per day (68 daytime + 7 overnight).
Raw archives under `raw/`, if any (for example from older runs with `--archive-raw`), are
deleted after 7 days. The `history/` ladder is unchanged. Live snapshots, `regions/`,
`static/`, and `manifest.json` are unaffected. Cloud Run, Scheduler, network and storage
operations may incur charges. Agree on retention and monitor actual costs before leaving
this enabled long term.

## Cloud deployment

The Terraform configuration enables required Google APIs and provisions
Firestore, a private GCS snapshot bucket, Secret Manager secrets, Artifact
Registry, and a publicly reachable backend Cloud Run service. Cloud Run provides
the service's generated HTTPS `run.app` URL; no custom domain, DNS record,
external load balancer, or Cloud Armor policy is configured. It does not create
placeholder frontend or data-ingestion services.

### 1. Prepare the GCP project

The GCP project must already exist and have active billing. Install Terraform,
`gcloud`, and (for Firestore rules) Firebase CLI. Sign in as a user who can
enable APIs and create IAM bindings/resources. If your access is limited, ask
your project administrator to grant the required roles or run the deployment
with you; do not download or share a service-account key.

```sh
gcloud auth login
gcloud auth application-default login
gcloud config set project YOUR_GCP_PROJECT_ID
gcloud auth application-default set-quota-project YOUR_GCP_PROJECT_ID
gcloud billing projects describe YOUR_GCP_PROJECT_ID
```

Confirm billing is enabled. The deployer needs permission to enable project
services, create service accounts and IAM bindings, and administer Cloud Run,
Firestore, Cloud Storage, Secret Manager, Artifact Registry, and Cloud Build
resources. A project Owner can bootstrap the stack; an
administrator can instead grant narrower roles according to organization
policy.

> **The shared project was adopted into Terraform state with `import` blocks** (see
> `docs/TERRAFORM_LIVE_SYNC.md`, section 5; the one-off `imports.tf` has since been removed once the
> takeover completed). Do not follow the "create the foundation" steps below on the live project:
> use the official `apply.yml` flow, and only `terraform apply` when the plan shows only the
> intended changes.

Official apply for the shared project goes only through
`.github/workflows/apply.yml`: `workflow_dispatch` on `main`, confirm exactly
`APPLY`, then GitHub Environment `gcp-apply` approval. See
[`docs/CICD_DESIGN.md`](docs/CICD_DESIGN.md). If
`.github/workflows/official-apply-nudge.yml` or
`scripts/dispatch-official-apply.sh` fails, open
https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/workflows/apply.yml,
choose **Run workflow**, branch `main`, set confirm to exactly `APPLY`, then
**Review deployments**, select `gcp-apply`, and **Approve and deploy**.
The `terraform apply` commands later in this section are for standing up a
project you control. They are not the official apply.

Day-to-day backend releases go through the manual **Deploy Backend** workflow
(`.github/workflows/deploy-backend.yml`, `workflow_dispatch` on `main`). With
`action=deploy` it builds and pushes the `server/` image into the existing
`hkparking` repository, deploys it as a candidate revision
(`--no-traffic --tag=cand`), checks `/health`, then moves 100% traffic and the
`cand` tag to the new revision and adds a `deploy/YYYYMMDD-HHMM-<sha7>` tag.
`action=rollback` switches traffic back to a named previous revision. Because
`cloud_run.tf` ignores image and traffic changes, these releases do not need a
Terraform plan or apply. The legacy Terraform pin-only happy path described in
`docs/CICD_DESIGN.md` is bootstrap-only and is not the routine release path.
Merging to `main` does not apply.

The legacy Terraform pins (`backend_image_digest` and `backend_traffic_revision`)
remain git defaults for standing up a fresh stack. They are not live Cloud Run
state and do not track what `Deploy Backend` is serving.

### Self-hosted Hong Kong OSRM & CI status (as of 2026-12-29)

- **Hong Kong OSRM (`osrm-hk-service`, Step 4, PR #187–#189)**: Provisioned via `osrm.tf` (`osrm_enabled = true`) in `asia-east2` (`min=0, max=2, 2Gi`, private IAM-only via dedicated `osrm-hk-sa`). Rebuilt monthly by `.github/workflows/build-osrm-hk.yml` (IPv4 + OSM.fr fallback mirror and 4-route HK Golden Route Gate). **Verified Live** on Cloud Run: passed 4/4 HK Golden Route checks (`66–190 ms`: IFC → Harbour City 7.52 km / 4.90x, Times Square → Hysan Place 1.25 km / 4.98x, Sha Tin → Mong Kok 10.12 km, 1-to-5 `/table` 66 ms).
- **Backend live flags**: `backend-ai-service`（`OSRM_ENABLED=true` 與 `VOICE_CLOUD_ENABLED=true` 已啟用，端到端實車／實機表現）（待實測確認）.
- **CI**: `.github/workflows/ci.yml` includes conditional `./gradlew :app:testDebugUnitTest` (PR #180).

### 2. Configure Terraform and create the foundation

Copy [`terraform.tfvars.example`](./terraform.tfvars.example) to
`terraform.tfvars` and replace the project ID and bucket name. Bucket names are
globally unique, lowercase, and cannot be changed after creation.

```sh
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your project ID and unique bucket name.
terraform init
terraform plan
```

Terraform's first run must create the Secret Manager containers and Artifact
Registry before secret versions and the API image exist. Apply foundation
resources first:

```sh
terraform apply \
  -target=google_project_service.required_apis \
  -target=google_firestore_database.database \
  -target=google_firestore_backup_schedule.daily \
  -target=google_firestore_field.active_sessions_ttl \
  -target=google_firestore_field.virtual_locks_ttl \
  -target=google_firestore_field.crowd_reports_ttl \
  -target=google_storage_bucket.state_snapshots \
  -target=google_secret_manager_secret.internal_api_key \
  -target=google_secret_manager_secret.crowd_ip_hash_secret \
  -target=google_artifact_registry_repository.api
```

### 3. Add secrets and build the API image

Secret values are deliberately not stored in Terraform or the repository.
Create them locally with restrictive file permissions, then upload them to
Secret Manager without printing the values:

```sh
umask 077
mkdir -p "$HOME/.config/hkparking"
openssl rand -hex 32 > "$HOME/.config/hkparking/internal-api-key"
openssl rand -hex 32 > "$HOME/.config/hkparking/crowd-ip-hash-secret"

gcloud secrets versions add hkparking-internal-api-key \
  --data-file="$HOME/.config/hkparking/internal-api-key"
gcloud secrets versions add hkparking-crowd-ip-hash-secret \
  --data-file="$HOME/.config/hkparking/crowd-ip-hash-secret"
```

The API key is also needed by the app client. Transfer it through your private
development workflow; it is only a basic client identifier, not a security
boundary. Do not commit the key or either local secret file.

Firestore uses a Terraform `ABANDON` deletion policy. Delete protection and
seven-day point-in-time recovery are enabled by default
(`firestore_enable_delete_protection` and
`firestore_enable_point_in_time_recovery` default **true**); the live database
reflects them after the official apply. Daily backups (14 days) remain a
separate switch (`firestore_enable_daily_backups`, currently **false**) because
they may incur additional charges; review the cost in `terraform plan` before
enabling. See `docs/TERRAFORM_LIVE_SYNC.md`.

The legacy bootstrap pin in `variables.tf` is `backend_image_digest`
(Artifact Registry tag `dest-ea9a7d6`, digest
`sha256:1b95650ea9dc54be528ad4c2beb51f4e479b249d66ef23b75917ed9c4a1bfae7`,
built from official `main` commit `ea9a7d6ae61a7e86b09740e6e62b739f5279ba92`).
The image is already in Artifact Registry `hkparking`
(`asia-east2-docker.pkg.dev/total-velocity-507606-q2/hkparking/server:dest-ea9a7d6`).
It is only used when Terraform creates a fresh Cloud Run service; the live
service ignores image changes and is released by the `Deploy Backend` workflow
above. Leave `backend_image` unset to use the pin. `server/main.py` reports API
version `2.11.0`; that string is not an image tag in this repo. Do not use
`:2.9.1` or invent a `:2.11.0` tag.

```text
asia-east2-docker.pkg.dev/YOUR_GCP_PROJECT_ID/hkparking/server@sha256:1b95650ea9dc54be528ad4c2beb51f4e479b249d66ef23b75917ed9c4a1bfae7
```

To bootstrap a fresh project with a different image, run
`gcloud builds submit server` and set `backend_image` to the digest Cloud Build
prints (`.../server@sha256:...`).

### 4. Deploy and get the Cloud Run URL

Review the full plan, then create the remaining resources:

```sh
terraform plan
terraform apply
terraform output -raw api_base_url
```

The backend permits unauthenticated invocation at IAM so that the generated
Cloud Run URL is reachable. The application still requires
`X-Internal-API-Key`, but this is not a security boundary. There is no Cloud
Armor IP throttling. Crowd-report grouping currently depends on the
`X-Load-Balancer-Client-IP` header, so that endpoint requires additional
configuration before it can be used safely without the load balancer.

### 5. Deploy Firestore rules and indexes

If the GCP project is not yet a Firebase project, register it first. Then
authenticate Firebase CLI and deploy the checked-in rules and indexes:

```sh
firebase login
# Run this only if the project has not already been registered with Firebase.
firebase projects:addfirebase YOUR_GCP_PROJECT_ID
firebase deploy --only firestore:rules,firestore:indexes \
  --project YOUR_GCP_PROJECT_ID
```

Keep the Terraform state file in a private, backed-up location and use the same
Terraform workspace for both the foundation and full applies. Never commit
`terraform.tfstate`, plan files, `terraform.tfvars`, or secret values.

### Cost and remaining setup

Cloud Run can scale to zero, but Firestore and storage can incur charges. Check
current GCP pricing and set project budgets/alerts before applying. No resources
are created in GCP by this repository until an apply runs. Merging to `main`
does not apply. Official apply is the `apply.yml` process above.

DATA.GOV.HK scheduled ingestion (`parking-data-ingest --with-history --with-context`) and the BigQuery `hkparking_history` dataset are deployed (see [`docs/OFFICIAL_STATUS.md`](docs/OFFICIAL_STATUS.md)). BigQuery J2/J3 analytics and `DEC-027` mall parking perks remain assigned to teammates; official POI master data and the 7-day/14-day chronic hotspot escalation flow remain out of current scope. The one-hour crowd-report penalty and two-source
ranking cap are implemented by the API. The `history/` lifecycle ladder is unchanged
(Nearline after 30 days, Coldline after 90 days, Archive after 365 days, deletion
after 730 days). Objects under `raw/` are deleted after 7 days; the current job
does not pass `--archive-raw`, so it does not write new raw archives. Live snapshots,
`regions/`, `static/`, and `manifest.json` are unaffected. Architecture diagram updates are deferred until live UI/device acceptance completes.
