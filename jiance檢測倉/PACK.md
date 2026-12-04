# 精煉包

```pack-meta
pack_version: PACK-v1.5
issued_on: "2026-11-30"
required_files:
  - README.md
  - PACK.md
  - MASTER_DESIGN.md
  - EDGE_CASES.md
  - CURRENT_STATUS.md
  - DECISIONS.md
  - HARNESS.md
  - DISCORD_USAGE.md
  - REPLY_REFS.md
  - scripts/check_memory_schema.py
  - CODEOWNERS
```

呢份係**短地圖加硬規則**，唔係官方設計全文。做嘢前先讀完，再按需要打開下面嘅正文。

**現行版本：PACK-v1.5**（2026-11-30）  
若你手上嘅精煉包唔係呢個版本，**先更新再繼續**。

- 本倉（官方記憶）：https://github.com/ChuiKinKeungKenny-2526/FYP-A05-jiance
- 產品倉（唔係本倉）：https://github.com/ChuiKinKeungKenny-2526/FYP-A05
- 對齊產品官方 `main`：2026-12-01 19:56（香港時間）`57bc16244555561ba8ebf19d644b3094cd05778c`（產品 PR #30 合併）。即時修訂名、digest、流量百分比唔寫喺本倉。快樂路徑同 2026-11-30 歷史 apply 見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。

## 去邊度睇

| 要查 | 打開 |
|---|---|
| 已拍板設計、邊啲仲未建成 | [`MASTER_DESIGN.md`](MASTER_DESIGN.md) |
| 已知案例、密鑰抹除類（表面得、其實唔同單） | [`EDGE_CASES.md`](EDGE_CASES.md) |
| 而家有冇待確認、Demo 暫用、已知差距 | [`CURRENT_STATUS.md`](CURRENT_STATUS.md)（每次做嘢前必睇） |
| 已駁回、已被取代嘅決定 | [`DECISIONS.md`](DECISIONS.md) |
| 審查、確認、程式閘口同暫行指引 | [`HARNESS.md`](HARNESS.md) |
| Discord 頻道同標籤（伺服器、論壇、五個標籤已有；#檢查通知同 #待確認通知已經存在並在用） | [`DISCORD_USAGE.md`](DISCORD_USAGE.md) |
| 已拍板文件確認人名單 | [`CODEOWNERS`](CODEOWNERS) |
| 回覆引用索引（編號、短寫法還原頁面、暫行限制複製段） | [`REPLY_REFS.md`](REPLY_REFS.md) |

