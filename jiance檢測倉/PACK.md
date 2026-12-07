# 精煉包

```pack-meta
pack_version: PACK-v1.5
issued_on: "2026-12-07"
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

**現行版本：PACK-v1.5**（2026-12-07）  
若你手上嘅精煉包唔係呢個版本，**先更新再繼續**。

- 而家官方記憶：https://github.com/ChuiKinKeungKenny-2526/FYP-A05/tree/main/jiance檢測倉
- 產品倉：https://github.com/ChuiKinKeungKenny-2526/FYP-A05
- 官方記憶唯一 Git 來源係產品倉資料夾 `jiance檢測倉/`。見 DEC-001
- 對齊產品官方 `main`：2026-12-06 15:05:10（香港時間）`043a242cae7d5b9042d32e09e16949959e2e71d8`（產品 PR #48 合併）。即時修訂名、digest、流量百分比唔寫喺呢個資料夾。快樂路徑同 2026-11-30 歷史 apply 見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。

## 去邊度睇

| 要查 | 打開 |
|---|---|
| 已拍板設計、邊啲仲未建成 | [`MASTER_DESIGN.md`](MASTER_DESIGN.md) |
| 已知案例、密鑰抹除類（表面得、其實唔同單） | [`EDGE_CASES.md`](EDGE_CASES.md) |
| 而家最新狀態（待確認、Demo 暫用、已知差距；已入產品 `main` 或已正式上雲但官方記憶尚未對齊） | [`CURRENT_STATUS.md`](CURRENT_STATUS.md)（每次做嘢前必睇；要理解最新狀態就去呢度） |
| 已駁回、已被取代嘅決定 | [`DECISIONS.md`](DECISIONS.md) |
| 審查、確認、程式閘口同暫行指引 | [`HARNESS.md`](HARNESS.md) |
| Discord（傾偈同交換意見；#檢查通知同 #待確認通知已經存在並在用） | [`DISCORD_USAGE.md`](DISCORD_USAGE.md) |
| 已拍板文件確認人名單 | [`CODEOWNERS`](CODEOWNERS) |
| 回覆引用索引（編號、短寫法還原頁面、暫行限制複製段） | [`REPLY_REFS.md`](REPLY_REFS.md) |

產品細節以產品倉官方文件為準，尤其是 [`UNIFIED_BASELINE.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/UNIFIED_BASELINE.md)、[`OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md)、[`CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md) 同 [README](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/README.md)。呢個資料夾唔另建第二份產品基線。

擷取窗口、`raw/` 生命週期、產品 CI／官方 apply 路徑，同產品倉 `main` 必需要求狀態檢查 `ci`、`high-risk`、`ai-explain`，已經落地；現況板唔再把佢哋列做差距或未做。獨立審查專案（Project B）`fyp-a05-jiance-review`（地區 `asia-east2`，帳單已連結）同第一線服務 `parking-review-bot` 已經運行，亦唔再列做未做。該服務讀產品倉 `jiance檢測倉/` 同產品倉官方文件。第一線仍然唔可以合併、確認、或改已拍板正文，亦唔寫入產品 App 雲端。把程式推上 GitHub 仍然唔會自動 apply。原文欄精簡仍然未完成。收集確認面已上線。#檢查通知同只有確認人可睇嘅 #待確認通知已經存在並在用。真正產品 PR 的審查主場係 GitHub 留言；Discord 只用嚟討論。Discord 用嚟傾偈同交換意見。官方問題請直接睇 GitHub 產品倉官方記憶（jiance檢測倉/，尤其 PACK.md），亦可以用自己嘅 AI 讀呢啲檔。而家狀態跟 CURRENT_STATUS.md。產品改動開對住產品 main 嘅 pull request。審查意見同檢查結果留喺該張 pull request 嘅 GitHub 留言同 Actions。產品倉 `.github/workflows/ci-failure-note.yml`（工作流程名「檢查失敗留言」）會喺名為 `CI` 的工作流程完結之後，由 `main` 跑；只會喺對住產品 `main`、而且必需要求檢查名剛好係 `ci` 失敗時，喺嗰張產品 pull request 留一則去重留言。`high-risk` 同 `ai-explain`（包括「需要長評」「普通高風險」）唔會因此留呢則留言。呢個工作流程本身唔係必需要求檢查，唔改合併掣；留言寫唔到亦唔會令 `ci` 失敗。呢條路徑冇用 Vertex／模型。檢查結果同某次檢查點解失敗，以 GitHub Actions 同該張 pull request 嘅 GitHub 留言為準。`#檢查通知` 放短通知，包括討論串已經寫低模型補充；檢查結果留喺 GitHub。自動 @、夜間品質審查、第一線重調未上線，唔好寫成已經運行。見 [`CURRENT_STATUS.md`](CURRENT_STATUS.md)。

官方換映像嘅快樂路徑（產品 PR #30 起）係一張 pin-only 產品 pull request，加一次官方 [apply.yml](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/workflows/apply.yml)：只可以 `workflow_dispatch`、分支 `main`、confirm 正好 `APPLY`、Environment `gcp-apply`。官方 workflow 唔 build、唔 push `hkparking` 映像；人手先 build 並 push 入已經存在嘅庫。同一次 run 開新 revision，等到 Ready（約 180 秒），再把 100% 同現有 0% `cand` 切去該具名 revision，然後先開記錄 pull request 寫 `backend_traffic_revision`。流量已經切咗，記錄 pull request 唔好再 apply。Ready 一直唔出現，流量留喺之前嘅 revision，唔開記錄 pull request。合併入 `main` 仍然唔會自動 apply。人手 pull request 要隔離：CI 仍然會令 pin 同 traffic 夾雜、旋鈕夾雜、同 `LATEST` 失敗關閉。Knob-only 同 traffic-revision-only 仍然喺，用嚟處理舊單或回滾，唔會自動切流量。唔好再把「兩次人手 apply／再開一張只改 traffic 嘅 pull request」寫成現行設計；2026-11-30 嗰次滾動只係歷史，見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。

