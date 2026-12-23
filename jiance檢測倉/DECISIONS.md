# 決策紀錄

呢份係可搜尋嘅決策日誌。已拍板、已駁回、已被取代嘅紀錄都留喺呢度，方便第一線避免把舊建議再提一次。

規則：

- 已拍板結論要改時，喺同一編號更新正文並遞增 revision，以最新修訂為準；舊結論留喺 Git 歷史。唔可以靜默改寫而不換修訂。除非整條決定被推翻、唔再沿用嗰個編號，先至開新 DEC，並把舊紀錄改為「已取代」，互相填上 `supersedes`／`superseded_by`。
- 已駁回唔長期放喺現況板；除非駁回後仲有代碼要改返。
- 確認必須綁死該建議版本。本檔第一版記錄嘅係治理層已拍板決定，尚未有同學提交並獲確認嘅單項建議指紋。

## 已拍板

### DEC-001 官方記憶以產品倉 `jiance檢測倉/` 為唯一來源

```decision-item
id: DEC-001
status: 已拍板
title: 官方記憶以產品倉 jiance檢測倉/ 為唯一來源
date: "2026-12-12"
revision: v8
supersedes: []
superseded_by: null
summary: "官方記憶唯一 Git 來源係產品倉資料夾 jiance檢測倉/：https://github.com/ChuiKinKeungKenny-2526/FYP-A05/tree/main/jiance檢測倉。已拍板設計、已知案例、現況板、決策紀錄同精煉包以呢個資料夾嘅 Git 為準。Firestore 只可放待確認建議、決策歷史摘要同 Demo 捷徑。官方記憶 PR 係只改 jiance檢測倉/ 嘅產品倉 PR，由指定確認人合併。機械人唔再自動開 PEND／ALIGN PR。改動時同步對齊現況板。第一線仍然唔可以合併、確認、或改已拍板正文。「狀態欄」定名為現況板「代碼已入、記憶未確認」，只限 ALIGN-###。狀態欄自動寫入功能已有，而家預設關。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。官方記憶確認係指定確認人自己改檔並合併。見 DEC-022、DEC-023。產品 main、官方記憶、同 official apply 仍然分三道閘。產品功能 PR 唔好隨便改 jiance檢測倉/。格式檢查喺資料夾根跑 python3 scripts/check_memory_schema.py。產品倉 main 必需要求狀態檢查係 ci、high-risk、ai-explain，enforce_admins 係 true；require_code_owner_reviews 仍然係 false。現況見 CURRENT_STATUS.md。"
links:
  - MASTER_DESIGN.md
  - PACK.md
  - CURRENT_STATUS.md
  - README.md
```

### DEC-002 產品入 main 同更新官方記憶係兩道閘

```decision-item
id: DEC-002
status: 已拍板
title: 產品倉入 main 同更新官方記憶係兩道分開嘅閘
date: "2026-12-06"
revision: v2
supersedes: []
superseded_by: null
summary: "入產品 main、更新官方記憶、同 official apply 仍然分三道閘。官方記憶更新只經獨立 pull request，只改 jiance檢測倉/，由指定確認人合併。位置同現況見 DEC-001。"
links:
  - MASTER_DESIGN.md
```

### DEC-003 普通改動可先入產品 main；高風險分普通同最高

