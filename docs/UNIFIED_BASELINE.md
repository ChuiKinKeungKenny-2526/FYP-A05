# 統一起點同已知差距

呢個倉庫嘅統一版本，係 App 分支 `完整app`（commit `a594445`）同雲端分支 `feature/scheduler`（commit `858fb45`）合併後嘅起點。之後嘅改動應該由官方分支 `main` 開出。舊嘅 `完整app` 同 `feature/scheduler` 只作歷史參考，唔好再用舊副本直接改或者 apply。

官方現況、完整度（最後一步做唔做得到）同未驗證項目，見 [`OFFICIAL_STATUS.md`](OFFICIAL_STATUS.md)。

呢次統一有意保留以下已知差距，之後先獨立更新，唔好當成已經定稿。

## 資料擷取排程

而家嘅排程（香港時間）係：

- 6:00–23:59 每 5 分鐘
- 0:00–5:59 每 15 分鐘

之前講定嘅係：

- 繁忙時段 07:30–09:30 同 17:30–20:00：每 5 分鐘
- 夜間 01:00–06:00：每 1 小時
- 其餘時間：每 15 分鐘

## 原始資料生命週期

呢項已經寫入 Terraform。`history/` 階梯不變（30 日轉 Nearline、90 日轉 Coldline、365 日轉 Archive、730 日刪除）。擷取原文放喺 `raw/td_carpark/` 同 `raw/td_meters/`，`raw/` 90 日後刪除。即時快照、`regions/`、`static/`、`manifest.json` 不受影響。

## 原文欄位精簡

邊啲原文欄其實唔使留，仍待之後研究。呢次統一冇改檔案格式。

## 雲端更新

把程式推上 GitHub 唔會自動改雲端。任何雲端更新都要先跑 `terraform plan`，睇過計劃先至考慮 apply。唔好用預設值 apply：預設會把資料擷取當成關閉，計劃可能會拆掉而家運行緊嘅擷取工作同排程。

第一版 CI/CD 設計見 [`CICD_DESIGN.md`](CICD_DESIGN.md)。
