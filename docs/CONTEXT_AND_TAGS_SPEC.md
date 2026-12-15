# 情境增強層與三層標籤設計規格（Context & Tags Spec）

> **重要狀態聲明（計劃中／尚未上線）：**  
> **本文件係增強層設計規格（計劃中，尚未上線），唔係現行已部署現況，亦唔取代 [`jiance檢測倉/`](../jiance檢測倉/PACK.md) 官方記憶。**  
> - 現行已部署／已接好實作以 [`docs/USER_FUNCTIONS.md`](USER_FUNCTIONS.md) 同 [`docs/OFFICIAL_STATUS.md`](OFFICIAL_STATUS.md) 為準。  
> - 目標架構總藍圖與對照口徑見 [`docs/TARGET_ARCHITECTURE.md`](TARGET_ARCHITECTURE.md)、[`docs/TARGET_ARCHITECTURE_COMPONENTS.md`](TARGET_ARCHITECTURE_COMPONENTS.md) 及 [`docs/TARGET_VS_CURRENT.md`](TARGET_VS_CURRENT.md)。  
> - 官方治理、確認規則與高風險紅線以 [`jiance檢測倉/PACK.md`](../jiance檢測倉/PACK.md) 為準。

> **硬邊界與設計留白聲明：**  
> 1. **嚴守 [`docs/TARGET_ARCHITECTURE.md`](TARGET_ARCHITECTURE.md) 第 6 節全部硬邊界**：雲端唔幫個別司機做個人排名；唔改動核心手機端計分權重（`w_dist=50`、`w_vac=40`、`H=3`、`k=5`）；拉取失敗絕唔將舊快照換時間戳當新抽樣；未知絕唔當零；**Gemini 絕唔進入即時搵位路徑**（只留於夜間批次文字總結與優惠草稿）；路線查詢唔寫死 3／5／7 硬上限亦唔因出卡張數截斷；優惠草稿必須人手審核先發布；亦唔重做已剔出目標主路徑之舊設計（半路強制查空位、變色燈代表整體鬆緊、5 km 雙池、沿途監察路口、Gemini Decision 1、端側大型語言模型、無定位生出填滿假推薦、額外中央 AI／研究必要節點、寫入失敗當場滿並自動改線）。  
> 2. **UI 排版刻意留白**：所有 UI 排版細節（例如推薦卡面顯示幾多粒 Tag、Banner 擺位、顏色字級、詳情抽屜互動）**刻意留白唔寫死**，留待接手手機端計分遷移時配合實際卡片版面微調；**本規格只定後端與共享事實數據契約**。

---

## 1. 狀態聲明與 2026-12-15 雲端實況基準

### 1.1 文件定位與未定事項邊界

本規格定義泊車副駕喺「共享事實層（Context）」同「半開放標籤系統（`context_tags`）」嘅增強設計，屬於目標架構下之漸進擴充藍圖，未拍板或未部署前唔當作現行生產契約。涉及 [`docs/TARGET_ARCHITECTURE.md`](TARGET_ARCHITECTURE.md) 第 7 節之未定事項（例如「共享資料捆綁之實體格式／存放位置／下載契約」及「J3／J4 實際啟用時程」），本文件只規定邏輯欄位語義，唔寫死尚未拍板嘅實體捆綁格式。

### 1.2 2026-12-15 雲端實況基準（`total-velocity-507606-q2`）

根據 2026-12-15 正式環境（GCP Project：`total-velocity-507606-q2`）實況核對：

| 資源／組件 | 2026-12-15 實況 | 對本增強層之影響 |
| --- | --- | --- |
| Cloud Run `backend-ai-service` | 正常運作中 | 保留現行推薦／鎖位／釋放端點，後續按 Phase 漸進擴展共享事實輸出 |
| 排程擷取 `parking-data-ingest` | 正常運作中 | 維持現行 5／15／60 分鐘空位擷取主路徑，唔干擾現有 `raw/` 與熱快照流程 |
| GCS `history/grid_occupancy/` | **仍為空白** | 可直接按既有不可變 slot 契約啟用 J1 冷抽樣，無歷史格式衝突 |
| BigQuery dataset 與各分析表 | **尚未建立** | 可直接以乾淨 Schema 起步建立空位歷史、`context_history` 與標籤歷史表 |
| Firestore `carpark_pain_points` | **仍為空白** | 無舊痛點髒資料需清理，可直接落地 `context_tags` 與候選池結構 |
| Firestore `carpark_perks_master` | **仍為空白** | 無舊優惠格式包袱，可直接對接人手審核發布流 |
| Firestore `active_sessions` | **仍為空白** | 擴展 `TripReportFeedback` 時可安全保持向後相容，**零舊數據遷移成本** |