```decision-item
id: DEC-003
status: 已拍板
title: 普通改動經前門入產品 main；普通高風險要經確認人；最高風險檢查失敗
date: "2026-12-08"
revision: v7
supersedes: []
superseded_by: null
summary: 介面、測試、實作已拍板設計、以及標明而且唔觸及正式雲端嘅 Demo，要過前門（產品 CI、追上 main、以實際改動檔做第一輪高風險檢查、之後先 AI 解釋）先入產品 main。合併掣而家強制 ci、high-risk 同 ai-explain。若官方記憶尚未對齊，現況板必須用 ALIGN-### 留下「代碼已入、記憶未確認」，並分清只入咗 main 未上雲、同已正式上雲但仍未對齊；唔可以無聲消失。純測試，或細改動而且已經完全對齊，唔使另開 ALIGN-###。已入產品 main 嘅 Demo 暫用，記作 DEMO-###，唔好改用 ALIGN。高風險分類以 PACK.md 硬規則第 1 條為準。ai-explain 要有 AI 留言先至可以合併。模型或整體失敗會自動再試一次。需要長評同普通短評令檢查成功；需要長評嘅第一行同檢查摘要寫「需要長評（唔擋合併）」。普通高風險令檢查失敗，要經確認人。最高風險仍然令檢查失敗。同學把確認人指向該張 pull request。該張 pull request 就係紀錄。若阻擋代表官方規則要改，通知確認人更新官方記憶。封閉名單仍然空。細 diff 都可以係高風險。拆不開就只准喺分支準備。淨係改 UI、唔涉及雲端改動：合併後唔使另外 official apply。
links:
  - MASTER_DESIGN.md
  - EDGE_CASES.md
  - PACK.md
  - HARNESS.md
```

### DEC-004 雲端第一線 AI 不可確認、不可寫已拍板

```decision-item
id: DEC-004
status: 已拍板
title: 雲端第一線 AI 每次必讀當下 Git；不可確認或寫入已拍板
date: "2026-12-12"
revision: v16
supersedes: []
superseded_by: null
summary: "Project B 嘅雲端 AI 係同學第一線：答現況、解釋某次檢查點解失敗、審查對住產品 main 嘅 PR、整理建議紀錄、篩選全局影響。佢必須每次讀當下 Git 官方文件同現況板，並註明版本。Discord 舊傾偈唔可以蓋過 Git。佢唔可以確認，唔可以寫已拍板正文，亦唔可以把對話自動學進官方記憶；建議紀錄只係紀錄，唔等於改咗官方記憶。第一線服務 parking-review-bot 已經喺 fyp-a05-jiance-review（asia-east2）運行。真正產品 PR 的審查主場係 GitHub 留言（產品 PR #44，已合併並部署到 Project B）；Discord 只用嚟討論。Discord 用嚟傾偈同交換意見。官方問題請直接睇 GitHub 產品倉官方記憶（jiance檢測倉/，尤其 PACK.md），亦可以用自己嘅 AI 讀呢啲檔。而家狀態跟 CURRENT_STATUS.md。產品改動開對住產品 main 嘅 pull request。審查意見同檢查結果留喺該張 pull request 嘅 GitHub 留言同 Actions。產品倉 .github/workflows/ci-failure-note.yml（工作流程名「檢查失敗留言」；產品 PR #46）會喺名為 CI 的工作流程完結之後，由 main 跑。只會喺對住產品 main、而且必需要求檢查名剛好係 ci 失敗時，喺嗰張產品 pull request 留一則去重留言。high-risk 同 ai-explain（包括「需要長評」「普通高風險」）唔會因此留呢則留言。呢個工作流程本身唔係必需要求檢查，唔改合併掣；留言寫唔到亦唔會令 ci 失敗。呢條路徑冇用 Vertex／模型。檢查結果同某次檢查點解失敗，以 GitHub Actions 同該張 pull request 嘅 GitHub 留言為準。#檢查通知喺 CI 失敗時有短通知，並 @ 對應組員。GitHub 留言先係紀錄。夜間品質審查、第一線重調尚未建成。機械人唔再自動開 PEND／ALIGN PR。第一線仍然唔可以合併、確認、或改已拍板正文。「狀態欄」定名為現況板「代碼已入、記憶未確認」，只限 ALIGN-###。狀態欄自動寫入功能已有，而家預設關。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。官方記憶確認係指定確認人自己改檔並合併。見 DEC-022、DEC-023。位置見 DEC-001。"
links:
  - MASTER_DESIGN.md
  - HARNESS.md
  - CURRENT_STATUS.md
```