產品倉 `main` 要追上最新先可以合併。指定確認人於 2026-12-01 親眼確認 Settings「Require branches to be up to date before merging」已經開啟；呢個資料夾冇用 API 核對 `strict`。呢項唔阻止開 pull request。GitHub 因為分支落後而擋住合併時，唔好另開新 pull request，要喺同一張更新。詳見 [`HARNESS.md`](HARNESS.md) 第 9 節。呢項唔守護官方 apply。

## 硬規則（必須寫喺精煉包入面，唔好只靠另開長文）

1. **高風險清單**（未確認前，唔入產品倉 `main`）：資料攝取／排程；密鑰；Artifact Registry `hkparking`；正式 Cloud Run 映像、流量或修訂；會破壞 API 或已拍板架構嘅改動；密鑰抹除類（表面睇落得，其實唔係同一單）。改動細唔等於低風險。
2. **未確認嘅建議、Discord 傾偈、暫行指引，都唔係官方記憶。** 官方記憶以 Git 為準。位置見 DEC-001。舊傾偈唔可以蓋過 Git。
3. **Emoji 反應、讚好、一句「OK」，永遠唔算確認。** 只有允許名單上嘅確認動作，先可以寫入已拍板。
4. **Proposed ≠ 已拍板。** 建議、可行性、同學編程 AI 嘅計劃、尚未確認嘅暫行指引，一律不是已拍板。
5. 若精煉包版本過期，先更新再做判斷。
6. **官方記憶檔只可以由指定確認人編輯。** 同學同同學編程 AI 想改，只可以通知指定確認人。官方記憶 PR 係只改 `jiance檢測倉/` 嘅產品倉 pull request，由指定確認人合併。待確認窄路係只開或更新只改 `jiance檢測倉/CURRENT_STATUS.md`「待確認」節（`PEND-###`）嘅產品倉 pull request。第一線仍然唔可以合併、確認、或改已拍板正文。「合 PR #N」仍然只可以由指定確認人使用。產品功能 PR 唔好隨便改 `jiance檢測倉/`，亦永唔用「合」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。觸發同跳過條件見 DEC-022。見 DEC-001。
7. **要理解最新狀態，就去現況板。** 包括「代碼已入產品 `main`、官方記憶未確認」同「已正式上雲、官方記憶尚未對齊」。「狀態欄」定名為現況板「代碼已入、記憶未確認」，只限 `ALIGN-###`。待確認窄路已經上線；狀態欄自動寫入功能已有，而家預設關。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。見 DEC-001、DEC-022。

補充（同樣有效）：雲端第一線唔可以自行確認，亦唔可以寫入已拍板正文。本系統唔寫入產品 App 嘅 Google Cloud 專案，亦唔自動 `terraform apply`。讀現況板唔等於把板上嘅即時雲端現況句子（映像係咪已經／尚未／仲未返到、修訂名、映像標籤、流量百分比）寫成已核實嘅當下事實；呢類問題只可以叫人睇現況板原文。

空位資料路徑：官方係由排程工作下載運輸署開放數據，先寫入 `raw/`，再做成地區 snapshot；`manifest.json` 指向而家已發布嘅物件。App 只問官方產品 API，唔直接連政府資料源。若 manifest 或其所指嘅 snapshot 缺失，產品 API 必須回 HTTP `503`，唔可以編造資料。呢個同個別車場回 UNKNOWN，同鎖位／commit 因競爭而回 `503 CONTENTION`，唔係同一件事。見產品倉 README「Snapshot and POI data required」，同呢個資料夾 `EDGE_CASES.md`「API 同已拍板架構」。

普通產品改動（介面、測試、實作已拍板設計、已標明而且唔觸及正式雲端嘅 Demo）要過同一道前門先合併進產品 `main`：產品 CI 通過、分支追上 `main`、第一輪高風險檢查 OK（必須睇實際改動檔，唔係只睇標題）、同 AI 解釋（簡單可以短 OK；只可以喺高風險已過之後；AI 仍然要喺有問題時升級）。前門四項仍然係要跟嘅標準；產品倉 `main` 合併掣而家強制 `ci`、`high-risk` 同 `ai-explain` 呢三個 required status check。`ai-explain` 要有 AI 留言先至可以合併。模型或整體失敗會自動再試一次。「需要長評」同普通短評令檢查成功；「需要長評」嘅第一行同檢查摘要寫「需要長評（唔擋合併）」。「普通高風險」令檢查失敗，要經確認人。最高風險仍然令檢查失敗。同學把確認人指向該張 pull request。該張 pull request 就係紀錄。若阻擋代表官方規則要改，通知確認人更新官方記憶。詳見 [`HARNESS.md`](HARNESS.md)。若官方記憶尚未對齊，現況板必須用 `ALIGN-###` 留下「代碼已入、記憶未確認」，並分清「只入咗 `main`、未上雲」同「已經正式上雲」；已正式上雲但記憶未對齊同樣要留喺現況板，唔可以無聲消失。純測試，或細改動而且已經同已拍板記憶完全對齊，唔使另開 `ALIGN-###`。已入產品 `main` 嘅 Demo 暫用，記作 `DEMO-###`，唔好改用 ALIGN。淨係改 UI、唔涉及雲端改動：合併後唔使另外 official apply。合併產品 `main` 唔等於更新官方記憶，亦唔等於已經上雲。若普通同高風險拆不開，只准喺分支準備，唔好話可以先入產品 `main`。