> **基準結論**：由於冷歷史與標籤相關集合喺正式環境均為空白／未建立，本增強層**零舊數據遷移成本**；同時所有新增欄位維持向後相容既有模型（[`server/app/models.py`](../server/app/models.py)、[`server/app/history_bq.py`](../server/app/history_bq.py)）。

---

## 2. 開放數據源分類與接入節奏

所有外部政府／公共開放數據一律由**後端伺服器端**抓取與校驗，手機 App 絕不直連外部開放數據端點。按更新頻率與用途分為兩類：

| 類別 | 數據源 | 更新節奏 | 目標 Phase | 用途與邊界約束 |
| --- | --- | --- | --- | --- |
| **低頻／靜態類** | 香港公眾假期（1823 / GovHK ICS/JSON） | 年更（每年預載＋校對） | Phase 1 | 標註 `HOLIDAY` 條件旗標，並供 J1／J3 冷歷史按平日／紅日分組統計 |
| **低頻／靜態類** | 環保署（EPD）公共電動車充電站清單 | 季度更新 | Phase 1 | **只作靜態設施標籤**（例如設有充電設施／快充規格），**絕唔做失準的假即時空位** |
| **即時／動態類** | 香港天文台天氣報告與警告 JSON（`rhrread` / `warnsum` 等） | 自適應輪詢（Normal / Boost） | Phase 1 | 偵測降雨狀態（`RAINING`）及生效中天氣警告；驅動 2-State 輪詢升級 |
| **即時／動態類** | 運輸署特別交通消息 v2 XML | 自適應輪詢（Normal / Boost） | Phase 1 | 偵測鄰近突發交通意外或封路（`NEARBY_INCIDENT`）；驅動 2-State 輪詢升級 |
| **即時／動態類** | 運輸署策略性／主要道路車速 XML | 每 2 分鐘（進階動態） | Phase 4 | 計算主要幹道擠塞程度並產出 `NEARBY_JAM` |
| **即時／動態類** | 運輸署非咪錶感應器路邊車位 | 視評估結果而定 | Phase 4（先評估） | 納入前須先評估覆蓋率、感應器準確度與新鮮度，未驗前唔寫入推薦主路徑 |

---

## 3. Method B 三態共享事實契約

### 3.1 顯式三態封套（Envelope）

為免將「資料過期／拉取失敗」誤當成「零事件／零空位」，每個納入共享事實層之外部來源都**必須**顯式附帶三態中繼欄位：

| 欄位 | 型別 | 說明 |
| --- | --- | --- |
| `source_id` | `string` | 來源識別碼，例如 `hko_weather`、`td_special_traffic`、`td_traffic_speed`、`hk_holidays`、`epd_ev_chargers` |
| `status` | `"OK" \| "STALE" \| "UNAVAILABLE"` | 顯式三態狀態（見 §3.2 語義） |
| `observed_at` | `string \| null`（ISO-8601 + 時區） | 上游來源公布／觀測時間。失敗時**禁止**改寫為本機重試時間；從未成功時為 `null` |
| `expires_at` | `string \| null`（ISO-8601 + 時區） | 該份觀察之有效截止時間；超過即轉為 `STALE`（從未成功時為 `null`） |
| `payload` | `object \| null` | 來源正規化後內容；`UNAVAILABLE` 時必須為 `null` |

### 3.2 三態語義與降級規則

| `status` | 嚴格語義 | 扣分／條件判斷 | 前端行為要求 |
| --- | --- | --- | --- |
| `OK` | 來源完整拉取、校驗通過且未過 `expires_at`；空清單或 `0` 代表**確實無事件／確實零空位** | 正常參與 `NEARBY_INCIDENT`／`NEARBY_JAM` 與 `active_when` 條件觸發 | 正常顯示對應 `context_tags` |
| `STALE` | 曾經成功拉取，但當前時間已超過 `expires_at`（或上游時間戳過舊） | **未知絕唔當零**：唔得視作「無事件」，但**唔套用即時扣分（扣分歸 `0`）**，亦唔觸發依賴該來源嘅條件警告 | 優雅降級，唔阻斷搵位；可按需要標示情境資料未更新 |
| `UNAVAILABLE` | 從未成功拉取、上游逾時／格式錯誤或校驗失敗 | 同上：**未知絕唔當零**，微調扣分歸 `0`，保留核心車位與距離判斷 | 優雅降級，**絕唔回傳 503 阻斷搵位** |

