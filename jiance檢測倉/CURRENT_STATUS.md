# 現況板

呢份係可搜尋嘅現況清單。而家以本 Git 檔為準。Discord 只負責討論同通知，唔代替呢份板。

官方記憶唯一 Git 來源係產品倉資料夾 `jiance檢測倉/`。見 [`DECISIONS.md`](DECISIONS.md) DEC-001。

Discord 現行用法係 `#計劃討論`、`#檢查通知`、`#待確認通知`，機械人係「泊車副駕 測試」。見 [`HARNESS.md`](HARNESS.md) 第 11 節、[`DISCORD_USAGE.md`](DISCORD_USAGE.md) 同 DEC-023。機械人唔再自動開 PEND／ALIGN PR。ALIGN 自動寫入 poller 維持預設關。

每次做查詢、可行性、建議或審查之前，都要先讀呢份板。要理解最新狀態（包括已入產品 `main` 或已正式上雲、但官方記憶尚未對齊），就去呢度睇。精煉包版本見 [`PACK.md`](PACK.md)。官方記憶 PR 係只改 `jiance檢測倉/` 嘅產品倉 PR。第一線仍然唔可以合併、確認、或改已拍板正文。官方記憶確認係指定確認人自己改檔並合併。狀態欄（預設關）同日期戳手續見 [`HARNESS.md`](HARNESS.md) 第 2 節。產品 `main`、官方記憶、同 official apply 仍然分三道閘。產品功能 PR 唔好隨便改 `jiance檢測倉/`。

