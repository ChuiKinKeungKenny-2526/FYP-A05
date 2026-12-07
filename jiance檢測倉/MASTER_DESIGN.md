# 總設計（官方記憶）

呢份係檢測系統同產品治理層嘅已拍板設計。產品實作細節以產品倉官方文件為準，呢個資料夾只保留審查同記憶層需要用到嘅指針，唔另寫第二份產品基線。

產品倉：https://github.com/ChuiKinKeungKenny-2526/FYP-A05

閱讀時請分清兩種標記：

- **已拍板**：係官方記憶，可以作為判斷依據。
- **已設計但未實作**：方向已定，但列出嘅該部份尚未建成；唔好當成已經上線。

## 1. 一個產品倉；官方記憶住喺 `jiance檢測倉/`

官方記憶唯一 Git 來源係產品倉資料夾 `jiance檢測倉/`。見 [`DECISIONS.md`](DECISIONS.md) DEC-001。呢個資料夾放官方記憶，唔寫入產品雲端，唔加入產品用嘅 `apply.yml`。產品程式留喺資料夾以外。

把程式推上產品倉 **唔會**自動改產品雲端。產品倉第一版 CI／CD 設計見 [`docs/CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md)；統一起點見 [`docs/UNIFIED_BASELINE.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/UNIFIED_BASELINE.md)；官方現況見 [`docs/OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md)。對齊產品官方 `main` 至 2026-12-06 15:05:10（香港時間）`043a242cae7d5b9042d32e09e16949959e2e71d8`（產品 PR #48 合併）。即時修訂名、digest、流量百分比唔寫喺呢個資料夾。2026-11-29 21:41:20（香港時間）`ea9a7d6ae61a7e86b09740e6e62b739f5279ba92`（文件 PR #22）只係當時嘅尖端，唔好再寫成現行對齊，亦唔好再寫「該次合併之後冇官方 apply」。

## 2. 官方記憶放喺邊

**已拍板：**

- 已拍板設計、已知案例、決策紀錄、現況板，同精煉包以 Git 為準。位置見 DEC-001。
- 雲端第一線每次回答都要先讀**當下** Git 官方文件同現況板，並註明所用精煉包／檔案版本。Discord 舊傾偈唔可以蓋過官方記憶。
- 審查 AI 唔可以把對話自動「學」進官方記憶。

精煉包（[`PACK.md`](PACK.md)）係短地圖加硬規則：指去呢幾份正文，並寫明現行版本同必須遵守嘅禁區。詳細設計用到先至打開，唔好把全文一次倒入同學嘅編程 AI。

## 3. 角色

| 角色 | 責任 | 限制 |
|---|---|---|
| 同學同佢哋嘅編程 AI | 查詢、可行性、向指定確認人講建議、喺分支改產品碼、開**產品** PR | 唔能寫入已拍板；唔可以自己開只改 `jiance檢測倉/` 嘅官方記憶 PR；未確認唔當官方 |
| 雲端第一線 AI（Project B） | 審查對住產品 `main` 嘅 PR（合併閘同長評警報）、整理「建議紀錄」、篩選係咪影響全局；官方問題以 GitHub 官方記憶為準 | **已經運行**：Cloud Run 服務 `parking-review-bot`，專案 `fyp-a05-jiance-review`（地區 `asia-east2`）。讀產品倉 `jiance檢測倉/` 同產品倉官方文件。唔可以確認，唔可以寫已拍板正文，亦唔寫入產品 App 雲端。建議紀錄只係紀錄。真正產品 PR 的審查主場係 GitHub 留言；Discord 只用嚟討論。論壇「官方討論」而家有兩個正式用法標籤：可行性初探、提交改動建議。開帖要揀其中一個。「查詢／齋討論」呢個用法已經退役；官方問題請直接睇 GitHub 產品倉官方記憶（jiance檢測倉/，尤其 PACK.md）。產品倉 `.github/workflows/ci-failure-note.yml`（工作流程名「檢查失敗留言」）會喺名為 `CI` 的工作流程完結之後，由 `main` 跑；只會喺對住產品 `main`、而且必需要求檢查名剛好係 `ci` 失敗時，喺嗰張產品 pull request 留一則去重留言。`high-risk` 同 `ai-explain`（包括「需要長評」「普通高風險」）唔會因此留呢則留言。呢個工作流程本身唔係必需要求檢查，唔改合併掣；留言寫唔到亦唔會令 `ci` 失敗。呢條路徑冇用 Vertex／模型。檢查結果同某次檢查點解失敗，以 GitHub Actions 同該張 pull request 嘅 GitHub 留言為準。`#檢查通知` 放短通知，包括討論串已經寫低模型補充；檢查結果留喺 GitHub。自動 @、夜間品質審查、第一線重調都未上線。現況板「待確認」窄路已經上線：只開或更新只改 `jiance檢測倉/` 嘅產品倉 pull request，只改「待確認」節（`PEND-###`）。狀態欄自動寫入功能已有，而家預設關；開着時只開或更新只改同一檔「代碼已入、記憶未確認」節（`ALIGN-###`）嘅產品倉 pull request。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。第一線仍然唔可以合併。見 DEC-022。第一線唔可以自行合併或確認 |
| 設計顧問 | 只係顧問，幫指定確認人一項項討論待確認項目 | 同學唔會同佢傾。**唔係必要閘口** |
| 指定確認人 | 自己改官方記憶檔，開一張只改 `jiance檢測倉/` 嘅產品倉 PR；審閱建議後自己決定點改；將來可用「收集」處理隊列 | 無自動批准、無批量確認。「合 PR #N」仍然只可以由指定確認人使用，包括第一線開出嚟、只改現況板「待確認」或「代碼已入、記憶未確認」，或只改 `jiance檢測倉/PACK.md` 日期戳嘅 PR。產品功能 PR 唔好隨便改 `jiance檢測倉/`，亦永唔用「合」 |

建議只經兩個來源交俾指定確認人：同學直接講（唔用喺倉庫建檔提交建議），或 AI 寫建議紀錄檔。審閱建議本身唔更新官方記憶；確認人自己改官方記憶檔先至算更新。收集／確認動作面已上線。若仲有版本指紋，仍然綁死確認人見過嗰份正文；兩個邏輯入口共用允許名單同審計：（甲）顧問對話「收集」；（乙）只有擁有者可用嘅後備動作面。仍然唔取代確認人自己改檔開 PR。

## 4. 同學兩邊閘口

1. **第一線篩選：** 對住呢個資料夾 Git 官方記憶同現況板，判斷係咪普通改動，並喺產品 PR 做 AI 審查。官方問題以 GitHub 官方記憶為準。位置見 DEC-001。
2. **交俾確認人審閱：** 若建議可能改官方記憶，或屬篩唔清／密鑰抹除類（表面得、其實唔同單），同學直接通知指定確認人，或由第一線寫「建議紀錄」並通知確認人。第一線喺呢一步**唔當確認**。例外：第一線可以開或更新只改 `jiance檢測倉/CURRENT_STATUS.md`「待確認」節（`PEND-###`）或「代碼已入、記憶未確認」節（`ALIGN-###`）嘅產品倉 pull request，或一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；唔可以改已拍板正文，唔可以自行合併或確認。待確認窄路已上線；狀態欄自動寫入功能已有，而家預設關。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。見 DEC-022。「合 PR #N」仍然只可以由指定確認人使用，包括呢啲 PR。確認人審閱後自己改官方記憶。

建議紀錄／建議格式至少包括：失敗咗乜／想改乜、影響邊度、屬邊種用法、連到相關帖或 PR、建議版本（短版本號，例如 v3）。

## 5. 邊啲可以入產品 `main`

### 普通改動（過前門後可入；記憶未更新都得，但要公開寫明）

- 介面、測試
- 實作**已經拍板**嘅設計
- 清楚標明、而且**唔觸及正式雲端**嘅 Demo 暫用

前門：產品 CI 通過、分支追上 `main`、第一輪高風險檢查 OK（**實際改動檔**）、之後 AI 解釋（簡單可以短 OK）。**合併掣而家強制 `ci`、`high-risk` 同 `ai-explain`。**詳見 [`HARNESS.md`](HARNESS.md) 第 3A 節。

呢類合併之後，若官方記憶尚未對齊，現況板必須出現「代碼已入、記憶未確認」（`ALIGN-###`），並分清「只入咗 `main`、未上雲」同「已正式上雲、官方記憶未對齊」，**唔可以無聲消失**。純測試，或細改動而且已經同已拍板記憶完全對齊，唔使另開 `ALIGN-###`。已入產品 `main` 嘅 Demo 暫用，記作 `DEMO-###`，唔好改用 ALIGN。淨係改 UI、唔涉及雲端改動：合併後唔使另外 official apply。

### 高風險同最高風險

同學用嘅分類清單以 [`PACK.md`](PACK.md) 硬規則第 1 條為準，唔喺呢度另寫一套。短提醒：攝取／排程、密鑰、Artifact Registry `hkparking`、正式 Cloud Run 映像／流量／修訂、破壞 API 或已拍板架構、密鑰抹除類。

- **普通高風險：** 同學自己改正改動後，PR 走返前門就可以合併，唔涉及指定確認人。
- **最高風險：** AI 已判斷並阻擋；若仍想合併，通知指定確認人；確認人自己用新版本合併並通知同學；同學原 PR 唔合併。普通高風險由同學自修後再過前門，唔涉及指定確認人。封閉名單仍然空，唔好新設。

細 diff 都可以係高風險。影響面掃描之後，對齊而且非高風險嘅細 PR，用短評「可以入」，唔使長文。掃到高風險，先出長評，並用較深層模型。

**真正產品 PR 用 GitHub 留言（已經上線）：** 真正產品 PR 的審查主場係 GitHub 留言；Discord 只用嚟討論。Discord「確認」或反應唔係產品合併。論壇「官方討論」而家有兩個正式用法標籤：可行性初探、提交改動建議。開帖要揀其中一個。「查詢／齋討論」呢個用法已經退役；官方問題請直接睇 GitHub 產品倉官方記憶（jiance檢測倉/，尤其 PACK.md）。第一線仍然可以回覆已有討論。唔審每一個直接推去工作分支嘅 commit。

**檢查失敗留言（已經上線；產品倉 Actions）：** `.github/workflows/ci-failure-note.yml`（工作流程名「檢查失敗留言」）會喺名為 `CI` 的工作流程完結之後，由 `main` 跑。只會喺對住產品 `main`、而且必需要求檢查名剛好係 `ci` 失敗時，喺嗰張產品 pull request 留一則去重留言。`high-risk` 同 `ai-explain`（包括「需要長評」「普通高風險」）唔會因此留呢則留言。呢個工作流程本身唔係必需要求檢查，唔改合併掣；留言寫唔到亦唔會令 `ci` 失敗。呢條路徑冇用 Vertex／模型。檢查結果同某次檢查點解失敗，以 GitHub Actions 同該張 pull request 嘅 GitHub 留言為準。`#檢查通知` 放短通知，包括討論串已經寫低模型補充；檢查結果留喺 GitHub。

**尚未上線、唔好寫成已經運行：** 自動 @、夜間品質審查、第一線重調。

歡迎細、可增量嘅 PR。產品倉 pull request 檢查已經喺產品 `main`（見第 9 節同產品倉 `docs/CICD_DESIGN.md`）。推送仍然唔會自動 apply。

## 6. 同學兩個正式用法標籤

同學日常用法而家有兩個正式標籤，開帖要揀其中一個。「丟精煉包」係開場建議，見 [`PACK.md`](PACK.md)，唔係第三個論壇標籤。指定確認人嘅收集／確認唔屬同學用法。真正產品 PR 的審查寫喺該張 pull request 的 GitHub 留言；Discord 用嚟討論。「查詢／齋討論」呢個用法已經退役；官方問題請直接睇 GitHub 產品倉官方記憶（[`jiance檢測倉/`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/tree/main/jiance檢測倉)，尤其 [`PACK.md`](PACK.md)），亦可以用自己嘅 AI 讀呢啲檔。

1. 可行性初探：粗略想改，未提交、未推代碼，先問可唔可以、會唔會動全局。今次唔入待確認。
2. 提交改動建議：已整理好建議，交入篩選。唔影響全局：喺原討論回完就結束。會影響或篩唔清：先通知指定確認人，或由第一線寫「建議紀錄」。若要入現況板待確認：第一線可以開或更新只改 `jiance檢測倉/CURRENT_STATUS.md`「待確認」節嘅產品倉 pull request；仍然要由指定確認人合併，先至算寫入現況板。狀態欄自動寫入功能已有，而家預設關；開着時只開或更新只改同一檔「代碼已入、記憶未確認」節（`ALIGN-###`）嘅產品倉 pull request。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。第一線唔可以自行合併或確認。見 DEC-022。

同一單改動由傾、評估、交建議、到貼 PR，都留喺同一討論跟住做，必要時改標籤。只有換成另一件唔同嘅事，先開新討論。若有人另開咗，審查方應連返舊討論，唔好變成兩段失散紀錄。檢查結果同某次檢查點解失敗，以 GitHub Actions 同該張 pull request 嘅 GitHub 留言為準。檢查全部通過、但因為分支未跟上 `main` 而合併被擋，要喺同一張 pull request 更新分支。

## 7. 確認、版本指紋、回流

**已拍板：**

- 官方記憶檔只可以由指定確認人編輯；確認人自己改檔，開一張只改 `jiance檢測倉/` 嘅產品倉 PR。同學同同學編程 AI 唔可以自己開只改 `jiance檢測倉/` 嘅官方記憶 PR。例外：第一線可以開或更新只改 `jiance檢測倉/CURRENT_STATUS.md`「待確認」節（`PEND-###`）或「代碼已入、記憶未確認」節（`ALIGN-###`）嘅產品倉 PR，或一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；唔可以改已拍板正文，唔可以自行合併或確認。狀態欄自動寫入功能已有，而家預設關。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。見 DEC-022。「合 PR #N」仍然只可以由指定確認人使用，包括呢啲 PR。位置見 DEC-001。
- 建議只經兩個來源交俾指定確認人：同學直接講，或 AI 寫建議紀錄（只係紀錄）。審閱建議本身唔更新官方記憶；確認人自己改官方記憶檔先至算更新。
- 確認動作已上線。若仲有版本指紋，仍然綁死指定確認人見過嗰份正文。對人顯示短版本號（例如 v3）；完整雜湊留喺系統內核對。正文一改，舊確認作廢。
- Emoji 反應、讚好、一句「OK」永遠唔算確認，亦唔算產品合併。
- 已拍板喺同一編號更新並升修訂，以最新修訂為準；舊文留喺 Git。唔可以靜默改寫而不換修訂。除非整條決定被推翻，先至開新編號並把舊紀錄列作已取代。待確認同現況狀態可以就地更新；內容一改就要換新修訂。
- 確認或駁回之後，應用程式更新現況板、出新一版精煉包、喺原討論通知結果（完整回流已上線）。唔好靠人記得再丟一次包。
- 已駁回項目唔長期留喺現況板，改入可搜尋嘅 [`DECISIONS.md`](DECISIONS.md)。只有駁回後仲有代碼要改返，先留喺現況板（用 `ALIGN-###`，並設 `revert_remaining: true`）。
- 機械人嘅 Git 寫入權必須好窄（窄路；**現況板「待確認」寫入已上線；狀態欄自動寫入功能已有，而家預設關；精煉包日期戳寫入已上線**）。「狀態欄」已定名為現況板「代碼已入、記憶未確認」，只限 `ALIGN-###`。待確認窄路已上線。狀態欄自動寫入功能已有，而家預設關；開着時可以開或更新只改 `jiance檢測倉/CURRENT_STATUS.md`「代碼已入、記憶未確認」節（`ALIGN-###`）嘅產品倉 pull request；待確認節（`PEND-###`）寫入仍然可用。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。觸發範圍：指定確認人合併一張只改 `jiance檢測倉/`、而且確實改到已拍板正文（`MASTER_DESIGN.md`、`EDGE_CASES.md`、`DECISIONS.md`、`HARNESS.md`、`DISCORD_USAGE.md`、`REPLY_REFS.md`、官方記憶 `README.md`、`CODEOWNERS`、`scripts/check_memory_schema.py`），或 `PACK.md` 硬規則、`required_files`、日期戳以外正文。只改 `CURRENT_STATUS.md` 嘅 ALIGN／PEND，或只改現況板，就跳過。確認人已在同一張官方記憶 PR 改咗戳就跳過。權杖缺失就略過。寫入前跑 `python3 scripts/check_memory_schema.py`。模型同 Discord 訊息唔可以呼叫呢條路。第一線仍然唔可以合併、確認、或改已拍板正文。指定確認人合併之後先至算寫入現況板。見 DEC-022。
- 無自動批准、無批量確認。
- 確認掣已上線，官方記憶仍然唔會凍結；指定確認人自己改檔嘅有效做法見第 11 節。

## 8. 等待確認期間嘅暫行指引

確認人未睇之前，雲端 AI **唔可以當確認**，但應固定回覆三樣：邊啲可以先做、有咩限制、而家可以達到咩效果。

回覆開頭必須寫明：「呢個係暫行指引，官方記憶未改、尚未確認」，並連到現況板嗰項。

應附一段可直接丟俾同學編程 AI 嘅「只准做呢幾項」清單。可以先做嘅，限於可回溯、唔改官方記憶、亦唔觸及高風險嘅部份：例如喺分支實作、補測試、標明而且唔觸及正式雲端嘅 Demo。要等確認先做嘅：當已拍板、改攝取／密鑰／Artifact Registry／正式 Cloud Run、最高風險合併、以及會改已拍板官方記憶嘅部份。普通高風險：未過前門唔好合併。

若普通同高風險綁死拆不開，**默認只准喺分支準備，唔好話先入產品 `main`**。分唔清同樣默認只准分支。

駁回之後，回流通知要講清楚：已經按暫行指引做咗、或者已經入產品 `main` 嘅普通部份，係保留定要改返。

Demo 暫用必須寫「用到幾時」。過期之後，收集時要再出現，以免臨時變永久。呢條回流手續已上線。

## 9. 產品 CI／CD 同雲端邊界

產品 App 雲端專案（已見產品倉官方文件）：`total-velocity-507606-q2`，地區 `asia-east2`。官方記憶資料夾同獨立審查專案（Project B）`fyp-a05-jiance-review` **都唔寫入**呢個專案。

**已拍板：**

- 唔自動部署、唔自動 `terraform apply` 去產品雲端。把程式推上 GitHub 仍然唔會自動 apply。
- 產品倉官方 apply 路徑已經喺產品 `main`：`.github/workflows/apply.yml` 只可以由 `main` 以 `workflow_dispatch` 觸發，要輸入 `APPLY`，並經 GitHub Environment `gcp-apply` 批准。`push` 或 `pull_request` 唔會自動 apply。官方頁：https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/workflows/apply.yml。細節見產品倉 [`docs/CICD_DESIGN.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/CICD_DESIGN.md) 同 [`docs/OFFICIAL_STATUS.md`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/docs/OFFICIAL_STATUS.md)。
- **IDE：** `bash scripts/dispatch-official-apply.sh`（指令本身冇 `APPLY`、冇參數）；喺 `Confirmation:` 打準 `APPLY` 再 Enter。未打準 `APPLY` 就唔會 dispatch。呢句只係 dispatch 上面同一個 `apply.yml`、ref `main`，唔係本地 `terraform apply`。Dispatch 本身唔係 terraform apply。打準 `APPLY` 之後，若已登入嘅 `gh` 帳號係已列名嘅 `gcp-apply` User reviewer，腳本可以只自動批准呢一次剛 dispatch 的 run。若自動批准失敗或呢個登入唔在名單，仍然要人手喺該 run 批准 `gcp-apply`。URL 留嚟睇結果。合併產品 `main` 仍然唔會自動 apply。本地 `terraform apply` 唔係官方。
- **GUI（要保留）：** 開 apply.yml 頁 → Run workflow → branch `main` → `confirm` 欄打準 `APPLY` → 綠色 Run workflow → 新 run 再批准 `gcp-apply`（呢頁唔使打字）。`confirm` 唔係準 `APPLY`，plan 仍會跑但 apply 會跳過。唔好把 GUI 寫成「只點掣、唔使打字」。下次正式 apply 由指定確認人自己試 GUI；有問題再改；而家唔改 GUI 表單設計。
- 本地 `terraform apply` 唔係官方。只喺會改雲端嘅合併之後先需要 official apply。合併 ≠ 已上線。
- 官方記憶資料夾**唔會**加入產品用嘅 `apply.yml`，亦唔改產品倉分支保護。

**官方 Cloud Run 快樂路徑（產品 PR #30 起已入產品 `main`）：**

下面係審查要用嘅路徑，唔係第二份 Terraform 基線，亦唔寫 live 修訂名、digest 或流量百分比。要核對即時雲端句子，去產品倉 `docs/OFFICIAL_STATUS.md` 同呢個資料夾現況板，唔好把嗰啲句子再寫成已核實嘅當下事實。

1. 官方 GitHub workflow 仍然唔 build、唔 push `hkparking` 映像。人手先 build，並 push 入已經存在嘅庫，先開 pin pull request。
2. 快樂路徑只得一張 pin-only 產品 pull request，加一次官方 `apply.yml`。觸發只可以係 `workflow_dispatch`、分支 `main`、confirm 輸入正好 `APPLY`、GitHub Environment `gcp-apply`。合併入 `main` 仍然永遠唔會自動 apply。
3. 同一次 run 建立 Cloud Run revision，等到佢 Ready（約 180 秒），然後先把 100% 流量同現有 0% `cand` 標籤切到該具名 revision。
4. 切完之後先開記錄 pull request，把 `backend_traffic_revision` 寫入 git。live 流量已經切咗，呢張記錄 pull request 唔好再 apply。
5. 如果 Ready 一直唔出現，流量留喺之前嘅 revision，唔開記錄 pull request。
6. 人手 pull request 保持隔離。CI 仍然會令呢幾樣失敗關閉：pin 同 traffic 夾雜、旋鈕夾雜、分配類型改做 `LATEST`。
7. 失敗關閉：checkout 喺開始、切流量之前、同開記錄 pull request 之前，都必須同時係今次 `github.sha` 同 `origin/main` 嘅尖端。若之後一次 apply 會把流量由已經 Ready 嘅 revision 拉返去未改嘅 git pin，就係意外回滾，拒絕，唔 apply。
8. 同時嘅官方 apply 用 concurrency group `terraform-apply`，`cancel-in-progress` 係 false，再加上 Terraform state lock。第二個 apply 排隊，唔取消第一個。
9. Knob-only 同 traffic-revision-only 仍然喺，用嚟處理未切完嘅舊單或明確回滾。呢兩條唔會自動切流量。

**2026-11-30 嘅滾動只係歷史，唔係現行快樂路徑。** 當時先跑 pin-only 官方 apply [46284422243](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/46284422243)（2026-11-30 00:30:48–00:33:14 香港時間；`workflow_dispatch`、結論成功；head `fd84dc07677492da128f02aa86220bf028faa416`，產品 PR #23，更新映像 pin），其後另跑 traffic-revision-only 官方 apply [46289615759](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/46289615759)（2026-11-30 01:26:38–01:28:43 香港時間；`workflow_dispatch`、結論成功；head `ed5fcbbf3a8d606c22c9769dfe8a16623b21151b`，產品 PR #26，只改流量指向）。而家唔再係兩次人手 apply，亦唔再係先再開一張只改 traffic 嘅 pull request 先切流量。當時對齊當日，公開 `apply.yml` 列表入面最新一次成功 run 係 46289615759；由佢到當時產品尖端 `57bc162` 未見新嘅官方 apply run。唔好把「設計已入 `main`」寫成「新快樂路徑已經喺雲端跑過」。

**已經喺產品 main 或呢個資料夾生效（唔好再寫成未落地）：**

- 產品倉 CI 路徑（按改動範圍檢查、只讀 `terraform plan`、唔 apply）已經喺產品 `main`。設計同而家嘅範圍見產品倉 `docs/CICD_DESIGN.md`。呢個資料夾唔複製該 workflow。
- 產品倉 `main` 其餘保護同 GitHub Environment `gcp-apply` 以產品倉 `docs/OFFICIAL_STATUS.md` 為準。呢個資料夾唔改產品倉保護。「Require branches to be up to date before merging」見 [`HARNESS.md`](HARNESS.md) 第 9 節：指定確認人於 2026-12-01 親眼確認 Settings 核取方塊已經開啟。呢個資料夾冇用 API 核對 `strict`。`docs/OFFICIAL_STATUS.md` 喺 `57bc162` 仍有一句 2026-11-29 紀錄寫 `strict` 係 false；審查時跟 HARNESS 第 9 節，唔好用嗰句話分支可以落後 `main` 仍合併。
- 官方記憶必須經產品倉 pull request 入 `main`。產品倉 `main` 必需要求狀態檢查係 `ci`、`high-risk`、`ai-explain`，`enforce_admins` 係 true。`require_code_owner_reviews` 仍然係 false。見 [`HARNESS.md`](HARNESS.md) 第 7 節同 [`CODEOWNERS`](CODEOWNERS)。
- 獨立審查專案 `fyp-a05-jiance-review`（地區 `asia-east2`，帳單已連結）已經開立。第一線 Cloud Run 服務 `parking-review-bot` 正在運行，讀產品倉 `jiance檢測倉/` 同產品倉官方文件。佢唔可以確認，唔可以寫已拍板正文，亦冇寫入產品 App 專案嘅權限。Discord 伺服器「泊車副駕 官方」已經存在；論壇「官方討論」而家有兩個正式用法標籤，第一線可以回覆呢兩個用法。「查詢／齋討論」呢個用法已經退役。#檢查通知同只有確認人可睇嘅 #待確認通知已經存在並在用。

**仍然係已知差距或未確認（唔好當成已經完結）：**

- 有正式 Cloud Run 修訂曾經 `Ready=False`（現況板 `GAP-004`）。唔宣稱而家係唔係仍然非 Ready；即時值未喺呢個資料夾核實。即時修訂名、digest、流量百分比同樣唔寫成已核實。映像庫唔好叫人重建。先前「映像未返 `hkparking`、文件 PR #22 之後冇官方 apply」已經撤出，見現況板。
- 邊啲原文欄可以刪，仍然未確認（現況板 `Q-001`）。第一版產品 CD 唔會順便做欄位精簡。

擷取排程同 `raw/` 生命週期已經按產品官方文件落地，唔再係現況板差距。官方 Terraform 排程（香港時間，時區 `Asia/Hong_Kong`）係：繁忙 07:30–09:30 同 17:30–20:00 每 5 分鐘（端點包含）、夜間 01:00–06:00 每 60 分鐘、其餘每 15 分鐘而且唔同繁忙／夜間時刻重疊。原有工作名 `parking-data-ingest` 同 `parking-data-ingest-overnight` 保留。2026-11-29 20:22（香港時間）官方 apply [46261781438](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/46261781438)（產品 `main` `02ace77`）係 13 項新增、2 個排程更新、0 項銷毀；線上有 15 個 ENABLED 嘅 `parking-data-ingest*` 工作。其後 21:23:56（香港時間）官方 apply [46267081130](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/46267081130) 對 13 個工作做咗原位 `retry_count=0` 更新，冇銷毀。`raw/td_carpark/` 同 `raw/td_meters/` 嘅物件 90 日後刪除（2026-11-29 19:21 香港時間起生效）。`history/` 階梯不變（30 日 Nearline、90 日 Coldline、365 日 Archive、730 日刪除）。即時快照、`regions/`、`static/`、`manifest.json` 不受影響。用預設 tfvars 跑計劃而會關掉擷取，必須失敗關閉。見 [`EDGE_CASES.md`](EDGE_CASES.md)。

## 10. 程式閘口同 AI 判斷

以成果同穩陣為先，唔好為減少模型呼叫而把判斷改成脆弱死規則。

**應用程式做（唔經模型）：** 官方記憶格式檢查（編號、分類、必填欄、連結、狀態）；建議版本指紋；只有允許名單先確認得到；反應唔算確認；確認／駁回後更新現況板同精煉包版本；短通知；按路徑先標高風險（Terraform、密鑰、攝取、正式 Cloud Run、API）。

**AI 負責判斷：** 可唔可以改、影響面去到邊、同已知案例係咪同一單、暫行指引點寫、用人話解釋某次檢查點解失敗。路徑篩查可以**強制**標高風險；若篩查冇掃到，AI 仍然可以升級為高風險，唔好只靠檔案路徑。

審查時唔只睇改咗嗰幾個檔，要掃影響面：API、Terraform、密鑰、攝取、正式 Cloud Run。高風險用較深層模型。

格式檢查指令：

```sh
python3 scripts/check_memory_schema.py
```

呢條檢查只核格式同狀態合法性，**唔代替**指定確認人確認。確認後若格式唔合法，就唔寫入已拍板。

## 11. 已設計但未實作（清單）

以下方向已拍板，但列出嘅部份尚未建成。詳情見現況板「理想／未做」同相關決策紀錄。

- 同學尚未獲通知開始使用。見 [`DISCORD_USAGE.md`](DISCORD_USAGE.md)。
- 產品合併前門、GitHub 留言、現況板窄路同 apply 方便做法（詳見現況板 `IDEA-004`）：（1）產品 `main` 合併掣已經強制 `ci`、`high-risk` 同 `ai-explain`；（2）真正產品 PR 的審查主場已經係 GitHub 留言；Discord 只用嚟討論。論壇「官方討論」而家有兩個正式用法標籤：可行性初探、提交改動建議。開帖要揀其中一個。「查詢／齋討論」呢個用法已經退役；官方問題請直接睇 GitHub 產品倉官方記憶（jiance檢測倉/，尤其 PACK.md）。（3）監測／第一線機械人寫入現況板「待確認」（`PEND-###`）的窄路已經上線：只開或更新只改 `jiance檢測倉/CURRENT_STATUS.md`「待確認」節嘅產品倉 pull request。第一線仍然唔可以合併、確認、或改已拍板正文；狀態欄定名為現況板「代碼已入、記憶未確認」（只限 `ALIGN-###`）。狀態欄自動寫入功能已有，而家預設關。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。觸發同跳過條件見 DEC-022。（4）`bash scripts/dispatch-official-apply.sh` 仍然要先打準 `APPLY` 先會 dispatch；已列名嘅 `gcp-apply` User reviewer 用已登入 `gh` 可以只自動批准呢一次剛 dispatch 的 run；若自動批准失敗或登入唔在名單，仍然要人手批准。GUI `confirm` 仍然要打準 `APPLY`。本地 `terraform apply` 唔係官方。Dispatch 本身唔係 terraform apply。

Discord 伺服器「泊車副駕 官方」已經存在。論壇「官方討論」而家有兩個正式用法標籤（可行性初探、提交改動建議），第一線可以回覆呢兩個用法。「查詢／齋討論」呢個用法已經退役。#檢查通知同只有確認人可睇嘅 #待確認通知已經存在並在用，唔再列做未實作。真正產品 PR 的審查主場係 GitHub 留言；Discord 只用嚟討論。產品倉 `.github/workflows/ci-failure-note.yml`（工作流程名「檢查失敗留言」）會喺名為 `CI` 的工作流程完結之後，由 `main` 跑；只會喺對住產品 `main`、而且必需要求檢查名剛好係 `ci` 失敗時留一則去重留言。`high-risk` 同 `ai-explain`（包括「需要長評」「普通高風險」）唔會因此留呢則留言。呢個工作流程本身唔係必需要求檢查，唔改合併掣；留言寫唔到亦唔會令 `ci` 失敗。呢條路徑冇用 Vertex／模型。檢查結果同某次檢查點解失敗，以 GitHub Actions 同該張 pull request 嘅 GitHub 留言為準。`#檢查通知` 放短通知，包括討論串已經寫低模型補充；檢查結果留喺 GitHub。自動 @、夜間品質審查、第一線重調未上線，唔好寫成已經運行，亦唔好當成已經拍板嘅下一期。獨立審查專案（Project B）`fyp-a05-jiance-review`（地區 `asia-east2`，帳單已連結）同第一線 Cloud Run 服務 `parking-review-bot` 已經運行，見第 3 節同第 9 節。唔再列做未實作。硬限制不變：唔可以確認，唔可以寫已拍板正文，唔寫入產品 App 雲端。

產品倉 CI／官方 apply 路徑，同產品倉 `main` 必需要求狀態檢查 `ci`、`high-risk`、`ai-explain`，已經落地，見第 9 節。唔再列做未實作。

完整回流已上線。指定確認人可用「收集」、確認掣或駁回掣（顧問對話同後備入口）。確認或駁回之後開產品倉 pull request 更新現況板、升 `pack_version`、並喺原討論通知結果。兩個確認入口共用允許名單同審計：（甲）對話「收集」流程；（乙）只有擁有者可用嘅後備動作面（私人頻道掣或細確認頁係同一後備入口嘅實作選擇）。仍然唔取代 4A，亦唔取代第 11 節指定確認人自己改已拍板正文。確認掣唔係建議嘅定義，亦不表示已拍板正文已被機械人寫入。

確認掣／動作面已上線，官方記憶**仍然唔會凍結**。正式確認或更新已拍板文件，指定確認人**仍然可以自己改檔**，開一張只改 `jiance檢測倉/` 嘅產品倉 pull request，跑 `python3 scripts/check_memory_schema.py` 並必須通過，自己睇過之後先合併。位置見 DEC-001。「合 PR #N」仍然只可以由指定確認人使用，包括第一線開出嚟、只改現況板「待確認」或「代碼已入、記憶未確認」，或只改 `jiance檢測倉/PACK.md` 日期戳嘅 PR。同學同同學編程 AI 唔可以自己開只改 `jiance檢測倉/` 嘅官方記憶 PR。例外：第一線可以開或更新只改 `jiance檢測倉/CURRENT_STATUS.md`「待確認」節（`PEND-###`）或「代碼已入、記憶未確認」節（`ALIGN-###`）嘅產品倉 PR，或一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；唔可以改已拍板正文，唔可以自行合併或確認。狀態欄自動寫入功能已有，而家預設關。第一版只會寫「只入咗 main、未上雲」，唔會自動改成「已正式上雲」。精煉包日期戳寫入已上線。第一版只改 pack-meta 嘅 `issued_on`，同正文「現行版本」括號入面嘅日期；日期用指定確認人合併官方記憶 PR 當日嘅香港日期；唔會自動升 `pack_version`；唔改硬規則、`required_files` 或其他精煉包正文。機械人只開或更新一張只改 `jiance檢測倉/PACK.md` 日期戳嘅產品倉 pull request；指定確認人合併之後先至算寫入。機械人仍然拒絕推 `main`、拒絕合併。唔解除 `PACK.md` 嘅 CODEOWNERS 保護。硬規則仍然唔可以由機械人寫。完整回流（收集／確認掣、出新一版精煉包、原帖通知）已上線。見 DEC-022。GitHub 唔要求批准審查，亦唔要求 CODEOWNERS 審查。喺 Discord 或討論入面打「確認」、或者貼反應，仍然唔算確認，亦唔算產品合併。討論可以喺其他地方進行，但未確認內容唔入已拍板。
