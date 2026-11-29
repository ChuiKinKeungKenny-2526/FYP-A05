# Workload Identity Federation 設定（GitHub OIDC → Google Cloud）

呢份文件俾有 Google Cloud IAM 權限嘅同學跟住做，用來讓 GitHub Actions 用 OIDC 換取短暫憑證，跑只讀嘅 `terraform plan`。**唔好**把服務帳戶金鑰（JSON key）存進 GitHub，亦唔好喺倉庫、拉請求或檢查紀錄貼上密鑰內容。

倉庫：https://github.com/ChuiKinKeungKenny-2526/FYP-A05  
專案：`total-velocity-507606-q2`  
區域：`asia-east2`  
Terraform state bucket：`total-velocity-507606-q2-tfstate`（prefix `hkparking`）

計劃身份係 **plan 用、只讀** 的。正式 `terraform apply` 用另一組更窄、只限 GitHub Environment `gcp-apply` 嘅身份（見第 6 節）。唔好授權計劃帳戶去 apply。

## 倉庫擁有者要核對或設定嘅事項

以下兩項 **唔可以** 用跑 GitHub Actions 工作流程嘅方式去「順便建立」或覆蓋。如果一次 run 引用咗尚未設好確認人嘅 `gcp-apply` Environment，有機會自動建立一個冇確認人保護嘅 Environment，或者改動已有設定。官方倉庫已經有 pull request 檢查（`.github/workflows/ci.yml`），亦已經有正式 apply 路徑（`.github/workflows/apply.yml`）。`apply.yml` 會引用已經存在、而且有確認人嘅 `gcp-apply` Environment；仍然 **唔好** 用工作流程去建立或覆蓋呢個 Environment。

呢個倉庫喺個人帳號底下。按 [GitHub 說明](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)，個人倉庫嘅 Environment 只可以由擁有者設定。擁有者帳號係 `ChuiKinKeungKenny-2526`。

1. **`main` 分支保護（已經開咗）**  
   用擁有者帳號打開 https://github.com/ChuiKinKeungKenny-2526/FYP-A05/settings/branches 可以核對現況。`main` 嘅經典保護規則已喺 2026-11-29 大約 15:05（香港時間）設定。同日晚上（2026-11-29，香港時間）核實：呢條經典保護而家要求 GitHub Actions 狀態檢查 `ci`（`app_id` 15368，即 `.github/workflows/ci.yml` 入面匯總結果嘅 `ci` job）。`strict` 係 false，合併前唔使先更新到同 `main` 一致。以下各項冇改，仍然同當日下午設定一樣：必須經 pull request；必須批准次數仍然係 1；過時審查仍然會被作廢（`dismiss_stale_reviews` 仍然係 true）；唔使 code owner 審查（`require_code_owner_reviews` 仍然係 false）；唔使最後推送者再批准（`require_last_push_approval` 仍然係 false）；唔可以 force push，亦唔可以刪除呢條分支；必須簽署仍然係關閉；restrictions 仍然係 null。同日大約 20:29（香港時間）再收緊：`enforce_admins` 而家係 true，管理員都要跟上面嘅設定；普通合併同管理員合併都要有必須批准審查，同埋通過狀態檢查 `ci`。倉庫 ruleset `28319564` 冇改。GitHub Environment `gcp-apply` 嘅確認人名單冇改；`can_admins_bypass` 喺同一時間收緊做 false（見下一項）。而家唔使由頭再建立呢條保護規則。只有推送權限唔夠改呢項。