### DEC-005 確認綁死見過版本；建議兩個來源

```decision-item
id: DEC-005
status: 已拍板
title: 將來確認動作仍綁死見過版本；建議兩個來源；反應同 OK 唔算確認
date: "2026-12-12"
revision: v4
supersedes: []
superseded_by: null
summary: 建議只經兩個來源交俾指定確認人：同學直接講（唔用喺倉庫建檔提交建議），或 AI 寫「建議紀錄」檔（只係紀錄，AI 唔能改官方記憶）。確認人審閱後自己決定點改官方記憶；審閱建議本身唔更新官方記憶；確認人自己改官方記憶檔先至算更新。官方記憶確認係指定確認人自己改檔並合併。若仲有版本指紋，仍然必須綁死確認人見過嗰份正文；對人顯示短版本號，完整雜湊留喺系統內核對；正文一改，舊確認作廢。Emoji 反應、讚好、一句「OK」永遠唔算確認，亦唔算產品合併。無自動批准、無批量確認。設計顧問唔係必要閘口。
links:
  - HARNESS.md
  - MASTER_DESIGN.md
  - PACK.md
```

### DEC-006 已拍板以同一編號最新修訂為準，唔可靜默改寫

```decision-item
id: DEC-006
status: 已拍板
title: 已拍板喺同一編號更新並升修訂，以最新修訂為準；舊文留喺 Git；待確認狀態可就地更新
date: "2026-12-05"
revision: v2
supersedes: []
superseded_by: null
summary: 已拍板結論要改時，喺同一編號更新正文並遞增 revision，以最新修訂為準；舊結論留喺 Git 歷史，唔好另外再開一條新編號只為改寫法或更新結論。唔可以靜默改寫而不換修訂。除非整條決定被推翻、唔再沿用嗰個編號，先至開新 DEC，並把舊紀錄改為「已取代」，互相填上 supersedes／superseded_by。待確認同現況狀態可以就地更新；內容一改就要換新修訂。已駁回改入本決策檔，唔長期留喺現況板，除非仲有代碼要改返。
links:
  - CURRENT_STATUS.md
  - HARNESS.md
```

### DEC-007 官方問題讀官方記憶；Discord 用嚟傾偈；討論去 #計劃討論

```decision-item
id: DEC-007
status: 已拍板
title: "官方問題讀 jiance檢測倉；Discord 用嚟傾偈同交換意見；討論去 #計劃討論"
date: "2026-12-12"
revision: v7
supersedes: []
superseded_by: null
summary: "Discord 用嚟傾偈同交換意見。官方問題請直接睇 GitHub 產品倉官方記憶（jiance檢測倉/，尤其 PACK.md），亦可以用自己嘅 AI 讀呢啲檔。而家狀態跟 CURRENT_STATUS.md。產品改動開對住產品 main 嘅 pull request。審查意見同檢查結果留喺該張 pull request 嘅 GitHub 留言同 Actions。檢查全部通過、但因為分支未跟上 main 而合併被擋，要喺同一張 pull request 更新分支。官方記憶確認係指定確認人自己改檔。官方記憶 pull request 只改 jiance檢測倉/，由指定確認人自己開、自己合併。討論去 #計劃討論。機械人係「泊車副駕 測試」。#檢查通知同只限指定確認人嘅 #待確認通知係現行通知頻道。見 DEC-023。"
links:
  - DISCORD_USAGE.md
  - MASTER_DESIGN.md
```

### DEC-008 程式守閘，AI 負責判斷

```decision-item
id: DEC-008
status: 已拍板
title: 程式做閘口同手續；AI 負責判斷；成果優先
date: "2026-12-12"
revision: v2
supersedes: []
superseded_by: null
summary: 格式檢查、版本指紋、短通知、路徑高風險篩查用程式做，結果要一致。官方記憶確認係指定確認人自己改檔，開一張只改 jiance檢測倉/ 嘅產品倉 pull request，睇過之後先合併。可行性、影響面、是否同一已知案例、暫行指引同用人話解釋失敗，留俾 AI。路徑篩查可以強制標高風險；篩查漏咗，AI 仍可升級。唔為減少模型呼叫而用脆弱死規則取代判斷。審查要掃 diff 以外嘅影響面；高風險用較深層模型。
links:
  - HARNESS.md
  - scripts/check_memory_schema.py
```