產品目標設計對照已經喺 main：[產品倉 `docs/TARGET_ARCHITECTURE.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/TARGET_ARCHITECTURE.md)、[產品倉 `docs/TARGET_VS_CURRENT.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/TARGET_VS_CURRENT.md)、[產品倉 `docs/TARGET_ARCHITECTURE_COMPONENTS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/TARGET_ARCHITECTURE_COMPONENTS.md)。呢三份只作目標設計對照，唔係現行已部署現況，亦唔係官方記憶。對照表語音行已寫本程熱詞：規格第 5 節寫咗本程、本機離線熱詞嘅大概做法，關鍵字偵測模型未揀；Release 仍然一次過聽。

**近期 `main` 同步摘要（截至 `v2026.12-workflow-ready`，PR #129–#134）：** CI 補洞（`memory`、`discuss-bot`、`ci/test_line_a.py`）、`high-risk` 6 條硬路徑（新增 `firestore.rules`、`.github/workflows/apply.yml`）、[`AI_REVIEW_BRIEF.md`](AI_REVIEW_BRIEF.md)、`ai-explain` 讀取摘要＋拆 PR 建議＋自助重跑、本機 Key 範本（`android/local.properties.example`／`.env.example`），以及 `docs/TARGET_ARCHITECTURE.md` 4 項產品細則（`w_dist` 直線距離、全 `<= 0` 直接補位、現場即泊 1.5 km＋兩段式交換、去緊人數固定 30 分鐘到期）已全部合入 `main`。

**近期 `main` 同步摘要（截至 2026-12-16，PR #147–#162）：**
- **PR #147–#154（已合入 `main`／已上雲）：** HKO 天氣 TTL、運輸署特別交通消息 v2 XML 解析與 User-Agent 修正、BigQuery 歷史表與 IAM（`roles/bigquery.jobUser`）正式上線、Terraform CI plan drift 過濾、監控雲 `parking-review-bot` 遷至免費 `e2-micro` VM 降成本（Cloud Run 保留 `min-instances=0` 作回滾）。
- **PR #155（已合入 `main`）：** 隊友合入 `泊得住 2.0`（`lib/v2/`、`NavEta` 與藍線修正）作為現行 App UI 基線（暫維持深色主題，日夜模式留後）。
- **PR #157（Step 1，已合入 `main`）：** 修復 4 個閉環 Bug（`DEC-024` 單一「結束」掣抵達雙條件候選、語音偏好單一來源、`onSitePendingFix` 狀態與 15 秒提示、P 掣空結果／錯誤區分回饋）。
- **PR #158（Step 2，已合入 `main`／已透過 `Deploy Backend` 上雲）：** Firestore 隔離端點 `GET /v1/demo/scenarios` 與 `POST /v1/demo/reports`（`DEC-025`）。
- **PR #159（Step 3，已合入 `main`）：** App 2×2 獨立 Tag Demo 開關、3 級 `示範` tag chips、`issue_tags`（上限 3 個）與 Demo 回報隔離路由（已通過 Android 模擬器實測並補齊 `TripPlatformBridge.kt` 白名單）。
- **PR #160–#161（Step 4–5，已合入 `main`）：** 手機端推薦算分引擎 `ParkingScoringEngine`（`DEC-026`：1.5 km 粗篩、跨海排除、7.5 分鐘未知規則、兜路扣分、3 主＋2 備用）與 `TripController`／`lib/v2/` 接線及稀缺擴大範圍詢問流程。
- **PR #162（Step 6，已合入 `main`）：** 廣東話自然指令動詞集、句尾助詞清理、防誤觸保護、`stt_typo_corpus.json` 擴至 50 條並於 `TripRuntime` 真正載入、以及商場別名補齊。

**近期 `main` 同步摘要（截至 2026-12-24 00:19 HKT，PR #164–#166）：**
- **PR #164（`94fbb09`，已合入 `main`）：** `泊得住 2.0` 支援 Light/Dark/System 主題、偏好輔助與權限勾選顯示。
- **PR #165（`97f5be3`，已合入 `main`／已上雲）：** 後端將 `history` 快照同 `context_worker` 以獨立 `try/except` 併入 `app.ingest.td_carpark`（新增 `--with-history`、`--with-context`），取樣視窗簡化為 `07:00–24:00` 每 15 分鐘、`00:00–07:00` 每 60 分鐘（75 slots/日），`history/grid_occupancy/` 改用 `.ndjson.gz` 壓縮（實測體積縮減 ~96%，單次兩區合計僅 46 KiB）並於 `history_bq.py` 保持向下兼容舊 `.ndjson`。
- **PR #166（`54ab2b5`，已合入 `main`／已透過官方 `apply.yml` 上雲，`DEC-028`）：** Terraform 停用獨立 `history-occupancy-capture` 及 `context-worker-poll` Job 與其排程、`parking-data-ingest` 改用 `--with-history --with-context`（停用 `--archive-raw`）並收斂為 2 個排程、`backend-ai-service` 調優為 `1 vCPU / 1Gi / cpu_idle = true`、GCS `raw/` 及 `regions/*/snapshots/` 改為 7 日自動刪除、`ci/check-terraform-plan.py` 補齊退役刪除白名單與資源旋鈕驗證。
- **2026-12-24 00:19 HKT 線上實測與 BigQuery 抽檢摘要（專案 `total-velocity-507606-q2`，`asia-east2`）：** `backend-ai-service` 已完成 `1 vCPU / 1Gi / cpu-throttling = true` 調優與 100% 流量切換、`/health` HTTP 200（具體 live revision 名、image digest 與流量快照見產品倉 [`docs/OFFICIAL_STATUS.md`](../docs/OFFICIAL_STATUS.md)）；Cloud Run Jobs 共 2 個（`parking-data-ingest` 與 `hkparking-secret-backup`），2026-12-24 00:00 HKT 首次自動排程執行 9.25 秒完成三步驟（0 WARNING / 0 ERROR）；Cloud Scheduler 共 3 個（`parking-data-ingest-day` `*/15 7-23 * * *`、`parking-data-ingest-night` `0 0-6 * * *`、`hkparking-secret-backup` `0 2 * * *`，全入 GCP 免費額度，`ENABLED`，`Asia/Hong_Kong`）；GCS `gs://total-velocity-507606-q2-state-snapshots` 已生效 `raw/`、`regions/HK_TD/snapshots/`、`regions/HK_TD_METERS/snapshots/` 7 日刪除（`history/` 階梯不變）；BigQuery 2026-12-23 歷史驗證透過臨時預覽表確認 9 日歷史數據零斷層（三張正式表仍待後續 J2 Job 載入），並記錄 3 個數據注意事項供後續 J2／分析使用：`99` 疑似上限封頂值、4 個停車場連續 813 次長報 `0`、62 個停車場 100% `SOURCE_STALE/NO_COUNT`。

## 編號同欄位

編號全倉唯一，前綴代表分類：

| 前綴 | 分類 |
|---|---|
| `PEND-###` | 待確認 |
| `ALIGN-###` | 代碼已入、記憶未確認（含「只入咗 `main`、未上雲」同「已正式上雲、官方記憶未對齊」；同一塊板，唔另開前綴） |
| `DEMO-###` | Demo 暫用 |
| `TRIAL-###` | 試行中 |
| `GAP-###` | 已知差距 |
| `Q-###` | 開放問題 |
| `IDEA-###` | 理想／未做 |

每個項目必填：`id`、`category`、`who`、`what`、`area`、`links`、`revision`。`until_when` 喺「Demo 暫用」為必填（用到幾時）；其他分類可寫 `null`。內容改過就要把 `revision` 遞增（v1、v2、v3…）；完整建議指紋由手續系統保存，板上用短版本號。

`area` 只可以用以下 13 個值：攝取、資料生命週期、Artifact Registry、Cloud Run、API、App、CI/CD、官方記憶、審查流程、Discord、密鑰、Terraform、其他。

已駁回項目唔長期放喺呢份板，改入 [`DECISIONS.md`](DECISIONS.md)。若駁回後仲有代碼要改返，用 `ALIGN-###`，並設 `revert_remaining: true`（可選填 `related_decision` 指向相關決策編號）。冇「待辦」呢個分類。

Demo 同 ALIGN 唔好混用：已入產品 `main`、而且係 Demo 暫用嘅，只記作 `DEMO-###`（必須有 `until_when`）。`ALIGN-###` 用於已經入產品 `main`、但已拍板官方記憶尚未對齊嘅代碼，而且要喺項目正文分清兩種狀態：

1. **只入咗 `main`、尚未官方 apply／未上雲**
2. **已經正式上雲（官方 apply 完成）、官方記憶仍然未對齊**

兩種都留喺呢份現況板同一節，用 `ALIGN-###`，唔另開第三個地方，亦唔可以無聲消失。若同一張產品 PR 同時留下 ALIGN 同 DEMO 兩類工作，要分開記成兩項，唔好用 ALIGN 代替 DEMO，亦唔好用 DEMO 代替 ALIGN。純測試，或細改動而且已經完全對齊，唔使開 `ALIGN-###`。Demo 暫用過期後，現況板再列出。高風險或最高風險嘅雲端改動唔走普通合併後自行 apply 嗰條路，見 [`HARNESS.md`](HARNESS.md)。

機械人窄路（**機械人唔再自動開 PEND／ALIGN PR；狀態欄自動寫入預設關；日期戳寫入已上線**）：「狀態欄」係下面「代碼已入、記憶未確認」，只限 `ALIGN-###`。第一線仍然唔可以合併、確認、或改已拍板正文。指定確認人合併之後先至算寫入現況板。手續見 [`HARNESS.md`](HARNESS.md) 第 2 節、DEC-022 同 DEC-023。

## 待確認

目前空白。尚未有已提交、等指定確認人處理嘅建議。

## 代碼已入、記憶未確認

呢一節就係「狀態欄」，只限 `ALIGN-###`。標題係「代碼已入、記憶未確認」。狀態欄自動寫入功能已有，而家預設關。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。機械人唔再自動開 PEND／ALIGN PR。改動時同步對齊。指定確認人合併之後先至算寫入現況板。

若代碼已入產品 `main`，但已拍板官方記憶尚未對齊，必須喺呢度用 `ALIGN-###` 列出，唔可以無聲消失。項目 `what` 要寫明而家係「只入咗 `main`、未上雲」，定係「已正式上雲、官方記憶未對齊」。純測試，或已經完全對齊嘅細改動，唔使列。已入產品 `main` 嘅 Demo 暫用，記喺下一節，唔用 ALIGN。

### ALIGN-001 產品 PR #51

<!-- align-pr:51 -->
```memory-item
id: ALIGN-001
category: 代碼已入、記憶未確認
who: 第一線
what: 已正式上雲
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/51
revision: v2
```

### ALIGN-002 產品 PR #52

<!-- align-pr:52 -->
```memory-item
id: ALIGN-002
category: 代碼已入、記憶未確認
who: 第一線
what: 已正式上雲
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/52
revision: v2
```

### ALIGN-003 產品 PR #55

<!-- align-pr:55 -->
```memory-item
id: ALIGN-003
category: 代碼已入、記憶未確認
who: 第一線
what: 已正式上雲
area: 其他
until_when: null
links:
  - HARNESS.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/55
revision: v2
```

### ALIGN-004 產品 PR #57

<!-- align-pr:57 -->
```memory-item
id: ALIGN-004
category: 代碼已入、記憶未確認
who: 第一線
what: 已正式上雲
area: 其他
until_when: null
links:
  - HARNESS.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/57
revision: v2
```

### ALIGN-005 產品 PR #59

<!-- align-pr:59 -->
```memory-item
id: ALIGN-005
category: 代碼已入、記憶未確認
who: 第一線
what: 已正式上雲
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/59
revision: v2
```

### ALIGN-006 產品 PR #61

<!-- align-pr:61 -->
```memory-item
id: ALIGN-006
category: 代碼已入、記憶未確認
who: 第一線
what: 已正式上雲
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/61
revision: v2
```

## Demo 暫用

新增項目時必須寫 `until_when`（用到幾時），並說明唔觸及正式雲端。若該 Demo 已入產品 `main`，仍然只記喺呢一節，唔改用 ALIGN。

### DEMO-001 2×2 獨立 Demo 開關與雲端隔離示範集合

```memory-item
id: DEMO-001
category: Demo 暫用
who: 指定確認人
what: "2×2 獨立 Demo 開關（現有「行程／定位 Demo」＋新增「Tag Demo」）。現階段因正式 carpark_pain_points 尚未有真實司機報料，開啟「Tag Demo」時由雲端 Firestore 獨立集合 demo_scenarios 讀取 3 級示範 tag 暫代真實雲端 tag（手機內建假 tag 僅作離線保底）；任何 Demo 開啟時回報一律寫入隔離嘅 demo_reports（強制 is_demo: true），唔觸及亦絕不污染正式 reports 同 BigQuery。（後端 PR #158 已透過 Deploy Backend 上雲、App PR #159 已合入 main，維持至 FYP Final Demo 完成後移除或停用。）"
area: App
until_when: "FYP Final Demo 完成後移除或停用"
related_decision: DEC-025
links:
  - DECISIONS.md
  - DEC-025
revision: v2
```

## 試行中

目前空白。

## 已知差距

以下項目來自產品倉官方文件，或已記錄喺審查設計入面嘅已知事件類型。本板**唔寫**未核實嘅即時釘值、現況度量或修訂名稱，亦唔複製正式服務映像 digest。

擷取排程同 `raw/` 生命週期已經按產品官方文件落地，唔再列喺呢度。見 [`EDGE_CASES.md`](EDGE_CASES.md)、[產品倉 `docs/UNIFIED_BASELINE.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/UNIFIED_BASELINE.md) 同 [產品倉 `docs/OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md)。

先前嘅 GAP-003（正式服務映像尚未回到 `hkparking`，並寫產品文件 PR #22 合併之後冇官方 apply）已經撤出。嗰句唔再係現況。本板仍然唔寫 live 修訂名、digest 或流量百分比；呢類問題去產品倉 [`docs/OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md)。唔好叫人重建映像庫。官方換映像行 [`MASTER_DESIGN.md`](MASTER_DESIGN.md) 嘅 pin-only 快樂路徑。

### GAP-004 有 Cloud Run 修訂曾處於 Ready=False

```memory-item
id: GAP-004
category: 已知差距
who: 審查設計紀錄
what: 已知有正式 Cloud Run 修訂曾經處於 Ready=False。唔好把「服務而家似行緊」等同所有修訂都健康。本板唔寫修訂名稱，亦唔宣稱而家係唔係仍然非 Ready（即時值未喺呢個資料夾核實）。處理或宣布已修復必須走待確認，而且唔好叫人重試 gcloud run services update。
area: Cloud Run
until_when: null
links:
  - EDGE_CASES.md
revision: v2
```

## 開放問題

### Q-001 邊啲原文欄其實唔使留

```memory-item
id: Q-001
category: 開放問題
who: 產品倉官方文件
what: 邊啲擷取原文欄其實唔使留，仍待之後研究。產品倉統一時冇改檔案格式。2026-11-29 產品官方文件仍然寫明未確認。呢項尚未拍板，唔好當已決定可以刪欄。
area: 攝取
until_when: null
links:
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/UNIFIED_BASELINE.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md
revision: v2
```

## 理想／未做

下列除 IDEA-005、IDEA-001、IDEA-003 外，係已拍板方向、但尚未建成嘅工作。IDEA-005 搬遷已經完成。IDEA-001 三個文字頻道已經係現行用法。IDEA-003 官方記憶確認係指定確認人自己改檔並合併。產品倉 CI／官方 apply 路徑，同產品倉 `main` 必需要求狀態檢查 `ci`、`high-risk`、`ai-explain`，已經落地。獨立審查專案（Project B）`fyp-a05-jiance-review`（地區 `asia-east2`，帳單已連結）同第一線 Cloud Run 服務 `parking-review-bot` 已經運行。該服務讀產品倉 `jiance檢測倉/` 同產品倉官方文件。第一線仍然唔可以合併、確認、或改已拍板正文，亦唔寫入產品 App 雲端 `total-velocity-507606-q2`。見 [`HARNESS.md`](HARNESS.md) 同 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。

### IDEA-001 Discord 討論入口（三個文字頻道已經係現行用法）

```memory-item
id: IDEA-001
category: 理想／未做
who: 設計確認
what: "Discord 伺服器「泊車副駕 官方」用三個普通文字頻道，機械人係「泊車副駕 測試」。討論去 #計劃討論。要機械人答，就 @ 佢，或者回覆佢之前嘅訊息。@ 機械人同名嘅角色亦會當係叫佢。想各人分開傾，就喺 #計劃討論 開自己嘅討論串。公開討論串其他人仍然睇得到。#檢查通知喺 CI 失敗時有短通知，並 @ 對應組員；呢個短通知唔取代 ci-failure-note.yml 嘅去重留言，GitHub 留言先係紀錄。#待確認通知只限指定確認人。只限真正擋合併嘅「普通高風險」同「最高風險」先加 needs-confirmer，並推 #待確認通知。「需要長評」唔擋合併，唔加該 Label。AI 三行摘要係 AI 意見，唔係確認。模型全掛時仍推 PR 連結，唔作摘要。官方記憶確認係指定確認人自己改檔、開自己嘅、只改 jiance檢測倉/ 嘅產品倉 pull request。Discord 傾偈、反應、一句 OK 永遠唔算官方記憶，亦永遠唔算確認。真正產品 PR 的審查主場係 GitHub 留言（產品 PR #44，已合併並部署到 Project B）。檢查結果同某次檢查點解失敗，以 GitHub Actions 同該張 pull request 嘅 GitHub 留言為準。產品倉 .github/workflows/ci-failure-note.yml（工作流程名「檢查失敗留言」；產品 PR #46）會喺名為 CI 的工作流程完結之後，由 main 跑。只會喺對住產品 main、而且必需要求檢查名剛好係 ci 失敗時，喺嗰張產品 pull request 留一則去重留言。high-risk 同 ai-explain（包括「需要長評」「普通高風險」）唔會因此留呢則留言。呢個工作流程本身唔係必需要求檢查，唔改合併掣；留言寫唔到亦唔會令 ci 失敗。呢條路徑冇用 Vertex／模型。夜間品質審查、第一線重調尚未建成。詳見 DISCORD_USAGE.md、HARNESS.md、DEC-023。"
area: Discord
until_when: null
links:
  - DISCORD_USAGE.md
  - MASTER_DESIGN.md
  - HARNESS.md
  - DEC-007
revision: v12
```

### IDEA-003 官方記憶確認（指定確認人自己改檔）

```memory-item
id: IDEA-003
category: 理想／未做
who: 設計確認
what: "官方記憶確認係指定確認人自己改檔，開一張只改 jiance檢測倉/ 嘅產品倉 pull request，格式檢查通過並睇過之後先合併。討論去 #計劃討論。若仲有版本指紋，仍然綁死確認人見過嗰份正文；正文一改，舊確認作廢。顧問唔係必要閘口。Discord 傾偈、反應、一句 OK 永遠唔算確認。見 DEC-023。"
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - MASTER_DESIGN.md
  - DEC-005
revision: v6
```

### IDEA-004 產品合併前門、GitHub 留言、現況板窄路同 apply 方便做法（部份已上線）

```memory-item
id: IDEA-004
category: 理想／未做
who: 設計確認
what: "要跟嘅新標準已寫入 HARNESS／PACK／MASTER_DESIGN。現況要分清已上線同尚未上線，唔好寫成全部已經運行或全部未做：（1）產品 main 合併掣已經強制 ci、high-risk 同 ai-explain；（2）真正產品 PR 的審查主場已經係 GitHub 留言（產品 PR #44）；Discord 只用嚟討論。Discord 用嚟傾偈同交換意見。官方問題請直接睇 GitHub 產品倉官方記憶（jiance檢測倉/，尤其 PACK.md），亦可以用自己嘅 AI 讀呢啲檔。而家狀態跟 CURRENT_STATUS.md。產品改動開對住產品 main 嘅 pull request。審查意見同檢查結果留喺該張 pull request 嘅 GitHub 留言同 Actions。（3）機械人唔再自動開 PEND／ALIGN PR。改動時同步對齊現況板。第一線仍然唔可以合併、確認、或改已拍板正文；狀態欄定名為現況板「代碼已入、記憶未確認」（只限 `ALIGN-###`）。狀態欄自動寫入功能已有，而家預設關。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。官方記憶確認係指定確認人自己改檔並合併。見 DEC-022、DEC-023。（4）bash scripts/dispatch-official-apply.sh（產品 PR #33）仍然要先打準 APPLY 先會 dispatch。之後，若已登入嘅 gh 帳號係已列名嘅 gcp-apply User reviewer，腳本可以只自動批准呢一次剛 dispatch 的 run。若自動批准失敗或呢個登入唔在名單，仍然要人手喺該 run 批准 gcp-apply。合併產品 main 仍然唔會自動 apply。本地 terraform apply 唔係官方。Dispatch 本身唔係 terraform apply。GUI Run workflow 仍然要喺 confirm 欄打準 APPLY；唔改 GUI 表單設計。封閉名單仍然空，唔好新設。"
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - PACK.md
  - MASTER_DESIGN.md
  - CURRENT_STATUS.md
revision: v14
```

### IDEA-005 官方記憶搬入產品倉 `jiance檢測倉/`

```memory-item
id: IDEA-005
category: 理想／未做
who: 設計確認
what: 搬遷已經完成。官方記憶住喺產品倉 jiance檢測倉/。見 DEC-001。
area: 官方記憶
until_when: null
links:
  - DECISIONS.md
  - MASTER_DESIGN.md
  - README.md
  - DEC-001
revision: v2
```