2. **GitHub Environment `gcp-apply`（已經存在）**  
   用擁有者帳號打開 https://github.com/ChuiKinKeungKenny-2526/FYP-A05/settings/environments 可以核對現況。名稱係 `gcp-apply`（id `28895476687`），已經開咗 Required reviewers。`prevent_self_review` 係 false，名單上嘅確認人仍然可以批准自己觸發嘅 apply run。`deployment_branch_policy` 仍然係 null。現有確認人係 `ChuiKinKeungKenny-2526`、`YeeHimChow-2526`、`ChancheukMan-2526`、`CobusChan`。2026-11-29 大約 20:29（香港時間）收緊：`can_admins_bypass` 而家係 false，管理員唔可以跳過 Environment 批准。唔好再用工作流程去建立或覆蓋佢，亦唔好改確認人名單。`.github/workflows/apply.yml` 係官方 apply 路徑，只會喺呢個已有確認關卡嘅 Environment 批准之後先至 apply。

另外，GitHub Actions **repository variables**（下面第 5 節）亦要有權限改倉庫 Actions 設定嘅人先加到；Write 協作者通常加唔到。呢個倉庫而家只有擁有者係 Admin，所以呢一步亦預設由 `ChuiKinKeungKenny-2526` 設定。

## 1. 準備 gcloud

喺已登入、而且對專案 `total-velocity-507606-q2` 有建立服務帳戶同 IAM 綁定權限嘅環境執行：

```bash
PROJECT_ID=total-velocity-507606-q2
gcloud config set project "${PROJECT_ID}"
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"
echo "PROJECT_NUMBER=${PROJECT_NUMBER}"

gcloud services enable \
  iam.googleapis.com \
  iamcredentials.googleapis.com \
  cloudresourcemanager.googleapis.com \
  sts.googleapis.com \
  --project="${PROJECT_ID}"
```

下面建議名稱可以改，但一經寫入 GitHub 變數就要同工作流程一致。

- Workload Identity Pool：`github-pool`
- OIDC provider：`github`
- 計劃服務帳戶：`fyp-terraform-plan`

## 2. 建立 Pool 同 GitHub OIDC provider

```bash
gcloud iam workload-identity-pools create github-pool \
  --project="${PROJECT_ID}" \
  --location=global \
  --display-name="GitHub Actions"

gcloud iam workload-identity-pools providers create-oidc github \
  --project="${PROJECT_ID}" \
  --location=global \
  --workload-identity-pool=github-pool \
  --display-name="GitHub OIDC" \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.actor=assertion.actor,attribute.repository=assertion.repository,attribute.repository_owner=assertion.repository_owner,attribute.ref=assertion.ref,attribute.workflow_ref=assertion.workflow_ref,attribute.environment=assertion.environment" \
  --attribute-condition="assertion.repository=='ChuiKinKeungKenny-2526/FYP-A05'"
```

`attribute-condition` 把呢個 provider 限喺呢一個公開倉庫路徑，避免其他 GitHub 倉庫冒認。

如果 pool 或 provider 已經存在，唔好重複 create。可以改用 `gcloud iam workload-identity-pools describe` / `... providers describe` 核對。

完成後，工作流程要用嘅 provider 資源名稱係：

```text
projects/PROJECT_NUMBER/locations/global/workloadIdentityPools/github-pool/providers/github
```

把上面嘅 `PROJECT_NUMBER` 換成第 1 節印出嚟嘅數字。

## 3. 建立只讀計劃服務帳戶

```bash
gcloud iam service-accounts create fyp-terraform-plan \
  --project="${PROJECT_ID}" \
  --display-name="Read-only Terraform plan for GitHub Actions"

gcloud iam service-accounts add-iam-policy-binding \
  "fyp-terraform-plan@${PROJECT_ID}.iam.gserviceaccount.com" \
  --project="${PROJECT_ID}" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github-pool/attribute.repository/ChuiKinKeungKenny-2526/FYP-A05"
```

呢條綁定只允許「呢個倉庫」經 WIF 冒認呢個服務帳戶，唔好改成對成個 GitHub、或者對任意 pool 成員開放。

## 4. 計劃帳戶嘅 IAM（只讀、盡量收窄）

目標：夠權限讀 Terraform state、刷新現況、跑 `terraform plan`；**唔夠權限** apply、改 IAM、寫入 state、讀密鑰內容。