### DEC-009 本系統唔寫入產品 App 雲端，亦唔自動 apply

```decision-item
id: DEC-009
status: 已拍板
title: 官方記憶資料夾同 Project B 都唔寫入產品雲端；唔自動 terraform apply
date: "2026-11-28"
revision: v4
supersedes: []
superseded_by: null
summary: 產品 App 雲端專案 total-velocity-507606-q2（asia-east2）只可以由產品倉官方 apply 路徑更新。該路徑已經喺產品 main：.github/workflows/apply.yml 只可以由 main 以 workflow_dispatch 觸發，要輸入 APPLY，並經 GitHub Environment gcp-apply 批准；push 或 pull request 唔會自動 apply。官方記憶資料夾唔加入產品 apply.yml，亦唔對產品雲端 apply，亦唔改產品倉分支保護。獨立審查專案 fyp-a05-jiance-review（Project B，asia-east2）冇寫入產品專案嘅權限。把程式推上 GitHub 本身唔會自動改產品雲端。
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

### DEC-020 官方記憶只由指定確認人自己改同開 PR；日期戳窄路仍在；機械人唔再自動開 PEND／ALIGN PR

```decision-item
id: DEC-020
status: 已拍板
title: 官方記憶檔只由指定確認人編輯；日期戳窄路仍在；機械人唔再自動開 PEND／ALIGN PR；合 PR 仍只由指定確認人使用
date: "2026-12-12"
revision: v9
supersedes: []
superseded_by: null
summary: "官方記憶檔只可以由指定確認人編輯。同學同同學編程 AI 想改，只可以通知確認人，唔可以自己開只改 `jiance檢測倉/` 嘅官方記憶 pull request；他人開咗亦唔應合併。例外：第一線可以開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request。機械人唔再自動開 PEND／ALIGN PR。唔可以改已拍板正文，唔可以自行合併或確認。狀態欄自動寫入功能已有，而家預設關。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。官方記憶確認係指定確認人自己改檔並合併。見 DEC-022、DEC-023。「合 PR #N」仍然只可以由指定確認人使用，包括只改日期戳嘅產品倉 pull request。確認人自己改檔、開自己嘅 PR，格式檢查通過並睇過之後先合併。產品 PR 永唔用「合」。Discord 或討論入面嘅確認、合 PR、反應或 OK，唔算官方記憶確認。位置見 DEC-001。"
links:
  - HARNESS.md
  - MASTER_DESIGN.md
  - REPLY_REFS.md
  - PACK.md
```

### DEC-021 產品 PR 前門同 GitHub 留言標準

```decision-item
id: DEC-021
status: 已拍板
title: 產品 PR 經前門合併；審查留喺該張 pull request；Discord 用嚟傾偈
date: "2026-12-08"
revision: v7
supersedes: []
superseded_by: null
summary: "產品 PR 合併前門為：CI 通過、追上 main、以實際改動檔做第一輪高風險檢查、之後 AI 解釋。高風險檢查係第一道普通合併阻擋；AI 負責解釋同升級。真正產品 PR（唔係齋討論）統一用 GitHub 留言；Discord 只用嚟討論；Discord 確認或反應唔係產品合併。產品 main 合併掣而家強制 ci、high-risk 同 ai-explain。審查主場已經上線：真正產品 PR 的審查寫喺該張 pull request 的 GitHub 留言。Discord 用嚟傾偈同交換意見。官方問題請直接睇 GitHub 產品倉官方記憶（jiance檢測倉/，尤其 PACK.md），亦可以用自己嘅 AI 讀呢啲檔。而家狀態跟 CURRENT_STATUS.md。產品改動開對住產品 main 嘅 pull request。審查意見同檢查結果留喺該張 pull request 嘅 GitHub 留言同 Actions。ai-explain 要有 AI 留言先至可以合併。模型或整體失敗會自動再試一次。需要長評同普通短評令檢查成功；需要長評嘅第一行同檢查摘要寫「需要長評（唔擋合併）」。普通高風險令檢查失敗，要經確認人。最高風險仍然令檢查失敗。同學把確認人指向該張 pull request。該張 pull request 就係紀錄。若阻擋代表官方規則要改，通知確認人更新官方記憶。合併產品 main 唔等於更新官方記憶，亦唔等於已經上雲。"
links:
  - HARNESS.md
  - MASTER_DESIGN.md
  - DISCORD_USAGE.md
  - PACK.md
