# CI/CD 第一版設計

呢份文件係官方統一分支 `main` 之上，第一版持續整合（CI）同持續交付（CD）嘅可開工設計。目標係：同學由 `main` 開分支改嘢時，合併前先自動檢查；真正改雲端要再經人手確認。把程式推上 GitHub **唔會**自動 `terraform apply`。

倉庫：https://github.com/ChuiKinKeungKenny-2526/FYP-A05

示範用預覽路徑、同完整模擬器／真機驗收，唔納入第一版必跑項目，之後再加。

## 1. 工作方式

- 所有新工作由 `main` 開出新分支，再用 pull request 合併返 `main`。
- 舊分支 `完整app` 同 `feature/scheduler` 只作歷史參考，唔好再用舊副本直接改或者 apply。
- `main` 要開啟分支保護：必須經 pull request、下列必跑檢查要通過，先至可以合併。呢項要倉庫擁有者設定；只有推送權限唔夠改保護規則。
- 密鑰同 `local.properties` 唔入 Git，亦唔放入 GitHub Actions 密文去跑 App 單元測試。應用測試用模擬資料；Secret Manager 仍然係密鑰嘅唯一正式來源。

## 2. 改到邊度就檢查邊度

唔需要每次跑晒所有檢查，但官方倉庫要有能力覆蓋 App 同雲端。

| 改動範圍 | 必跑 |
|---|---|
| App：`lib/`、`test/`、`android/`、`pubspec.yaml`、`pubspec.lock`、`analysis_options.yaml`、以及 App 資源／工具 | `flutter analyze`、`flutter test` |
| 伺服器：`server/`、`server/requirements.txt`、`server/requirements-dev.txt` | `pytest`（見第 3 節） |
| 雲端設定：`*.tf`、`.terraform.lock.hcl`、`ci/terraform-ci.tfvars`、`terraform.tfvars.example`、`variables.tf`、`jobs/secret_backup/` 等 Terraform 檔 | `terraform fmt -check`、`terraform validate`、只讀 `terraform plan`、密鑰備份單元測試同計劃檢查自我測試，以及對 `scripts/*.sh` 做 `bash -n` |
| Firebase 設定：`firebase.json`、`firestore.rules`、`firestore.indexes.json` | 同上 Terraform 檢查。規則同索引而家未接入 Terraform，計劃可以係冇改動；仍然要跑，避免全部檢查被跳過 |
| 官方操作腳本：`scripts/*`（一層） | 伺服器 `pytest`，加上同上 Terraform 檢查 |
| 同時改多個範圍，或者改到 `.github/workflows/` | 上述受影響嘅檢查一齊跑 |
| 只改說明文件（例如 `docs/`、根目錄 Markdown），而且冇改到上面嘅路徑 | 唔跑應用測試，亦唔向 Google Cloud 要計劃 |

第一版唔跑模擬器、真機驗收，亦唔喺 CI 編譯發佈用 APK。Android `./gradlew test` 留待跑手環境穩定之後再加，唔阻擋第一版落地。

## 3. Pull request 上嘅檢查

### 應用同伺服器

- Flutter：`flutter analyze` 同倉庫現有嘅 `flutter test`。任一失敗，拉請求唔好合併。
- 伺服器：用 `server/requirements-dev.txt` 跑 `pytest`。第一版略過要 Firestore 模擬器嘅測試（例如 `server/tests/test_firestore_emulator.py`），避免 CI 因未啟動模擬器而誤紅。其餘現有單元／整合測試要通過。

### Terraform 只讀計劃

計劃必須用同而家雲端一致嘅**非密鑰**參數，檔案為 `ci/terraform-ci.tfvars`（入庫，唔放密鑰）。唔好用倉庫預設值跑計劃：預設 `ingestion_enabled = false`，計劃會提出拆掉現況嘅資料擷取工作、排程同相關權限，檢查會長期失敗，亦容易誤導。

2026-11-28 對現況核對過、可以用作起始內容嘅參數係：

