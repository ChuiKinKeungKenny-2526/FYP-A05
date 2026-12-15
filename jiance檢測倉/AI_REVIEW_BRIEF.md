# AI 審查濃縮紅線摘要（`ai-explain` 專用）

> 來源：`jiance檢測倉/PACK.md`、`docs/TARGET_ARCHITECTURE.md`（§6–7）、`docs/TARGET_VS_CURRENT.md`（§2–3）。
> 用途：供 `ci/ai_explain.py` 直接讀取；只作 PR 影響面判級參考，唔取代官方記憶原文。

## [FROZEN] 硬紅線（踩中須擋合併：`ordinary_high_risk` / `maximum_risk`）

- **高風險表面**（未確認前唔入 `main`，改動細唔等於低風險）：
  - 資料攝取／排程：`ingestion.tf`、擷取排程、擷取映像、寫入儲存桶權限。
  - 密鑰與備份：`secret_backup.tf`、`jobs/secret_backup/*`、Secret Manager 殼／版本／reload。
  - 映像庫與正式部署：`artifact_registry.tf`（`hkparking`）、正式 Cloud Run 映像／流量／修訂。
  - 規則與官方 deploy：`firestore.rules`、`.github/workflows/apply.yml`。
  - 會破壞現行公開 API 或已拍板架構嘅改動；密鑰抹除類（表面睇落得，實非同一單）。
  - `maximum_risk`：嚴重破壞生產安全／架構、或該 head 絕不應合併（須由確認人另開新版本）。
- **理想硬邊界**（`docs/TARGET_ARCHITECTURE.md` §6；將以下寫成目標路徑必判偏離，涉核心架構／公開 API 時擋合併）：
  1. 雲端幫每位司機做個人排名。
  2. 拉唔到數據時將舊快照換時間戳當新抽樣。
  3. 將 Gemini 放入即時搵位路徑（即時計分、即時原文抽標籤、即時改優惠；夜間批次除外）。
  4. 寫死 3／5／7 路線硬上限，或因出卡數（三主兩後備）截斷路線查詢。
  5. 將空位未知（失敗、欠奉、過咗 7.5 分鐘）當成 0。
  6. 優惠草稿跳過人手審核，或由 AI 直接改正式已發布優惠庫。
  7. 重啟已棄用主路徑：中途強制查空位／變色燈、5km＋1km 雙池或沿途路口監察。
  8. 語音重啟已棄用主路徑：Gemini Decision 1、端側大型語言模型語音理解（細本程熱詞除外）、預設每句上雲。
  9. 無可靠定位仍生出填滿推薦、額外中央 AI／外部研究必選節點、寫入失敗即當場已滿並自動改線。

## [WIP] 容許向目標架構漸進新增（綠燈：`allow` / `needs_long_review`）

- **漸進擴充唔擋**：
  - 新增獨立 function、模組、UI 元件、純測試或文件以向目標架構靠攏，只要唔破壞現行 `main` 公開 API 或正式基建，應放行綠燈。
  - 細改動判 `allow`，跨模組／複雜邏輯判 `needs_long_review`；**嚴禁僅因「新增檔案或 function」而誤判高風險**。
- **兩軸分離**（`docs/TARGET_VS_CURRENT.md` §2）：
  - 合併閘（「擋唔擋合併」）同產品對照（「符合／偏離／待拍板」）分開寫，唔併成一句。
  - 現行 `main` 與理想之間嘅既有差距唔算偏離；沿用現行路徑修復並標明未切換，按符合處理。
- **切換位禁同一條路混用相反語義**（`docs/TARGET_VS_CURRENT.md` §3）：
  - 推薦計分：現行「雲端推薦接口出卡（`POST /v1/recommend-and-route`）」vs 理想「手機篩場計分排序」；未切換前唔好一邊雲端排名一邊聲稱手機計分。
  - 留位語義：現行「鎖位扣位（`POST /v1/session/commit`）」vs 理想「去緊人數每程一行（只係提示、非留位）」；未切換前沿用預留語義，切換時整段切換。

## [AMBIGUITY] 灰色地帶防腦補

- 觸及 `docs/TARGET_ARCHITECTURE.md` §7 五項未定事項或規格未寫清之處，**嚴禁自行腦補合理性或當已拍板**：
  1. 共享資料與已發布報告標籤嘅實體格式、表名、存放位置及下載契約。
  2. 手機丟棄過時讀取後，伺服器寫入點樣對賬嘅具體方案。
  3. 帳戶體系（可選，未再確認必做，唔寫成必交付）。
  4. 語音雲端 Gemini 保底（可選，非預設必備；預設仍為手機轉文字＋本地規則）。
  5. 夜間 J3 每晚文字總結與 J4 優惠草稿（計劃中、未承諾時程）。
- **判級規則**：
  - 未拍板前只留分支試驗並交指定確認人定奪。
  - 非高風險細位標明 `[AMBIGUITY]` 歸 `needs_long_review`；涉及核心架構或公開 API 歸 `ordinary_high_risk`。