```

### DEC-022 現況板記錄最新未對齊狀態；機械人唔再自動開 PEND／ALIGN PR；狀態欄定名為代碼已入、記憶未確認；狀態欄自動寫入功能已有，而家預設關；精煉包日期戳寫入已上線

```decision-item
id: DEC-022
status: 已拍板
title: 現況板記錄已入 main 或已上雲但記憶未對齊；機械人唔再自動開 PEND／ALIGN PR；狀態欄定名為代碼已入、記憶未確認；狀態欄自動寫入功能已有，而家預設關；精煉包日期戳寫入已上線
date: "2026-12-12"
revision: v12
supersedes: []
superseded_by: null
summary: "要理解最新狀態就去現況板。ALIGN-### 必須留下「代碼已入、記憶未確認」，並分清只入咗 main 未上雲、同已正式上雲但仍未對齊；唔可以無聲消失，亦唔另開第三個地方。同學同同學編程 AI 唔可以改現況板或官方記憶。機械人唔再自動開 PEND／ALIGN PR。改動時同步對齊現況板。第一線仍然唔可以合併，唔可以改已拍板正文。「狀態欄」已定名為現況板「代碼已入、記憶未確認」，只限 ALIGN-###。狀態欄自動寫入功能已有，而家預設關（Project B 服務 `STATUS_ALIGN_POLLER_ENABLED` 未設即關；要開先設 `1`／`true`／`on`／`yes`）。開着時第一線可以開或更新一張只改 `jiance檢測倉/CURRENT_STATUS.md`「代碼已入、記憶未確認」節（ALIGN-###）嘅產品倉 pull request。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。第一線仍然唔可以合併，唔可以改已拍板正文。指定確認人合併之後先至算寫入現況板。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。官方記憶確認係指定確認人自己改檔並合併。觸發範圍：指定確認人合併一張只改 `jiance檢測倉/`、而且確實改到已拍板正文（`MASTER_DESIGN.md`、`EDGE_CASES.md`、`DECISIONS.md`、`HARNESS.md`、`DISCORD_USAGE.md`、`REPLY_REFS.md`、官方記憶 `README.md`、`CODEOWNERS`、`scripts/check_memory_schema.py`），或 `PACK.md` 硬規則、`required_files`、日期戳以外正文。只改 `CURRENT_STATUS.md` 嘅 ALIGN／PEND，或只改現況板，就跳過。確認人已在同一張官方記憶 PR 改咗戳就跳過。權杖缺失就略過。寫入前跑 `python3 scripts/check_memory_schema.py`。模型同 Discord 訊息唔可以呼叫呢條路。機械人唔再自動開 PEND／ALIGN PR。權杖缺失就安全略過：唔開 PR、唔寫入、唔算確認。「合 PR #N」仍然只可以由指定確認人使用。同學同同學編程 AI 仍然唔可以自己開只改 `jiance檢測倉/` 嘅官方記憶 pull request；他人開咗亦唔應合併。確認人之後會睇情況寫入已拍板並剷除重複或過時項。官方 apply 只喺會改雲端嘅合併之後；IDE 用 dispatch-official-apply.sh 並喺 Confirmation 打準 APPLY，未打準就唔會 dispatch；GUI 仍然要喺 confirm 欄打準 APPLY。打準 APPLY 之後，若已登入嘅 gh 帳號係已列名嘅 gcp-apply User reviewer，腳本可以只自動批准呢一次剛 dispatch 的 run。若自動批准失敗或呢個登入唔在名單，仍然要人手喺該 run 批准 gcp-apply。合併產品 main 仍然唔會自動 apply。Dispatch 本身唔係 terraform apply。本地 terraform apply 唔係官方。位置見 DEC-001。"
links:
  - CURRENT_STATUS.md
  - PACK.md
  - HARNESS.md
  - MASTER_DESIGN.md
  - DEC-002
