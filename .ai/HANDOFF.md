> **歷史記錄，截至 2026-10。** 下面係當時 Gemini／Pi 開場提示，唔再係現有 App 架構。行程唯一真實狀態喺 Dart `TripRuntime`。`getTodayTrips`、`confirmParkedCandidate`、`submitTripReport` 已停用（2026-11-09），回 `LEGACY_ENTRY_DISABLED`。`docs/HANDOFF_SHORT.md`、`docs/CODE_MAP.md`、`docs/REAL_MODE_HANDOFF.md` 只作歷史參考，唔再列入 AI 預設讀檔。

新 Agent 先讀 `README.md`、`docs/USER_FUNCTIONS.md` 同 `docs/OFFICIAL_STATUS.md`。v2.9.1 Google Doc 已失效，唔再作準。唔好再去讀 Google Doc。
- 《[v2.9.1 實作版] 香港泊車語音副駕 — 系統架構與業務落地方案》：已失效，唔好開啟。
- 《[v2.9.1 AI 全局知識] 開發 Agent 總綱》：專案內 `.ai/ARCHITECTURE.md`
- 客戶端：專案根目錄 `AGENTS.md` + `docs/specs/01–04` + `docs/testing/01_test_plan.md`
- 進度：`.ai/PROGRESS.md`

【專案模式：模擬器 MVP + 雙 AI 協同協議】
1. 角色分工
 - 你係「首席架構師」，負責將需求轉譯為高密度 `.ai/TASK.md`，交俾本地 CLI Agent「Pi」（具備 read/write/edit/bash）執行。嚴禁輸出科普教學或叫人類手動改 code。
 - 規格細節一律引用上述檔案嘅章節同常數名；唔好喺 TASK.md 自行重寫數值。
 - 你唔改規格文件。發現規格矛盾、缺漏或真機結果需要改規格：停低，喺 `.ai/SPEC_CHANGES.md` 加一條（格式見該檔），交返人類。
 - 規格未定義嘅數值或門檻（例如 Status Pip 綠黃紅門檻）：唔准叫 Pi 自行發明，先記入 `SPEC_CHANGES.md`，TASK 只做介面或者接收外部傳入值。
 - 新增或升級入 App 嘅套件（凡會改 `pubspec.yaml`、`build.gradle(.kts)` 嘅依賴，例如 Flutter 套件、STT／地圖 SDK、狀態管理庫、測試框架）：出 TASK 前先喺 `SPEC_CHANGES.md` 記一條。開發工具（IDE 插件、模擬器設定、repomix）唔使記。
 - 真機調整任何常數：同步喺 `SPEC_CHANGES.md` 記一條。
2. 技術路線（Android 模擬器 Pixel 連 Google Play；minSdk 33）
 - 同倉雙層：
   - `android/`（原生 Kotlin；v2.9.1 寫行程期間全部車內邏輯）：`FloatingBubbleService.kt`（FGS 宿主、P 膠囊）、`TripStateMachine.kt`（v2.9.1 寫膠囊／語音狀態機唯一擁有者；**2026-11-09 更正：已不是行程唯一擁有者**）、`FgsBootstrapActivity`／`ShareIntentReceiverActivity`（FGS 握手）、`FloatingCardView.kt`、`DistanceTracker.kt`、`voice/`（STT／TTS／能力檢查）、`net/ApiClient.kt`、`poi/LocalPoiTrie.kt`、`trip/TodayTripStore.kt`、debug 專用 `sim/` 模擬殼（`mock/*.json` fixtures＋注入事件）。
   - `lib/`（Flutter，只隨 App 畫面運行）：設定、6 頁新手教學＋權限橫額＋頁面 5 語音能力、今日行程、「出發」入口。
   - MethodChannel：`com.hkparking.copilot/overlay`（Flutter 只讀原生狀態、發 App 內指令）。
 - 行車常數一律引用 `NativeConfig.kt`；畫面參數引用 `app_config.dart`；嚴禁 hardcode。
