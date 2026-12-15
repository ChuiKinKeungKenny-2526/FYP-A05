# 統一起點同已知差距

呢個倉庫嘅統一版本，係 App 分支 `完整app`（commit `a594445`）同雲端分支 `feature/scheduler`（commit `858fb45`）合併後嘅起點。之後嘅改動應該由官方分支 `main` 開出。舊嘅 `完整app` 同 `feature/scheduler` 只作歷史參考，唔好再用舊副本直接改或者 apply。

官方現況、完整度（最後一步做唔做得到）同未驗證項目，見 [`OFFICIAL_STATUS.md`](OFFICIAL_STATUS.md)。官方 apply 後備同密鑰還原見 [`OFFICIAL_HANDOFF.md`](OFFICIAL_HANDOFF.md)。

呢次統一有意保留以下已知差距，之後先獨立更新，唔好當成已經定稿。

## 資料擷取排程

呢項唔再係未落地嘅差距。官方 Terraform 排程（香港時間）就係之前講定嘅窗口。時段端點包含在內，各工作唔會喺同一分鐘重疊：

- 繁忙 07:30–09:30 同 17:30–20:00：每 5 分鐘（第一跳 07:30、17:30；最後一跳 09:30、20:00）
- 夜間 01:00–06:00：每 60 分鐘（01:00、02:00、03:00、04:00、05:00、06:00）。呢段窗口入面其餘分鐘唔排
- 其餘時間：每 15 分鐘，而且唔包括上面繁忙同夜間嗰啲時刻（06:15 喺 06:00 夜間之後；07:15 然後 07:30 繁忙；09:45 喺 09:30 繁忙之後；17:15 然後 17:30 繁忙；20:15 喺 20:00 繁忙之後；00:00–00:45 係離峰，然後 01:00 夜間）

現有 `parking-data-ingest`（日間離峰 10:00–16:45）同 `parking-data-ingest-overnight`（夜間 01:00–06:00）只改排程、唔改名。其餘時段由新嘅 Cloud Scheduler 工作覆蓋。上面講定嘅香港時間窗口已經生效：2026-11-29 20:22（香港時間）官方 apply [`46261781438`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/46261781438)（`main` `02ace77`）套用咗 13 項新增、2 個排程更新、0 項銷毀。線上有 15 個 ENABLED 嘅 `parking-data-ingest*` 工作，原本兩個名稱保留，時區 `Asia/Hong_Kong`。

## 原始資料生命週期

呢項已經寫入 Terraform。`history/` 階梯不變（30 日轉 Nearline、90 日轉 Coldline、365 日轉 Archive、730 日刪除）。擷取原文放喺 `raw/td_carpark/` 同 `raw/td_meters/`，`raw/` 90 日後刪除。即時快照、`regions/`、`static/`、`manifest.json` 不受影響。

## 原文欄位精簡

邊啲原文欄其實唔使留，仍待之後研究。呢次統一冇改檔案格式。

## 雲端更新

把程式推上 GitHub 唔會自動改雲端。任何雲端更新都要先跑 `terraform plan`，睇過計劃先至考慮 apply。唔好用預設值 apply：預設會把資料擷取當成關閉，計劃可能會拆掉而家運行緊嘅擷取工作同排程。

第一版 CI/CD 設計見 [`CICD_DESIGN.md`](CICD_DESIGN.md)。