```

### DEC-023 新版 Discord 同通知架構已經係現行用法

```decision-item
id: DEC-023
status: 已拍板
title: 新版 Discord 同通知架構已經係現行用法
date: "2026-12-12"
revision: v3
supersedes: []
superseded_by: null
summary: "伺服器「泊車副駕 官方」而家用三個普通文字頻道，機械人名字係「泊車副駕 測試」。討論去 #計劃討論。冇 @ 機械人、亦冇回覆機械人嘅訊息，機械人唔會答。要佢答，就 @ 佢，或者回覆佢之前嘅訊息。@ 機械人同名嘅角色亦會當係叫佢。機械人只會帶埋你回覆緊嗰一條前文，唔會記住成個頻道。想每個人分開傾，就喺 #計劃討論 開自己嘅討論串。公開討論串其他人仍然睇得到。只讀工具按需讀檔。摘錄只做材料，模型仍然會跑。429 三級備援係而家專案 global、另一個專案 global、eu，同一請求嚴禁用 us。#檢查通知喺 CI 失敗時有短通知，並 @ 對應組員，用彈性對照表覆蓋全體組員；呢個短通知唔取代 ci-failure-note.yml 嘅去重留言，GitHub 留言先係紀錄。#待確認通知只限指定確認人。只限真正擋合併嘅「普通高風險」同「最高風險」先加 needs-confirmer Label 並推 #待確認通知。「需要長評」唔擋合併，唔加該 Label。AI 三行摘要係 AI 意見，唔係確認。模型全掛時仍推 PR 連結，唔作摘要。合併掣照舊失敗即關閉。機械人唔再自動開 PEND／ALIGN PR。ALIGN 自動寫入 poller 維持預設關。現況板「代碼已入、記憶未確認」嘅對齊要求保留：改動時同步對齊。Discord 傾偈、反應、一句 OK 永遠唔算官方記憶，亦永遠唔算確認。全文見 HARNESS.md 第 11 節同 DISCORD_USAGE.md。"
links:
  - HARNESS.md
  - DISCORD_USAGE.md
  - DEC-007
  - DEC-022
```

### DEC-024 單一「結束」掣＋抵達雙條件自動資格判定

```decision-item
id: DEC-024
status: 已拍板
title: "單一「結束」掣＋抵達雙條件自動資格判定"
date: "2026-12-16"
revision: v2
supersedes: []
superseded_by: null
summary: "App 維持單一「結束」掣。當用戶手動按結束時，若已鎖定停車場（committedCarparkId != null）且「最後有效定位 ≤ 150m（APPROACH_RADIUS_M）或行程曾進入 approachMuted」，寫入 TodayTripRecord 為 candidate，仍須用戶於「今日行程」手動確認已泊車先可提交報料（維持「手動結束 ≠ 已泊車」防刷底線）；未達雙條件則照舊記為 USER_ABORT。（代碼已合入 main，見 PR #157。）"
links:
  - CURRENT_STATUS.md
  - PACK.md