```hcl
project_id                 = "total-velocity-507606-q2"
region                     = "asia-east2"
state_snapshot_bucket_name = "total-velocity-507606-q2-state-snapshots"
ingestion_enabled          = true
ingestion_image            = "asia-east2-docker.pkg.dev/total-velocity-507606-q2/hkparking/server@sha256:17358f8dea2553a08c21551240fac40da0351d61b2e54ac253a61bb375c03a42"
backend_secret_reload_ts  = "1795798559"
```

有人**故意**改咗現況（例如換咗擷取映像、或者改咗 Cloud Run 範本上嘅 `SECRET_RELOAD_TS`），要同一張 pull request 或者隨即更新 `ci/terraform-ci.tfvars`，並喺說明寫明日期同原因。呢份檔唔係可以盲目前 apply 嘅許可；每次正式 apply 前都要再跑一次計劃確認。

> **2026-12-27 更新：** 日常 serving 映像同流量由第 4 節嘅 `.github/workflows/deploy-backend.yml` 擁有。下面嘅 pin-only 同 traffic-revision-only 路徑只係 bootstrap／舊路徑；knob-only 仍然有效。`backend_image_digest` 同 `backend_traffic_revision` 唔代表線上狀態。

後端服務映像用 `variables.tf` 嘅 `backend_image_digest` 釘住 Artifact Registry `hkparking` 入面嘅 `server` 映像，形式係 `asia-east2-docker.pkg.dev/<project>/hkparking/server@sha256:<64位小寫十六進制>`。官方 pull request 仍然有三條，而且要分開。快樂路徑係第一條：人手 build 並 push 一張映像入已經存在嘅 `hkparking`（官方 GitHub workflow 唔會 build，亦唔會 push 呢張映像），pull request 只改 digest，合併之後人手跑**一次**官方 apply。嗰一次 apply 先建立新 revision（git 入面嘅 `backend_traffic_revision` 未改，所以流量仲指住舊 revision），等到個新 revision Ready，然後喺同一輪做第二個帶鎖 plan/apply，只把兩個 traffic block 嘅 revision 名改去嗰個已經 Ready 嘅名。成功之後先自動開記錄 pull request，把新名寫入 `variables.tf`；如果 `ci/terraform-ci.tfvars` 而家有覆蓋，同一值寫入嗰一行。記錄 pull request 唔使第二次 apply。第二條仍然保留，用嚟明確回滾或者處理未切到流量嘅舊 revision：pull request 只改 `backend_traffic_revision`，再經一次官方 apply，而且唔會觸發上面嘅自動切流量。第三條：只用另一張 pull request 改官方 Cloud Run 旋鈕，即 `backend_secret_reload_ts`（環境變數 `SECRET_RELOAD_TS` 嘅值）、`backend_snapshot_on_demand_refresh_enabled`、`backend_capacity_bootstrap_enabled`、`backend_max_concurrency` 入面一項或者多項；呢條亦唔會觸發自動切流量。呢三條唔可以同一張 pull request，亦唔可以同一份計劃。自動切流量只發生喺 pin-only 官方 apply 入面、而且係 Ready 之後，唔係喺 pull request 嘅計劃入面。合併檢查 `ci/check-terraform-plan.py` 容許 `google_cloud_run_v2_service.backend` 嘅就地 update，但只限下面三種之一。

只改映像 digest（pin-only）要全部成立：

- 動作只係 `update`（唔係 delete、create 或 replace）
- 計劃前後比較入面，唯一已設定變更係容器映像。計算／輸出欄位未知，或者因為新修訂而被重新計算，唔算額外變更
- `traffic` 同修訂目標唔變（revision、percent、tag、分配類型）
- 冇其他 Cloud Run 服務或 template 設定變更，包括環境變數（例如 `SECRET_RELOAD_TS`）、密鑰、CPU、記憶體、並行數、ingress、縮放、VPC、probe。官方旋鈕要走下面嘅 knob-only，唔可以同呢次 digest 一齊改
- 變更後嘅映像必須係上面嗰種 digest pin。可變 tag、只得 tag 嘅參考（包括 `server:sha256:…`）、以及 `hkparking/server` 以外嘅映像（包括 ingest 映像）都唔通過

