# FYP-A05 檢測

呢個倉庫係 FYP-A05 **官方記憶同架構審查約定**，獨立於產品 App 倉庫。

公開網址：https://github.com/ChuiKinKeungKenny-2526/FYP-A05-jiance

- 產品倉（App、雲端程式、Terraform）：[https://github.com/ChuiKinKeungKenny-2526/FYP-A05](https://github.com/ChuiKinKeungKenny-2526/FYP-A05)
- 本倉只保存已拍板認知、現況板、已知案例、決策紀錄，同雲端第一線要遵守嘅 Harness
- 本倉**唔係**產品 App，亦**唔會**、**唔可以**寫入產品所用嘅 Google Cloud 專案
- 同學唔使登入都可以讀呢個公開倉庫

產品細節以產品倉官方文件為準，尤其是 [`docs/UNIFIED_BASELINE.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/UNIFIED_BASELINE.md)、[`docs/OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md)、[`docs/CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md) 同 [README](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/README.md)。本倉唔另建第二份產品基線，亦唔複製產品倉全文。對齊產品官方 `main` 至 2026-12-01 19:56（香港時間）`57bc16244555561ba8ebf19d644b3094cd05778c`（產品 PR #30）。即時修訂名、digest、流量百分比唔寫喺本倉。快樂路徑同 2026-11-30 歷史 apply 見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。

## 點用精煉包

做任何查詢、可行性判斷、改動建議或審查之前：

1. 打開本倉嘅 [`PACK.md`](PACK.md)，把**成份短地圖**丟俾你用緊嘅編程 AI。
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
| [`CURRENT_STATUS.md`](CURRENT_STATUS.md) | 現況板：待確認、Demo 暫用、已知差距等 |
| [`DECISIONS.md`](DECISIONS.md) | 可搜尋決策紀錄（已拍板、已駁回、已取代） |
| [`HARNESS.md`](HARNESS.md) | 審查同確認手續：程式閘口 vs AI 判斷 |
| [`DISCORD_USAGE.md`](DISCORD_USAGE.md) | Discord 用法（伺服器、論壇、五個標籤已有；#檢查通知同 #待確認通知已經存在並在用） |
| [`scripts/check_memory_schema.py`](scripts/check_memory_schema.py) | 唔經模型嘅格式檢查 |
| [`CODEOWNERS`](CODEOWNERS) | 已拍板文件嘅審查名單 |

## 檢查官方記憶格式

唔經語言模型。核對編號、分類、必填欄位、連結，同回覆引用索引係咪齊：

```sh
python3 scripts/check_memory_schema.py
```

可選：`python3 scripts/check_memory_schema.py --root .`  
成功完結碼係 0；有錯會列出檔案同項目編號。

## 而家仲未做嘅

以下已經設計，但**尚未建成**，唔好當成已經上線：

- CI 自動解釋、自動 @、自動開解釋帖、夜間品質審查、第一線重調未上線。同學尚未獲通知開始使用
- 指定確認人嘅「收集／確認」動作面

以下**已經落地**，唔好再寫成未做：

- 產品倉 CI 路徑，同官方 `apply.yml` 加 GitHub Environment `gcp-apply`，已經喺產品 `main`。正式 apply 只可以由 `main` 以 `workflow_dispatch` 觸發，要輸入 `APPLY`，並經 `gcp-apply` 批准。把程式推上 GitHub **仍然唔會**自動 apply。換映像嘅快樂路徑係一張 pin-only pull request 加一次 apply：等到 Ready 先切 100% 同現有 0% `cand`，記錄 pull request 唔好再 apply。唔好再把兩次人手 apply 寫成現行設計。見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md) 同產品倉 [`docs/CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md)。
- 產品倉 `main` 要追上最新先可以合併。指定確認人於 2026-12-01 親眼確認 Settings「Require branches to be up to date before merging」已經開啟；本倉冇用 API 核對 `strict`。落後 `main` 就唔好另開 pull request。見 [`HARNESS.md`](HARNESS.md) 第 9 節。呢項唔守護官方 apply。
- 本倉 `main` 經典分支保護已經由本倉擁有者開啟（2026-11-29 約 21:52 香港時間），並於 2026-11-30 調整審查要求。必須經 pull request 先入 `main`；`required_approving_review_count` 係 0（唔要求 GitHub 批准審查）、唔要求 CODEOWNERS 審查、陳舊審查會作廢、管理員都要守規則；冇必需要求嘅狀態檢查（本倉冇 Actions workflow，格式檢查仍然本地跑 `python3 scripts/check_memory_schema.py`）；唔准強推、唔准刪分支。確認仍然係指定確認人睇過該 PR，並明確批准合併之後先合併。見 [`HARNESS.md`](HARNESS.md) 第 7 節。
- 獨立審查專案（Project B）`fyp-a05-jiance-review`（地區 `asia-east2`，帳單已連結）已經開立。第一線 Cloud Run 服務 `parking-review-bot` 正在運行：讀本倉同公開產品倉嘅官方 Git；唔可以確認，唔可以寫已拍板正文，亦唔寫入產品 App 雲端 `total-velocity-507606-q2`。對住產品 `main`、可以審查嘅人類 fork 或 pull request，自動開「請審查、準備入 main」已經運行（草稿要等；Dependabot 同其他機械人唔開）。
- Discord 伺服器「泊車副駕 官方」已經存在。論壇同五個用法標籤已有，第一線已經接上，可以回覆呢五種用法。#檢查通知同只有確認人可睇嘅 #待確認通知已經存在並在用。

產品倉把程式推上 GitHub **唔會**自動改產品雲端。本倉亦唔會加入產品用嘅 `apply.yml`，亦唔會對產品雲端做 `terraform apply`。本倉唔加 GitHub Actions workflow，亦唔改產品倉分支保護。

## 安全

唔好把密鑰、服務帳戶金鑰、`terraform.tfvars`、API 真值或任何秘密寫入本倉。需要引用產品雲端時，只寫已經公開出現喺產品倉官方文件嘅名稱（例如專案編號、地區、映像庫名），唔好寫入現行密鑰、密碼或未核實嘅即時釘值。
