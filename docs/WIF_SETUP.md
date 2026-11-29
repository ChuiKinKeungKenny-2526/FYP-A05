# Workload Identity Federation 設定（GitHub OIDC → Google Cloud）

呢份文件俾有 Google Cloud IAM 權限嘅同學跟住做，用來讓 GitHub Actions 用 OIDC 換取短暫憑證，跑只讀嘅 `terraform plan`。**唔好**把服務帳戶金鑰（JSON key）存進 GitHub，亦唔好喺倉庫、拉請求或檢查紀錄貼上密鑰內容。

倉庫：https://github.com/ChuiKinKeungKenny-2526/FYP-A05  
專案：`total-velocity-507606-q2`  
區域：`asia-east2`  
Terraform state bucket：`total-velocity-507606-q2-tfstate`（prefix `hkparking`）

呢一步只係建立 **plan 用、只讀** 的身份。正式 `terraform apply` 要用另一組更窄、只限 GitHub Environment `gcp-apply` 嘅身份，稍後先做，而家唔好授權呢個計劃帳戶去 apply。

## 倉庫擁有者要核對或設定嘅事項

以下兩項 **唔可以** 用跑 GitHub Actions 工作流程嘅方式去「順便建立」或覆蓋。如果合併咗會引用 `gcp-apply` 嘅工作流程，一次 run 有機會自動建立一個冇確認人保護嘅 Environment，或者改動已有設定。所以而家倉庫入面只有 pull request 檢查（`.github/workflows/ci.yml`），未有 apply 工作流程；呢份指南所屬嘅 pull request 亦 **唔好** 加入 `apply.yml`。

呢個倉庫喺個人帳號底下。按 [GitHub 說明](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)，個人倉庫嘅 Environment 只可以由擁有者設定。擁有者帳號係 `ChuiKinKeungKenny-2526`。

1. **`main` 分支保護（已經開咗）**  
   用擁有者帳號打開 https://github.com/ChuiKinKeungKenny-2526/FYP-A05/settings/branches 可以核對現況。`main` 嘅經典保護規則已喺 2026-11-29 大約 15:05（香港時間）設定：必須經 pull request、至少一個批准、過時審查會被作廢、唔可以 force push 或刪除呢條分支。`enforce_admins` 仍然係 false，即管理員暫時仲可以繞過。尚未加入必須通過嘅狀態檢查，因為 `.github/workflows/ci.yml` 仲未合入 `main`。等 CI 喺 `main` 之後，可以把必須通過嘅檢查名稱 `ci` 加進去；如果之後團隊想收緊，可以再勾選「Do not allow bypassing the above settings」（即 `enforce_admins`）。而家唔使由頭再建立呢條保護規則。只有推送權限唔夠改呢項。

2. **GitHub Environment `gcp-apply`（已經存在）**  
   用擁有者帳號打開 https://github.com/ChuiKinKeungKenny-2526/FYP-A05/settings/environments 可以核對現況。名稱係 `gcp-apply`，已經開咗 Required reviewers，而且 `prevent_self_review` 為 true。現有確認人係 `ChuiKinKeungKenny-2526`、`YeeHimChow-2526`、`ChancheukMan-2526`、`CobusChan`。唔好再用工作流程去建立或覆蓋佢，亦唔好喺跟住呢份指南時改確認人名單。Environment 已經有確認關卡，但正式 apply 工作流程（例如 `apply.yml`）仍然 **唔好** 喺而家呢個 pull request 加入，呢個係之後先至做嘅檢查點。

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
  --attribute-mapping="google.subject=assertion.sub,attribute.actor=assertion.actor,attribute.repository=assertion.repository,attribute.repository_owner=assertion.repository_owner,attribute.ref=assertion.ref,attribute.workflow_ref=assertion.workflow_ref" \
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
| `GCP_WORKLOAD_IDENTITY_PROVIDER` | `projects/PROJECT_NUMBER/locations/global/workloadIdentityPools/github-pool/providers/github`（換成真實專案編號） |
| `GCP_PLAN_SERVICE_ACCOUNT` | `fyp-terraform-plan@total-velocity-507606-q2.iam.gserviceaccount.com` |

`.github/workflows/ci.yml` 會讀呢兩個變數。專案 ID 已經寫喺入庫嘅 `ci/terraform-ci.tfvars`，唔使再當密鑰處理。

變數未設定之前，任何改到 Terraform／雲端設定、或者改到 `.github/workflows/` 嘅 pull request，計劃檢查都會 **失敗關閉**（唔當跳過）。呢個係設計如此：雲端檔案有改、但計劃跑唔成，檢查必須紅。只改 `docs/` 等說明文件、而且冇改到上述路徑嘅拉請求，唔會向 Google Cloud 要計劃。

設定完成後，喺一張會觸發 `terraform` 工作嘅 pull request 再跑一次檢查，確認只讀計劃可以跑，而且計劃全文同 JSON 會留喺該次檢查紀錄同 `terraform-plan` artifact。

## 6. 稍後先做（而家唔好做）

- 唔好為 apply 另外建立工作流程（例如 `apply.yml`）。`gcp-apply` Environment 已經有 Required reviewers，但加入 apply 工作流程仍然係之後先至做嘅檢查點，唔屬於而家呢個 pull request。
- Apply 身份要比計劃身份更窄，並且只允許嚟自呢個倉庫、而且係 `gcp-apply` 呢個 Environment 嘅工作流程冒認（GitHub OIDC token 有 `environment` 聲明）。呢個帳戶先至應該有寫入／apply 權限同 state lock 權限。
- 把程式推上 GitHub **唔會**、亦 **唔應該** 自動 `terraform apply`。

完整設計見 [CICD_DESIGN.md](CICD_DESIGN.md)。
