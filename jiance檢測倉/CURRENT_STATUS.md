# 現況板

呢份係可搜尋嘅現況清單，以本 Git 檔為準。Discord 只負責討論同通知，唔代替呢份板。

每次做查詢、可行性、建議或審查之前，都要先讀呢份板。精煉包版本見 [`PACK.md`](PACK.md)。

## 編號同欄位

編號全倉唯一，前綴代表分類：

| 前綴 | 分類 |
|---|---|
| `PEND-###` | 待確認 |
| `ALIGN-###` | 代碼已入、記憶未確認 |
| `DEMO-###` | Demo 暫用 |
| `TRIAL-###` | 試行中 |
| `GAP-###` | 已知差距 |
| `Q-###` | 開放問題 |
| `IDEA-###` | 理想／未做 |

每個項目必填：`id`、`category`、`who`、`what`、`area`、`links`、`revision`。`until_when` 喺「Demo 暫用」為必填（用到幾時）；其他分類可寫 `null`。內容改過就要把 `revision` 遞增（v1、v2、v3…）；完整建議指紋由手續系統保存，板上用短版本號。

`area` 只可以用以下 13 個值：攝取、資料生命週期、Artifact Registry、Cloud Run、API、App、CI/CD、官方記憶、審查流程、Discord、密鑰、Terraform、其他。

已駁回項目唔長期放喺呢份板，改入 [`DECISIONS.md`](DECISIONS.md)。若駁回後仲有代碼要改返，用 `ALIGN-###`，並設 `revert_remaining: true`（可選填 `related_decision` 指向相關決策編號）。冇「待辦」呢個分類。

Demo 同 ALIGN 唔好混用：已入產品 `main`、而且係 Demo 暫用嘅，只記作 `DEMO-###`（必須有 `until_when`）。`ALIGN-###` 只用於已經入產品 `main`、但已拍板官方記憶尚未對齊嘅代碼。若同一張產品 PR 同時留下呢兩類工作，要分開記成兩項，唔好用 ALIGN 代替 DEMO，亦唔好用 DEMO 代替 ALIGN。純測試，或細改動而且已經完全對齊，唔使開 `ALIGN-###`。Demo 暫用過期後，收集時必須再出現。

機械人日後只可以更新待確認同狀態欄，唔可以改已拍板正文。

## 待確認

目前空白。尚未有已提交、等指定確認人處理嘅建議。

## 代碼已入、記憶未確認

目前空白。若代碼已入產品 `main`，但已拍板官方記憶尚未對齊，必須喺呢度用 `ALIGN-###` 列出，唔可以無聲消失。純測試，或已經完全對齊嘅細改動，唔使列。已入產品 `main` 嘅 Demo 暫用，記喺下一節，唔用 ALIGN。

## Demo 暫用

目前空白。新增項目時必須寫 `until_when`（用到幾時），並說明唔觸及正式雲端。若該 Demo 已入產品 `main`，仍然只記喺呢一節，唔改用 ALIGN。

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
what: 已知有正式 Cloud Run 修訂曾經處於 Ready=False。唔好把「服務而家似行緊」等同所有修訂都健康。本板唔寫修訂名稱，亦唔宣稱而家係唔係仍然非 Ready（即時值未喺本倉核實）。處理或宣布已修復必須走待確認，而且唔好叫人重試 gcloud run services update。
area: Cloud Run
until_when: null
links:
  - EDGE_CASES.md
revision: v1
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

下列係已拍板方向、但尚未建成嘅工作。唔好當成已經上線。產品倉 CI／官方 apply 路徑，同本倉 `main` 分支保護，已經落地，唔再列喺呢度。獨立審查專案（Project B）`fyp-a05-jiance-review`（地區 `asia-east2`，帳單已連結）同第一線 Cloud Run 服務 `parking-review-bot` 已經運行，亦唔再列喺呢度。該服務讀本倉同公開產品倉嘅官方 Git；唔可以確認，唔可以寫已拍板正文，亦唔寫入產品 App 雲端 `total-velocity-507606-q2`。見 [`HARNESS.md`](HARNESS.md) 同 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。

### IDEA-001 Discord 討論入口（伺服器已有；兩個通知頻道已經在用）

```memory-item
id: IDEA-001
category: 理想／未做
who: 設計確認
what: Discord 伺服器「泊車副駕 官方」已經存在。論壇同五個用法標籤已經有，第一線已經接上，可以回覆呢五種用法。#檢查通知同只有確認人可睇嘅 #待確認通知已經存在並在用。#檢查通知放短通知，包括討論串已經寫低模型補充，唔會自動貼 CI 結果。#待確認通知係真風險等官方確認時通知指定確認人。官方確認仍然只係檢測倉 pull request；Emoji、「確認」或 OK 唔算確認。對住產品 main、已經可以審查嘅人類 fork 或 pull request（草稿要等；Dependabot 同其他機械人唔開），若未有論壇帖，會自動開「請審查、準備入 main」。CI 自動解釋、自動 @、自動開解釋帖、夜間品質審查、第一線重調都未上線，唔好寫成已經運行。同學尚未獲通知開始使用。詳見 DISCORD_USAGE.md。
area: Discord
until_when: null
links:
  - DISCORD_USAGE.md
  - MASTER_DESIGN.md
  - DEC-007
revision: v4
```

### IDEA-003 收集同確認動作面

```memory-item
id: IDEA-003
category: 理想／未做
who: 設計確認
what: 指定確認人用「收集」取出待確認隊列，一次只處理一項，撳確認或駁回。確認只有兩個邏輯入口，共用允許名單、審計同建議版本指紋：（甲）顧問對話入面嘅「收集」流程；（乙）只有擁有者可用嘅後備動作面（可用私人頻道掣或細確認頁來實作，兩者係同一後備入口嘅實作選擇，唔係第三個入口）。顧問唔係必要閘口。已設計，尚未建成。
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - MASTER_DESIGN.md
  - DEC-005
revision: v2
```
