# 決策紀錄

呢份係可搜尋嘅決策日誌。已拍板、已駁回、已被取代嘅紀錄都留喺呢度，方便第一線避免把舊建議再提一次。

規則：

- 已拍板正文唔可以靜默改寫。要改結論，就新增一條紀錄，並把舊紀錄改為「已取代」，互相填上 `supersedes`／`superseded_by`。
- 已駁回唔長期放喺現況板；除非駁回後仲有代碼要改返。
- 確認必須綁死該建議版本。本檔第一版記錄嘅係治理層已拍板決定，尚未有同學提交並獲確認嘅單項建議指紋。

## 已拍板

### DEC-001 官方記憶只住喺本檢測倉

```decision-item
id: DEC-001
status: 已拍板
title: 官方記憶只住喺本檢測倉；Firestore 唔做第二真相
date: "2026-11-28"
revision: v1
supersedes: []
superseded_by: null
summary: 已拍板設計、已知案例、現況板同決策紀錄以本 Git 倉庫為唯一官方記憶。日後 Firestore 若存在，只可放待確認建議、決策歷史摘要同 Demo 捷徑，唔可以成為第二份官方真相，亦唔可以蓋過 Git。
links:
  - MASTER_DESIGN.md
  - PACK.md
```

### DEC-002 產品入 main 同更新官方記憶係兩道閘

```decision-item
id: DEC-002
status: 已拍板
title: 產品倉入 main 同更新官方記憶係兩道分開嘅閘
date: "2026-11-28"
revision: v1
supersedes: []
superseded_by: null
summary: 產品倉同檢測倉分開。代碼合併進產品 main，唔等於官方記憶已更新；官方記憶更新亦唔自動部署產品雲端。
links:
  - MASTER_DESIGN.md
```

### DEC-003 普通改動可先入產品 main；高風險必須先確認

```decision-item
id: DEC-003
status: 已拍板
title: 普通改動可先入產品 main 但要公開對齊；高風險必須確認後先入
date: "2026-11-28"
revision: v3
supersedes: []
superseded_by: null
summary: 介面、測試、實作已拍板設計、以及標明而且唔觸及正式雲端嘅 Demo，可在產品 CI 通過後入產品 main。若官方記憶尚未對齊，現況板必須用 ALIGN-### 留下「代碼已入、記憶未確認」，唔可以無聲消失；純測試，或細改動而且已經完全對齊，唔使另開 ALIGN-###。已入產品 main 嘅 Demo 暫用，記作 DEMO-###，唔好改用 ALIGN。高風險分類以 PACK.md 硬規則第 1 條為準，必須確認後先入產品 main。細 diff 都可以係高風險。拆不開就只准喺分支準備。
links:
  - MASTER_DESIGN.md
  - EDGE_CASES.md
  - PACK.md
```

### DEC-004 雲端第一線 AI 不可確認、不可寫已拍板

```decision-item
id: DEC-004
status: 已拍板
title: 雲端第一線 AI 每次必讀當下 Git；不可確認或寫入已拍板
date: "2026-11-28"
revision: v3
supersedes: []
superseded_by: null
summary: Project B 嘅雲端 AI 係同學第一線：答現況、解釋檢查失敗、審查對住產品 main 嘅 PR、整理建議、篩選全局影響。佢必須每次讀當下 Git 官方文件同現況板，並註明版本。Discord 舊傾偈唔可以蓋過 Git。佢唔可以確認，唔可以寫已拍板正文，亦唔可以把對話自動學進官方記憶。第一線服務 parking-review-bot 已經喺 fyp-a05-jiance-review（asia-east2）運行。對住產品 main、可以審查嘅人類 fork 或 pull request，若未有論壇帖，會自動開「請審查、準備入 main」（草稿要等；Dependabot 同其他機械人唔開）。CI 自動解釋、自動 @、夜間品質審查、第一線重調都未上線。
links:
  - MASTER_DESIGN.md
  - HARNESS.md
```

### DEC-005 確認綁死建議版本指紋

```decision-item
id: DEC-005
status: 已拍板
title: 確認綁死指定確認人見過嘅建議版本；反應同 OK 唔算確認
date: "2026-11-28"
revision: v1
supersedes: []
superseded_by: null
summary: 確認必須綁死該份建議正文嘅指紋。對人顯示短版本號（例如 v3），完整雜湊留喺系統內核對。正文一改，舊確認作廢。兩個確認入口共用同一份允許名單同審計。Emoji 反應、讚好、一句「OK」永遠唔算確認。無自動批准、無批量確認。設計顧問唔係必要閘口；顧問不在，指定確認人可以單獨對住同一版本確認。
links:
  - HARNESS.md
  - MASTER_DESIGN.md
  - PACK.md
```

