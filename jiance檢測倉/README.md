# 泊車副駕官方記憶

呢個資料夾放住泊車副駕 **官方記憶同架構審查約定**。官方記憶唯一 Git 來源係產品倉資料夾 `jiance檢測倉/`。見 [`DECISIONS.md`](DECISIONS.md) DEC-001。

公開網址：https://github.com/ChuiKinKeungKenny-2526/FYP-A05/tree/main/jiance檢測倉

- 產品倉（App、雲端程式、Terraform）：[https://github.com/ChuiKinKeungKenny-2526/FYP-A05](https://github.com/ChuiKinKeungKenny-2526/FYP-A05)
- 呢個資料夾保存已拍板認知、現況板、已知案例、決策紀錄，同雲端第一線要遵守嘅 Harness
- 呢個資料夾唔寫入產品所用嘅 Google Cloud 專案
- 同學唔使登入都可以讀呢個公開資料夾

產品細節以產品倉官方文件為準，尤其是 [`docs/UNIFIED_BASELINE.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/UNIFIED_BASELINE.md)、[`docs/OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md)、[`docs/CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md) 同 [README](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/README.md)。呢個資料夾唔另建第二份產品基線，亦唔複製產品倉全文。對齊產品官方 `main` 至 2026-12-06 15:05:10（香港時間）`043a242cae7d5b9042d32e09e16949959e2e71d8`（產品 PR #48 合併）。即時修訂名、digest、流量百分比唔寫喺呢個資料夾。快樂路徑同 2026-11-30 歷史 apply 見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。

## 點用精煉包

做任何查詢、可行性判斷、改動建議或審查之前：

1. 打開呢個資料夾嘅 [`PACK.md`](PACK.md)，把**成份短地圖**丟俾你用緊嘅編程 AI。
2. 確認精煉包版本仍然係 [`PACK.md`](PACK.md) 開頭寫明嗰個；若過期，先更新再繼續。
3. 按短地圖指示，再打開你今次用得着嘅正文（至少要睇 [`CURRENT_STATUS.md`](CURRENT_STATUS.md)）。
4. 詳細設計、已知案例、已駁回決定，用到先至打開，唔好假設舊對話已經係最新官方記憶。

精煉包係目錄加硬規則，唔係把全部官方設計一次倒進去。

## 文件

| 檔案 | 用途 |
|---|---|
| [`PACK.md`](PACK.md) | 精煉包：短地圖、現行版本、硬規則 |
| [`MASTER_DESIGN.md`](MASTER_DESIGN.md) | 已拍板設計；清楚標明「已設計但未實作」 |
| [`EDGE_CASES.md`](EDGE_CASES.md) | 已知事件同邊緣案例，包括密鑰抹除類 |
| [`CURRENT_STATUS.md`](CURRENT_STATUS.md) | 現況板：最新狀態（待確認、Demo 暫用、已知差距；已入 main 或已上雲但記憶未對齊） |
| [`DECISIONS.md`](DECISIONS.md) | 可搜尋決策紀錄（已拍板、已駁回、已取代） |
| [`HARNESS.md`](HARNESS.md) | 審查同確認手續：程式閘口 vs AI 判斷 |
| [`DISCORD_USAGE.md`](DISCORD_USAGE.md) | Discord 用法（傾偈同交換意見；#檢查通知同 #待確認通知已經存在並在用） |
| [`scripts/check_memory_schema.py`](scripts/check_memory_schema.py) | 唔經模型嘅格式檢查 |
| [`CODEOWNERS`](CODEOWNERS) | 已拍板文件嘅審查名單 |

## 檢查官方記憶格式

唔經語言模型。核對編號、分類、必填欄位、連結，同回覆引用索引係咪齊：

```sh
python3 jiance檢測倉/scripts/check_memory_schema.py --root jiance檢測倉
```

喺產品倉根目錄跑。`--root` 係官方記憶資料夾。成功完結碼係 0；有錯會列出檔案同項目編號。

喺產品倉根目錄跑 `python3 jiance檢測倉/scripts/check_memory_schema.py --root jiance檢測倉`。見 DEC-001。

## 而家仲未做嘅

以下已經設計，但**尚未建成**，唔好當成已經上線：

- 自動 @、夜間品質審查、第一線重調未上線。

以下**已經落地**，唔好再寫成未做：

- 完整回流已上線：指定確認人可用「收集」、確認掣或駁回掣（顧問對話同後備入口），確認或駁回後開產品倉 PR 更新現況板、升 `pack_version`、並通知原討論；仍然唔取代確認人自己改已拍板正文。
- 真正產品 PR 的審查主場已經係 GitHub 留言（產品 PR #44，已合併並部署到 Project B）。Discord 只用嚟討論。Discord 用嚟傾偈同交換意見。官方問題請直接睇 GitHub 產品倉官方記憶（jiance檢測倉/，尤其 PACK.md），亦可以用自己嘅 AI 讀呢啲檔。而家狀態跟 CURRENT_STATUS.md。產品改動開對住產品 main 嘅 pull request。審查意見同檢查結果留喺該張 pull request 嘅 GitHub 留言同 Actions。檢查結果同某次檢查點解失敗，以 GitHub Actions 同該張 pull request 嘅 GitHub 留言為準。`#檢查通知` 放短通知，包括討論串已經寫低模型補充；檢查結果留喺 GitHub。
- 產品倉 `.github/workflows/ci-failure-note.yml`（工作流程名「檢查失敗留言」；產品 PR #46）會喺名為 `CI` 的工作流程完結之後，由 `main` 跑。只會喺對住產品 `main`、而且必需要求檢查名剛好係 `ci` 失敗時，喺嗰張產品 pull request 留一則去重留言。`high-risk` 同 `ai-explain`（包括「需要長評」「普通高風險」）唔會因此留呢則留言。呢個工作流程本身唔係必需要求檢查，唔改合併掣；留言寫唔到亦唔會令 `ci` 失敗。呢條路徑冇用 Vertex／模型。
- 產品倉獨立高風險檢查 `high-risk`，同獨立檢查 `ai-explain`，已經接到產品 `main` 合併掣，同 `ci` 一齊強制（2026-12-05 再核對）。
- 產品倉 CI 路徑，同官方 `apply.yml` 加 GitHub Environment `gcp-apply`，已經喺產品 `main`。正式 apply 只可以由 `main` 以 `workflow_dispatch` 觸發，要輸入 `APPLY`，並經 `gcp-apply` 批准。IDE：`bash scripts/dispatch-official-apply.sh`（產品 PR #33），仍然要先喺 `Confirmation:` 打準 `APPLY` 先會 dispatch。之後，若已登入嘅 `gh` 帳號係已列名嘅 `gcp-apply` User reviewer，腳本可以只自動批准呢一次剛 dispatch 的 run；若自動批准失敗或呢個登入唔在名單，仍然要人手喺該 run 批准 `gcp-apply`。GUI：apply.yml 頁 Run workflow，`confirm` 仍然要打準 `APPLY`，再批准 `gcp-apply`。本地 `terraform apply` 唔係官方。Dispatch 本身唔係 terraform apply。把程式推上 GitHub **仍然唔會**自動 apply。換映像嘅快樂路徑係一張 pin-only pull request 加一次 apply：等到 Ready 先切 100% 同現有 0% `cand`，記錄 pull request 唔好再 apply。唔好再把兩次人手 apply 寫成現行設計。見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)、[`HARNESS.md`](HARNESS.md) 第 10 節，同產品倉 [`docs/CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md)。
- 產品倉 `main` 要追上最新先可以合併。指定確認人於 2026-12-01 親眼確認 Settings「Require branches to be up to date before merging」已經開啟；呢個資料夾冇用 API 核對 `strict`。落後 `main` 就唔好另開 pull request。見 [`HARNESS.md`](HARNESS.md) 第 9 節。呢項唔守護官方 apply。
- 官方記憶必須經產品倉 pull request 入 `main`。產品倉 `main` 必需要求狀態檢查係 `ci`、`high-risk`、`ai-explain`，`enforce_admins` 係 true。`require_code_owner_reviews` 仍然係 false。格式檢查仍然本地跑，唔係第四個必需要求狀態檢查。見 [`HARNESS.md`](HARNESS.md) 第 7 節同 DEC-001。
- 精煉包日期戳寫入已上線（2026-12-06）。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。觸發同跳過條件見 DEC-022。
- 現況板「待確認」窄路已經上線（2026-12-06）：監測／第一線機械人可以喺符合條件時，開或更新一張只改 `jiance檢測倉/CURRENT_STATUS.md`「待確認」節（`PEND-###`）嘅產品倉 pull request。第一線仍然唔可以合併、確認、或改已拍板正文。「狀態欄」定名為現況板「代碼已入、記憶未確認」（只限 `ALIGN-###`）。狀態欄自動寫入功能已有，而家預設關。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。機械人只開或更新只改該節嘅產品倉 pull request；指定確認人合併之後先至算寫入現況板。見 DEC-022。
- 獨立審查專案（Project B）`fyp-a05-jiance-review`（地區 `asia-east2`，帳單已連結）已經開立。第一線 Cloud Run 服務 `parking-review-bot` 正在運行：讀產品倉 `jiance檢測倉/` 同產品倉官方文件；唔可以確認，唔可以寫已拍板正文，亦唔寫入產品 App 雲端 `total-velocity-507606-q2`。真正產品 PR 的審查主場係 GitHub 留言；Discord 只用嚟討論。
- Discord 伺服器「泊車副駕 官方」已經存在，用嚟傾偈同交換意見。官方問題讀 `jiance檢測倉/`（尤其 PACK.md）。而家狀態跟 CURRENT_STATUS.md。#檢查通知同只有確認人可睇嘅 #待確認通知已經存在並在用。

產品倉把程式推上 GitHub **唔會**自動改產品雲端。官方記憶資料夾唔加入產品用嘅 `apply.yml`，亦唔對產品雲端做 `terraform apply`，亦唔改產品倉分支保護。

## 安全

唔好把密鑰、服務帳戶金鑰、`terraform.tfvars`、API 真值或任何秘密寫入呢個資料夾。需要引用產品雲端時，只寫已經公開出現喺產品倉官方文件嘅名稱（例如專案編號、地區、映像庫名），唔好寫入現行密鑰、密碼或未核實嘅即時釘值。
