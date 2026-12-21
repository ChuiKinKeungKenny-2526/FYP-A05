# 泊得住 2.0 更新（取代 1.0 UI）

日期：2026-12-15｜分支：`ui-2.0`｜被取代嘅 1.0：`完整app` 分支（hold 喺 `98a18a2`）

2.0 係一次 **Flutter 畫面全面重寫**：同 1.0 用同一套行程邏輯、API、原生 overlay／語音／今日行程存儲，只係換咗成個介面同互動。舊版 1.0 保留喺 `完整app` 分支，兩版可以同時安裝喺手機。

## 1. 新 App 身分（可同 1.0 並存）

| 項目 | 1.0 | 2.0 |
|---|---|---|
| App 名 | 泊得住 | 泊得住 2.0 |
| applicationId | `com.hkparking.copilot` | `com.hkparking.copilot.v2` |
| version | 1.0.0 | 2.0.0+2 |
| Flutter 入口 | `lib/features/…`（`IgnitionScreen`） | `lib/v2/…`（`CockpitScreen`） |

- 改咗：`android/app/build.gradle.kts`（applicationId、label）、`pubspec.yaml`（version）、`lib/main.dart`（theme ＋ home）。
- `lib/features/` 舊畫面原封不動留喺 repo（1.0 hold 用），2.0 唔再用佢哋；舊 widget 測試照跑。

## 2. 設計方向：「夜航儀表」

`lib/v2/theme.dart`

- 純黑畫布、全幅地圖、石墨色儀表面板（radius 28／22 ＋ hairline 邊）、單一 signal 琥珀 `#FFC53D` 做動作色；綠／黃／紅只留俾空位數據。
- 所有掣 pill／圓形，觸控 ≥ 48dp；Roboto 字階；tabular numerals 用喺 ETA／距離。
- 動畫：詳情 pop-up 淡入＋上移；圓掣撳落 0.92 縮放；空位紅燈／警示用 `BreathingDot`（系統關動畫就靜態）。

## 3. 新畫面（`lib/v2/`）

| 檔案 | 內容 |
|---|---|
| `cockpit_screen.dart` | 首頁：地圖永遠係首頁。左上模式標籤（如實顯示數據／導航來源）、右上圓形「座艙」掣；底部 dock＝「去邊度？」搜尋 pill（`去`）＋「出發」＋「現場即泊」；權限橫額；`座艙` 底部選單（今日行程／偏好／設定／新手教學），冇標題。 |
| `trip_cockpit.dart` | 行程中 HUD：左上唔再擺嘢，成個頂部留返俾 SDK 轉向指示／車道箭咀；**細粒狀態膠囊**泊喺左下（目的地＋`DEMO` 細 tag＋空位燈／1 km 狀態），撳一下彈**行程詳情 pop-up overlay**（起點／終點／狀態 pills／導航目標行／改目的地；X、撳出面、返回鍵收埋；鍵盤升起自動上移）；**右側 4 個有標籤圓掣**：靜音／開聲、泊車（琥珀 P＋卡數 badge）、總覽、結束；**附近停車場牌堆**一次一張（頁點、示範／未更新誠實標示、第 3 次換場原卡變「確認／取消」）。 |
| `parking_deck.dart` | 停車場牌堆卡：240+ 字階、空位 pill、距離／咪錶後備、收費、警告（資料未更新／舊版伺服器）、CTA（示範數據／空位未確認／只供參考＝停用）。 |
| `trips_page.dart` | 今日行程：收據式卡、候選「確認已泊妥」、三格大掣反饋（中文標籤：好／一般／差；有效／無效／冇優惠；備註 140 字）、失敗訊息、已提交。wire value 照舊 `GOOD/OK/BAD`、`VALID/INVALID/NONE`。 |
| `preferences_page.dart` | 偏好：3 個泊車口味（trailing radio）、本程熱詞開關（首次啟用顯示模型下載進度／失敗重試，約 240MB）。 |
| `settings_page.dart` | 設定：模式標籤、DEMO 模式開關、權限狀態（刷新、4 個權限列、允許／系統設定）、新手教學入口、原生狀態（診斷，可收合）。 |
| `tutorial_page.dart` | 新手教學 4 頁、進度條、下一步／完成。 |
| `widgets.dart` | `ModeBadge`、`V2Panel`、`V2Pill`、`BreathingDot`、`RailButton`（caption＋badge）、`V2GroupLabel`。 |

## 4. 行為／邏輯更新

- **泊車 P 掣合併**：以前「P 搵位」同「車場卡」兩個掣易混亂；而家得一個琥珀 **P「泊車」**（badge＝附近停車場卡數）：有卡未開 → 開牌堆；冇卡或牌堆已開 → 重新搵位（有結果自動開）。牌堆開咗時左下狀態膠囊暫時收埋。
- **底部 ETA 改由 Flutter overlay 畫**：關閉 SDK 原生 navigation footer（會被系統 navigation bar 遮住），改為自己畫懸浮 bar：`預計到達 HH:mm`（琥珀 pill；由 SDK 剩餘秒數即時推算）＋ `N 分鐘` ＋ `X.X 公里`；資料嚟自 SDK `RemainingTimeOrDistanceChangedEvent`（engine 加 `NavEta`／`NavEngine.eta`）；冇事件時顯示「計算行程時間中…」。
- **導航藍線修正**：view 喺 session／定位未 ready 前建立時，SDK 會將 navigation UI 重設做關；而家每次 `startGuidance()` 成功後再明確開一次（必要時延遲 300ms 再試），路線藍線／3D 導航畫面穩定返嚟。
- **行程中 DEMO 標示**：由浮喺地圖上嘅大 pill 改為收喺狀態膠囊入面嘅細 `DEMO` tag；正常模式唔顯示。
- **狀態膠囊縮細**：由全闊 bar 改為跟內容闊度嘅細膠囊；泊去左下、ETA bar 上面，唔遮 SDK 箭咀。
- **詳情改 overlay**：由 modal bottom sheet 改為棧內 pop-up overlay（scrim、動畫、鍵盤／safe-area 處理），唔再被系統 bar 遮住。
- **反饋標籤中文化**：介面顯示粵語，wire value 不變。

