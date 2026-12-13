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

- 官方記憶唯一 Git 來源係產品倉資料夾 `jiance檢測倉/`。見 DEC-001
- 而家官方記憶：https://github.com/ChuiKinKeungKenny-2526/FYP-A05/tree/main/jiance檢測倉
- 產品倉：https://github.com/ChuiKinKeungKenny-2526/FYP-A05
- 對齊產品官方 `main`：2026-12-06 15:05:10（香港時間）`043a242cae7d5b9042d32e09e16949959e2e71d8`（產品 PR #48 合併）。即時修訂名、digest、流量百分比唔寫喺呢個資料夾。

Discord 現行用法係三個普通文字頻道：`#計劃討論`、`#檢查通知`、`#待確認通知`。機械人係「泊車副駕 測試」。全文見 [`HARNESS.md`](HARNESS.md) 第 11 節同 [`DISCORD_USAGE.md`](DISCORD_USAGE.md)。見 DEC-023。

## 去邊度睇

| 要查 | 打開 |
|---|---|
| 已拍板設計、邊啲仲未建成 | [`MASTER_DESIGN.md`](MASTER_DESIGN.md) |
| 已知案例、密鑰抹除類 | [`EDGE_CASES.md`](EDGE_CASES.md) |
| 而家最新狀態 | [`CURRENT_STATUS.md`](CURRENT_STATUS.md)（每次做嘢前必睇） |
| 已駁回、已被取代嘅決定 | [`DECISIONS.md`](DECISIONS.md) |
| 審查、確認、程式閘口、機械人窄路 | [`HARNESS.md`](HARNESS.md) |
| Discord 用法 | [`DISCORD_USAGE.md`](DISCORD_USAGE.md) |
| 已拍板文件確認人名單 | [`CODEOWNERS`](CODEOWNERS) |
| 回覆引用索引 | [`REPLY_REFS.md`](REPLY_REFS.md) |
| 用家功能、推薦／鎖位／釋放邊界 | 產品倉 [`docs/USER_FUNCTIONS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/USER_FUNCTIONS.md) |

產品細節以產品倉官方文件為準，尤其 [`UNIFIED_BASELINE.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/UNIFIED_BASELINE.md)、[`OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md)、[`CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md) 同 [README](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/README.md)。呢個資料夾唔另建第二份產品基線。

`docs/HANDOFF_SHORT.md`、`docs/CODE_MAP.md`、`docs/REAL_MODE_HANDOFF.md` 只作歷史參考，唔入 AI 預設讀檔。

空位資料路徑同三種 `503`／UNKNOWN 點分，見產品倉 `docs/USER_FUNCTIONS.md`；審查對照見 [`EDGE_CASES.md`](EDGE_CASES.md)。精煉包日期戳、狀態欄自動寫入見 [`HARNESS.md`](HARNESS.md) 第 2 節。快樂路徑見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)。分支要追上 `main` 見 [`HARNESS.md`](HARNESS.md) 第 9 節。

## 硬規則（必須寫喺精煉包入面，唔好只靠另開長文）

1. **高風險清單**（未確認前，唔入產品倉 `main`）：資料攝取／排程；密鑰；Artifact Registry `hkparking`；正式 Cloud Run 映像、流量或修訂；會破壞 API 或已拍板架構嘅改動；密鑰抹除類（表面睇落得，其實唔係同一單）。改動細唔等於低風險。
2. **未確認嘅建議、Discord 傾偈、暫行指引，都唔係官方記憶。** 官方記憶以 Git 為準。位置見 DEC-001。舊傾偈唔可以蓋過 Git。
3. **Emoji 反應、讚好、一句「OK」，永遠唔算確認。** 只有允許名單上嘅確認動作，先可以寫入已拍板。
4. **Proposed ≠ 已拍板。** 建議、可行性、同學編程 AI 嘅計劃、尚未確認嘅暫行指引，一律不是已拍板。
5. 若精煉包版本過期，先更新再做判斷。
6. **官方記憶檔只可以由指定確認人編輯。** 同學同同學編程 AI 想改，只可以通知指定確認人。官方記憶 PR 係只改 `jiance檢測倉/` 嘅產品倉 pull request，跑 `python3 jiance檢測倉/scripts/check_memory_schema.py --root jiance檢測倉` 通過，由指定確認人睇過之後先確認／合併。確認人睇過嗰份正文一改，舊確認即作廢。第一線仍然唔可以合併、確認、或改已拍板正文。「合 PR #N」仍然只可以由指定確認人使用。產品功能 PR 唔好隨便改 `jiance檢測倉/`，亦永唔用「合」。日期戳窄路同狀態欄自動寫入（預設關）見 [`HARNESS.md`](HARNESS.md) 第 2 節、DEC-022 同 DEC-023。機械人唔再自動開 PEND／ALIGN PR。見 DEC-001。
7. **要理解最新狀態，就去現況板。** 包括「代碼已入產品 `main`、官方記憶未確認」同「已正式上雲、官方記憶尚未對齊」。「狀態欄」定名為現況板「代碼已入、記憶未確認」，只限 `ALIGN-###`。狀態欄自動寫入 poller 維持預設關，唔開返。改動時要同步對齊，唔靠機械人另開 PR。見 DEC-001、DEC-022，手續見 [`HARNESS.md`](HARNESS.md) 第 2 節。

補充（同樣有效）：雲端第一線唔可以自行確認，亦唔可以寫入已拍板正文。本系統唔寫入產品 App 嘅 Google Cloud 專案，亦唔自動 `terraform apply`。讀現況板唔等於把板上嘅即時雲端現況句子寫成已核實嘅當下事實；呢類問題只可以叫人睇現況板原文。

普通產品改動要過同一道前門先合併進產品 `main`：產品 CI 通過、分支追上 `main`、第一輪高風險檢查 OK（必須睇實際改動檔）、同 AI 解釋。合併掣而家強制 `ci`、`high-risk`、`ai-explain`。分級見 [`HARNESS.md`](HARNESS.md) 第 3A 節。若官方記憶尚未對齊，現況板必須用 `ALIGN-###` 留下「代碼已入、記憶未確認」，並分清「只入咗 `main`、未上雲」同「已經正式上雲」。純測試，或細改動而且已經同已拍板記憶完全對齊，唔使另開 `ALIGN-###`。已入產品 `main` 嘅 Demo 暫用，記作 `DEMO-###`。合併產品 `main` 唔等於更新官方記憶，亦唔等於已經上雲。若普通同高風險拆不開，只准喺分支準備。