產品細節以產品倉官方文件為準，尤其是 [`UNIFIED_BASELINE.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/UNIFIED_BASELINE.md)、[`OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md)、[`CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md) 同 [README](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/README.md)。本倉唔另建第二份產品基線。

擷取窗口、`raw/` 生命週期、產品 CI／官方 apply 路徑，同本倉 `main` 分支保護，已經落地；現況板唔再把佢哋列做差距或未做。獨立審查專案（Project B）`fyp-a05-jiance-review`（地區 `asia-east2`，帳單已連結）同第一線服務 `parking-review-bot` 已經運行，亦唔再列做未做。該服務讀本倉同公開產品倉官方 Git，唔可以確認，唔可以寫已拍板正文，亦唔寫入產品 App 雲端。把程式推上 GitHub 仍然唔會自動 apply。原文欄精簡同收集確認面仍然未完成。#檢查通知同只有確認人可睇嘅 #待確認通知已經存在並在用。對住產品 `main`、可以審查嘅人類 fork 或 pull request，自動開「請審查、準備入 main」已經運行（草稿要等；Dependabot 同其他機械人唔開）。CI 自動解釋、自動 @、自動開解釋帖、夜間品質審查、第一線重調未上線，唔好寫成已經運行。見 [`CURRENT_STATUS.md`](CURRENT_STATUS.md)。

官方換映像嘅快樂路徑（產品 PR #30 起）係一張 pin-only 產品 pull request，加一次官方 [apply.yml](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/workflows/apply.yml)：只可以 `workflow_dispatch`、分支 `main`、confirm 正好 `APPLY`、Environment `gcp-apply`。官方 workflow 唔 build、唔 push `hkparking` 映像；人手先 build 並 push 入已經存在嘅庫。同一次 run 開新 revision，等到 Ready（約 180 秒），再把 100% 同現有 0% `cand` 切去該具名 revision，然後先開記錄 pull request 寫 `backend_traffic_revision`。流量已經切咗，記錄 pull request 唔好再 apply。Ready 一直唔出現，流量留喺之前嘅 revision，唔開記錄 pull request。合併入 `main` 仍然唔會自動 apply。人手 pull request 要隔離：CI 仍然會令 pin 同 traffic 夾雜、旋鈕夾雜、同 `LATEST` 失敗關閉。Knob-only 同 traffic-revision-only 仍然喺，用嚟處理舊單或回滾，唔會自動切流量。唔好再把「兩次人手 apply／再開一張只改 traffic 嘅 pull request」寫成現行設計；2026-11-30 嗰次滾動只係歷史，見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。

產品倉 `main` 要追上最新先可以合併。指定確認人於 2026-12-01 親眼確認 Settings「Require branches to be up to date before merging」已經開啟；本倉冇用 API 核對 `strict`。呢項唔阻止開 pull request。GitHub 因為分支落後而擋住合併時，唔好另開新 pull request，要喺同一張更新。詳見 [`HARNESS.md`](HARNESS.md) 第 9 節。呢項唔守護官方 apply。

## 硬規則（必須寫喺精煉包入面，唔好只靠另開長文）

1. **高風險清單**（未確認前，唔入產品倉 `main`）：資料攝取／排程；密鑰；Artifact Registry `hkparking`；正式 Cloud Run 映像、流量或修訂；會破壞 API 或已拍板架構嘅改動；密鑰抹除類（表面睇落得，其實唔係同一單）。改動細唔等於低風險。
2. **未確認嘅建議、Discord 傾偈、暫行指引，都唔係官方記憶。** 官方記憶只喺本 Git 倉庫嘅已拍板文件同現況板。舊傾偈唔可以蓋過 Git。
3. **Emoji 反應、讚好、一句「OK」，永遠唔算確認。** 只有允許名單上嘅確認動作，先可以寫入已拍板。
4. **Proposed ≠ 已拍板。** 建議、可行性、同學編程 AI 嘅計劃、尚未確認嘅暫行指引，一律不是已拍板。
5. 若精煉包版本過期，先更新再做判斷。

補充（同樣有效）：雲端第一線唔可以自行確認，亦唔可以寫入已拍板正文。本系統唔寫入產品 App 嘅 Google Cloud 專案，亦唔自動 `terraform apply`。讀現況板唔等於把板上嘅即時雲端現況句子（映像係咪已經／尚未／仲未返到、修訂名、映像標籤、流量百分比）寫成已核實嘅當下事實；呢類問題只可以叫人睇現況板原文。

空位資料路徑：官方係由排程工作下載運輸署開放數據，先寫入 `raw/`，再做成地區 snapshot；`manifest.json` 指向而家已發布嘅物件。App 只問官方產品 API，唔直接連政府資料源。若 manifest 或其所指嘅 snapshot 缺失，產品 API 必須回 HTTP `503`，唔可以編造資料。呢個同個別車場回 UNKNOWN，同鎖位／commit 因競爭而回 `503 CONTENTION`，唔係同一件事。見產品倉 README「Snapshot and POI data required」，同本倉 `EDGE_CASES.md`「API 同已拍板架構」。

普通產品改動（介面、測試、實作已拍板設計、已標明而且唔觸及正式雲端嘅 Demo）可以在產品 CI 通過後合併進產品 `main`。若官方記憶尚未對齊，現況板必須用 `ALIGN-###` 留下「代碼已入、記憶未確認」，唔可以無聲消失。純測試，或細改動而且已經同已拍板記憶完全對齊，唔使另開 `ALIGN-###`。已入產品 `main` 嘅 Demo 暫用，記作 `DEMO-###`，唔好改用 ALIGN。若普通同高風險拆不開，只准喺分支準備，唔好話可以先入產品 `main`。