喺專案層級授予：

```bash
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:fyp-terraform-plan@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/viewer" \
  --condition=None

gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:fyp-terraform-plan@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/iam.securityReviewer" \
  --condition=None
```

- `roles/viewer`：讀大多數被 Terraform 管理嘅資源現況（Cloud Run、Cloud Scheduler、Artifact Registry、Firestore 設定、服務帳戶等）。
- `roles/iam.securityReviewer`：讀 IAM policy。純 `roles/viewer` 通常唔包括 `getIamPolicy`，計劃刷新 `google_project_iam_member`、bucket IAM、Secret／Cloud Run IAM 會失敗。

喺 **Terraform state bucket** 授予物件讀取（專案 Viewer 只夠睇 bucket 中繼資料，唔夠讀 state 物件）：

```bash
gcloud storage buckets add-iam-policy-binding "gs://total-velocity-507606-q2-tfstate" \
  --member="serviceAccount:fyp-terraform-plan@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/storage.objectViewer"
```

CI 嘅計劃用 `terraform plan -lock=false`，所以呢個帳戶 **唔需要** 寫入 state bucket 嘅 lock 物件，亦 **唔應該** 有 `roles/storage.objectAdmin` 或任何可以覆寫 state 嘅角色。`-lock=false` 係為咗保持計劃身份只讀；正式 apply 稍後會用可以加鎖嘅另一個帳戶，而且會再跑一次計劃確認。

### 唔好授予呢個帳戶嘅權限

- `roles/editor`、`roles/owner`，或任何可以 `terraform apply` 嘅寫入角色（例如 `roles/run.admin`、`roles/iam.securityAdmin`、`roles/secretmanager.admin`）
- `roles/secretmanager.secretAccessor`（計劃只管理密鑰外殼，唔需要讀密鑰內容）
- state bucket 嘅 `roles/storage.objectAdmin` / `roles/storage.objectUser` / `roles/storage.admin`
- 之後先至需要嘅 apply 權限；唔好提前加喺呢個計劃帳戶

如果第一次計劃仍然因為某個 `get` / `getIamPolicy` 失敗，再補該資源類型嘅**讀取**角色，並喺拉請求或設定紀錄寫明加咗乜。唔好為求方便改成 Editor。

## 5. 寫入 GitHub Actions 變數（唔係 Secrets）

呢啲值唔係密鑰，應該用 repository **Variables**，唔好放進 Secrets，更唔好寫死金鑰檔。用擁有者帳號打開：

https://github.com/ChuiKinKeungKenny-2526/FYP-A05/settings/variables/actions

新增：

| 名稱 | 值 |
|---|---|
| `GCP_WORKLOAD_IDENTITY_PROVIDER` | `projects/PROJECT_NUMBER/locations/global/workloadIdentityPools/github-pool/providers/github`（換成真實專案編號；官方專案編號係 `883749621896`） |
| `GCP_PLAN_SERVICE_ACCOUNT` | `fyp-terraform-plan@total-velocity-507606-q2.iam.gserviceaccount.com` |
| `GCP_APPLY_SERVICE_ACCOUNT` | `fyp-terraform-apply@total-velocity-507606-q2.iam.gserviceaccount.com` |

`.github/workflows/ci.yml` 會讀呢兩個變數。專案 ID 已經寫喺入庫嘅 `ci/terraform-ci.tfvars`，唔使再當密鑰處理。

變數未設定之前，任何改到 Terraform／雲端設定、或者改到 `.github/workflows/` 嘅 pull request，計劃檢查都會 **失敗關閉**（唔當跳過）。呢個係設計如此：雲端檔案有改、但計劃跑唔成，檢查必須紅。只改 `docs/` 等說明文件、而且冇改到上述路徑嘅拉請求，唔會向 Google Cloud 要計劃。

設定完成後，喺一張會觸發 `terraform` 工作嘅 pull request 再跑一次檢查，確認只讀計劃可以跑，而且計劃全文同 JSON 會留喺該次檢查紀錄同 `terraform-plan` artifact。