### 3.3 共享事實輸出範例（邏輯契約）

> 註：以下只定義邏輯欄位契約；實體捆綁格式與下載端點仍屬 [`docs/TARGET_ARCHITECTURE.md`](TARGET_ARCHITECTURE.md) 第 7 節未定事項，正式拍板前唔寫死實體打包形態。

```json
{
  "context_sources": {
    "hko_weather": {
      "source_id": "hko_weather",
      "status": "OK",
      "observed_at": "2026-12-15T11:30:00+08:00",
      "expires_at": "2026-12-15T11:45:00+08:00",
      "payload": {
        "is_raining": true,
        "active_warnings": ["WRAINY"]
      }
    },
    "td_special_traffic": {
      "source_id": "td_special_traffic",
      "status": "STALE",
      "observed_at": "2026-12-15T11:02:00+08:00",
      "expires_at": "2026-12-15T11:17:00+08:00",
      "payload": {
        "incident_count": 3
      }
    },
    "td_traffic_speed": {
      "source_id": "td_traffic_speed",
      "status": "UNAVAILABLE",
      "observed_at": null,
      "expires_at": null,
      "payload": null
    }
  }
}
```

---

## 4. 2-State 自適應輪詢規格（`Normal` vs `Boost`）

為平衡即時度、上游請求負載與零閒置雲端成本，動態情境來源採用 **固定輕量排程觸發 ＋ Worker 狀態閘門** 模式，唔喺運行期間動態修改 Cloud Scheduler cron 表達式：

1. **固定輕量排程觸發**：由 Cloud Scheduler 以固定輕量週期喚醒輪詢 Worker。
2. **Worker 間隔檢查**：Worker 讀取共享狀態中該來源的 `last_checked_at` 與當前輪詢模式（`Normal` / `Boost`）；若距離上次檢查未達當前模式設定間隔，立即結束（no-op），唔發上游 HTTP 請求。

### 4.1 雙態節奏對照

| 輪詢模式 | 適用情境 | 典型拉取節奏（由設定常數控制） |
| --- | --- | --- |
| `Normal` | 天氣平穩、無新特別交通消息、查詢量低 | 低頻穩態間隔（例如天文台 15 分鐘；特別交通消息 10 分鐘；Phase 4 車速按需或降頻） |
| `Boost` | 天氣變化、突發交通事件或用車活躍時段 | 高頻即時間隔（例如天文台 3–5 分鐘；特別交通消息 2–3 分鐘；Phase 4 車速每 2 分鐘） |

> 所有間隔數值必須集中放置於伺服器設定常數（類似 [`server/app/config.py`](../server/app/config.py) 做法），嚴禁喺業務邏輯寫死（hardcode）。

### 4.2 狀態切換規則

- **升級至 `Boost`（滿足以下任一條件即時觸發）**：
  1. 天文台存在**生效中天氣警告**（`active_warnings` 非空）；
  2. 運輸署特別交通消息**出現新事件**（與對上一次成功快照相比新增有效事故）；
  3. 系統過去 **5 分鐘內錄得 ≥ 5 次活躍查詢**。
- **回落至 `Normal`（滯後防抖）**：
  - 上述三項觸發條件全部解除後，須**持續無新事件及低負載滿 20 分鐘**，方自動回落 `Normal` 模式，避免邊界狀態反覆抖動。

---

## 5. 計分邊界與微調約束

### 5.1 核心公式常數固定不變

目標架構嘅手機端核心計分常數維持完全固定，**絕唔因天氣、紅日或交通狀態動態改寫全域權重**：

- 距離權重 `w_dist = 50`（目的地點至停車場直線距離，上限 `d_max_meters = 1500`）
- 空位權重 `w_vac = 40`
- 兜路門檻 `H = 3` 分鐘
- 兜路扣分斜率 `k = 5` 分／分鐘

### 5.2 即時交通微調（按單一停車場獨立計算）

即時交通微調只按單一停車場周邊半徑獨立計算，唔影響全城其他無關停車場：