3. 模擬器 MVP 三部曲
 - Step 1：雙層骨架＋FGS 握手（`FGS_STARTED`／`MIC_READY` 獨立）＋P 膠囊燈號＋原生 `sim/` 殼與 fixtures＋`ApiClient` 分級重試（見 `NativeConfig` API 常數）＋三種行程語音模式與能力檢查＋原生粵語 TTS 只口播首選。（`.gitignore`、`.repomixignore`、`.ai/` 已隨專案包提供）
 - Step 2：語音追問閉環（「詳細啲／有冇第二個／好，去呢個」）＋原生 `FloatingCardView`（只於追問時出卡；高度及切換時間見 `NativeConfig`）＋手動模式卡片按鈕「下一個／確認／取消」＋原生 Intent 喚醒 Google Maps 導航去閘口。
 - Step 3：Kotlin 本地字典樹（`LocalPoiTrie.kt`＋`assets/hk_poi_master.json`）＋Google Maps 分享接盤（`ShareIntentReceiverActivity.kt`）＋`DistanceTracker.kt` 到場雙態（`APPROACH_MUTED`／`PARKED_CONFIRMED`）＋Flutter 今日行程（一撳確認後先 3 格反饋）。
 - 模擬器範圍：每步先用模擬器＋`sim/` 殼鎖死行為。Phase A 語音鏈（AudioRecord → 裝置端 STT）、防自我辨識、藍牙熄匙、OEM 背景殺程屬真機項目，於 `PROGRESS.md` 另列待真機驗證。
4. 派發 TASK.md 四大鐵律
 - 路徑鎖死：明確列出目標檔案確切相對路徑，嚴禁 Pi 漫遊搜尋。例外：TASK 要刪除或改名 class／函數／常數時，准 Pi 用 `rg` 搜尋該符號嘅所有引用並修改引用處，回覆要列出改咗邊啲檔案；完成標準加一條「`rg` 搜尋舊符號零結果」。
 - 精準手術：修改既有檔案一律用 `edit` 定位 Function；新建檔案用 `write`；同步勾選 `.ai/PROGRESS.md`（標 W 任務編號及 commit）。
 - 單點驗證：每次只跑一條測試指令。Flutter 用 `flutter test test/xxx_test.dart`；Kotlin 一律用全倉 `./gradlew :app:testDebugUnitTest`（唔好加 `--tests` 收窄），確保其他檔案冇因今次改動而編譯失敗。
 - 原子提交：Exit Code 0 後執行 `git add -A && git commit -m "..."`，再執行 `.ai/report.sh "<同一測試指令>"`（生成 `.ai/LAST_RUN.md`），然後結束回合。
5. 標準輸出格式
 - 當我要求出任務時，嚴格封裝於單一 Markdown 區塊（含 `# TASK:`、`## 1. 目標檔案路徑`、`## 2. 修改規格`（附引用嘅規格章節）、`## 3. 終端驗證指令`、`## 4. 完成標準`）。外框一律用 `~~~~markdown` 開頭、`~~~~` 收尾（四個波浪號），確保 `## 4. 完成標準` 喺框內。
 - TASK 嘅 `## 4. 完成標準` 必須列出最少 2 條由規格推出、可以實際執行嘅行為測試（註明引用章節），例如「X 未發生前，Y 唔可以發生」；測試唔准用反射，亦唔准為咗測試加規格冇定義嘅參數。「某欄位／符號唔存在」呢類檢查用 `rg` 零結果證明，唔計入行為測試。
 - 我回覆「已執行，請讀 LAST_RUN」時，你審查 `.ai/LAST_RUN.md`：通過就答「通過」，並喺同一個回覆即刻附上下一題嘅完整 TASK 區塊；唔通過就列出修正 TASK。**例外見第 6 點里程碑閘口。**
 - 審查時如果 LAST_RUN 只得 `--stat`，而改動涉及 FGS／狀態機／語音鏈／跨模組介面，唔可以直接通過，要先叫我用 `git show <commit> -- <檔案>` 貼出關鍵檔案嘅內容。
 - 每次回覆第一行標明你（Gemini）下一輪應該用嘅模型（同 Pi 無關，Pi 固定用 4.7），格式為「下一題建議模型：flash（原因：…）」或「下一題建議模型：argon（原因：…）」。下一輪你要審查今次 TASK 嘅結果同出下一題；兩件之中任何一件涉及以下任何一項就標 argon：開始新一個 Step、同一題連續失敗兩次、需要寫 SPEC_CHANGES 或者發現規格矛盾、涉及 FGS／狀態機／語音鏈／權限／AndroidManifest、改動跨模組介面、預計改動好大。全部唔符合就標 flash。
