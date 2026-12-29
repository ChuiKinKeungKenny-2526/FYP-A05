# 官方現況同完整度

本文件記錄官方倉庫喺分支 `main` 嘅現況完整度：元件齊唔齊、最後一步做唔做得到。唔係施工說明，亦唔係要把未做嘅功能即刻整完。未標明可以完成嘅項目，唔好當成已經就緒。本文件係紀錄。標明 2026-11-29 嘅句子留作當日紀錄；唔好用新嘅 live Cloud Run revision 名、映像 digest、Artifact Registry tag 或流量百分比取代佢哋。

統一起點見 [`UNIFIED_BASELINE.md`](UNIFIED_BASELINE.md)。擷取排程、`raw/` 生命週期同密鑰備份已經套用，見下面「已經官方套用」。原文欄位精簡仍未確認。

紀錄日期：2026-11-29（香港時間）。2026-12-01 產品 pull request [#30](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/30) 刷新咗「官方基準」入面官方 CD 快樂路徑嗰一句；新路徑已經寫喺該次合併嘅 [`CICD_DESIGN.md`](CICD_DESIGN.md)。同日，指定確認人目視確認合併前要更新到最新嘅勾選已經開啟，見「已經官方套用」；呢項唔係 API 讀到 `strict`。本輪冇打 GCP，唔宣稱 Cloud Run 正在跑嘅 revision 已經係 `main` tip。2026-12-29 補充：下方已按 Step 0–4（PR #178–#189）加入已合併里程碑、已線上實測通過嘅 `osrm-hk-service`，以及尚未完成實機／實車驗收嘅項目（統一標註（待實測確認）），並保留所有 2026-11-29 歷史紀錄。

## 官方基準

- 官方樹係分支 `main`。`完整app` 同 `feature/scheduler` 只作歷史合併來源，唔好再喺舊分支開工。
- 官方映像 pin 寫喺 `variables.tf` 嘅 `backend_image_digest`。`server/main.py` 嘅 API 版本字串唔係映像 tag，亦唔好用佢做 tag。2026-11-29（香港時間）紀錄：當時 pin 係 Artifact Registry tag `dest-ea9a7d6`，digest `sha256:1b95650ea9dc54be528ad4c2beb51f4e479b249d66ef23b75917ed9c4a1bfae7`，由當時官方 `main` commit `ea9a7d6ae61a7e86b09740e6e62b739f5279ba92` 構建；映像當時已經喺 Artifact Registry `hkparking`（`asia-east2-docker.pkg.dev/total-velocity-507606-q2/hkparking/server:dest-ea9a7d6`）。當日 `server/main.py` 報告 API 版本 `2.11.0`。當日紀錄寫推上 registry 冇改 live Cloud Run，正在跑嘅 revision 可能仍然係先前 pin `dest-15aab20`，要等之後另一次官方 apply 先會轉，而且呢次只改 pin、唔可以同一輪 apply。以上只係當日紀錄，唔係而家嘅操作現況，亦唔係重新探測到嘅 live revision、digest、tag 或流量百分比。
- 官方入口係公開 `run.app`、`ingress = INGRESS_TRAFFIC_ALL`、冇 Cloud Armor（`cloud_run.tf`、`README.md`）。
- 官方 Terraform pin：`CAPACITY_BOOTSTRAP_ENABLED=true`、`SNAPSHOT_ON_DEMAND_REFRESH_ENABLED=true`；runtime service account 同時有 `roles/storage.objectViewer` 同 `roles/storage.objectUser`（`cloud_run.tf` 嘅 `snapshot_runtime_writer_live`）。`config.py` 喺冇環境變數時，按需刷新預設仍然係 false。
- 把程式推上 GitHub 唔會自動改雲端。官方 `main` 已經有 pull request 檢查（`.github/workflows/ci.yml`）同計劃用 WIF。正式 apply 路徑係 `.github/workflows/apply.yml`：只可以由 `main` 以 `workflow_dispatch` 觸發，要輸入 `APPLY`，並經 GitHub Environment `gcp-apply` 批准；唔會因 `push` 或 `pull_request` 自動 apply。名單上嘅 reviewer 可以批准自己觸發嘅 run。
- 官方映像嘅快樂路徑（2026-12-01 產品 pull request [#30](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/30) 刷新呢句；全文已經喺該次合併寫入 [`CICD_DESIGN.md`](CICD_DESIGN.md)）：人手 build 並 push 去已經存在嘅 `hkparking`，pull request 只改 digest，合併之後人手跑一次官方 apply。同一次 apply 會等新 revision Ready，再把 100% 同 tag `cand` 切去嗰個 revision，然後開記錄 pull request 寫低 `backend_traffic_revision`。記錄 pull request 唔好再 apply。上一項 2026-11-29 關於 `dest-ea9a7d6`、`dest-15aab20` 同「另一次官方 apply／唔可以同一輪 apply」嘅句子係當日紀錄，唔係呢條路徑，亦唔係重新探測 live revision。
- 合併入 `main`、而且改咗 `*.tf`、`.terraform.lock.hcl`、`ci/terraform-ci.tfvars` 或 `jobs/secret_backup/backup.py` 嘅 pull request，會由只負責留言嘅 `.github/workflows/official-apply-nudge.yml` 喺該 PR 寫低下一步：打開 https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/workflows/apply.yml ，揀分支 `main`，將 confirm 設成正好 `APPLY`，再喺該次 run 批准 `gcp-apply`。只改 App、說明文件、其他 `ci/` 檔、`terraform.tfvars.example`，或者只改 workflow、腳本或呢份說明，唔會留呢則留言。留言有固定標記，重跑唔會重複貼。呢個工作流程唔會 dispatch apply。
- 終端機可以執行 `bash scripts/dispatch-official-apply.sh`。操作者要先輸入 `APPLY`，腳本先用 `gh` 對官方倉庫 `main` dispatch 上面同一個工作流程，並印出今次 run 嘅網址。佢唔會喺本機跑 `terraform plan` 或 `terraform apply`，亦唔會跳過 `gcp-apply` 批准。
- CI 與每月自動化：`.github/workflows/ci.yml` 已加入條件式 Android Kotlin 單元測試（`./gradlew :app:testDebugUnitTest`，PR #180）。每月資料集與香港 OSRM 路網建置分別由 `.github/workflows/update-utility-datasets.yml`（PR #181）與 `.github/workflows/build-osrm-hk.yml`（PR #187–#189）負責。
- 架構圖更新策略：現階段所有架構圖、SVG 與 Mermaid 圖刻意維持不變，待線上 UI／實機驗收完成後再統一重繪。

## 元件齊、路徑打通（線上仍未驗）

以下路徑喺官方 `main` 嘅 App 同伺服器源碼已經接好，但未驗 live API，唔可以當成線上通過。

- 推薦：`POST /v1/recommend-and-route`（Step 4，PR #187–#189 已接通後端 `OsrmClient` 查詢私有 `osrm-hk-service`，附 Haversine 後備與 `distance_source`；`backend-ai-service`（`OSRM_ENABLED=true` 與 `VOICE_CLOUD_ENABLED=true` 已啟用，端到端實車／實機表現）（待實測確認））
- 語音意圖路由：`POST /v1/voice/intent`（Step 2，PR #182–#183：「Python Sandwich」三層路由 — Layer 1 決定性粵語規則 → Layer 2 Gemini Decision 2 / 3.1 Flash-Lite → Layer 3 `assets/utility/` 查詢＋醫管局急症室輪候時間按需查詢 300s 快取＋固定粵語 TTS 模板；Docker 構建已打包 `assets/utility/`）。App 端已接通雲端語音意圖（`/v1/voice/intent`）、純雲端測試開關、兩步輕量繞路（`PENDING_CONFIRM` 10–15s TTL）與 1-Slot `previousTripContext` 原目的地還原（PR #185）（待實測確認）
- 原生瘦身與語音契約（Step 0A–0B，PR #178–#179）：`FloatingBubbleService.kt` 已瘦身為精簡 FGS + `DartBridgeRuntime` 外殼（移除舊凍結 Kotlin 重複層）；同步 Kotlin↔Flutter 雙靜音 SoT（`navMuted` / `copilotMuted`）、自然粵語 `CANCEL` 與最多 1 次重試優雅退出
- `P` 掣外框狀態與斷網自動恢復 UI 表現（Step 3A，PR #184：琥珀呼吸＝重試／429、灰＝離線／未就緒、綠／黃／紅實線＝新鮮空位，`onNetworkChanged(true)` 由灰自動重試）（待實測確認）
- 推薦卡 3-Slot 高對比標籤、`+N` 抽屜與 1.5x 大字體適配（Step 3A–3B，PR #184–#185：`Tier 1 Red > Tier 3 Green > Tier 2 Yellow` 最多 3 個＋`+N` 詳情抽屜、`ParkingDeck` `textScaler` 修正；另含「唔好意思」禮貌詞排除與 23 組粵語 STT 同音校正）（待實測確認）
- 離線公共設施資料集（`assets/utility/`，7 類共 7,062 筆，`UtilityDatasetStore`）與 5 個 Demo 情境實機表現（Step 1 & 3B，PR #181、#185）（待實測確認）
- 英文 `"Hey Parking"` 3 選 1 喚醒詞（Porcupine vs Sherpa-ONNX 實機對比）與 0.2 秒開咪提示音（Step 3C，PR #186：互斥 `WakeWordEngineManager` 三模式 `OFF_TAP_TO_TALK`／`PICOVOICE_PORCUPINE`／`SHERPA_ONNX_KWS`，零二進制／零金鑰入倉，設定見 [`wakeword_local_setup.md`](wakeword_local_setup.md)；STT／TTS 期間自動暫停＋20 筆觸發遙測環形緩衝）（待實測確認）
- 鎖位：`POST /v1/session/commit` 而家仲帶 `destination_epoch` 同 `idempotency_key`（App 公式 `c{epoch}-{carpark}`）。有 `destination_epoch` 時，成功回應仲有 `contract_version` 2、`lock_id`（`{session_id}:{lock_revision}`）、`lock_revision`、`destination_epoch`、`replayed`
- 釋放：v2 終結釋放要帶 `lock_revision`；`DESTINATION_CHANGED` 要 `new_destination_epoch`。成功回應有 `ratable=false`、`released`、`result`，冇 `lock_id`
- 司機確認泊妥：走 Dart `TodayTripSync` → `POST /v1/sync/outbox`（`DRIVER_CONFIRMED`）。舊 overlay `getTodayTrips`、`confirmParkedCandidate`、`submitTripReport` 已停用
- 今日行程：讀本機 Dart `TodayTripStore`；後端不設行程查詢端點
- 行程反饋（App 路徑）：確認同步要明確成功先送；body 只係 `{session_id, trip_timestamp, feedback:{rating_tag, perk_status_tag, perk_notes}}`；反饋冇自動補送。伺服器側檢查見下一節，唔好同映像 pin 混為一談

## 2026-11-29 行程反饋紀錄；眾包入口未齊

- 行程反饋檢查：`main` 嘅 `submit_trip_report` 會驗證 feedback 內容，並拒絕同一 session 重複提交。2026-11-29（香港時間）紀錄，唔係而家嘅操作現況：當時新官方 pin `dest-ea9a7d6`（commit `ea9a7d6`）由當時嘅官方 `main` 構建，映像入面有呢兩項檢查；先前 pin `dest-15aab20`（commit `15aab20`）未有。當日紀錄寫 live Cloud Run 未因今次推映像而改，可能仍然跑緊舊 pin，所以唔好用當日句子宣稱正在跑嘅 revision 已經有呢兩項；當日亦寫呢次 pin 更新唔可以同 apply 一併做。之後嘅公開官方 apply 只係歷史，唔係而家嘅快樂路徑：[`46284422243`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/46284422243)（2026-11-30 00:30:48–00:33:14 香港時間，pin-only）同 [`46289615759`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/46289615759)（2026-11-30 01:26:38–01:28:43 香港時間，traffic-revision-only）。而家嘅官方快樂路徑係上面產品 pull request #30 嗰條：一張 pin-only pull request，加一次 `apply.yml`，同一次 run 等到 Ready 再切流量，然後開一張唔好再 apply 嘅記錄 pull request。唔好把 2026-11-30 嗰兩次人手 apply 當成而家嘅路徑。本文件唔抄新嘅 revision 名、digest 或流量百分比當而家嘅官方事實。
- 眾包黃旗（`POST /v1/feedback/crowd-report`）：API 有來源 IP 分組同雙來源排序封頂邏輯，但要求 `X-Load-Balancer-Client-IP`。官方入口冇負載平衡器，喺官方入口呼叫會因為缺呢個頭而失敗。App 而家亦未送呢條。最後一步做唔到。

## 已經官方套用

- 擷取排程已經係講定嘅香港時間窗口，而且已經套用（2026-11-29 20:22 香港時間，官方 apply [`46261781438`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/46261781438)，`main` `02ace77`：13 項新增、2 個排程更新、0 項銷毀）。時段端點包含在內，同一分鐘唔會重疊：繁忙 07:30–09:30 同 17:30–20:00 每 5 分鐘、夜間 01:00–06:00 每 60 分鐘、其餘時間每 15 分鐘（唔包括上述繁忙同夜間時刻）。線上有 15 個 ENABLED 嘅 `parking-data-ingest*` 工作，原本兩個名稱保留，時區 `Asia/Hong_Kong`。詳見 [`UNIFIED_BASELINE.md`](UNIFIED_BASELINE.md)。
- `history/` 階梯不變（30 日轉 Nearline、90 日轉 Coldline、365 日轉 Archive、730 日刪除）。`raw/` 擷取原文嘅 Delete age 90 已於 2026-11-29 19:21（香港時間）由官方 apply [`46256716961`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/46256716961)（`main` `03a488a`）套用，覆蓋 `raw/td_carpark/` 同 `raw/td_meters/`。當時已存在嘅 raw 物件全部未滿 90 日，所以第一次 apply 冇即時刪走佢哋。即時快照、`regions/`、`static/`、`manifest.json` 不受影響。
- 兩條 Secret Manager 密鑰（`hkparking-internal-api-key`、`hkparking-crowd-ip-hash-secret`）嘅備份資源已經套用。每日香港時間 02:00（`hkparking-secret-backup`），桶 `gs://total-velocity-507606-q2-secret-backups`（asia-east2）。第一次成功備份係 2026-11-29 19:07（香港時間），execution `hkparking-secret-backup-hsgtb`；兩條密鑰嘅 disabled version 1 被跳過，唔喺桶入面。物件名、還原、格式規則同已經授予嘅桶層角色見 [`OFFICIAL_HANDOFF.md`](OFFICIAL_HANDOFF.md)。
- 官方 `main` 嘅經典分支保護同官方 apply 路徑已經生效。`enforce_admins` 係 true。必須狀態檢查係 `ci`（app_id 15368）。2026-12-01 指定確認人目視確認 Settings「Require branches to be up to date before merging」已經開啟。呢句係目視確認，唔係 API 讀到 `strict`；API 仍然核實唔到呢個旗標。`allow_auto_merge` 係 false。呢個勾選只關合併，唔守護 `apply.yml`。必須 1 次批准審查，`dismiss_stale_reviews` 係 true。GitHub Environment `gcp-apply` 嘅 `can_admins_bypass` 係 false，`prevent_self_review` 係 false，現有四位 reviewer 維持不變。Cloud Agent 開出嘅 pull request 會顯示成倉庫擁有者，所以 1 次審查閘門會擋住普通合併；`enforce_admins` 係 true 時，管理員合併亦唔可以繞過。已授權嘅操作路徑係短暫解開：只將 `enforce_admins` 設成 false，由管理員合併一張已經獨立審查、`ci` 綠燈、而且已經點名嘅 pull request，然後即刻再鎖（`enforce_admins` 設返 true）。留言或腳本失效時嘅後備，同密鑰還原，見 [`OFFICIAL_HANDOFF.md`](OFFICIAL_HANDOFF.md)。
- 2026-12-15 BigQuery 歷史資料集與冷路徑工作已經套用（PR #136–#151）：
  - BigQuery 資料集 `hkparking_history`（`asia-east2`）及三張按日分區表（`grid_occupancy_history`、`context_history`、`report_tags_history`）已建立，三張表均開啟 `deletion_protection = true`。
  - Cloud Run Jobs `history-occupancy-capture`（15 條排程均比 `parking-data-ingest` 遲 1 分鐘，確保記低當輪新快照）同 `context-worker-poll`（每 3 分鐘輪詢，寫入 `history/context/`、`state/context_latest.json`、`state/context_polling_state.json`）已上線。
  - `parking-data-ingest` 已獲專案層 `roles/bigquery.jobUser`（由 Terraform 管理）。
  - `server/` 已合併 Context Signals（含 HKO 4500s TTL 同運輸署 v2 XML 標籤解析）、3-Tier Semi-Open Tags（`issue_tags` 向下兼容可選欄位）以及 J2／J3 決定性模組（`context_bq.py`、`context_insights.py`）。
- 2026-12-24 00:19（香港時間）雲端成本與 GCS 儲存瘦身已套用並完成線上實測（PR #165–#166，`DEC-028`；專案 `total-velocity-507606-q2`，`asia-east2`）：
  - **Cloud Run Service (`backend-ai-service`)**：資源調優為 `1 vCPU`、`1Gi`、`cpu-throttling = true`（Terraform `cpu_idle = true`），100% 流量已切換至 `backend-ai-service-00018-chf`（image digest `sha256:5f9cf54c86eab32e3c7299ad9ec991d2b1c074c57a2cf6b49d89a5f481c5ed96`），`/health` HTTP 200。（此為 2026-12-24 實測紀錄，不取代上方 2026-11-29 當日紀錄。）
  - **Cloud Run Jobs（共 2 個）**：`parking-data-ingest`（啟用 `--with-history --with-context`、停用 `--archive-raw`；2026-12-24 00:00 HKT 首次自動排程 `parking-data-ingest-f7j2q` 9.25 秒成功完成三步驟，0 WARNING / 0 ERROR）及 `hkparking-secret-backup`。原獨立 `history-occupancy-capture` 及 `context-worker-poll` Job 與其排程已停用（保留 `app.history` 與 `app.context_worker` 獨立 CLI 入口以便日後拆分）。
  - **Cloud Scheduler（共 3 個，全入 GCP 免費額度，`ENABLED`，`Asia/Hong_Kong`）**：`parking-data-ingest-day`（`*/15 7-23 * * *`）、`parking-data-ingest-night`（`0 0-6 * * *`）、`hkparking-secret-backup`（`0 2 * * *`）。取樣視窗簡化為 `07:00–24:00` 每 15 分鐘、`00:00–07:00` 每 60 分鐘（75 slots/日）。
  - **GCS Lifecycle Rules（`gs://total-velocity-507606-q2-state-snapshots`）**：`raw/` 改為 7 日自動刪除、`regions/HK_TD/snapshots/` 與 `regions/HK_TD_METERS/snapshots/` 設為 7 日自動刪除；`history/` 維持 30 日 Nearline → 90 日 Coldline → 365 日 Archive → 730 日刪除。`history/grid_occupancy/` 改用 `.ndjson.gz` 壓縮（實測體積縮減 ~96%，單次兩區合計僅 46 KiB；`history_bq.py` 保持向下兼容舊 `.ndjson`）。
  - **BigQuery 歷史驗證備忘（2026-12-23）**：已透過臨時預覽表驗證 9 日歷史數據零斷層（三張正式表仍待後續 J2 Job 載入），並記錄 3 個數據注意事項供後續 J2／分析使用：`99` 疑似上限封頂值、4 個停車場連續 813 次長報 `0`、62 個停車場 100% `SOURCE_STALE/NO_COUNT`。
  - **App 近期合併備忘**：PR #164（`94fbb09`）已合入 `main`，`泊得住 2.0` 支援 Light/Dark/System 主題、偏好輔助與權限勾選顯示。
- 2026-12-29 Step 0–4 合併與雲端上線紀錄（PR #178–#189）：
  - **已合併里程碑摘要（PR #178–#189）**：
    - **Step 0A–0B（PR #178–#179）**：瘦身 `FloatingBubbleService.kt` 為精簡 FGS + `DartBridgeRuntime` 外殼（移除舊凍結 Kotlin 重複層）；同步 Kotlin↔Flutter 雙靜音 SoT（`navMuted` / `copilotMuted`）、自然粵語 `CANCEL` 與最多 1 次重試優雅退出。
    - **CI Android Kotlin 測試（PR #180）**：`.github/workflows/ci.yml` 加入條件式 `./gradlew :app:testDebugUnitTest`。
    - **Step 1（PR #181）**：每月 GitHub Actions（`update-utility-datasets.yml`）產生 7 類香港公共設施資料集於 `assets/utility/`（共 7,062 筆：EV 充電器、公廁連 ≤500m 油站配對、油站、石油氣站、GPA 停車場、CARE AED 連 `street_level` 優先、醫管局急症室）＋`manifest.json`。
    - **Step 2（PR #182–#183）**：後端 `POST /v1/voice/intent`「Python Sandwich」路由（Layer 1 決定性粵語規則 → Layer 2 Gemini Decision 2 / 3.1 Flash-Lite → Layer 3 公共設施查詢＋醫管局急症室輪候時間按需查詢 300s 快取＋固定粵語 TTS 模板），Docker 構建已打包 `assets/utility/`。
    - **Step 3A（PR #184）**：`P` 掣外框狀態（琥珀呼吸＝重試／429、灰＝離線／未就緒、綠／黃／紅實線＝新鮮空位）、`onNetworkChanged(true)` 由灰自動重試、3-Slot 高對比深色膠囊標籤（`Tier 1 Red > Tier 3 Green > Tier 2 Yellow`，最多 3 個＋`+N` 抽屜）、禮貌詞排除（「唔好意思」）與 23 組粵語 STT 同音校正。
    - **Step 3B（PR #185）**：`ParkingDeck` 標籤列字體縮放修正（`textScaler`）、內嵌離線 `assets/utility/` 後備（`UtilityDatasetStore`）、App 接通 `/v1/voice/intent`＋設定頁純雲端語音測試開關、兩步輕量繞路（`PENDING_CONFIRM` 10–15s TTL）＋1-Slot `previousTripContext` 原目的地還原按鈕及語音指令、以及 5 個公共設施／離線 Demo 情境。
    - **Step 3C（PR #186）**：Android 英文 `"Hey Parking"` 互斥 3 選 1 `WakeWordEngineManager`（`OFF_TAP_TO_TALK`、`PICOVOICE_PORCUPINE`、`SHERPA_ONNX_KWS`，零二進制／零金鑰入倉，設定見 [`wakeword_local_setup.md`](wakeword_local_setup.md)）、STT／TTS 期間自動暫停、200ms 開咪提示音與 20 筆觸發遙測環形緩衝。
    - **Step 4（PR #187–#189）**：自託管香港 OSRM（`osrm-hk-service`、`asia-east2`、`min=0, max=2, 2Gi`、專屬 `osrm-hk-sa` 私有 IAM-only、每月 `build-osrm-hk.yml` 含 IPv4＋OSM.fr 後備鏡像與 4 條香港黃金路線閘門）＋後端 `OsrmClient`（附 Haversine 後備與 `distance_source`）。
  - **已線上實測通過（Verified Live）**：`osrm-hk-service` 已透過 Terraform Apply（`osrm.tf`，`osrm_enabled = true`）部署上線，並在 Cloud Run 通過 4/4 香港黃金路線實測（`66–190 ms`：IFC → 海港城 7.52 km / 4.90x、時代廣場 → 希慎廣場 1.25 km / 4.98x、沙田 → 旺角 10.12 km、1 對 5 `/table` 66 ms）。
  - **已線上啟用／合併，待 UI 與實機驗收**：
    - `backend-ai-service`（`OSRM_ENABLED=true` 與 `VOICE_CLOUD_ENABLED=true` 已啟用，端到端實車／實機表現）（待實測確認）
    - `P` 掣外框狀態與斷網自動恢復 UI 表現（待實測確認）
    - 推薦卡 3-Slot 高對比標籤、`+N` 抽屜與 1.5x 大字體適配（待實測確認）
    - 離線公共設施資料集（`assets/utility/`）與 5 個 Demo 情境實機表現（待實測確認）
    - 雲端語音意圖（`/v1/voice/intent`）、純雲端測試開關、兩步輕量繞路與 1-Slot 原目的地還原（待實測確認）
    - 英文 `"Hey Parking"` 3 選 1 喚醒詞（Porcupine vs Sherpa-ONNX 實機對比）與 0.2 秒開咪提示音（待實測確認）
  - **明確維持不變／範圍以外**：BigQuery J2／J3 分析與 `DEC-027` 商場泊車優惠繼續由組員負責；架構圖重繪刻意順延至 UI／實機驗收完成後處理。

## 未整好，所以最後一步做唔到

- 官方入口冇 Cloud Armor 或同等邊緣限流。客戶端收到 429 時會等候後只重試一次，呢個只係客戶端行為。
- 行程反饋冇香港時間午夜截止；body 亦冇 `target_carpark_id`。
- 原文欄位精簡仍待研究。
- 而家範圍仍未包括官方 POI 資料、Gemini 優惠核對、7 日／14 日慢性熱點升級流程。
- 冇藍牙就唔會自動判斷「可能已泊入」。手動結束唔等於泊妥。
- BigQuery J2／J3 分析（每晚 GCS→BigQuery 自動入庫與即時洞察接線）及 `DEC-027` 商場泊車優惠維持由組員負責，不在 Step 0–4 範圍內。
- 推薦卡 3-Slot 高對比標籤、`+N` 抽屜與 1.5x 大字體適配已於 Step 3A–3B 合入（待實測確認）；手機端個人計分遷移仍未切換（維持現行雲端推薦出卡）。

## 有咗，但未驗證

- `osrm-hk-service` 已於 Cloud Run 實測通過 4/4 香港黃金路線檢查（`66–190 ms`）；以下 Step 0–4 已啟用／已合併項目尚未完成 UI／實機／實車驗收：
  - `backend-ai-service`（`OSRM_ENABLED=true` 與 `VOICE_CLOUD_ENABLED=true` 已啟用，端到端實車／實機表現）（待實測確認）
  - `P` 掣外框狀態與斷網自動恢復 UI 表現（待實測確認）
  - 推薦卡 3-Slot 高對比標籤、`+N` 抽屜與 1.5x 大字體適配（待實測確認）
  - 離線公共設施資料集（`assets/utility/`）與 5 個 Demo 情境實機表現（待實測確認）
  - 雲端語音意圖（`/v1/voice/intent`）、純雲端測試開關、兩步輕量繞路與 1-Slot 原目的地還原（待實測確認）
  - 英文 `"Hey Parking"` 3 選 1 喚醒詞（Porcupine vs Sherpa-ONNX 實機對比）與 0.2 秒開咪提示音（待實測確認）
- 除上方已實測嘅 `osrm-hk-service` 外，其餘 live API 仍未驗。模擬器反饋用 debug 測試注入，唔能當成線上通過。
- Navigation SDK 粵語未驗證。App 自己嘅粵語 TTS 唔可以當 SDK 係粵語。
- 第三次唔同停車場嘅畫面確認已驗；真機咪「好／唔好」未驗。
- 未驗：藍牙熄匙先至有「可能已泊入」、橫向、成功空推薦（`parse=ok cards=0`）。
- Firestore emulator 測試通過，唔等於生產已驗。
- 本輪冇打 GCP，未覆核正在跑嘅 Cloud Run revision，亦未覆核按需刷新同容量帳旗標喺 live 係咪同官方 pin 一致。