### DEC-006 已拍板以新紀錄取代，唔可靜默改寫

```decision-item
id: DEC-006
status: 已拍板
title: 已拍板以新紀錄取代舊紀錄；待確認狀態可就地更新
date: "2026-11-28"
revision: v1
supersedes: []
superseded_by: null
summary: 已拍板用新紀錄取代舊紀錄，並保留可搜尋歷史，先至追到當時憑邊個決定。待確認同現況狀態可以就地更新；內容一改就要換新修訂。已駁回改入本決策檔，唔長期留喺現況板，除非仲有代碼要改返。
links:
  - CURRENT_STATUS.md
  - HARNESS.md
```

### DEC-007 同學五種用法，同一事務留喺同一討論

```decision-item
id: DEC-007
status: 已拍板
title: 同學只有五種用法；同一單改動跟同一討論，必要時改標籤
date: "2026-11-28"
revision: v3
supersedes: []
superseded_by: null
summary: 用法為：查詢／齋討論；可行性初探（未推代碼，唔入待確認）；提交改動建議；請審查、準備入 main；解釋檢查失敗。收集／確認唔屬同學用法。同一單改動由傾到貼 PR 都留喺同一討論，必要時改標籤。另開討論只適用於另一件事。Discord 伺服器「泊車副駕 官方」、論壇同五個用法標籤已經有，第一線可以回覆呢五種用法。#檢查通知同只有確認人可睇嘅 #待確認通知已經存在並在用。同學尚未獲通知開始使用。
links:
  - DISCORD_USAGE.md
  - MASTER_DESIGN.md
```

### DEC-008 程式守閘，AI 負責判斷

```decision-item
id: DEC-008
status: 已拍板
title: 程式做閘口同手續；AI 負責判斷；成果優先
date: "2026-11-28"
revision: v1
supersedes: []
superseded_by: null
summary: 格式檢查、版本指紋、允許名單確認、回流更新、短通知、路徑高風險篩查用程式做，結果要一致。可行性、影響面、是否同一已知案例、暫行指引同用人話解釋失敗，留俾 AI。路徑篩查可以強制標高風險；篩查漏咗，AI 仍可升級。唔為減少模型呼叫而用脆弱死規則取代判斷。審查要掃 diff 以外嘅影響面；高風險用較深層模型。
links:
  - HARNESS.md
  - scripts/check_memory_schema.py
```

### DEC-009 本系統唔寫入產品 App 雲端，亦唔自動 apply

```decision-item
id: DEC-009
status: 已拍板
title: 檢測倉同 Project B 都唔寫入產品雲端；唔自動 terraform apply
date: "2026-11-28"
revision: v3
supersedes: []
superseded_by: null
summary: 產品 App 雲端專案 total-velocity-507606-q2（asia-east2）只可以由產品倉官方 apply 路徑更新。該路徑已經喺產品 main：.github/workflows/apply.yml 只可以由 main 以 workflow_dispatch 觸發，要輸入 APPLY，並經 GitHub Environment gcp-apply 批准；push 或 pull request 唔會自動 apply。本檢測倉唔加入產品 apply.yml，亦唔對產品雲端 apply，亦唔改產品倉分支保護。獨立審查專案 fyp-a05-jiance-review（Project B，asia-east2）冇寫入產品專案嘅權限。把程式推上 GitHub 本身唔會自動改產品雲端。
links:
  - MASTER_DESIGN.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/UNIFIED_BASELINE.md
  - https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md
```

### DEC-010 精煉包用短地圖，已駁回必須可搜尋

```decision-item
id: DEC-010
status: 已拍板
title: 精煉包係短地圖加硬規則；已駁回留喺決策紀錄俾人搜尋
date: "2026-11-28"
revision: v1
supersedes: []
superseded_by: null
summary: 精煉包只寫現行版本、文件地圖，同必須遵守嘅硬規則（高風險清單、未確認或 Discord 傾偈唔係官方記憶、反應或 OK 唔算確認、只有允許名單先寫得入已拍板、Proposed 唔等於已拍板、版本過期要先更新）。已駁回建議留喺本檔，避免同一類「表面得、其實唔同單」再出現。
links:
  - PACK.md
```

### DEC-011 等待期間必須給暫行指引，但唔當確認