## 5. 冇變（刻意保留）

- `TripController`／`TripRuntime`／`TripStateMachine`／API 合約／鎖位／第 3 次換場要明確確認／今日行程存儲／反饋 payload／語音能力。
- 原生 Kotlin（overlay 膠囊、FloatingCardView、FGS 通知、TTS／STT）同 MethodChannel 嘅原有方法全部保留。
- 誠實文案：示範數據、資料未更新、唔保證、只供參考、唔可以預留等全部保留原意。

## 5A. 熱詞長聽（sherpa-onnx）

- 新 Kotlin（`android/app/src/main/kotlin/com/hkparking/copilot/hotword/`）：
  - `HotwordMatcher`：正簡體／標點容忍，抽熱詞後文字／目的地（純 Kotlin）。
  - `HotwordCoordinator`：`IDLE → HOTWORD_LISTENING → COMMAND_LISTENING → COOLDOWN` 狀態機，TTS／audio focus／isClientSilenced 暫停（純 Kotlin）。
  - `HotwordModelManager`：首次啟用下載 `sherpa-onnx-streaming-paraformer-trilingual-zh-cantonese-en` int8（encoder 166MB＋decoder 72MB＋tokens，約 240MB）到 app 私有目錄，`.part`＋atomic rename、進度／錯誤／重試。
  - `SherpaHotwordEngine`：AudioRecord 16k mono（`VOICE_RECOGNITION`→`UNPROCESSED`）＋能量 gate＋3 chunk pre-roll＋sherpa online recognizer；`AudioRecordingCallback` 偵測 `isClientSilenced`。
  - `HotwordRuntime`：程序級協調；App 前台未出發或行程中 FGS 長聽，其他人聲／自己 TTS／系統靜音會暫停；events 經 `com.hkparking.copilot/overlay`：`getHotwordStatus`、`retryHotwordModelDownload`、`onHotwordStatus`、`onHotwordCommand{kind:destination,text}`、`onHotwordError`。
- 依賴：官方 release `sherpa-onnx-2.0.4.aar` 放 `android/app/libs/`（含 Kotlin API 同各 ABI JNI；`app/build.gradle.kts` 用 `implementation(files("libs/sherpa-onnx-2.0.4.aar"))`）。JitPack 預設 artifact 係 JVM jar（唔啱 Android），所以用官方 AAR。
- 現有流程接駁：`DartBridgeRuntime`／`FloatingBubbleService` 開系統語音前先停熱詞；系統辨識結果／錯誤解鎖冷卻；`TtsService.onSpeakingChanged`＋`onAudioFocusChanged`＋權限變更同步閘門。
- Flutter：`OverlayChannel` 加熱詞 events／方法；`HotwordUiState` 統一狀態；未出發熱詞填「終點」欄（`cockpit_screen.dart` _HomeDock 同 legacy `DestinationInputBar`）＋提示「聽緊…去邊度？」；偏好頁顯示模型下載進度／重試。原有 `destination_field`、`pref_hotword` 等 Keys 保留。
- 未改動 principal：今日行程／評分／鎖位／API；debug 語音輸入仍係 `SimVoiceInput`。
- 測試：Kotlin `HotwordTest`（matcher／coordinator／model manager）；Flutter `test/core/voice/hotword_ui_state_test.dart`。

## 6. 測試與建置

- `flutter analyze`：0 error／warning（只有全 repo 原有嘅 `flutter/material.dart` deprecation info）。
- `flutter test`：**303 過**（舊 283＋新 v2 20）；唯一失敗係 `trip_report_contract_test`（要隔離雲端 repo checkout，環境問題，與 UI 無關）。
- 新測試：`test/v2/v2_ui_test.dart`（20）、`test/core/nav/google_nav_engine_test.dart` 加咗 ETA 事件測試（R10-1／R10-2）。
- 真機（Samsung Galaxy A34）實測：首頁、行程中導航（藍線／3D／SDK header）、狀態膠囊、詳情 overlay、停車場牌堆、底部 ETA overlay、座艙 sheet 全部正常。
- Debug 建置（本機 Flutter 3.50 要求 AGP ≥ 9.1.1，專案用 9.1.0，所以用 skip flag）：

```text
flutter build apk --debug --target-platform android-arm64 --android-skip-build-dependency-validation
adb install -r build/app/outputs/flutter-apk/app-debug.apk
```

## 7. 分支

- `完整app`：1.x（Google 風格 UI ＋ 藍線修正 checkpoint `98a18a2`），已 hold。
- `ui-2.0`：泊得住 2.0（本文件所在分支）。