## 6. 正式 apply 身份同 `apply.yml`

計劃帳戶仍然只讀，唔好把寫入、apply 或 state lock 權限加喺 `fyp-terraform-plan`。正式 apply 用另一個服務帳戶，而且只允許呢個倉庫、而且係 GitHub Environment `gcp-apply` 嘅工作流程冒認：

- 服務帳戶：`fyp-terraform-apply@total-velocity-507606-q2.iam.gserviceaccount.com`
- 有效嘅 WIF 成員係按 Environment 名稱授權（對應 `attribute.environment=assertion.environment`）：
  `principalSet://iam.googleapis.com/projects/883749621896/locations/global/workloadIdentityPools/github-pool/attribute.environment/gcp-apply`
  GitHub 而家喺 Environment 工作流程發出嘅 OIDC `sub` 會帶擁有者同倉庫嘅數字 ID（例如 `repo:OWNER@ID/REPO@ID:environment:NAME`），所以只綁定舊格式 `principal://.../subject/repo:OWNER/REPO:environment:gcp-apply` **唔足夠**，換 token 會失敗。呢條 principalSet 仍然受 provider 嘅 `attribute-condition` 限制，只得倉庫 `ChuiKinKeungKenny-2526/FYP-A05` 可以用，唔會開放畀其他倉庫。
- Provider 已加上 `attribute.environment=assertion.environment`，但 **唔好** 放寬 `attribute-condition`（仍然限 `ChuiKinKeungKenny-2526/FYP-A05`）。
- GitHub Actions repository variable（唔係 Secret）：`GCP_APPLY_SERVICE_ACCOUNT` = 上面嘅 apply 服務帳戶電郵。設定位置同第 5 節一樣。
- 已授予呢個 apply 帳戶、而且**冇**授予計劃帳戶嘅權限：專案層級 `roles/viewer`、`roles/iam.securityReviewer`、`roles/run.admin`、`roles/cloudscheduler.admin`、`roles/serviceusage.serviceUsageAdmin`、`roles/iam.serviceAccountAdmin`，以及自訂角色 `fypTfApplySecrets`（密鑰外殼同密鑰 IAM，唔包括 `secretmanager.versions.access`）同 `fypTfApplyFirestore`（資料庫／索引／備份排程等中繼資料，唔包括 entity 讀寫）。`roles/resourcemanager.projectIamAdmin` 有條件，只可以增刪 `roles/datastore.user` 同 `roles/aiplatform.user`。Terraform state bucket `gs://total-velocity-507606-q2-tfstate` 只有 `roles/storage.objectAdmin`；快照桶 `gs://total-velocity-507606-q2-state-snapshots` 只有桶層級 `roles/storage.admin`；映像庫 `hkparking` 有庫層級 `roles/artifactregistry.admin`。另外喺 `serverless-app-sa`、`parking-data-ingest`、`parking-ingest-scheduler` 三個執行用服務帳戶加咗 `roles/iam.serviceAccountUser`。呢個帳戶 **冇** `roles/owner`、`roles/editor`、`roles/secretmanager.secretAccessor` 或 `roles/secretmanager.admin`。

官方 apply 路徑係 `.github/workflows/apply.yml`：只接受 `workflow_dispatch`，而且只喺 `main` 執行。把程式推上 GitHub **唔會**、亦 **唔應該** 自動 `terraform apply`。要先喺 dispatch 輸入 `APPLY`，等 `plan` 工作（用計劃身份、唔經 Environment）出審查計劃，再由 `gcp-apply` 確認人批准之後，`apply` 工作先會用 apply 身份再跑一次帶鎖嘅計劃、核對資源改動一致，先至 apply。唔好用工作流程建立或覆蓋 `gcp-apply` Environment。

完整設計見 [CICD_DESIGN.md](CICD_DESIGN.md)。