| Tag 代碼 | 觸發來源 | 單項微調扣分 | 啟用階段 |
| --- | --- | --- | --- |
| `NEARBY_INCIDENT` | 運輸署特別交通消息 v2 XML（`status == "OK"`） | `-10` | Phase 1 |
| `NEARBY_JAM` | 運輸署策略性／主要道路車速 XML（`status == "OK"`） | `-5` | Phase 4 |

- **合併扣分上限封頂**：同一停車場即使同時命中多個交通事件或同時觸發 `NEARBY_INCIDENT` 與 `NEARBY_JAM`，**總交通微調扣分上限封頂為 `-15`**，防止輕微／重疊路況徹底壓過核心空位與距離評估。
- 若對應來源處於 `STALE` 或 `UNAVAILABLE`，該項交通微調扣分強制為 `0`。

### 5.3 雨天偏好約束

- 落雨（`RAINING`）**絕唔偷偷改寫司機偏好**（`INDOOR_ONLY`、`SMART_HYBRID`、`METERS_FOCUS` 均維持司機原設定）。
- 只對設定為 `METERS_FOCUS` 嘅司機，喺推薦結果附加非強制提醒（例如提示雨天可考慮室內備選）；司機仍有最終選擇權，推薦排序規則唔被系統暗中推翻。具體 UI Banner／提示擺位留白。

### 5.4 過渡防呆（嚴禁雲端與手機重複扣分）

現行雲端 [`server/app/scoring.py`](../server/app/scoring.py) 使用 `P_i`（`pain_points`：`GENERAL` 20／`CHRONIC` 40）與 `C_i`（`crowd_report_single_penalty` 45）喺雲端總分中扣減。對照 [`docs/TARGET_VS_CURRENT.md`](TARGET_VS_CURRENT.md) 第 3 節雙語義防呆要求：

- **切換手機端計分之前**：維持現行雲端計分路徑，`context_tags` 唔參與現行雲端加減分，兩邊唔混用。
- **切換手機端計分之後**：舊雲端 `P_i`／`C_i` 扣分邏輯退場，相關痛點與眾包事實**統一轉由 `context_tags` 承載**並交由手機端單點計分處理；**嚴禁雲端先扣一次 `P_i`／`C_i`，手機收到 `context_tags` 後再扣一次**。

---

## 6. 3 層半開放 Tag 數據契約（`context_tags`）

### 6.1 統一輸出結構

每個停車場喺共享事實回應中可附帶 `context_tags` 陣列，每項必須符合以下統一 Schema（UI 卡片顯示粒數與 Banner 位置刻意留白唔寫死）：

| 欄位 | 型別 | 必填 | 說明 |
| --- | --- | --- | --- |
| `code` | `string` | 是 | 穩定機器代碼（大寫底線，例如 `NARROW_ENTRANCE`、`NEARBY_INCIDENT`） |
| `label` | `string` | 是 | **2–5 個中文字短標題**，供精簡展示 |
| `layer` | `"STATIC" \| "CONDITIONAL" \| "LIVE"` | 是 | 所屬層級（第 1 層慢速／第 2 層條件／第 3 層即時） |
| `priority` | `"P0" \| "P1" \| "P2" \| "P3"` | 是 | 優先級（`P0` 最高，用於將來 UI 按版面空間取捨排序） |
| `severity` | `"CRITICAL" \| "WARNING" \| "INFO" \| "POSITIVE"` | 是 | 語義嚴重度（例如 `POSITIVE` 用於已發布優惠或 EV 設施） |
| `active_when` | `string[]` | 否 | 條件觸發清單（主要用於第 2 層，如 `["HOLIDAY"]`、`["RAINING"]`、`["PEAK"]`） |
| `detail` | `string` | 是 | 詳情抽屜用短句說明（繁體中文） |
| `observed_at` | `string`（ISO-8601 + 時區） | 是 | 該標籤所依據數據之觀測或統計時間 |
| `expires_at` | `string`（ISO-8601 + 時區） | 是 | 標籤過期時間，逾期不得再作為有效標籤展示或扣分 |