只改 traffic 指向嘅 revision 名（traffic-revision-only）要全部成立。官方 Terraform 用同一個 `backend_traffic_revision` 填 100% 同 0% tag 兩個 traffic block，所以兩個 block 都只係把 revision 名改成同一個新 revision，先至係容許情況：

- 動作只係 `update`（唔係 delete、create 或 replace）
- 容器映像唔變，亦唔可以同一次變更
- 每個 traffic block 嘅 percent、tag 唔變（官方 tag 仍然係 `cand`）。分配類型仍然係 `TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION`，唔容許改去 `LATEST`
- 變更之後，每個 traffic block 都指向同一個 revision 名。檢查唔會把某一個 revision 名寫死成唯一允許目標
- 冇其他 Cloud Run 服務或 template 設定變更，包括環境變數、密鑰、CPU、記憶體、並行數、ingress、縮放、VPC、probe。官方旋鈕要走下面嘅 knob-only，唔可以同呢次 traffic 一齊改
- 計算／輸出欄位（例如 `latest_ready_revision`）可以未知或者被重新計算，同 pin-only 一樣
- 變更後每個 traffic block 點名嘅 revision，都要經只讀查詢確認已經存在而且 Ready。查詢唔到、revision 唔存在、或者未 Ready，檢查失敗關閉

只改官方旋鈕（knob-only）要全部成立。可以同時改下面一項或者多項，但唔可以有其他已設定變更，亦唔可以同 pin-only 或者 traffic-revision-only 放喺同一份計劃：

- 動作只係 `update`（唔係 delete、create 或 replace）
- 容器映像唔變。每個 traffic block 嘅 revision、percent、tag、分配類型都唔變
- 只可以改呢四項對應嘅已設定值：環境變數 `SECRET_RELOAD_TS` 嘅值（`backend_secret_reload_ts`）、環境變數 `SNAPSHOT_ON_DEMAND_REFRESH_ENABLED` 嘅值（`backend_snapshot_on_demand_refresh_enabled`）、環境變數 `CAPACITY_BOOTSTRAP_ENABLED` 嘅值（`backend_capacity_bootstrap_enabled`）、template 嘅 `max_instance_request_concurrency`（`backend_max_concurrency`）
- 環境變數要仍然叫同一個名。唔可以改名、加環境變數、刪環境變數，或者改其他環境變數同密鑰
- 唔可以改 CPU、記憶體、`cpu_idle`、ingress、縮放（min／max instances）、VPC、probe，或者其他 Cloud Run 服務或 template 設定
- 計算／輸出欄位（例如 `latest_ready_revision`）可以未知或者被重新計算，同另外兩條路徑一樣。呢四個旋鈕本身如果未知，就唔通過
- 呢條路徑唔查 Artifact Registry，亦唔查 revision 係咪 Ready。一旦夾雜映像、traffic，或者其他設定，檢查失敗關閉

檢查比較 Terraform JSON 嘅 before 同 after。三種容許更新都可以同時有 Cloud Run 計算／輸出欄位變成未知，或者被重新計算。呢啲唔係服務設定，包括 `latest_ready_revision`、`latest_created_revision`、`etag`、`generation`、`conditions`、`create_time`、`update_time`、`observed_generation`、`reconciling`、`terminal_condition`、`uri`／`urls`、`traffic_statuses`，以及 template 上自動產生嘅 revision 名。容器 `image` 本身未知就唔通過。任何已設定欄位未知都唔通過，包括 traffic、環境變數、密鑰、CPU、記憶體、並行數、ingress、縮放、VPC、probe，同埋呢啲欄位嘅 sensitive 標記。官方旋鈕都係已設定欄位：值可以改，但未知就唔通過。

