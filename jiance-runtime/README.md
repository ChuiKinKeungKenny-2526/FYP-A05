# jiance-runtime

呢個資料夾係泊車副駕第一線審查機械人 `parking-review-bot` 嘅運行源碼，用 prefix 放喺產品倉入面，同 `jiance檢測倉/` 並列。

佢**唔係**官方記憶。官方記憶唯一 Git 來源係產品倉 `jiance檢測倉/`。呢個資料夾亦**唔經**產品 official apply；部署只去獨立審查專案 Project B（`fyp-a05-jiance-review`，地區 `asia-east2`）嘅 Cloud Run 同 Artifact Registry。密鑰只住 Project B Secret Manager，唔入 git。

## 線上映像

2026-12-06 11:20 香港時間，停自動開帖改動已經部署到 Project B，並承接 100% 流量。當時核對到嘅線上映像係：

- 服務：`parking-review-bot`（專案 `fyp-a05-jiance-review`，地區 `asia-east2`）
- 就緒修訂：`parking-review-bot-00027-nw4`（Ready 2026-12-06 11:20:07 HKT），100% 流量
- 映像：`asia-east2-docker.pkg.dev/fyp-a05-jiance-review/review/parking-review:20261206-1119`
- digest：`sha256:989cd0a24123620aa06ff3d66e36a7f2688dc72c173339beb3d7e420f2ccf982`

產品 PR 審查寫喺 GitHub 留言。可選 `GITHUB_TOKEN` 仍然只讀。呢段係 2026-12-06 嘅部署紀錄，唔係今次 Discord 頻道說明。

舊嘅本機草稿測試並無一併放入，因為有部份同當初對齊嘅線上映像 `parking-review:20261201-2025`（修訂 `parking-review-bot-00026-lzh`）唔一致。

## 討論同審查主場

Discord 伺服器「泊車副駕 官方」用 `#計劃討論`、`#檢查通知`、`#待確認通知`。機械人係「泊車副駕 測試」。討論去 `#計劃討論`。要機械人答，就 @ 佢，或者回覆佢之前嘅訊息。官方問題讀產品倉 `jiance檢測倉/`（尤其 PACK.md）。而家狀態跟 `CURRENT_STATUS.md`。產品 PR 的審查寫喺該張 pull request 的 GitHub 留言。檢查結果留喺 GitHub Actions 同該張 pull request。

可選 `GITHUB_TOKEN` 仍然只讀，只用嚟提高 GitHub 讀取限額。呢個機械人唔會寫 GitHub pull request 評論。

## 本機檢查（唔使 token）

喺呢個資料夾入面：

```sh
export PYTHONPATH=src
python3 -m parking_review smoke
```

冇 `DISCORD_BOT_TOKEN` 就唔會啟動 Discord Gateway。

## 現況板待確認窄路

第一線程式真係為指定確認人記下待確認項目之後，可以用 `GITHUB_STATUS_TOKEN` 只改 `jiance檢測倉/CURRENT_STATUS.md` 嘅「待確認」節（`PEND-###`），跑官方 `python3 jiance檢測倉/scripts/check_memory_schema.py --root jiance檢測倉`，再開或更新一張只改呢個檔嘅產品倉 pull request。

- 環境變數：`GITHUB_STATUS_TOKEN`。Secret Manager 名稱仍然係 `github-status-token`。呢支權杖需要產品倉 `contents:write` 同 `pull_requests:write`。
- 唔擴大只讀 `GITHUB_TOKEN`／`github-token`。唔改用 `GITHUB_ISSUES_TOKEN`／`github-issues-token`。
- 未設定 token 就略過：唔開 pull request、唔寫檔、唔當成確認。
- 機械人拒絕推送產品倉 `main`，亦拒絕合併。合併仍然係指定確認人用「合 PR #N」。
- 呢條路只寫待確認。唔改 ALIGN、DEMO、IDEA、GAP 或其他節，唔改已拍板檔，唔改精煉包戳。
- 預設 `JIANCE_REPO` 係產品倉，`JIANCE_MEMORY_PREFIX` 係 `jiance檢測倉`。本地 `MEMORY_LOCAL_ROOT` 可以指向官方記憶資料夾（前綴留空），或者指向產品倉根（用前綴）。
- 呢份改動本身唔建立密鑰、唔部署 Project B、唔寫線上服務。真寫入要等之後部署，而且要有真正嘅待確認項目。

## 現況板代碼已入窄路（狀態欄 v1）

狀態欄就係現況板已有標題「## 代碼已入、記憶未確認」。自動排程預設已經停咗，Discord 就緒之後唔會自動開呢類 pull request。寫入器仍然留喺程式入面。只有環境變數 `STATUS_ALIGN_POLLER_ENABLED` 設成 `1`、`true`、`on` 或 `yes` 先至會再排程。未設定、空白或其他值都係關閉。呢個開關唔會停讀 `GITHUB_STATUS_TOKEN`。待確認窄路、完整回流、精煉包日期戳仍然用同一支權杖。

開啟之後，程式先會喺見到產品 pull request 合併入 `main`，而且嗰張唔係只改 `jiance檢測倉/` 嘅官方記憶 PR、官方記憶仍然未對齊時，用同一支 `GITHUB_STATUS_TOKEN` 只改呢一節，項目只可以係 `ALIGN-###`。

