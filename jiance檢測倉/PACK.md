# 精煉包

```pack-meta
pack_version: PACK-v1.5
issued_on: "2026-12-24"
required_files:
  - README.md
  - PACK.md
  - AI_REVIEW_BRIEF.md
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

**現行版本：PACK-v1.5**（2026-12-24）— 精煉包唔係最新就先更新再判斷。

- **官方記憶唯一 Git 來源**：`jiance檢測倉/`（[目錄](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/tree/main/jiance檢測倉)），見 DEC-001。
- **產品倉**：https://github.com/ChuiKinKeungKenny-2526/FYP-A05 （對齊產品 `main` 基準點 `043a242cae7d5b9042d32e09e16949959e2e71d8`，PR #48；即時 revision、digest、流量百分比唔寫喺呢度）。
- **Discord 現行頻道**：三個普通文字頻道 `#計劃討論`、`#檢查通知`、`#待確認通知`（詳見 [`DISCORD_USAGE.md`](DISCORD_USAGE.md)、[`HARNESS.md`](HARNESS.md) §11、DEC-023）。
- **`[FROZEN]` vs `[WIP]` 分區**：AI 審查濃縮紅線與綠燈／灰色地帶對照見 [`AI_REVIEW_BRIEF.md`](AI_REVIEW_BRIEF.md)；`[FROZEN]` 屬高風險／硬邊界須擋合併，`[WIP]` 容許唔破壞現行 `main` 公開 API 與正式基建下向目標架構漸進新增（對照見 [`docs/TARGET_VS_CURRENT.md`](../docs/TARGET_VS_CURRENT.md)）。
- **2026-12-16 同步與新拍板**（詳見 [`CURRENT_STATUS.md`](CURRENT_STATUS.md)、[`DECISIONS.md`](DECISIONS.md)）：`main` 已合入 PR #147–#155（HKO TTL、TD v2 XML／UA、BigQuery 歷史表與 IAM 上線、Terraform plan drift 過濾、監控雲 `parking-review-bot` 遷免費 `e2-micro` VM 降成本、App `泊得住 2.0` `lib/v2/` UI 基線）及 PR #157–#162（`DEC-024` 單一「結束」掣與 4 個閉環修復、`DEC-025`／`DEMO-001` 2×2 獨立 Tag Demo 與 Firestore `demo_scenarios`／`demo_reports` 隔離且後端已上雲、`DEC-026` 手機端推薦算分引擎與 `lib/v2/` 接線、廣東話自然指令集與 50 條 typo 語料庫）；新拍板 `DEC-027`（純本機會員配對與無空位優惠商場三級彈性提權）——代碼待後續 PR 實作，尚未入 `main`。
- **2026-12-24 同步與新拍板**（詳見 [`CURRENT_STATUS.md`](CURRENT_STATUS.md)、[`DECISIONS.md`](DECISIONS.md)、[`docs/OFFICIAL_STATUS.md`](../docs/OFFICIAL_STATUS.md)）：`main` 已合入 PR #164（`泊得住 2.0` Light/Dark/System 主題、偏好輔助與權限勾選）及 PR #165–#166（新拍板 `DEC-028` 雲端成本與 GCS 儲存瘦身：單一 `parking-data-ingest` 併入 `--with-history --with-context` 並停用 `--archive-raw`、停用獨立 `history-occupancy-capture`／`context-worker-poll`、全專案收斂至 3 個免費額度排程、`backend-ai-service` 調優為 `1 vCPU / 1Gi / cpu_idle = true`、`raw/` 與 `regions/*/snapshots/` 改 7 日刪除、`history/grid_occupancy/` 改 `.ndjson.gz` 縮減 ~96%），並已完成 2026-12-24 線上驗證與 2026-12-23 BigQuery 9 日歷史零斷層抽檢。

## 去邊度睇

