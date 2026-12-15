# 審查同確認約定（Harness）

呢份係雲端第一線 AI，同參與審查嘅人，都要遵守嘅手續。

**現行：** 第一線服務 `parking-review-bot` 已經喺獨立審查專案 `fyp-a05-jiance-review`（地區 `asia-east2`）運行，讀產品倉 `jiance檢測倉/` 同產品倉官方文件；佢唔可以確認，唔可以寫已拍板正文，亦唔寫入產品 App 雲端。伺服器「泊車副駕 官方」而家用 `#計劃討論`、`#檢查通知`、`#待確認通知`。機械人名字係「泊車副駕 測試」。官方記憶確認係指定確認人自己改檔。見第 11 節同 [`DISCORD_USAGE.md`](DISCORD_USAGE.md)。

相關已拍板結論見 [`DECISIONS.md`](DECISIONS.md)。同學用嘅短地圖見 [`PACK.md`](PACK.md)。

## 1. 每次做判斷之前

1. 讀現行精煉包，核對版本係咪 [`PACK.md`](PACK.md) 寫明嗰個。過期就先更新。
2. 讀當下 [`CURRENT_STATUS.md`](CURRENT_STATUS.md)、同今次有關嘅 [`MASTER_DESIGN.md`](MASTER_DESIGN.md)、[`EDGE_CASES.md`](EDGE_CASES.md)、[`DECISIONS.md`](DECISIONS.md)。
3. 產品細節打開產品倉官方文件。用家功能同推薦／鎖位／釋放邊界見 [`docs/USER_FUNCTIONS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/USER_FUNCTIONS.md)。唔好憑舊對話或呢個資料夾摘要改寫產品基線。
4. `docs/HANDOFF_SHORT.md`、`docs/CODE_MAP.md`、`docs/REAL_MODE_HANDOFF.md` 只作歷史參考，唔入 AI 預設讀檔。
5. 回覆註明所用精煉包版本，同主要依據邊幾份檔。Discord 或舊傾偈同 Git 衝突時，以 Git 為準。
6. 讀現況板係要對住官方原文，唔係把板上關於即時雲端現況嘅句子重寫成已核實嘅當下事實。呢個係一類硬規則，唔只係某一句禁詞：包括映像係咪喺倉庫、係咪已經／尚未／仲未返到、邊個修訂、邊個映像標籤、流量百分比。呢啲即時雲端數值或過時結語一律唔當已核實；遇到呢類問題，只可以叫人睇現況板原文，唔好自行斷言「已經回到」或「尚未回到／仲未返到」。現況板其他已列明嘅差距、待確認項同手續，仍然以板上原文為準。呢條唔等於改現況板正文。板上過時結語如需更正，只可以由指定確認人自己改官方記憶（自己改檔，開一張只改 `jiance檢測倉/` 嘅產品倉 PR）；同學同同學編程 AI 只可以通知確認人，唔可以自己開只改 `jiance檢測倉/` 嘅官方記憶 PR。位置見 DEC-001。

空位資料路徑同三種 `503`／UNKNOWN 點分，見產品倉 `docs/USER_FUNCTIONS.md`。審查時對照 [`EDGE_CASES.md`](EDGE_CASES.md)「API 同已拍板架構」。呢度唔再長抄。

唔好把對話自動寫入官方記憶。

## 2. 程式做嘅閘口同手續

以下用程式執行，唔經語言模型，務求每次結果一致：

| 手續 | 目的 |
|---|---|
| 官方記憶格式檢查 | 編號、分類、必填欄、連結、狀態合法；見第 8 節 |
| 建議版本指紋 | 同一段正文得出同一指紋；改一個字就換新指紋。對人顯示 v1／v2／v3，完整雜湊只供核對 |
| 官方記憶確認 | 指定確認人自己改檔，開一張只改 `jiance檢測倉/` 嘅產品倉 pull request，睇過之後先合併 |
| 反應留喺傾偈 | Emoji、讚好、一句「OK」留喺傾偈。官方記憶以 Git 為準 |
| 短通知之後嘅討論 | 討論去 `#計劃討論`。各人開自己嘅討論串 |
| 短通知 | `#檢查通知` 喺 CI 失敗時放短通知，並 @ 對應組員。`#待確認通知` 只限指定確認人，只推真正擋合併嘅「普通高風險」同「最高風險」。GitHub 留言先係紀錄。全文見 [`DISCORD_USAGE.md`](DISCORD_USAGE.md) |
| 路徑高風險篩查 | 改到 Terraform、密鑰、攝取、正式 Cloud Run、API 相關路徑，強制標高風險 |

機械人 Git 權限必須好窄。下面只寫一次。第 4、7、9 節唔再抄。

**現行手續：**

- 「狀態欄」定名為現況板「代碼已入、記憶未確認」，只限 `ALIGN-###`。
- 機械人唔再自動開 PEND／ALIGN PR。若官方記憶尚未對齊，現況板用 `ALIGN-###` 留下「代碼已入、記憶未確認」，並分清「只入咗 `main`、未上雲」同「已經正式上雲」。改動時同步對齊。
- 狀態欄自動寫入功能已有，而家預設關。Project B 服務 `STATUS_ALIGN_POLLER_ENABLED` 未設即關；要開先設 `1`／`true`／`on`／`yes`。**維持預設關，唔開返。** 開着時先可以開或更新只改同一檔「代碼已入、記憶未確認」節（`ALIGN-###`）嘅產品倉 pull request。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。
- 精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期。日期用指定確認人合併官方記憶 PR 當日嘅香港日期。唔會自動升 `pack_version`。唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。
- 日期戳觸發範圍：指定確認人合併一張只改 `jiance檢測倉/`、而且確實改到已拍板正文（`MASTER_DESIGN.md`、`EDGE_CASES.md`、`DECISIONS.md`、`HARNESS.md`、`DISCORD_USAGE.md`、`REPLY_REFS.md`、官方記憶 `README.md`、`CODEOWNERS`、`scripts/check_memory_schema.py`），或 `PACK.md` 硬規則、`required_files`、日期戳以外正文。只改 `CURRENT_STATUS.md` 嘅 ALIGN／PEND，或只改現況板，就跳過。確認人已在同一張官方記憶 PR 改咗戳就跳過。權杖缺失就略過。寫入前跑 `python3 jiance檢測倉/scripts/check_memory_schema.py --root jiance檢測倉`。模型同 Discord 訊息唔可以呼叫呢條路。權杖缺失就安全略過：唔開 PR、唔寫入、唔算確認。指定確認人合併之後先至算寫入。
- 機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。第一線仍然唔可以合併、確認、或改已拍板正文。「合 PR #N」仍然只可以由指定確認人使用。同學同同學編程 AI 唔可以改現況板。見 DEC-022、DEC-023。
- 官方記憶確認係指定確認人自己改檔，開一張只改 `jiance檢測倉/` 嘅產品倉 pull request，睇過之後先合併。見第 4A 節。現況板係官方記憶入面嘅現況紀錄，唔等於已拍板設計正文。

格式檢查通過 **唔等於** 已經確認。確認後若格式唔合法，就唔寫入已拍板。

## 3. AI 必須負責嘅判斷

- 可唔可以改、會唔會動全局
- 影響面：API、Terraform、密鑰、攝取、正式 Cloud Run、已拍板架構
- 同 [`EDGE_CASES.md`](EDGE_CASES.md) 已知案例係咪**同一單**，定只係表面相似（尤其密鑰抹除類）
- 暫行指引點寫、邊啲可先做
- 用人話解釋某次檢查點解失敗，同下一步

路徑篩查可以強制標高風險。路徑冇打中，AI 仍然可以升級。唔好只靠檔案路徑，亦唔好為減少模型呼叫而跳過判斷。

高風險審查用較深層模型，並寫長評。對齊而且非高風險嘅細 PR，影響面掃描之後用短評「可以入」。

### 3A. 產品 PR 合併前門（要跟嘅新標準；合併掣已經強制呢啲檢查）

大部份合併情況都先過同一道前門：

1. **產品 CI 通過**
2. **分支追上 `main`**（見第 9 節）
3. **第一輪高風險檢查 OK**：以**實際改動檔**為準，唔係只睇標題。呢道應該係第一道普通合併阻擋
4. **AI 解釋**：簡單可以短 OK；**只可以喺高風險檢查已過之後**先做。AI 負責解釋同升級，唔係第一道阻擋；有問題仍然要升級

然後先至可以合併。

- **需要長評同普通短評：** `ai-explain` 檢查成功。「需要長評」（`needs_long_review`）嘅第一行同檢查摘要寫「需要長評（唔擋合併）」，長評最尾會附「綠燈自決確認提示」（提醒作者細閱影響面並確認可控後，喺 PR 留言確認自負責任即可直接合併，唔使另搵確認人）。模型或整體失敗會自動再試一次；若遇 429 或服務故障，會提示等 1–2 分鐘後自助 `Re-run failed jobs`（或 Close 再 Reopen PR），只有連試兩次仍失敗兼急合先搵指定確認人。
- **普通高風險：** `ai-explain` 檢查失敗，要經確認人。`ordinary_high_risk` 長評最尾會附「拆 PR 建議（可直接貼畀編程 AI）」，區分可先獨立合併嘅安全檔案同須拆出交確認人嘅高風險檔（若整張 PR 全屬高風險檔則註明無法拆開）。同學把確認人指向該張 pull request。該張 pull request 就係紀錄。若阻擋代表官方規則要改，通知確認人更新官方記憶。
- **最高風險：** `ai-explain` 檢查失敗。同學把確認人指向該張 pull request。該張 pull request 就係紀錄。封閉名單仍然空。
- **淨係改 UI、唔涉及雲端改動：** 合併後唔使另外 official apply。
- **合併產品 `main` 唔等於**更新官方記憶，亦唔等於已經上雲。

**合併掣現況（2026-12-08）：** 產品倉 `main` 而家強制 `ci`、`high-risk` 同 `ai-explain` 呢三個 required status check。「CI + 高風險檢查 + AI 解釋」已經接到合併掣。`ai-explain` 要有 AI 留言先至可以合併。合併掣失敗即關閉（Fail-Closed）。

**CI 與 `ai-explain` 運作細節同步（PR #129–#134）：**
- `ci` 聚合閘現已自動覆蓋 `memory`（`python3 jiance檢測倉/scripts/check_memory_schema.py --root jiance檢測倉`）、`discuss-bot` 單元測試（`discord-discuss-bot/tests`），並於 `terraform` 檢查內加跑 `ci/test_line_a.py`。
- `high-risk`（`ci/high_risk_paths.py`）現為 **6 條硬路徑**：`ingestion.tf`、`secret_backup.tf`、`artifact_registry.tf`、`jobs/secret_backup/*`，新增 `firestore.rules`、`.github/workflows/apply.yml`。
- `ai-explain`（`ci/ai_explain.py`）現會讀取 `main` 嘅 [`AI_REVIEW_BRIEF.md`](AI_REVIEW_BRIEF.md)：容許喺唔破壞現行 `main` 公開 API 與正式基建前提下向目標架構漸進新增（綠燈：`allow`／`needs_long_review`）；灰色地帶標 `[AMBIGUITY]` 防腦補；`needs_long_review` 長評尾附「綠燈自決確認提示」；`ordinary_high_risk` 長評尾附「拆 PR 建議（可直接貼畀編程 AI）」；429／故障時提示等 1–2 分鐘自助 `Re-run failed jobs`（或 Close 再 Reopen PR），連試兩次仍失敗兼急合先搵指定確認人。

### 3B. 真正產品 PR 用 GitHub 留言（已經上線）

真正產品 PR：審查主場係 **GitHub 留言**。Discord 用嚟傾偈同交換意見。官方問題請直接睇 GitHub 產品倉官方記憶（`jiance檢測倉/`，尤其 PACK.md），亦可以用自己嘅 AI 讀呢啲檔。而家狀態跟 CURRENT_STATUS.md。產品改動開對住產品 `main` 嘅 pull request。審查意見同檢查結果留喺該張 pull request 嘅 GitHub 留言同 Actions。Discord 討論、反應、打「確認」或 OK，留喺傾偈，永遠唔算官方記憶，亦永遠唔算確認。

**檢查失敗留言（已經上線）：** 產品倉 `.github/workflows/ci-failure-note.yml`（工作流程名「檢查失敗留言」）會喺名為 `CI` 的工作流程完結之後，由 `main` 跑。只會喺對住產品 `main`、而且必需要求檢查名剛好係 `ci` 失敗時，喺嗰張產品 pull request 留一則去重留言。`high-risk` 同 `ai-explain`（包括「需要長評」「普通高風險」）唔會因此留呢則留言。呢個工作流程本身唔係必需要求檢查，唔改合併掣；留言寫唔到亦唔會令 `ci` 失敗。呢條路徑冇用 Vertex／模型。檢查結果同某次檢查點解失敗，以 GitHub Actions 同該張 pull request 嘅 GitHub 留言為準。GitHub 留言先係紀錄。`#檢查通知` 喺 CI 失敗時放短通知，並 @ 對應組員。呢個短通知唔取代上面嘅去重留言。

**尚未建成：** 夜間品質審查、第一線重調。

## 4. 確認手續

### 4A. 官方記憶邊個改、點合併

1. **官方記憶檔只可以由指定確認人編輯。** 同學同同學編程 AI 想改官方記憶，只可以通知指定確認人；**唔可以**自己開只改 `jiance檢測倉/` 嘅官方記憶 pull request。他人開咗亦唔應合併。日期戳窄路見第 2 節。機械人唔再自動開 PEND／ALIGN PR，亦唔可以改已拍板正文，唔可以自行合併或確認。見 DEC-022、DEC-023。
2. 指定確認人**自己改檔**，開一張只改 `jiance檢測倉/` 嘅產品倉 PR，跑 `python3 jiance檢測倉/scripts/check_memory_schema.py --root jiance檢測倉` 並必須通過，自己睇過之後先合併。位置見 DEC-001。
3. 確認人睇過嗰份正文一改，舊確認即作廢，必須重新確認該新版本。
4. 「**合 PR #N**」仍然只可以由指定確認人使用，包括第一線開出嚟、只改現況板或只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 PR；唔等於講完就當已經審查完。確認人亦可以自己喺 GitHub 合併嗰張 PR。**產品 PR 永唔用「合」。**
5. 喺 Discord 或討論打「確認」、「合 PR #N」、貼反應、或一句「OK」，永遠唔算官方記憶確認，亦唔算產品合併。
6. GitHub 唔要求批准審查，亦唔要求 CODEOWNERS 審查（`require_code_owner_reviews` 仍然係 false）。助手或第一線唔可以自行確認。
7. 已拍板若要改結論，喺同一編號更新並升修訂，以最新修訂為準；舊文留喺 Git。唔好靜默改寫而不換修訂。除非整條決定被推翻，先至開新編號。無自動批准、無批量確認。

### 4B. 建議兩個來源

建議有兩個來源：

1. **同學直接向指定確認人講**（唔可以用喺倉庫建檔嚟提交建議）。
2. **AI 同同學交流之後**，可以寫一份「**建議紀錄**」檔：只係紀錄，方便確認人審閱；**AI 冇能力改官方記憶**。

指定確認人審閱之後，**自己決定**點樣改官方記憶。**審閱建議本身唔更新官方記憶**；確認人自己改官方記憶檔先至算更新。若仲有版本指紋，只係綁死確認人見過嗰份正文，唔代表建議已經入庫。

### 4C. 討論同確認而家點做

討論去 `#計劃討論`。想各人分開傾，就喺 `#計劃討論` 開自己嘅討論串。公開討論串其他人仍然睇得到。機械人係「泊車副駕 測試」。要佢答，就 @ 佢，或者回覆佢之前嘅訊息。

官方記憶確認行 4A：指定確認人自己改檔，開一張只改 `jiance檢測倉/` 嘅產品倉 pull request，睇過之後先合併。官方記憶仍然可以由指定確認人自己改。正文一改，舊確認作廢。見 [`DISCORD_USAGE.md`](DISCORD_USAGE.md) 同 DEC-023。

## 5. 暫行指引格式

項目一入待確認，第一線就要給暫行指引，而唔係叫同學停死等。開頭固定寫：

> 呢個係暫行指引，官方記憶未改、尚未確認。

並連到現況板該項。然後列出：

1. 而家可以先做嘅（只限可回溯、唔改官方記憶、唔觸及高風險）
2. 限制（唔准當已拍板、唔准改攝取／密鑰／映像庫／正式 Cloud Run、唔准未確認就入產品 `main` 嘅高風險部份）
3. 呢啲先做可以達到咩效果
4. 一段可直接複製俾同學編程 AI 嘅「只准做呢幾項」清單

若普通同高風險拆不開，或分唔清，清單只能寫：喺分支準備，**唔好**寫可以先合併進產品 `main`。

駁回後必須說明：已按指引開始做、或已入產品 `main` 嘅普通部份，係保留定要改返。

## 6. 路徑高風險篩查（程式可先標，AI 可再升級）

同學用嘅高風險分類清單以 [`PACK.md`](PACK.md) 硬規則第 1 條為準。下面唔係第二套清單，而係把該分類落到常見路徑同設定嘅篩查例子；程式打中就要強制標高風險，路徑冇打中，AI 仍然可以升級：

- `ingestion.tf`、擷取排程、擷取映像、擷取服務帳戶或寫入儲存桶權限
- Secret Manager 外殼或版本、密鑰 reload 標記、任何密鑰檔
- Artifact Registry `hkparking` 或正式服務映像釘值
- 正式 Cloud Run 服務映像、流量、修訂
- `firestore.rules` 與官方部署流程 `.github/workflows/apply.yml`（連同 `ingestion.tf`、`secret_backup.tf`、`artifact_registry.tf`、`jobs/secret_backup/*`，構成 `ci/high_risk_paths.py` 現行 6 條硬路徑）
- 公開 API 契約、會破壞已拍板架構嘅改動
- 密鑰抹除類，或同 [`EDGE_CASES.md`](EDGE_CASES.md) 對唔清嘅相似事件
- Terraform 計劃會銷毀／重建上述資源，或漏咗 `ingestion_enabled = true` 而提出拆掉擷取

產品倉 CI 設計對「計劃要直接失敗」嘅情況，見 [產品倉 `docs/CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md)。呢度只引用，唔複製即時釘值。

## 7. 已拍板文件保護（產品倉 main）

官方記憶經產品倉 pull request 入 `main`。產品倉 `main` 必需要求狀態檢查係 `ci`、`high-risk`、`ai-explain`，`enforce_admins` 係 true。`require_code_owner_reviews` 仍然係 false。

[`CODEOWNERS`](CODEOWNERS) 係官方記憶檔，列出已拍板正文的指定確認人。GitHub 只認倉庫根、`.github/CODEOWNERS` 或 `docs/CODEOWNERS`。真正生效嘅係產品倉 [`.github/CODEOWNERS`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/.github/CODEOWNERS)，路徑全部帶 `/jiance檢測倉/` 前綴。`CURRENT_STATUS.md` 有意唔列入名單。

官方記憶 PR 係只改 `jiance檢測倉/` 嘅產品倉 pull request，由指定確認人合併。機械人窄路見第 2 節，呢度唔再抄。產品功能 PR 唔好隨便改 `jiance檢測倉/`。產品 `main`、官方記憶、同 official apply 仍然分三道閘。

`require_code_owner_reviews` 保持 false：而家只有一位指定確認人，官方記憶 PR 由確認人自己開出；GitHub 唔准作者批准自己嘅 PR。「合 PR #N」仍然只可以由指定確認人使用。

`PACK.md` 硬規則受保護，仍然唔可以由機械人寫。精煉包日期戳窄路見第 2 節，唔解除 `PACK.md` 嘅 CODEOWNERS 保護。格式檢查除本地先跑外，現已納入 `ci` 嘅 `memory` 子工作自動執行，唔另外增設第四個必需要求狀態檢查。產品倉 `main` 要追上最新先可以合併，見第 9 節。

## 8. 格式檢查（而家就可以跑）

格式檢查除本地先跑外，改動 `jiance檢測倉/` 時亦已納入產品倉 `ci` 嘅 `memory` 子工作自動執行（唔另設第四個必需要求狀態檢查）。喺產品倉根目錄跑：

```sh
python3 jiance檢測倉/scripts/check_memory_schema.py --root jiance檢測倉
```

`--root` 係官方記憶資料夾。需要 Python 3，並使用已安裝嘅 PyYAML。檢查內容包括：

- `PACK.md` 有合法 `pack-meta`，版本同必列文件存在
- 現況板同決策檔入面每條 `memory-item`／`decision-item` 欄位齊全
- 編號唯一，前綴同分類相符
- 允許嘅分類／狀態先至合法
- Demo 暫用必須有 `until_when`
- `links` 必須係存在嘅官方記憶檔案、已出現嘅項目編號、或公開 `https://` 網址
- 已駁回項目唔出現喺現況板，除非板上有對應、而且寫明仲有代碼要改返嘅項目
- 已取代／取代關係要互相指得到
- `REPLY_REFS.md` 以「最新版」表做回覆編號準則：每個編號同版本都有對應節（例如 `## 倉庫索引 v1`）；有更新版本時舊版本節仍然留低。特別短名要寫喺「倉庫索引」最新一節。通用短寫法（`產品 PR #N`、`產品 CI <run id>`、`檔名 @ commit`）同產品倉普通源碼檔唔使逐個開新編號。官方記憶 PR 用 `產品 PR #N`，而且只改 `jiance檢測倉/`。唔會用短名引用嘅必填檔可以標「唔使入索引」

退出碼 0 代表通過。呢條檢查唔會讀產品雲端，亦唔會寫入任何遠端系統。

## 9. 產品倉 main：要追上最新先可以合併

呢節係俾審查 AI 解釋產品倉 `main` 嘅合併保護。官方 Cloud Run 快樂路徑見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md) 第 9 節，唔好同下面呢項混為一談。

Settings 核取方塊「Require branches to be up to date before merging」已經開啟。指定確認人於 2026-12-01 親眼確認。呢個資料夾**冇**用 API 核對 `strict` 旗標，唔好寫成 API 已核實。產品倉 [`docs/OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/57bc16244555561ba8ebf19d644b3094cd05778c/docs/OFFICIAL_STATUS.md) 喺尖端 `57bc16244555561ba8ebf19d644b3094cd05778c` 仍有一句 2026-11-29 紀錄寫 `strict` 係 false。審查時跟本節，唔好用嗰句話分支可以落後 `main` 仍合併。

- 呢個設定唔阻止開 pull request。分支落後 `main` 時，佢阻止合併。
- 同學做得到嘅話，開 pull request 之前應先把分支更新到最新 `main`。
- GitHub 因為分支未更新而擋住合併時，唔好另開一張新 pull request。要喺**同一張** pull request 更新分支。
- 如果冇文字衝突，更新通常會自動併入最新 `main`，然後 CI 再跑。CI 通過仍然唔會自動合併。公開倉庫設定 `allow_auto_merge` 係 false（2026-12-01 讀倉庫物件）。
- 如果有文字衝突，同學自己解決，再等 CI，然後先撳 Merge。
- 呢個係 GitHub 合併保護，唔係 CI 測試失敗。有人問到檢查係綠、但 pull request 合併唔到，而且原因係分支未跟上 `main`，就要解釋呢條路徑：喺同一張 pull request 更新分支。
- 呢個設定唔守護官方 apply。`apply.yml` 自己喺開始、切流量之前、同開記錄 pull request 之前，檢查 checkout 係咪同時係 `github.sha` 同 `origin/main` 嘅尖端。見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md) 第 9 節。

官方記憶唯一 Git 來源係產品倉資料夾 `jiance檢測倉/`。見 DEC-001。指定確認人自己改檔同開自己嘅 pull request。窄路見第 2 節。「合 PR #N」仍然只可以由指定確認人使用。助手或第一線唔可以自行確認。同學唔可以開只改 `jiance檢測倉/` 嘅官方記憶 PR。

## 10. 官方 apply（只喺會改雲端嘅合併之後）

合併產品 `main` **唔會**自動 apply。本地 `terraform apply` **唔係**官方。只有會改雲端嘅合併之後，先至需要官方 apply。

### IDE／終端機

1. 喺產品倉執行：`bash scripts/dispatch-official-apply.sh`（指令本身冇 `APPLY`、冇參數）。
2. 喺 `Confirmation:` 提示打準 `APPLY` 再 Enter。未打準 `APPLY` 就唔會 dispatch。
3. 呢句只係用 `gh` dispatch 產品倉 https://github.com/ChuiKinKeungKenny-2526/FYP-A05 嘅 `.github/workflows/apply.yml`、ref `main`，confirm 係 `APPLY`；**唔係**喺本地 `terraform apply`。Dispatch 本身唔係 terraform apply。
4. 腳本會印出今次 run 網址，用嚟睇結果。若已登入嘅 `gh` 帳號係已列名嘅 `gcp-apply` User reviewer，腳本可以只自動批准呢一次剛 dispatch 的 run。若自動批准失敗或呢個登入唔在名單，仍然要人手喺該 run 批准 `gcp-apply`。

**已經上線：** 打準 `APPLY` 之後，已列名嘅 `gcp-apply` User reviewer 用已登入嘅 `gh` 可以只自動批准呢一次剛 dispatch 的 run。URL 仍然留嚟睇結果。若自動批准失敗或登入唔在名單，仍然要人手喺該 run 批准 `gcp-apply`。GUI 路徑要保留：`confirm` 仍然要打準 `APPLY`，再批准 `gcp-apply`。合併產品 `main` 仍然唔會自動 apply。本地 `terraform apply` 唔係官方。

### 線上 GUI（要保留）

1. 開 https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/workflows/apply.yml
2. Run workflow，branch 選 `main`
3. 喺 `confirm` 欄打準 `APPLY`，再撳綠色 Run workflow
4. 新 run 要再批准 `gcp-apply`（Review deployments／批准並部署；呢一頁唔使打字）
5. `confirm` 唔係準 `APPLY`，plan 仍然會跑但 apply 會跳過

唔好把線上 GUI 寫成「只點掣、唔使打字」：線上 Run workflow 表單仍然有 `confirm` 文字欄。指定確認人話下次正式 apply 會自己試 GUI，有問題再改；呢份文件而家**唔改** GUI 表單設計。

快樂路徑細節（pin-only、Ready、切流量、記錄 PR）見 [`MASTER_DESIGN.md`](MASTER_DESIGN.md) 第 9 節。

## 11. 現行 Discord 同通知

伺服器「泊車副駕 官方」而家用三個普通文字頻道。機械人係「泊車副駕 測試」。頻道、點樣叫機械人、429 備援、CI 短通知、`needs-confirmer` 同 AI 三行摘要嘅全文寫喺 [`DISCORD_USAGE.md`](DISCORD_USAGE.md)。DEC-023。

要點：只限真正擋合併嘅「普通高風險」同「最高風險」先通知確認人；「需要長評」唔擋合併。合併掣照舊失敗即關閉（Fail-Closed）。機械人唔再自動開 PEND／ALIGN PR。對齊要求同 poller 預設關見第 2 節。日期戳窄路仍然見第 2 節。Discord 傾偈、反應、一句「OK」永遠唔算官方記憶，亦永遠唔算確認。