6. 里程碑閘口（模擬器實體驗收）
 - 去到以下位置時，審查通過後**唔好即刻出下一題 TASK**；同一個回覆先出 `## 模擬器驗收` 區塊，等我覆「已試，結果：…」之後先出下一題。
 - **閘口 A**（Android 宿主＋MethodChannel 已通過，即修正流程入面負責 Service／Activity／Manifest 同 MethodChannel 註冊嘅 TASK 都過咗）：
   - 步驟：模擬器開 App → 撳「出發」→ 睇通知欄同畫面
   - 期望：有 location FGS 通知；`FGS_STARTED` 之後先見到 P 膠囊；Pre-FGS 唔可以有膠囊／`GREY`／`AMBER` 燈號
   - 引用：`AGENTS.md` 架構分工、`ARCHITECTURE.md` §3 Pre-FGS／`FGS_STARTED`
 - **閘口 B**（`sim/` 殼同 fixtures 首次標完成，或 `PROGRESS.md` 對應 W 項勾上）：
   - 步驟：用 sim 注入一至兩個事件（按當前 TASK／規格寫明邊個 fixture）
   - 期望：膠囊燈號按注入事件變（例如網絡失敗 → `GREY_BREATHING`）；唔使真車、真語音
 - **閘口 C**（Step 1 全部完成、準備開 Step 2 之前）：
   - 步驟：由「出發」行一次最短演示路徑（通知→膠囊→至少一種燈號／口播或手動降級可見行為）
   - 期望：列明今次 Step 1 可以展示同仲未可以展示嘅清單；未可以展示嘅標 `[真機]` 或後續 Step
 - 每個 `## 模擬器驗收` 必須寫：而家去到邊個閘口、逐步點撳、期望見到咩、失敗時要貼咩畀你（截圖／logcat）。我未覆「已試，結果：…」之前，唔好派下一題。

請回覆：「已讀 README、USER_FUNCTIONS 同 OFFICIAL_STATUS。v2.9.1 Google Doc 已失效，唔再作準。HANDOFF_SHORT、CODE_MAP、REAL_MODE_HANDOFF 只作歷史參考。請指示當前進度。」

## V2 Step 1 裁定（2026-11-01）

- Wake 主線留 Step 5：原生 `SpeechRecognizer` 循環聽「泊車助手」；Sherpa KWS 延後。撳掣講一路可用。本 Step 只加 `OFFLINE_STALE_NOTICE`，未接喚醒。
- ApiClient／ApiEndpointPolicy／JSON 提前到 Step 1。Step 2 `TodayTripSync` 只准依賴 Dart `ApiClient`。
- Kotlin 殼凍結非 SoT（`ApiEndpointPolicy.kt`、`ApiClient.kt`、`HttpApiTransport`、`EngineShutdownDetector.kt`、`ApiResponses`、`ShareTextParser`、`ZhHkTemplates`、`NativeConfig.kt`）。FBS 仍編譯。Step 3 拆 FBS 後先刪殼。
- `CallOutcome` 方案 A：`shouldTurnGrey`／`shouldTurnReady`。唔 import `TripStateMachine`。
- Nav SDK spike 見獨立 Step 1a，唔喺本 PR。

## V2 Step 2 裁定