| 要查 | 打開 |
|---|---|
| AI 審查紅線與 `[FROZEN]`／`[WIP]`／`[AMBIGUITY]` 摘要 | [`AI_REVIEW_BRIEF.md`](AI_REVIEW_BRIEF.md) |
| 已拍板設計、未建成項目 | [`MASTER_DESIGN.md`](MASTER_DESIGN.md) |
| 已知案例、密鑰抹除類 | [`EDGE_CASES.md`](EDGE_CASES.md) |
| 最新狀態（做嘢前必睇） | [`CURRENT_STATUS.md`](CURRENT_STATUS.md) |
| 已駁回／已取代決定 | [`DECISIONS.md`](DECISIONS.md) |
| 審查、確認、程式閘口、窄路 | [`HARNESS.md`](HARNESS.md) |
| Discord 用法 | [`DISCORD_USAGE.md`](DISCORD_USAGE.md) |
| 已拍板文件確認人名單 | [`CODEOWNERS`](CODEOWNERS) |
| 回覆引用索引 | [`REPLY_REFS.md`](REPLY_REFS.md) |
| 用家功能、推薦／鎖位／釋放邊界、空位資料路徑與 `503`/UNKNOWN | [`docs/USER_FUNCTIONS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/USER_FUNCTIONS.md) |

- 產品細節以產品倉官方文件為準（`README.md`、`docs/USER_FUNCTIONS.md`、`docs/OFFICIAL_STATUS.md`、`docs/UNIFIED_BASELINE.md`、`docs/CICD_DESIGN.md`）；`docs/HANDOFF_SHORT.md`、`docs/CODE_MAP.md`、`docs/REAL_MODE_HANDOFF.md` 只作歷史參考。

## 硬規則

1. **高風險清單**（未確認前唔入產品倉 `main`；改動細唔等於低風險）：資料攝取／排程；密鑰；Artifact Registry `hkparking`；正式 Cloud Run 映像、流量或修訂；`firestore.rules` 與官方部署流程 `.github/workflows/apply.yml`（對應 `ci/high_risk_paths.py` 6 條硬路徑：`ingestion.tf`、`secret_backup.tf`、`artifact_registry.tf`、`jobs/secret_backup/*`、`firestore.rules`、`.github/workflows/apply.yml`）；會破壞 API 或已拍板架構嘅改動；密鑰抹除類（表面睇落得，實非同一單）。
2. **官方記憶以 Git 為準**：未確認建議、Discord 傾偈、暫行指引都唔係官方記憶，舊傾偈唔可蓋過 Git（DEC-001）。
3. **Reaction 永遠唔算確認**：Emoji、讚好、一句「OK」唔觸發寫入；只有允許名單上嘅確認動作先寫得入已拍板。
4. **Proposed ≠ 已拍板**：建議、可行性、同學編程 AI 計劃、尚未確認嘅暫行指引，一律唔算已拍板。
5. **過期即更新**：手上精煉包唔係現行版本就先更新再判斷。
6. **官方記憶只限指定確認人編輯與合併**：同學／編程 AI 想改只可通知確認人。官方記憶 PR 只改 `jiance檢測倉/`、必須通過 `python3 jiance檢測倉/scripts/check_memory_schema.py --root jiance檢測倉` 並由指定確認人審閱合併；確認人睇過嘅正文一改，舊確認即作廢。第一線唔可自行確認、合併或改已拍板正文；「合 PR #N」只限指定確認人使用，產品功能 PR 唔好隨便改 `jiance檢測倉/` 亦永唔用「合」。機械人唔再自動開 PEND／ALIGN PR（日期戳窄路與狀態欄預設關見 [`HARNESS.md`](HARNESS.md) §2、DEC-001、DEC-022、DEC-023）。
7. **最新狀態睇現況板**：`CURRENT_STATUS.md` 記錄「代碼已入 `main`、記憶未確認」（`ALIGN-###`）同「已正式上雲、記憶未對齊」。`STATUS_ALIGN_POLLER_ENABLED` 維持預設關，唔開返；改動時同步對齊，唔靠機械人另開 PR（DEC-001、DEC-022、[`HARNESS.md`](HARNESS.md) §2）。

## 執行邊界與合併前門

- 第一線唔寫入產品 App 雲端專案，亦唔自動 `terraform apply`；現況板即時雲端數值唔當已核實事實，須叫人睇現況板原文。
- 合併產品 `main` 強制前門：`ci`、`high-risk`、`ai-explain`＋分支追上 `main`（分級見 [`HARNESS.md`](HARNESS.md) §3A）。
- 官方記憶未對齊須記 `ALIGN-###`（分清「只入 `main`、未上雲」vs「已正式上雲」；純測試或已完全對齊細改動除外）；Demo 暫用記 `DEMO-###`。合併 `main` ≠ 更新官方記憶 ≠ 已上雲；普通同高風險拆唔開就只留分支準備。