```json
{
  "carpark_id": "tdc_0042",
  "context_tags": [
    {
      "code": "NEARBY_INCIDENT",
      "label": "附近有意外",
      "layer": "LIVE",
      "priority": "P0",
      "severity": "CRITICAL",
      "detail": "鄰近路段剛錄得特別交通消息，入場前請留意改道或車龍。",
      "observed_at": "2026-12-15T11:32:00+08:00",
      "expires_at": "2026-12-15T11:47:00+08:00"
    },
    {
      "code": "HOLIDAY_FULL_FAST",
      "label": "假日易爆滿",
      "layer": "CONDITIONAL",
      "priority": "P1",
      "severity": "WARNING",
      "active_when": ["HOLIDAY"],
      "detail": "過去 30 日公眾假期時段經常出現滿額，建議預備後備場。",
      "observed_at": "2026-12-15T03:00:00+08:00",
      "expires_at": "2026-12-16T04:00:00+08:00"
    },
    {
      "code": "NARROW_ENTRANCE",
      "label": "入口偏窄",
      "layer": "STATIC",
      "priority": "P2",
      "severity": "INFO",
      "detail": "近 30 日多位司機回報入口通道較窄，較大車身須留意角度。",
      "observed_at": "2026-12-15T03:00:00+08:00",
      "expires_at": "2027-01-14T03:00:00+08:00"
    }
  ]
}
```

### 6.2 第 1 層：`STATIC`（慢速／長期標籤）

包含以下四類慢速共享標籤：

1. **預設核心 enum（9 個，與問卷 `issue_tags` 共用）**：

| `code` | `label`（2–5 字） | `severity` | 適用說明 |
| --- | --- | --- | --- |
| `NARROW_ENTRANCE` | `入口偏窄` | `WARNING` | 閘口或進場通道偏窄，大車／新手須留神 |
| `STEEP_OR_NARROW_RAMP` | `斜路窄彎` | `WARNING` | 場內斜坡陡峭或轉彎半徑狹窄 |
| `LOW_HEIGHT_LIMIT` | `限高較低` | `WARNING` | 高度限制偏低（七人車／客貨車須特別留意） |
| `HARD_TO_FIND_ENTRANCE` | `入口難搵` | `INFO` | 入口隱蔽或指示牌唔清晰 |
| `TIGHT_BAYS` | `車位偏窄` | `INFO` | 泊位闊度較緊或柱位阻礙開門 |
| `EXIT_QUEUE_SLOW` | `出閘易塞` | `INFO` | 離場閘口排隊慢或對接主幹道擠塞 |
| `PAYMENT_FRICTION` | `繳費不便` | `INFO` | 繳費方式受限（如只收指定電子支付或必須現場拍卡） |
| `SUSPECTED_OCCUPIED` | `疑似霸位` | `WARNING` | 長期較高頻出現實地被霸佔或與顯示空位不符 |
| `POOR_SIGNAL_INDOOR` | `場內無訊號` | `INFO` | 地庫或室內手機／GPS 訊號極弱 |

2. **`EMERGING` 半開放候選池**：
   - 當核心 enum 未能覆蓋某類新興問題，或某核心痛點正在累積但未達 `CHRONIC` 時，先進入 `EMERGING` 候選池觀察。
   - **升級門檻**：**30 日內累積 ≥ 3 程獨立行程**確認或回報同一項問題，觸發升級為可公開展示之第 1 層標籤。
   - **自動淡出**：若連續 **60 日無新報告**，自動降級淡出並從共享熱標籤移除，保持標籤新鮮與克制。
3. **`CHRONIC` 長期痛點**：
   - 由夜間 J3 純程式統計（7／14／30 日滾動視窗）達標後標記為 `CHRONIC`（承接原有長期痛點語義，唔靠人手或模型主觀猜測）。
4. **靜態設施與已發布優惠標籤**：
   - **靜態 EV 標籤**：來自 EPD 季度清單（例如 `EV_CHARGER_AVAILABLE` / `設有充電位`），純屬設施屬性，唔提供假即時充電空位。
   - **已發布優惠標籤**：只讀取經人手審核寫入 Firestore `carpark_perks_master` 嘅有效優惠（例如 `PARKING_PERK` / `泊車優惠`）；未審核草稿絕唔輸出。

### 6.3 第 2 層：`CONDITIONAL`（條件觸發標籤）

- **數據來源**：由夜間 J3 讀取 BigQuery 冷歷史表，以純程式計算 7／14／30 日規律（例如「紅日較平日顯著更快爆滿」、「雨天入場明顯慢」），產出條件標籤規則。
- **運行時觸發**：標籤必須附帶 `active_when` 欄位（支援條件旗標如 `HOLIDAY`、`RAINING`、`PEAK` 等）；查詢當下只比對已發布之共享環境狀態（Method B 來源須為 `OK`），符合條件先激活輸出。
- **紅線遵守**：查詢當下**絕唔即時查詢 BigQuery**，亦唔即時呼叫 Gemini。