計劃身份 `fyp-terraform-plan` 已經有專案 `roles/viewer`（見 [WIF_SETUP.md](WIF_SETUP.md)）。呢個角色包含 `artifactregistry.dockerimages.get`，亦可以 describe Cloud Run revision（`run.revisions.get`）。合併檢查喺只讀計劃之後：pin-only 用呢個身份跑 `gcloud artifacts docker images describe`，確認該 digest 已經存在於 `hkparking`；traffic-revision-only 用 `gcloud run revisions describe`，地區用計劃入面個服務嘅 location，確認每個目標 revision 已經存在而且 Ready。查詢成功先至算通過。digest 唔存在、revision 唔存在或未 Ready、權限被拒、或者查詢失敗（包括跑唔到 gcloud，或者計劃冇有效 location），檢查失敗關閉。呢項唔擴 IAM，亦唔改計劃身份。knob-only 唔跑呢啲查詢。`--self-test` 可以注入假查詢，唔會打 Artifact Registry 或 Cloud Run；真正嘅 pull request 計劃檢查先會查。

### 計劃要直接失敗嘅情況

出現以下任一項，呢張 pull request 嘅雲端檢查就應該失敗：

- 計劃要銷毀或重建兩條 Secret Manager 密鑰外殼、或者 `hkparking` 映像庫
- 計劃要銷毀資料擷取工作、兩個排程、擷取／排程服務帳戶，或擷取寫入儲存桶嘅權限（通常代表漏咗 `ingestion_enabled = true` 或者擷取映像釘錯）
- 任何 delete 或 replace 都失敗關閉，包括拉請求已經說明清楚嘅刪除或取代。檢查唔會因為拉請求有描述就通過
- 計劃銷毀、取代或新建 Cloud Run 正式服務；改 traffic 百分比或 tag；改分配類型（包括改去 `LATEST`）；幾個 traffic block 指向唔同 revision；映像同 traffic 一齊改；映像同官方旋鈕一齊改；traffic revision 同官方旋鈕一齊改；映像連同任何其他 Cloud Run 服務或 template 設定一齊改；容器映像未知，或者 traffic、環境變數、密鑰、CPU、記憶體、並行數、ingress、縮放、VPC、probe 等已設定欄位未知；除咗下面三條孤立路徑之外，呢啲已設定欄位有變都要失敗，包括其他環境變數、密鑰、CPU、記憶體、`cpu_idle`、ingress、min／max instances。變更後嘅映像唔係 `asia-east2-docker.pkg.dev/<project>/hkparking/server@sha256:<hex>`（可變 tag、tag-only 或 ingest 映像）；該 digest 未能喺 `hkparking` 只讀確認存在；或者 traffic 只改 revision 名，但目標 revision 唔存在、未 Ready、或查詢未能確認。只可以通過下面三條其中一條，而且唔可以同一份計劃夾雜多於一條：只改官方 server 映像 digest（上面嘅 pin-only 條件全部成立）；只把每個 traffic block 嘅 revision 名改去同一個已經 Ready 嘅 revision（上面嘅 traffic-revision-only 條件全部成立）；或者只改官方旋鈕（上面嘅 knob-only 條件全部成立）。計算／輸出欄位未知或被重新計算，唔使因此失敗
- 今次改咗 Terraform／雲端設定，但計劃因為權限或設定問題跑唔成（失敗關閉，唔可以當跳過）
- 計劃授予 apply 或 plan 身份密鑰內容讀取（包括 `roles/secretmanager.secretAccessor`），把密鑰讀取放到專案層級，放寬自訂角色去包含 `secretmanager.versions.access`，或者備份桶 `total-velocity-507606-q2-secret-backups` 出現允許範圍以外嘅桶層授權。允許範圍只有兩項：備份執行帳戶嘅 `roles/storage.objectCreator`，同已經生效嘅兩位 `user:`（`user:chowenochcyn@gmail.com`、`user:goo123123jimmy@gmail.com`）嘅桶層 `roles/storage.objectViewer`。仍然要失敗：桶上有專案 Owner／Editor／Viewer、plan／apply／應用程式服務帳戶有物件 get、list 或 create、用 `google_storage_bucket_iam_policy` 覆蓋成個桶、放寬自訂角色，或者銷毀備份桶、工作或排程。舊嘅整桶政策可以以 forget（`destroy = false`）脫離 state；呢個唔係 delete，亦唔會清走 live 政策
- 計劃銷毀密鑰備份桶、備份工作、排程或相關權限。任何 delete 本來已經失敗關閉；兩條密鑰外殼同 `hkparking` 映像庫嘅保護維持不變