```decision-item
id: DEC-011
status: 已拍板
title: 待確認期間要給清楚嘅暫行指引，並附可複製限制清單
date: "2026-11-28"
revision: v1
supersedes: []
superseded_by: null
summary: 確認人未處理前，第一線唔可以當確認，但必須說明邊啲可以先做、有咩限制、而家可以達到咩效果，並標記尚未確認、官方記憶未改。清單要可直接丟俾同學編程 AI。分唔清或拆不開普通同高風險時，默認只准喺分支做，唔好話先入產品 main。駁回後要講已開始或已合併嘅普通部份係保留定改返。
links:
  - HARNESS.md
  - MASTER_DESIGN.md
```

## 已駁回

### DEC-012 用五個分開文字頻道代替論壇標籤

```decision-item
id: DEC-012
status: 已駁回
title: 用五個分開文字頻道代替論壇標籤
date: "2026-11-28"
revision: v2
supersedes: []
superseded_by: null
summary: 五個分開頻道容易貼錯，部份會長時間空白。改用一個論壇頻道，開帖時必選一個用法標籤；同一單改動跟同一帖，必要時改標籤。
links:
  - DISCORD_USAGE.md
  - DEC-007
```

### DEC-013 讓審查 AI 把對話自動學進官方記憶

```decision-item
id: DEC-013
status: 已駁回
title: 讓審查 AI 把對話自動學進官方記憶
date: "2026-11-28"
revision: v2
supersedes: []
superseded_by: null
summary: 有啲現成工具會把對話吸收成記憶。呢套設計更嚴：官方記憶只可以由允許名單上嘅確認動作，對住指定版本寫入本 Git 倉庫。
links:
  - DEC-001
  - DEC-004
  - DEC-005
```

### DEC-014 把官方記憶放進 Firestore 當第二真相

```decision-item
id: DEC-014
status: 已駁回
title: 把官方記憶放進 Firestore 當第二真相
date: "2026-11-28"
revision: v2
supersedes: []
superseded_by: null
summary: Firestore 日後最多只放待確認、歷史摘要同 Demo 捷徑。以資料庫代替本倉 Git 作為已拍板真相，已被駁回。
links:
  - DEC-001
```

### DEC-015 用讚好或一句 OK 當作確認

```decision-item
id: DEC-015
status: 已駁回
title: 用讚好或一句 OK 當作確認
date: "2026-11-28"
revision: v2
supersedes: []
superseded_by: null
summary: 口頭或表情同意容易喺多人討論入面被誤讀，亦無法綁死建議版本。只有允許名單上嘅確認動作先寫得入已拍板。
links:
  - DEC-005
  - PACK.md
```

### DEC-016 用現成 PR 機器人取代確認權同官方記憶

```decision-item
id: DEC-016
status: 已駁回
title: 用現成 PR 機器人取代確認權同官方記憶
date: "2026-11-28"
revision: v2
supersedes: []
superseded_by: null
summary: 市面 PR 機器人強喺掃代碼影響面，弱喺守住官方記憶同確認權。之後可以當輔助審查，但確認同記憶層留喺本套機制。
links:
  - MASTER_DESIGN.md
  - DEC-005
```

### DEC-017 只用路徑規則取代 AI 判斷以節省模型呼叫

```decision-item
id: DEC-017
status: 已駁回
title: 只用路徑規則取代 AI 判斷以節省模型呼叫
date: "2026-11-28"
revision: v2
supersedes: []
superseded_by: null
summary: 路徑篩查可以強制標高風險，但唔可以因為篩查冇打中，就自動當成普通改動。成果同漏網風險優先於減少模型呼叫。
links:
  - DEC-008
  - HARNESS.md
```

### DEC-018 顧問不在就無法確認，或改為自動批准

```decision-item
id: DEC-018
status: 已駁回
title: 顧問不在就無法確認，或改為自動批准
date: "2026-11-28"
revision: v2
supersedes: []
superseded_by: null
summary: 設計顧問只係顧問。顧問不在，指定確認人可以單獨對住同一建議版本確認。但唔可以改成自動批准，亦唔可以一次過確認多項。
links:
  - DEC-005
```

### DEC-019 在檢測倉加入產品 apply.yml 或自動部署去正式雲端

```decision-item
id: DEC-019
status: 已駁回
title: 在檢測倉加入產品 apply.yml 或自動部署去正式雲端
date: "2026-11-28"
revision: v3
supersedes: []
superseded_by: null
summary: 即使為加快示範或審查，亦不喺本倉加入針對產品雲端嘅 apply workflow，更唔自動 terraform apply。正式 apply 只屬於產品倉已經喺產品 main 嘅官方路徑（GitHub Environment gcp-apply）；本倉仍然唔加入該 workflow。
links:
  - DEC-009
```

## 已取代

目前空白。尚未有被新紀錄取代嘅已拍板決定。