### 6.4 第 3 層：`LIVE`（即時動態標籤）

| `code` | `label` | 來源與計算規則 | 視窗／有效期 |
| --- | --- | --- | --- |
| `NEARBY_INCIDENT` | `附近有意外` | 運輸署特別交通消息 v2 XML（`status == "OK"`）命中該場影響半徑 | 隨事件結束或 `expires_at` 失效（單項 `-10`） |
| `NEARBY_JAM` | `附近擠塞` | Phase 4 運輸署道路車速 XML（`status == "OK"`）判定鄰近主幹道慢車 | 隨車速恢復或 `expires_at` 失效（單項 `-5`，合併封頂 `-15`） |
| `SUSPECTED_BLOCKED` | `疑似受阻` | 沿用 [`server/app/firestore.py`](../server/app/firestore.py) 現有 `add_crowd_report` HMAC-SHA256 來源 IP 分組（5 分鐘 bucket 去重）與 **1 小時窗口**；≥ 1 獨立來源發黃旗，≥ 2 獨立來源觸發排名封頂／警告提示 | 1 小時滑動窗口（`crowd_window_expires_at`） |

> **眾包前置條件備註**：按 [`docs/OFFICIAL_STATUS.md`](OFFICIAL_STATUS.md) 紀錄，現行官方入口缺少負載平衡器注入之 `X-Load-Balancer-Client-IP` 標頭且 App 尚未送出 `POST /v1/feedback/crowd-report`；在該入口基建補齊前，`SUSPECTED_BLOCKED` 維持規格定義與現有後端程式對齊，唔當作已於線上驗通。

---

## 7. 問卷與冷熱雙軌管線（J1–J4 落地細節）

### 7.1 `TripReportFeedback` 向後相容擴展

現行 `POST /v1/trip/report`（[`server/app/models.py`](../server/app/models.py) `TripReportFeedback` 與 [`server/app/firestore.py`](../server/app/firestore.py) `submit_trip_report`）強制要求且只允許三個欄位：`rating_tag`、`perk_status_tag`、`perk_notes`。本增強層採用**向後相容擴展**：

- 保留原有 3 個必填欄位及驗證規則不變；
- 新增**選填**欄位 `issue_tags: list[IssueTagEnum]`（預設空陣列 `[]`，上限例如最多 3 項，值域嚴格對應 §6.2 第 1 層 9 個核心 enum）；
- 舊版客戶端只送 3 個欄位時，後端完全接受（視為 `issue_tags = []`），唔破壞現有契約。

### 7.2 J1：冷抽樣（`history/grid_occupancy/` ＋ `context_history`）

- **`history/grid_occupancy/` 保持不變**：沿用 [`server/app/history.py`](../server/app/history.py) 動態節奏（繁忙 07:30–09:30 及 17:30–20:00 每 5 分鐘、夜間 01:00–06:00 每 60 分鐘、其餘每 15 分鐘），寫入不可變 NDJSON slot 物件；熱快照唔夠新才向運輸署拉取，拉唔到就標缺口／失敗，絕唔換時間戳假冒新抽樣。
- **新增獨立輕量 `context_history`**：於每個 J1 抽樣時段或獨立輕量路徑，另外記錄當下香港公眾假期旗標、天文台天氣／警告摘要、特別交通消息摘要及各來源 Method B `status`，寫入獨立 prefix（例如 `history/context/`）。
- **零侵入舊表**：喺 BigQuery 分析時以 `(snapshot_date, slot_start)` 時間槽與空位歷史表 `JOIN`，**完全唔改動既有 `grid_occupancy_history` 表 Schema**。

### 7.3 J2：每日夜間入庫（冪等 `MERGE` ＋ 過期前去識別化抽取）

每日夜間排程執行 J2，按 [`server/app/history_bq.py`](../server/app/history_bq.py) 既定安全模式（staging 載入 ＋ 交易內 insert-only `MERGE`）匯入三類冷表：