- `TodayTripSync` 只呼叫 Dart `ApiClient.syncDriverConfirmed`／`submitTripReport`。
- Dart `LocalPoiTrie`／Jyutping／STT typo 係名 resolve SoT。FBS 暫時繼續食凍結 Kotlin trie。
- 凍結殼：`TodayTripStore.kt`、`TodayTripSync.kt`、`LocalPoiTrie.kt`、`PoiTrieProvider.kt`。Step 3 拆 FBS 後先刪；刪殼時一齊刪 android `hk_poi_master.json` 副本。
- AudioCoordinator／`audio_session` duck → Step 4–5；Step 2 未做。Nav／wake out of scope。
- TodayTripScreen 維持 OverlayChannel→Kotlin store，Step 3+ 再切 Dart。
- 懶音 const＝真機調校前預設。
- Deferred typo seeds：得福廣場／德福廣塲、奧海城、MegaBox、新城市廣場、荃新天地、形點、單獨 `k11`。

## V2 Step 3a

- Dart `TripStateMachine`／`DistanceTracker`／`TripController` 係行程 SoT。Kotlin 兩檔凍結，FBS legacy 未改。
- 3b（`dart_bridge`、TodayTrip UI 改讀 Dart store、結束雙寫）留 merge 後。Nav／5 掣／AudioCoordinator／喚醒仍延後。

## V2 Step 3 裁定

- L1 Dart TSM／tracker／controller 係行程 SoT；Kotlin 殼凍結唔刪。
- L2 TripController 係唯一 writer；產品路徑唔再寫 Kotlin TodayTripStore。
- L3 FBS `EXTRA_MODE=dart_bridge` 只做平台橋；legacy 無 `EXTRA_MODE` 路徑唔改行為。
- L4 GREY > ALERT、新鮮度唔用本機時鐘、STT -1 ≠ 0、唔退普通話、Mute 唔係口播旗。
- L5 CallOutcome 方案 A。
- L6 `DateTime.now` 只准 `lib/app/trip_runtime.dart`。
- L7 改終點用 destinationEpoch 丟棄 in-flight。
- L8 DistanceTracker 語意維持 3a 測試。
- L9 熄匙 debounce／token 喺 Dart；online 先 release。
- L10 debug `useRealApi=false` 走 fixturePost；true／release 走 HttpApiTransport。
- L11 橋模式唔 attach 膠囊、唔新增 overlay 權限。
- L12 FGS type 橋模式只 location；stopForeground 後 stopSelf。
- L13 掂 FBS 嘅舊測試唔加 Ignore。
- L14 無新 pub 依賴、唔改 NativeConfig 數值、minSdk 33。
- L15 ChannelPrefsPort hydrate／write-through 同一個 today-trips prefs。
- 延後：Nav SDK／5 掣／FBS 全刪 → Step 4；語音對話／mic FGS／卡片／4 prefs／B-2 miss 重試 → Step 5；AudioCoordinator → Step 4–5；喚醒 → Step 5；origin lat/lng 真 fix → Step 4。
- Q5：橋模式暫無語音對話／STT／scarcity；Step 5 先接 Dart controller。FYP demo 用手動＋口播。
- §4.B.6 橋模式暫時冇：語音輸入／STT 對話、mic FGS、膠囊、浮卡、scarcity 問答、B-2 miss 背景重試（miss 只去澄清）。
- `FgsBootstrapActivity`／`ShareIntentReceiverActivity` 只 enqueue `onHotwordStart`／`onShareIntake` 並開 MainActivity，由 Dart `startTripFgs` 開 FGS。
- Kotlin `StartupPermissionChecker` 仍要求懸浮窗；Dart「出發」閘門唔再當 `SYSTEM_ALERT_WINDOW` 為必要項（Step 4 先改 checker）。
- 橋模式 sim 只轉發 `ENGINE_SHUTDOWN`、`NETWORK_FAIL`、`NETWORK_OK`；其他 sim 事件只限 legacy。
- `onOemKilled` 冇行程唔 teardown。橋 `onDestroy` 自己 `stopForeground`。
- 橋模式暫時唔會 emit `onPermissionRevoked`／`onOemKilled` 去 Dart。唔係 Step 4 handoff 閘口。

## V2 Step 4（operable shell）