```

### DEC-025 2×2 獨立 Demo 架構與雲端隔離集合

```decision-item
id: DEC-025
status: 已拍板
title: "2×2 獨立 Demo 架構與雲端隔離集合"
date: "2026-12-16"
revision: v2
supersedes: []
superseded_by: null
summary: "現有「行程／定位 Demo」與新增「Tag Demo」設為兩個獨立開關，支援 4 種組合（全真實、只開行程 Demo、只開 Tag Demo、雙開）。後端於 Firestore 新增獨立 demo_scenarios（讀，現階段暫代真實雲端痛點 tag；離線時 App 才退回內建保底）與 demo_reports（寫，零 Terraform 改動），強制帶 is_demo: true；任一 Demo 開關啟用時，所有試玩回報一律導向 demo_reports，零污染正式 reports 與 BigQuery。（代碼已合入 main，見 PR #158–#159；DEC-025 後端端點已透過 Deploy Backend 部署上雲。）"
links:
  - CURRENT_STATUS.md
  - PACK.md
  - DEMO-001
```

### DEC-026 推薦算分邏輯遷移至手機端，保留 `泊得住 2.0` 版面

```decision-item
id: DEC-026
status: 已拍板
title: "推薦算分邏輯遷移至手機端，保留泊得住 2.0 版面"
date: "2026-12-16"
revision: v2
supersedes: []
superseded_by: null
summary: "將 1.5 km 粗篩、跨海排除、未知空位 7.5 分鐘處理、個人偏好計分、3 主推＋2 備用、繞路扣分（>3 分鐘每分鐘 -5）與資源稀缺擴大範圍邏輯遷移至手機端（拆分為純邏輯＋單元測試 PR 及接線 PR）。現階段保留隊友 lib/v2/（PR #155 泊得住 2.0）版面佈局，暫維持深色主題，日夜模式切換延後處理以避免 UI 衝突。（代碼已合入 main，見 PR #160–#161。）"
links:
  - CURRENT_STATUS.md
  - PACK.md
```

### DEC-027 純本機會員配對與無空位優惠商場三級彈性提權

```decision-item
id: DEC-027
status: 已拍板
title: "純本機會員配對與無空位優惠商場三級彈性提權"
date: "2026-12-16"
revision: v1
supersedes: []
superseded_by: null
summary: "駕駛者可自願喺手機 App 本地記錄所屬商場會員身份，會員資料僅留存於手機本機、絕不上載雲端，於手機端與雲端 carpark_perks_master 優惠資料配對。優惠爬蟲優先覆蓋 6 個網頁規則較清晰嘅商場：經 2026-12-16 實時核對運輸署公開資料，圓方（tdc8p10）與利園區（tdc1p1/tdc1p2/tdc1p4/tdc1p5）已有政府即時空位；德福廣場、時代廣場、MegaBox、國際金融中心（連同其餘 3 個較難爬商場：海港城、朗豪坊、K11 MUSEA）均確認無政府公開空位，其中前 4 個將以靜態私人場方式收錄（並補齊漏收錄嘅德福廣場、MegaBox 至 POI 字典）。排位方面，將「本身無開放空位但有已核實優惠嘅商場場」與「政府數據過期 >7.5 分鐘場」區分，採三級彈性提權：(1) 目的地即該商場（或 ≤150–250m）且配對到本地會員免費泊車優惠 → 豁免無空位降級，直接參與主卡（第 1–3 張）競爭並標示「無即時空位 · 配合會員優惠」；(2) 有清晰優惠但未中目的地／會員條件 → 排於有位場之後，但優先於所有 effectiveVacancies <= 0 爆滿／負數場；(3) 無優惠或政府數據過期 >7.5 分鐘 → 維持 backupUnknown 排最後。（已拍板，代碼待後續 PR 實作，尚未入 main。）"
links:
  - CURRENT_STATUS.md
  - PACK.md