1. `grid_occupancy_history`：匯入每日 `history/grid_occupancy/` NDJSON；
2. `context_history`：匯入每日 `history/context/` 輕量情境快照；
3. `report_tags_history`（去識別化報告標籤歷史）：
   - **必須喺 TTL 過期前抽走**：`active_sessions`（`session_retention_hours = 24`）內之 `trip_report.issue_tags`、`rating_tag`、`perk_status_tag`，以及 7 日 TTL `carpark_pain_points/{id}/reports`（`crowd_report`）之 `report_type` 與獨立來源統計，必須於過期刪除前由 J2 抽取入庫；
   - **去識別化與唔帶原文**：只寫入 `carpark_id`、時間槽／日期、結構化 `issue_tags`／`report_type`、評分標籤與去重來源數，**絕唔帶入 `perk_notes` 原文、session 個人痕跡或 IP 資訊**。

### 7.4 J3：夜間大歸納（純程式統計 ＋ 有新報告先跑批次 Gemini）

1. **純程式統計先行**：由確定性程式／SQL 計算 7／14／30 日滾動統計，包括紅日／雨天／繁忙時段爆滿規律（生成第 2 層 `CONDITIONAL` 規則）、`CHRONIC` 升級與 `EMERGING` 30 日 ≥ 3 程升級／60 日自動淡出，**次數與升降級判定絕唔交由 LLM 估算**。
2. **有新報告先跑夜間批次 Gemini**：只針對當日實際有新 `trip_report` 或 `crowd_report` 入庫之停車場，呼叫**一次**夜間批次 Gemini，將已由程式整理好的統計事實轉寫成可公開嘅短簡介（寫入 `carpark_insights`）；當日無新報告嘅場直接跳過以控制成本。
3. **隔日生效**：產出結果寫入 Firestore `carpark_insights` 與月報表，**第二日日間推薦先讀到**，完全隔離於即時搵位路徑之外。

### 7.5 J4：優惠草稿（保留計劃中，必須人手審核）

- J4 繼續保留喺「計劃中」狀態（跟隨 [`docs/TARGET_ARCHITECTURE.md`](TARGET_ARCHITECTURE.md) 第 7 節，未承諾上線時程）。
- 將來啟用時，批次 Gemini 僅可將起草結果寫入草稿暫存區（`perks_drafts`），**未經人手審核絕唔計分、亦絕唔當作已發布優惠輸出**；必須由管理員人手確認後方可發布至 `carpark_perks_master`。

---

## 8. 分階段推進摘要（Phase 0–4）

| Phase | 核心範圍 | 主要交付物 | 前置依賴 |
| --- | --- | --- | --- |
| **Phase 0** | 契約拍板與基線對齊 | 本規格文件確認、BigQuery dataset／冷表 DDL 準備、設定常數命名對齊 | 2026-12-15 空白基準確認（零遷移） |
| **Phase 1** | 靜態＋基礎即時情境與 Method B | 公眾假期（年更）、EPD EV 靜態標籤（季更）、天文台 JSON 與運輸署特別交通消息 v2 XML、2-State（`Normal`/`Boost`）輪詢、`NEARBY_INCIDENT`（`-10`）與 `METERS_FOCUS` 雨天非強制提示 | Phase 0 完成 |
| **Phase 2** | 問卷擴展與 J1／J2 冷熱管線 | `TripReportFeedback.issue_tags` 向後相容擴展、J1 `context_history` 獨立抽樣、J2 冪等 `MERGE`（含 TTL 前抽走去識別化 `report_tags_history`） | Phase 0；與現行 `active_sessions` / `crowd_report` TTL 對齊 |
| **Phase 3** | J3 夜間大歸納與 3 層標籤成熟 | 純程式 7／14／30 日統計、`EMERGING`（≥3 程升級 / 60 日淡出）、`CHRONIC` 升級、`CONDITIONAL` 規則生成、有新報告場跑一次夜間批次 Gemini 簡介（隔日生效）；接駁手機端計分時同步清理舊雲端 `P_i`／`C_i` 防重複扣分 | Phase 1、Phase 2 累積冷歷史；眾包入口須待 LB IP 標頭基建齊備 |
| **Phase 4** | 進階交通與路邊車位評估 | 運輸署策略性／主要道路車速 XML（2 分鐘）接入並啟用 `NEARBY_JAM`（`-5`，與 `NEARBY_INCIDENT` 合計封頂 `-15`）；評估非咪錶感應器路邊車位數據質素；J4 優惠草稿（須人手審核）按排程接續 | Phase 1–3 穩定運行 |
