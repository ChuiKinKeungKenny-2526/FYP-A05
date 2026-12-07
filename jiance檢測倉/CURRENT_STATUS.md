# 現況板

呢份係可搜尋嘅現況清單。而家以本 Git 檔為準。Discord 只負責討論同通知，唔代替呢份板。

官方記憶唯一 Git 來源係產品倉資料夾 `jiance檢測倉/`。見 [`DECISIONS.md`](DECISIONS.md) DEC-001。

每次做查詢、可行性、建議或審查之前，都要先讀呢份板。要理解最新狀態（包括已入產品 `main` 或已正式上雲、但官方記憶尚未對齊），就去呢度睇。精煉包版本見 [`PACK.md`](PACK.md)。官方記憶 PR 係只改 `jiance檢測倉/` 嘅產品倉 PR。待確認窄路係只開或更新只改 `jiance檢測倉/CURRENT_STATUS.md`「待確認」節（`PEND-###`）嘅產品倉 PR。第一線仍然唔可以合併、確認、或改已拍板正文。「狀態欄」已定名為現況板「代碼已入、記憶未確認」，只限 `ALIGN-###`，寫入已上線。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。產品 `main`、官方記憶、同 official apply 仍然分三道閘。產品功能 PR 唔好隨便改 `jiance檢測倉/`。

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

兩種都留喺呢份現況板同一節，用 `ALIGN-###`，唔另開第三個地方，亦唔可以無聲消失。若同一張產品 PR 同時留下 ALIGN 同 DEMO 兩類工作，要分開記成兩項，唔好用 ALIGN 代替 DEMO，亦唔好用 DEMO 代替 ALIGN。純測試，或細改動而且已經完全對齊，唔使開 `ALIGN-###`。Demo 暫用過期後，收集時必須再出現。高風險或最高風險嘅雲端改動唔走普通合併後自行 apply 嗰條路，見 [`HARNESS.md`](HARNESS.md)。

機械人窄路（**待確認寫入已上線；狀態欄寫入已上線；精煉包日期戳寫入已上線**）：「狀態欄」已定名為下面「代碼已入、記憶未確認」，只限 `ALIGN-###`。第一線可以喺符合條件時，開或更新一張只改 `jiance檢測倉/CURRENT_STATUS.md`「待確認」節（`PEND-###`）嘅產品倉 pull request；亦可以開或更新一張只改同一檔「代碼已入、記憶未確認」節（`ALIGN-###`）嘅產品倉 pull request。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。第一線仍然唔可以合併、確認、或改已拍板正文。指定確認人合併之後先至算寫入現況板。之後會睇情況把需要的內容寫入已拍板，並剷除重複或過時項。見 DEC-022。

## 待確認

目前空白。尚未有已提交、等指定確認人處理嘅建議。

## 代碼已入、記憶未確認

呢一節就係「狀態欄」，只限 `ALIGN-###`。標題係「代碼已入、記憶未確認」。寫入已上線。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。機械人只開或更新只改呢一節嘅產品倉 pull request；指定確認人合併之後先至算寫入現況板。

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

### ALIGN-007 產品 PR #64

<!-- align-pr:64 -->
```memory-item
id: ALIGN-007
category: 代碼已入、記憶未確認
who: 第一線
what: 只入咗 main、未上雲
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/64
revision: v1
```

### ALIGN-008 產品 PR #68

<!-- align-pr:68 -->
```memory-item
id: ALIGN-008
category: 代碼已入、記憶未確認
who: 第一線
what: 只入咗 main、未上雲
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/68
revision: v1
```

### ALIGN-009 產品 PR #70

<!-- align-pr:70 -->
```memory-item
id: ALIGN-009
category: 代碼已入、記憶未確認
who: 第一線
what: 只入咗 main、未上雲
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/70
revision: v1
```

### ALIGN-010 產品 PR #76

<!-- align-pr:76 -->
```memory-item
id: ALIGN-010
category: 代碼已入、記憶未確認
who: 第一線
what: 只入咗 main、未上雲
area: 其他
until_when: null
links:
  - HARNESS.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/76
revision: v1
```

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

下列除 IDEA-005、IDEA-003 外，係已拍板方向、但尚未建成嘅工作。IDEA-005 搬遷已經完成。IDEA-003 收集同確認動作面已上線。產品倉 CI／官方 apply 路徑，同產品倉 `main` 必需要求狀態檢查 `ci`、`high-risk`、`ai-explain`，已經落地。獨立審查專案（Project B）`fyp-a05-jiance-review`（地區 `asia-east2`，帳單已連結）同第一線 Cloud Run 服務 `parking-review-bot` 已經運行。該服務讀產品倉 `jiance檢測倉/` 同產品倉官方文件。第一線仍然唔可以合併、確認、或改已拍板正文，亦唔寫入產品 App 雲端 `total-velocity-507606-q2`。見 [`HARNESS.md`](HARNESS.md) 同 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。

### IDEA-001 Discord 討論入口（伺服器已有；兩個通知頻道已經在用）