```

### DEC-028 雲端成本與 GCS 儲存瘦身（方案 1 全合併＋停用 raw 歸檔＋7 日 Lifecycle＋gzip 壓縮）

```decision-item
id: DEC-028
status: 已拍板
title: "雲端成本與 GCS 儲存瘦身（方案 1 全合併、停用 --archive-raw、7 日 Lifecycle、.ndjson.gz 壓縮）"
date: "2026-12-24"
revision: v1
supersedes: []
superseded_by: null
summary: "採納「方案 1 全合併」：單一 parking-data-ingest 容器順序執行即時快照 → 獨立 try/except 歷史快照（--with-history）→ 獨立 try/except 外部環境快照（--with-context），停用獨立 history-occupancy-capture 及 context-worker-poll Job 與其排程，保留 app.history 與 app.context_worker 獨立 CLI 入口以便日後隨時拆回獨立 Job。取樣視窗簡化為 07:00–24:00 每 15 分鐘（*/15 7-23 * * *）、00:00–07:00 每 60 分鐘（0 0-6 * * *），每日 75 slots；連同 hkparking-secret-backup（0 2 * * *）全專案收斂至 3 個 Cloud Scheduler（全入 GCP 免費額度，Asia/Hong_Kong）。backend-ai-service 調優為 1 vCPU / 1Gi / cpu_idle = true。關閉 --archive-raw（因 87% 為 static/ 已有之重複靜態檔），以 GCS 7 日自動刪除 Lifecycle 清理舊 raw/ 與 regions/HK_TD/snapshots/、regions/HK_TD_METERS/snapshots/（history/ 維持 30d Nearline → 90d Coldline → 365d Archive → 730d 刪除），並以 .ndjson.gz 壓縮 history/grid_occupancy/（實測體積縮減 ~96%，單次兩區合計僅 46 KiB；history_bq.py 保持向下兼容舊 .ndjson）。（代碼與 Terraform 已合入 main 並透過官方 apply 上雲，見 PR #165–#166。）"
links:
  - CURRENT_STATUS.md
  - PACK.md
  - MASTER_DESIGN.md
  - EDGE_CASES.md
```

## 已駁回

### DEC-012 用五個分開文字頻道代替論壇標籤

```decision-item
id: DEC-012
status: 已駁回
title: 用五個分開文字頻道代替論壇標籤
date: "2026-11-28"
revision: v3
supersedes: []
superseded_by: null
summary: 五個分開頻道容易貼錯，部份會長時間空白。當時改用一個論壇頻道，開帖時必選一個用法標籤；同一單改動跟同一帖，必要時改標籤。呢條維持已駁回。而家討論頻道見 DEC-023。
links:
  - DISCORD_USAGE.md
  - DEC-007
```

### DEC-013 讓審查 AI 把對話自動學進官方記憶

```decision-item
id: DEC-013
status: 已駁回
title: 讓審查 AI 把對話自動學進官方記憶
date: "2026-12-06"
revision: v3
supersedes: []
superseded_by: null
summary: "有啲現成工具會把對話吸收成記憶。呢套設計更嚴：官方記憶只可以由允許名單上嘅確認動作，對住指定版本寫入 Git。位置見 DEC-001。"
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
revision: v3
supersedes: []
superseded_by: null
summary: 以資料庫代替 Git 作為已拍板真相，已被駁回。見 DEC-001。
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

### DEC-019 在官方記憶資料夾加入產品 apply.yml 或自動部署去正式雲端

```decision-item
id: DEC-019
status: 已駁回
title: 在官方記憶資料夾加入產品 apply.yml 或自動部署去正式雲端
date: "2026-11-28"
revision: v4
supersedes: []
superseded_by: null
summary: 即使為加快示範或審查，亦不喺官方記憶資料夾加入針對產品雲端嘅 apply workflow，更唔自動 terraform apply。正式 apply 只屬於產品倉已經喺產品 main 嘅官方路徑（GitHub Environment gcp-apply）。
links:
  - DEC-009
```

## 已取代

目前空白。只有整條已拍板決定被推翻、唔再沿用嗰個編號時，先移入呢一欄。只係更新結論或改寫法，唔開新編號，亦唔移入呢一欄。
