# 已知案例同邊緣情況

呢份文件記錄審查時必須對住嚟睇嘅已知事件類型。目的係避免「表面睇落得、其實唔係同一單」被當成已經處理完，或者被用錯修復方法。

若新建議同下列案例相似，但核對唔清係唔係同一單，應升級為待確認，唔好喺第一線當已拍板或當已修復。

呢度唔提供會改到正式雲端嘅操作步驟，亦**唔叫人**重試 `gcloud run services update`，或重建 Artifact Registry。

## 密鑰抹除類（必須升級）

密鑰抹除類係一類「睇落似修到、其實唔係同一件事」嘅風險，唔限於密鑰本身。典型特徵：

- 改動或修復喺介面、計劃或部屬紀錄上顯示成功
- 但實際對象已經唔同：例如外殼被刪除再建、映像庫被重建、修訂已換成另一個、密鑰版本已經唔係原來嗰份
- 後續若當成「同一單、已經得」，可能改錯對象、開到新嘅正式修訂、或把暫時狀態當成已拍板

**審查規則：**

- 第一線若遇到密鑰、映像庫、正式 Cloud Run 修訂、或攝取工作「好像已經復原」，必須對住本文件同現況板，判斷係咪同一單。
- 對唔清、證據唔夠、或只係「而家睇落好似跑得」，一律入待確認。唔好寫成已拍板，亦唔好叫人用即時指令去「再試一次」正式服務或重建映像庫。
- 細 diff 都可以屬呢一類。唔可以只因為改動行數少就當普通改動。

相關高風險範圍：密鑰、Artifact Registry `hkparking`、正式 Cloud Run 映像／流量／修訂、攝取同排程、會破壞 API 或已拍板架構嘅改動。

## 攝取同排程

產品倉官方文件寫明：擷取排程已經係之前講定嘅窗口，唔再係未落地差距。官方 Terraform 排程（香港時間，時區 `Asia/Hong_Kong`）時段端點包含在內，各工作唔會喺同一分鐘重疊：

- 繁忙 07:30–09:30 同 17:30–20:00：每 5 分鐘
- 夜間 01:00–06:00：每 60 分鐘
- 其餘時間：每 15 分鐘，而且唔包括上面繁忙同夜間嗰啲時刻

原有工作名 `parking-data-ingest` 同 `parking-data-ingest-overnight` 保留。2026-11-29 20:22（香港時間）官方 apply [46261781438](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/46261781438)（產品 `main` `02ace77`）係 13 項新增、2 個排程更新、0 項銷毀。線上有 15 個 ENABLED 嘅 `parking-data-ingest*` Cloud Scheduler 工作。其後 2026-11-29 21:23:56（香港時間）官方 apply [46267081130](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/46267081130) 對 13 個工作做咗原位 `retry_count=0` 更新，冇銷毀。2026-11-29 21:41:20（香港時間）`ea9a7d6ae61a7e86b09740e6e62b739f5279ba92`（文件 PR #22）只係當時嘅尖端。而家對齊係 2026-12-06 15:05:10（香港時間）`043a242cae7d5b9042d32e09e16949959e2e71d8`（產品 PR #48 合併）。PR #22 之後有官方 apply，唔好再寫「該次合併之後冇官方 apply」。見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。

來源：[產品倉 `docs/UNIFIED_BASELINE.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/UNIFIED_BASELINE.md)、[產品倉 `docs/OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md)。邊界分鐘嘅例子以呢兩份為準，呢個資料夾唔另寫第二份排程表。

**2026-12-24 更新（PR #165–#166，`DEC-028`）：** 上述 15 個擷取排程窗口已收斂為 2 個 `parking-data-ingest` 排程（`parking-data-ingest-day` `*/15 7-23 * * *` 及 `parking-data-ingest-night` `0 0-6 * * *`，每日 75 slots，`Asia/Hong_Kong`）；獨立 `history-occupancy-capture` 及 `context-worker-poll` Job 與其排程已退役（改以 `--with-history --with-context` 併入 `parking-data-ingest`，並停用 `--archive-raw`），連同 `hkparking-secret-backup`（`0 2 * * *`）全專案共 3 個免費額度 Cloud Scheduler。預設 tfvars 會關掉擷取並須失敗關閉嘅規則維持不變。