```memory-item
id: IDEA-001
category: 理想／未做
who: 設計確認
what: "Discord 伺服器「泊車副駕 官方」已經存在。論壇同五個用法標籤已經有，第一線已經接上，可以回覆呢五種用法，包括人手用「請審查、準備入 main」開討論帖。#檢查通知同只有確認人可睇嘅 #待確認通知已經存在並在用。#檢查通知放短通知，包括討論串已經寫低模型補充，仍然唔會自動貼 CI 結果。#待確認通知係真風險等官方確認時通知指定確認人。官方記憶確認仍然只係指定確認人自己改檔、開自己嘅、只改 `jiance檢測倉/` 嘅產品倉 pull request；Emoji、「確認」或 OK 唔算確認，亦唔算產品合併。第一線已經唔會再自動開 Discord「請審查、準備入 main」（產品 PR #44，已合併並部署到 Project B）。真正產品 PR 的審查主場係 GitHub 留言；Discord 只用嚟討論。Discord 人手用法「解釋檢查失敗」仍然保留；唔會自動開呢類解釋帖。產品倉 .github/workflows/ci-failure-note.yml（工作流程名「檢查失敗留言」；產品 PR #46）會喺名為 CI 的工作流程完結之後，由 main 跑。只會喺對住產品 main、而且必需要求檢查名剛好係 ci 失敗時，喺嗰張產品 pull request 留一則去重留言。high-risk 同 ai-explain（包括「需要長評」「普通高風險」）唔會因此留呢則留言。呢個工作流程本身唔係必需要求檢查，唔改合併掣；留言寫唔到亦唔會令 ci 失敗。呢條路徑冇用 Vertex／模型。自動 @、夜間品質審查、第一線重調、同自動開 Discord「解釋檢查失敗」帖都未上線，唔好寫成已經運行。同學尚未獲通知開始使用。詳見 DISCORD_USAGE.md、HARNESS.md。"
area: Discord
until_when: null
links:
  - DISCORD_USAGE.md
  - MASTER_DESIGN.md
  - HARNESS.md
  - DEC-007
revision: v7
```

### IDEA-003 收集同確認動作面（已上線）

```memory-item
id: IDEA-003
category: 理想／未做
who: 設計確認
what: 指定確認人用「收集」取出待確認隊列，一次只處理一項，撳確認或駁回。確認只有兩個邏輯入口，共用允許名單、審計同建議版本指紋：（甲）顧問對話入面嘅「收集」流程；（乙）只有擁有者可用嘅後備動作面（可用私人頻道掣或細確認頁來實作，兩者係同一後備入口嘅實作選擇，唔係第三個入口）。顧問唔係必要閘口。已上線。仍然唔取代「確認人自己改官方記憶檔、開自己嘅 PR」；指紋頁「確認」唔係建議嘅定義。
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - MASTER_DESIGN.md
  - DEC-005
revision: v4
```

### IDEA-004 產品合併前門、GitHub 留言、現況板窄路同 apply 方便做法（部份已上線）

```memory-item
id: IDEA-004
category: 理想／未做
who: 設計確認
what: "要跟嘅新標準已寫入 HARNESS／PACK／MASTER_DESIGN。現況要分清已上線同尚未上線，唔好寫成全部已經運行或全部未做：（1）產品 main 合併掣已經強制 ci、high-risk 同 ai-explain；（2）真正產品 PR 的審查主場已經係 GitHub 留言（產品 PR #44）；Discord 只用嚟討論。第一線已經唔會再自動開 Discord「請審查、準備入 main」。五個用法標籤仍然在，包括人手用「請審查、準備入 main」開討論帖；（3）監測／第一線機械人寫入現況板「待確認」（`PEND-###`）的窄路已經上線：只開或更新只改 `jiance檢測倉/CURRENT_STATUS.md`「待確認」節嘅產品倉 pull request。第一線仍然唔可以合併、確認、或改已拍板正文；狀態欄定名為現況板「代碼已入、記憶未確認」（只限 `ALIGN-###`），寫入已上線。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。觸發同跳過條件見 DEC-022。（4）bash scripts/dispatch-official-apply.sh（產品 PR #33）仍然要先打準 APPLY 先會 dispatch。之後，若已登入嘅 gh 帳號係已列名嘅 gcp-apply User reviewer，腳本可以只自動批准呢一次剛 dispatch 的 run。若自動批准失敗或呢個登入唔在名單，仍然要人手喺該 run 批准 gcp-apply。合併產品 main 仍然唔會自動 apply。本地 terraform apply 唔係官方。Dispatch 本身唔係 terraform apply。GUI Run workflow 仍然要喺 confirm 欄打準 APPLY；唔改 GUI 表單設計。封閉名單仍然空，唔好新設。"
area: 審查流程
until_when: null
links:
  - HARNESS.md
  - PACK.md
  - MASTER_DESIGN.md
  - CURRENT_STATUS.md
revision: v10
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