- v1 嘅 `what` 固定為「只入咗 main、未上雲」。機械人唔會寫成已正式上雲。
- 只記寫入器第一次出現喺產品 `main` 之後先合併嘅產品 pull request。登陸以 `jiance-runtime/src/parking_review/status_align.py` 喺 `main` 最早一次合併入 main 嘅 pull request 為準：用佢嘅 `merged_at` 做截止，並按編號略過呢張登陸 PR。`merged_at` 早於或等於截止時間嘅都略過。查唔到所屬 pull request 就當未見登陸，嗰個週期完全唔寫。14 日回望只補登陸之後嘅空窗，唔回望登陸之前嘅歷史。
- 標記係 `<!-- status-align-board -->`，同待確認嘅 `<!-- status-pending-board -->` 分開。同時只維持一張寫入器 pull request。
- 純測試、改動清單入面有官方記憶檔、或者讀唔到官方記憶，都保守唔寫。官方記憶專用 PR 唔觸發。
- 只改 ALIGN 一節。待確認、Demo、試行中、已知差距、開放問題、理想／未做、已拍板檔、精煉包戳都唔摸。寫入前跑 `python3 jiance檢測倉/scripts/check_memory_schema.py --root jiance檢測倉`。
- 模型唔可以呼叫呢條路。未設定權杖就略過。機械人拒絕推送 `main`，亦拒絕合併。
- 呢份改動唔建立新 secret、唔部署 Cloud Run、唔改官方記憶。官方記憶仍然寫「寫入尚未上線」，要等指定確認人另合併先至可以改呢句。

## 精煉包日期戳窄路

指定確認人合併一張只改 `jiance檢測倉/` 嘅官方記憶產品 pull request，而且確實改到已拍板正文，或者改到 `PACK.md` 硬規則、`required_files`、或日期戳以外嘅精煉包正文之後，程式可以用同一支 `GITHUB_STATUS_TOKEN` 開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request。

已拍板正文係 `jiance檢測倉/` 入面嘅 `MASTER_DESIGN.md`、`EDGE_CASES.md`、`DECISIONS.md`、`HARNESS.md`、`DISCORD_USAGE.md`、`REPLY_REFS.md`、`README.md`、`CODEOWNERS`、`scripts/check_memory_schema.py`。`jiance-runtime/README.md` 唔算觸發檔。

- 只改兩處，而且要一齊對齊：pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期。日期係該次合併當日嘅香港日期（`Asia/Hong_Kong`），唔用 UTC 日曆。
- 唔改 `pack_version`。保持檔案入面當下字串，唔會自動升版本。
- 唔改硬規則、`required_files`、其他精煉包正文，亦唔改其他官方記憶檔。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。
- 唔觸及只改 `CURRENT_STATUS.md` 嘅 ALIGN／PEND 寫入器 pull request，亦唔觸及只改現況板嘅官方記憶 pull request。
- 若日期戳已經係該次合併嘅香港日期，或者確認人已經喺同一張官方記憶 pull request 自己改咗戳，就跳過，唔開空 pull request。
- 只記寫入器第一次出現喺產品 `main` 之後先合併嘅官方記憶 pull request。登陸以 `jiance-runtime/src/parking_review/pack_stamp.py` 喺 `main` 最早一次合併入 main 嘅 pull request 為準。查唔到就當未見登陸，嗰個週期完全唔寫。14 日回望只補登陸之後嘅空窗。
- 權杖缺失就略過：唔開 pull request、唔寫入、唔算確認。模型同 Discord 訊息處理唔可以呼叫呢條路。只由程式排程觸發。
- 機械人拒絕推送產品倉 `main`，亦拒絕合併。指定確認人如果同意，先用「合 PR #N」。
- 呢條日期戳路徑唔喺 Discord 發通知。
- 寫入前跑 `python3 jiance檢測倉/scripts/check_memory_schema.py --root jiance檢測倉`。
- 官方文字仍然寫「精煉包版本戳寫入仍然尚未上線」。呢條程式路徑唔改呢句，亦唔等於已經上線。
- 呢份改動唔部署、唔改官方記憶。

## 源碼入面嘅收集同確認掣

下面描述 `return_flow.py` 源碼仍然有嘅路徑，唔係 Discord 現行用法。現行討論去 `#計劃討論`。官方記憶確認係指定確認人自己改檔並合併。

源碼入面，指定確認人發「收集」之後，程式一次只顯示一項，並附上確認掣同駁回掣。兩個入口共用允許名單、審計同版本指紋：（甲）顧問對話入面嘅「收集」；（乙）源碼仍然有嘅私人頻道確認掣。顧問唔係必要閘口。

源碼喺撳確認或駁回之後，用 `GITHUB_STATUS_TOKEN` 開一張對住產品 `main` 嘅 pull request：更新現況板、升 `PACK.md` 嘅 `pack_version`（唔係只改日期）。駁回先至加可搜尋嘅已駁回決策。已駁回項目唔長期留喺現況板；只有仲有代碼要改返，先加 `ALIGN-###` 並設 `revert_remaining: true`。然後源碼會嘗試喺原討論通知結果。駁回通知會寫明已經按暫行指引做咗、或者已經入產品 `main` 嘅普通部份，係保留定要改返。

- Emoji、讚好、一句「OK」、打字「確認」都唔算確認。冇自動批准，冇批量確認。正文改過，舊確認作廢，要再收集嗰份新版本。指紋若有，會綁死確認人見過嗰份正文。
- 硬規則、`required_files`、日期戳、`CODEOWNERS` 都唔改。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。
- 機械人拒絕推產品 `main`，拒絕合併。指定確認人合併之後，現況板同已拍板正文先至算寫入。
- 待確認窄路、狀態欄窄路、精煉包日期戳窄路保持原樣。日期戳仍然唔升 `pack_version`。
- 模型、第一線審查、反應都唔可以呼叫呢條路。第一線仍然唔可以確認、唔可以自行改已拍板正文、唔可以自行合併。
- 官方記憶仍然寫完整回流尚未建成。呢段程式路徑唔改 `jiance檢測倉/` 嚟宣佈已經建成。