計劃結果係「冇任何改動」，或者只有已說明、而且唔屬於上面禁項嘅改動，先至可以算通過。計劃全文要留喺拉請求嘅檢查紀錄，方便審查。

CI **唔會**執行 `terraform apply`。

## 4. 正式 apply（CD）

- 只可以由已經合併進 `main` 嘅版本觸發。官方路徑係 `.github/workflows/apply.yml`，只接受 `workflow_dispatch`，並使用已經存在嘅 GitHub Environment `gcp-apply`。唔好加 `push` 或 `pull_request` 去自動 apply。
- 要由 GitHub Environment `gcp-apply` 名單上嘅 reviewer 喺該次 run 批准。Required reviewers 維持開啟。`prevent_self_review` 而家係關閉，名單上嘅 reviewer 可以批准自己觸發嘅 run。
- 有 pull request 合併入 `main`，而且改動咗 `*.tf`、`.terraform.lock.hcl`、`ci/terraform-ci.tfvars` 或 `jobs/secret_backup/backup.py` 時，`.github/workflows/official-apply-nudge.yml` 會喺該 PR 留言，附上 https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/workflows/apply.yml ，並寫明：揀分支 `main`、confirm 輸入正好 `APPLY`、再批准該次 run 嘅 `gcp-apply`。如果個 diff 只係記錄 `backend_traffic_revision`，留言改為唔好再 apply。留言用固定標記，重跑唔會重複貼。呢個工作流程只得留言同讀取改動路徑所需嘅權限，唔申請 `id-token`，唔使用 GCP 或 WIF，亦唔會 dispatch apply。只改 App、說明文件、`ci/` 入面其他檔（包括計劃檢查腳本）、`terraform.tfvars.example`、備份測試檔，或者只改 `.github/workflows/`、腳本或呢份說明，唔會留呢則留言。
- 終端機可以執行 `bash scripts/dispatch-official-apply.sh`（Windows Git Bash 同一般 bash 都可以）。操作者要先輸入正好 `APPLY`，腳本先用 `gh` 對官方倉庫 `main` dispatch `.github/workflows/apply.yml`（confirm 係 `APPLY`），然後印出今次 run 嘅網址，等 reviewer 去批准 `gcp-apply`。腳本唔會喺本機執行 `terraform plan` 或 `terraform apply`，亦唔會跳過 Environment 批准。
- Pin-only 嘅同一次 apply，喺第一個帶鎖 apply 成功之後先做切流量。新 revision 名係 Cloud Run 喺嗰次 apply 產生，git 入面冇。Apply 用只讀 describe 搵 `latestCreatedRevisionName`，核對映像 digest 係今次 pin，而且建立時間唔早過今次 apply 開始。然後每 10 秒查一次 Ready，最多等 180 秒。Ready 之後先跑第二個帶鎖 plan/apply：`-var backend_traffic_revision=<該 revision>`，計劃必須係 traffic-revision-only，兩個 block 都指住同一個名，百分比、tag `cand`、分配類型 `TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION` 都唔變。唔改做 `LATEST`。第二個 apply 成功，而且只讀查到 100% 同 `cand` 都已經喺嗰個 revision，先開記錄 pull request。
- 新 revision 一直未 Ready、映像唔係今次 pin、或者查詢失敗：流量留喺之前嗰個 revision，工作失敗，唔開記錄 pull request。
- Knob-only、traffic-revision-only、冇改動，或者其他 Terraform 改動，唔會做呢個自動切流量。
- Apply job 一開始、切流量之前、同開記錄 pull request 之前，都會再 `git fetch origin main`。Checkout 必須同時等於今次 run 嘅 `github.sha` 同 `origin/main` 嘅 tip。排隊中嘅舊 SHA、或者批准期間 `main` 又前進咗，都失敗，唔 apply。唔會靜默 rebase，亦唔會改跑一個新過批准 SHA 嘅 tip。
- 記錄 pull request 未合併之前，git 仍然寫住舊 `backend_traffic_revision`，但 state 已經係新 revision。之後嘅官方 apply 如果計劃要把流量由而家 Ready 嘅 revision 拉返去呢個未改嘅 git pin，就係意外回滾，失敗關閉，唔 apply。例外只係今次 commit 本身改咗 `backend_traffic_revision`，而且計劃係孤立嘅 traffic-revision-only（明確回滾或者補切）。檢查係 `ci/check-terraform-plan.py --from-git`：比較 `HEAD^1` 同 `HEAD` 嘅有效 pin（`ci/terraform-ci.tfvars` 有覆蓋就用覆蓋，否則用 `variables.tf` default）。
- 記錄 pull request 唔可以直接推上受保護嘅 `main`。Apply 用 `GITHUB_TOKEN` 開分支 `traffic-record/<revision>` 再開 pull request。`GITHUB_TOKEN` 開嘅 pull request 唔會觸發 `pull_request` 工作流程，所以同一個 token 會 `workflow_dispatch` `.github/workflows/ci.yml`（GitHub 允許 `GITHUB_TOKEN` 觸發 `workflow_dispatch`）。必跑狀態檢查仍然係 job `ci`。呢條路唔新增 secret，亦唔改分支保護。如果倉庫未允許 GitHub Actions 開 pull request，切流量仍然會做，但開 pull request 會失敗；日誌會寫低 revision 名，要人手開同一張記錄 pull request，唔好再跑 apply。
- 記錄 pull request 合併之後，`.github/workflows/official-apply-nudge.yml` 如果確認個 diff 只係 `backend_traffic_revision` 嘅值，留言會寫明唔好再 apply。其他 Terraform 合併仍然係原本嘅 apply 提醒。
- 同一時間只可以有一個 apply。批准前要再跑一次 `terraform plan`，用同一份 `ci/terraform-ci.tfvars`；得同先前審查過嘅計劃一致（仍然係「冇任何改動」，或者只係今次已同意嘅改動），先至可以 apply。比較時只核對資源改動，忽略嘈雜嘅計劃中繼資料。
- 為減少誤觸，dispatch 要輸入確認字 `APPLY`，先會進入 apply 工作；輸入其他字仍然可以跑審查計劃，但唔會 apply。
- 官方 apply 只經 `.github/workflows/apply.yml`：`main`、`workflow_dispatch`、confirm 正好 `APPLY`、GitHub Environment `gcp-apply` 批准。如果 `.github/workflows/official-apply-nudge.yml` 嘅留言或者 `scripts/dispatch-official-apply.sh` 失效，後備係同一個工作流程嘅介面：打開 https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/workflows/apply.yml ，撳 **Run workflow**，分支揀 `main`，將 confirm 設成正好 `APPLY`，喺該次 run 撳 **Review deployments**，揀 `gcp-apply`，再撳 **Approve and deploy**。唔好改為喺手提電腦跑 `terraform apply`。
- 已知、有意保留嘅差距（原文欄位精簡）見 [`UNIFIED_BASELINE.md`](UNIFIED_BASELINE.md)。第一版 CD 唔會順便改呢項。
- 密鑰備份（`secret_backup.tf`、`jobs/secret_backup/backup.py`）只經上面同一條官方 apply。每日香港時間 02:00，只把 `hkparking-internal-api-key` 同 `hkparking-crowd-ip-hash-secret` 嘅 ENABLED 版本寫入獨立桶 `total-velocity-507606-q2-secret-backups`，唔寫入 state snapshot 桶，亦唔改正式服務映像。Apply 同 plan 身份唔會得到密鑰內容讀取，亦唔會得到呢個桶嘅物件權限。開桶同設定桶 IAM、而且唔包含物件讀取嘅窄權限已經授予，唔喺 Terraform 入面，因為 apply 身份改唔到自己嘅專案 IAM。Apply 服務帳戶 `fyp-terraform-apply` 已有自訂角色 `projects/total-velocity-507606-q2/roles/fypTfApplyBackupBuckets`，只得 `storage.buckets.create`、`storage.buckets.get`、`storage.buckets.update`、`storage.buckets.getIamPolicy`、`storage.buckets.setIamPolicy`。Plan 服務帳戶 `fyp-terraform-plan` 已有自訂角色 `projects/total-velocity-507606-q2/roles/fypTfPlanBackupBuckets`，只得 `storage.buckets.get` 同 `storage.buckets.getIamPolicy`。呢兩個角色唔可以再放寬到物件讀取：唔好加 `storage.objects.get`、`storage.objects.list` 或 `storage.objects.create`，亦唔好用 `roles/storage.admin` 或 Editor 代替。plan 同 apply 仍然冇物件讀取。常設人類物件讀取只係而家兩個專案 Owner 嘅 `user:` 成員喺呢個備份桶嘅桶層 `roles/storage.objectViewer`（`user:chowenochcyn@gmail.com`、`user:goo123123jimmy@gmail.com`），2026-11-29 20:52（香港時間）起已經生效。呢兩條 `objectViewer` 而家寫喺 `secret_backup.tf`，只權威於呢個角色，唔覆蓋成個桶政策。呢次源碼改動唔改 live IAM；合併之後要官方 apply，先入 Terraform state。套用之後如果綁定唔見咗，之後嘅官方 apply 會補返。
- **後端日常部署通道（`.github/workflows/deploy-backend.yml`，2026-12-15 起）**：隊友部署 `server/` 改用呢條日常通道，以 `workflow_dispatch` 喺 `main` 觸發（刻意唔設 `environment:`，以配合 GitHub `use_immutable_subject=true` 嘅 OIDC subject 綁定），並使用窄權限 WIF 帳戶 `fyp-backend-deploy`。`action=deploy` 會先以 `--no-traffic --tag=cand` 部署候選修訂並驗證 `/health`，通過後再將 100% 流量同 `cand` 切去新修訂並打上 `deploy/YYYYMMDD-HHMM-<sha7>` 標籤；亦支援 `action=rollback` 30 秒切回指定舊修訂。
- **後端服務與 Terraform 解耦**：`cloud_run.tf` 已對後端服務（`google_cloud_run_v2_service.backend`）嘅 `template[0].containers[0].image` 同 `traffic` 加上 `ignore_changes`，與 `Deploy Backend` 解耦，Terraform `Apply` 唔會再覆蓋線上後端映像或流量。
- **計劃比較過濾與 Apply IAM 白名單更新**：`ci/compare-terraform-plans.py` 已喺 `NOISY_KEYS` 過濾 Cloud Run Job／Service 同 BigQuery 運行時只讀欄位（包括 `execution_count`、`latest_created_execution`、`latest_created_revision`、`latest_ready_revision`、`traffic_statuses`、`num_rows`、`num_bytes`、`num_long_term_bytes`），避免高頻排程觸發 plan drift 誤判；另外，`fyp-terraform-apply` 嘅條件式 `roles/resourcemanager.projectIamAdmin` 白名單已擴展至包含 `roles/bigquery.jobUser`。
- **發佈擁有權（2026-12-27 釐清）**：日常後端映像同流量由 `deploy-backend.yml` 單一擁有；`backend_image_digest` 同 `backend_traffic_revision` 只係 bootstrap pin，唔係線上狀態。`cloud_run.tf` 對映像同 `traffic` 嘅 `ignore_changes` 已經生效，所以一般 `Deploy Backend` 發佈唔需要亦唔會觸發 Terraform apply；要改其他 Cloud Run 旋鈕或 Terraform 管理嘅資源，仍然行官方 apply。