用倉庫預設值跑 `terraform plan` 會把 `ingestion_enabled` 當成關閉，計劃可能提出拆掉而家運行緊嘅擷取工作同排程。呢類計劃必須失敗關閉，唔可以當跳過。見 [產品倉 `docs/CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md)。官方記憶資料夾唔寫入產品雲端，亦唔自動 `terraform apply`。

審查攝取改動時要問：係想改而家已經生效嘅講定窗口、係想改返舊嘅 6:00–23:59／0:00–5:59 cron、定係無意間用錯變數令計劃拆掉擷取？三者唔係同一單。

## 儲存生命週期

`raw/` 生命週期已經寫入官方 Terraform，並已套用（2026-11-29 19:21 香港時間起生效）。`raw/td_carpark/` 同 `raw/td_meters/` 下面嘅物件 90 日後刪除。`history/` 階梯不變：30 日轉 Nearline、90 日轉 Coldline、365 日轉 Archive、730 日刪除。即時快照、`regions/`、`static/`、`manifest.json` 不受影響。

**2026-12-24 更新（PR #166，`DEC-028`）：** `raw/` 保留期已由 90 日收緊為 7 日自動刪除；`regions/HK_TD/snapshots/` 及 `regions/HK_TD_METERS/snapshots/` 亦已設為 7 日自動刪除；`history/` 階梯不變（30 日轉 Nearline、90 日轉 Coldline、365 日轉 Archive、730 日刪除，且 `history/grid_occupancy/` 改用 `.ndjson.gz` 壓縮）；`static/` 及 `manifest.json` 維持不受影響。

來源：[產品倉 `docs/UNIFIED_BASELINE.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/UNIFIED_BASELINE.md)、[產品倉 `docs/OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md)、[產品倉 README](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/README.md)。

再改保留日數，或把刪除規則伸去即時快照、`regions/`、`static/`、`manifest.json`，仍然要走待確認，並評估刪除影響。呢個資料夾唔寫入產品雲端，亦唔自動 apply。

## Artifact Registry 同正式映像

**唔好叫人重建 `hkparking`。** 計劃若要銷毀或重建映像庫，產品 CI 應直接失敗。呢類改動屬高風險，要確認後先入產品 `main`，更唔可以未確認就 apply。

映像係咪已經喺庫入面、而家跑緊邊個修訂、流量百分比，呢個資料夾唔複製，亦唔寫成已核實嘅當下事實。去產品倉 [`docs/OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md) 同呢個資料夾現況板。唔好把 2026-11-29「映像尚未回到庫、文件 PR #22 之後冇官方 apply」當成而家嘅事實。公開 Actions 其後有成功官方 apply；2026-11-30 嗰兩次係歷史滾動，見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。

而家換官方 server 映像嘅快樂路徑係：人手 build 並 push 入已經存在嘅庫，然後一張 pin-only pull request，再一次官方 apply。夾雜 traffic、旋鈕或 `LATEST` 仍然失敗關閉。細節見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md) 第 9 節同產品倉 [`docs/CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md)。

## Cloud Run 修訂處於非 Ready

已知有正式 Cloud Run 修訂曾經處於 `Ready=False`。呢項係已知事件類型，用來提醒：唔好把「服務而家似行緊」等同「所有修訂都健康」，亦唔好用更新正式服務嘅即時指令去當修復建議。

呢個資料夾**唔寫死**修訂名稱、時間或而家係唔係仍然非 Ready；呢啲即時值未喺呢個資料夾核實。要處理或宣布已修復，必須有可核對證據，並走待確認，而**唔係**叫人重試 `gcloud run services update`。

## API 同已拍板架構

以下改動預設高風險，要掃完整影響面，唔只睇 diff：

- 改公開 API 路徑、請求／回應欄位、認證方式，或令已拍板契約不相容
- 令 API 喺缺少 snapshot／manifest 時改為編造資料（產品現況係缺失時回 `503`，唔編造）
- 把缺少 snapshot／manifest 嘅 `503`、個別車場 UNKNOWN、同鎖位競爭嘅 `503 CONTENTION` 當成同一件事。三者唔係同一件事。產品邊界見 [`docs/USER_FUNCTIONS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/USER_FUNCTIONS.md)「推薦、鎖位、釋放同泊妥」。呢度唔再長抄
- 改鎖位、commit、回滾或反饋契約，而呢啲契約已喺產品官方文件說明

產品 API 同攝取行為以產品倉 README 同相關文件為準。呢個資料夾只要求：破壞契約就要升級，唔好當純重整程式碼。

## 審查時要問嘅對照

遇到高風險或疑似舊案，至少核對：

1. 而家官方文件同現況板點寫？精煉包版本係邊個？
2. 呢次改動影響邊度：API、Terraform、密鑰、攝取、正式 Cloud Run、映像庫？
3. 同本文件邊一條案例最接近？係同一單，定只係表面相似？
4. 可唔可以拆成「普通、可先入產品 main」同「要等確認」？拆不開就只准喺分支準備。
5. 有冇人已經把普通部份入咗產品 `main`，但官方記憶未對齊？

分唔清，就入待確認。