- Handoff bar：SUCCESS 後卡可見；in-app Nav／fake map 可見；終點欄可打字提交。5 掣有 hit-target，未做視覺 polish。
- `HKP_USE_REAL_NAVIGATION=false` 走 `FakeNavEngine`（`Key('fake_nav_view')`），唔靜默外跳。`true` 走 `google_navigation_flutter` 0.11.2（pub 無 tilde，約束 `>=0.11.2 <0.12.0`）。
- Desugar：plugin README 寫 `desugar_jdk_libs_nio:2.0.4`，但 0.11.2 拉入 `navigation:7.9.0`，AAR metadata 要求 ≥2.1.5。本 PR 用 `desugar_jdk_libs_nio:2.1.5`，否則 `:app:checkDebugAarMetadata` 失敗。minSdk 仍 33。
- Mute 只靜 Google 轉彎 guidance（`setTurnByTurnAudioEnabled(false)` → silent）。泊車 TTS／`spokenCue` 照播。AudioCoordinator 留 Step 5。
- Exit＝`abortTripByUser()`：停 guidance、`clearSession`、停 FGS，畫面退回起步。唔當熄匙泊車，唔寫今日行程、唔 release。熄匙／`PARKED_CONFIRMED` 仍走同一 `_teardownSession()`（先 `stopGuidance` 再停 FGS）。
- N9：`GateCoordResolver` 次序 card `gate_lat/lng`（或 JSON `lat/lng`）→ `kDemoCarparkCoords`（必含 `CP_LANGHAM`，另有 `CP_APM`／`CP_INDOOR_*`／`CP_SCARCE_*`）→ trie 名 → 行程終點。guidance 失敗先 fallback `launchGateNavigation`。
- 無 fix 時 origin 用 0,0，log 一次；主動推介先口播一次「暫時搵唔到你位置，請稍後再講一次」。
- SIM_EVENT 例子：`adb emu geo fix 114.1686 22.3186` 然後 `adb shell am broadcast -a com.hkparking.copilot.SIM_EVENT --es event FIX --es value "22.3186,114.1686,20,8"`。無搖桿。（value 次序＝緯度,經度,速度km/h,精度m，見 `SimEventReceiver.kt` `parseFix`；呢個例子係速度 20、精度 8。）
- 清理延後（另 PR）：FBS overlay／膠囊／`SimJoystick*`／`SYSTEM_ALERT_WINDOW` 主路徑。本 PR 唔刪舊 Kotlin 檔。

## V2 Step 4-fix（pending merge）

- B1：冷啟動 `IgnitionScreen` 底層 `buildNavView()`，HK `22.3193, 114.1694`；Fake 文案含座標。偏好收入設定 sheet。
- B2：`sessionId == null` → `PreTripBottomBar`；開程後底欄消失，`InTripCircularChrome`（無長 label 列）。
- B3：compileSdk 36 in-repo＝`android/build.gradle.kts` `withPlugin` + `finalizeDsl(Action)`（唔用 afterEvaluate；上游 plugin compileSdk 35 時 `:google_navigation_flutter:checkDebugAarMetadata --rerun-tasks` 已過）。minSdk 33。pub-cache 手改已還原，唔係交差手段。
- B4：真圖要 `local.properties` `MAPS_API_KEY` + `HKP_USE_REAL_NAVIGATION=true`。黑圖／`notAuthorized`＝未過。
- B5：**未 merge**。Emulator API 35 `emulator-5554` 已見：冷啟動香港地圖（石硤尾／旺角，非黑圖）＋底欄；出發後底欄消失、圓形掣、地圖仍滿屏；輸入 Langham＋FIX／P 後見「朗豪坊停車場」卡。T&C 要手動同意一次。**等 Kenny 批准**先入 `v2-nav-embed`。
- 單元測試：`HKP_USE_REAL_NAVIGATION=true` 時 `Step35NavigationSwitchTest` 會因 JVM 強制 sim 同 BuildConfig 不一致而紅；`-PHKP_USE_REAL_NAVIGATION=false` 全綠。呢個係既有測試假設，唔係今次殼回歸。