## 5. AI 審查（第一版稍後加，規則先定）

AI 喺 Terraform 計劃出嚟之後、合併進 `main` 之前閱讀拉請求同計劃。第一版以拉請求上嘅審查意見為主。AI 要先用自己嘅文字解釋呢份計劃改咗邊啲資源、邊啲欄位，再對照第 3 節。唔好再用舊嘅「Cloud Run 正式服務只准改映像 digest」立場否決一條已經寫明嘅孤立路徑。

- 計劃解釋清楚，而且只係第 3 節其中一條孤立官方路徑：接受。三條係（1）官方 server digest pin、（2）traffic-revision-only，把每個 traffic block 指去同一個已經 Ready 嘅 revision、（3）knob-only，只改 `backend_secret_reload_ts`（環境變數 `SECRET_RELOAD_TS` 嘅值）、`backend_snapshot_on_demand_refresh_enabled`、`backend_capacity_bootstrap_enabled`、`backend_max_concurrency` 入面一項或者多項。三條要分開，唔可以同一張 pull request，亦唔可以同一份計劃。快樂路徑嘅切流量唔喺 pin pull request 入面；佢發生喺該次官方 apply、Ready 之後。記錄 pull request 如果計劃係冇資源改動，係事後紀錄，唔使第二次 apply。
- 機械檢查容許咗某一條路徑，但拉請求冇解釋點解要改，或者解釋同計劃唔符：阻擋合併。容許唔等於唔使理由。
- 同一份計劃夾雜多於一條路徑，或者改咗該條路徑以外嘅設定：阻擋合併。包括映像同 traffic 一齊改、旋鈕同映像或者 traffic 一齊改、改 traffic 百分比或 tag、改分配類型（包括改去 `LATEST`）、幾個 traffic block 指向唔同 revision、改 CPU、記憶體、`cpu_idle`、ingress、min／max instances、其他環境變數、密鑰、VPC、probe，以及銷毀、取代或新建正式服務。
- 要拆資料擷取、郁到密鑰外殼或映像庫、或者任何 delete／replace：阻擋合併。Delete 唔會因為拉請求有描述就通過；檢查對任何 delete 都失敗關閉。
- 用字、風格、同非安全嘅建議：只出意見，唔卡住合併。

Apply 之後如果再做一次檢查，只係事後預警，唔能自動撤回已經套用嘅改動。示範用、暫時接受但未完成嘅紀錄，以拉請求為準。

## 6. 一次性設定（實作前要備好）

1. 倉庫擁有者開啟 `main` 保護：要 pull request、要指定 CI 檢查通過、唔好直接推上 `main`。
2. 喺 GitHub 建立 `gcp-apply` Environment，寫入指定確認人。
3. 用 Workload Identity Federation（GitHub OIDC 連到 Google Cloud），唔好把服務帳戶金鑰存進 GitHub。CI 計劃用只讀／可以跑 plan 嘅權限；apply 用另外一組更窄、只畀呢個 Environment 用嘅權限。設定步驟見 [WIF_SETUP.md](WIF_SETUP.md)。
4. 落地 `ci/terraform-ci.tfvars`（內容見第 3 節）。`.gitignore` 仍然忽略一般嘅 `*.tfvars`，但會用例外規則把呢份非密鑰檔入庫。本地真正嘅 `terraform.tfvars` 同密鑰檔繼續忽略。

## 7. 建議實作次序

1. 把呢份設計同 `ci/terraform-ci.tfvars` 併入 `main`。（已完成）
2. 完成第 6 節嘅保護、Environment 同雲端身份聯合。（已完成；見 [WIF_SETUP.md](WIF_SETUP.md)）
3. 新增 `.github/workflows/ci.yml`：按第 2、3 節喺 pull request 跑測試同只讀計劃，唔 apply。（已完成）
4. `.github/workflows/apply.yml` 係官方 apply 路徑：只可以由 `main` 以 `workflow_dispatch` 觸發，經 `gcp-apply` 確認後，先再計劃、確認資源改動一致，先至 apply。把程式推上 GitHub 仍然唔會自動 apply。合併後若改動咗計劃輸入，`.github/workflows/official-apply-nudge.yml` 只會喺該 PR 留言提示下一步；`scripts/dispatch-official-apply.sh` 只係由終端機 dispatch 同一個工作流程。兩者都唔會自動 apply。
5. 再加 AI 審查。
6. 之後先設計示範用預覽路徑；正式 Cloud Run、密鑰同映像庫唔好被示範路徑改到。

實作時如果同一張 pull request 既要改正式雲端設定，又只係想試嘢，應該拆開，唔好混進一次正式 apply。
