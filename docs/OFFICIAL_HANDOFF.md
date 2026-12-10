# 官方操作交代

記錄日期：2026-11-29（香港時間）。本文寫喺官方 `main` `74ce714`（pull request #19 合併）之後。下面係已經生效嘅操作事實；備份桶俾兩位專案 Owner 使用者嘅常設物件讀取已於 2026-11-29 20:52（香港時間）生效（見第 3 節）。另一個人或者之後嘅 AI 可以照住做。

呢份係操作交代。完整度仍然見 [`OFFICIAL_STATUS.md`](OFFICIAL_STATUS.md)。統一起點見 [`UNIFIED_BASELINE.md`](UNIFIED_BASELINE.md)。用家功能見 [`USER_FUNCTIONS.md`](USER_FUNCTIONS.md)。[`HANDOFF_SHORT.md`](HANDOFF_SHORT.md)、[`REAL_MODE_HANDOFF.md`](REAL_MODE_HANDOFF.md)、[`../.ai/HANDOFF.md`](../.ai/HANDOFF.md) 同 [`CODE_MAP.md`](CODE_MAP.md) 只作歷史參考，唔再列入 AI 預設讀檔。本文唔改寫官方基準。

公開網址只用 https://github.com/ChuiKinKeungKenny-2526/FYP-A05 。本文冇任何密鑰內容。

## 1. 官方 apply，同留言或腳本失效時嘅後備

推上 GitHub 同合併入 `main` 仍然唔會 apply。

正常路徑：計劃相關嘅 pull request 合併之後（改咗 `*.tf`、`.terraform.lock.hcl`、`ci/terraform-ci.tfvars` 或 `jobs/secret_backup/backup.py`），[`.github/workflows/official-apply-nudge.yml`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/.github/workflows/official-apply-nudge.yml) 會喺該 PR 留言，指向官方 workflow。終端機亦可以執行 `bash scripts/dispatch-official-apply.sh`。操作者要先輸入正好 `APPLY`，腳本先用 `gh` 對官方倉庫 `main` dispatch 同一個工作流程，並印出今次 run 嘅網址。留言同腳本都只係帶人去呢一步。

如果該則留言或者腳本唔工作，就人手開始：

1. 打開 https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/workflows/apply.yml 。
2. 撳 **Run workflow**。
3. 分支揀 `main`。
4. 將 confirm 設成正好 `APPLY`。其他字仍然可以跑審查計劃，但 apply job 唔會開始，頁面亦唔會有 `gcp-apply` 可批准。
5. 喺該次 run 撳 **Review deployments**。
6. 揀 `gcp-apply`。
7. 撳 **Approve and deploy**。

官方 apply 仍然只經 [`.github/workflows/apply.yml`](https://github.com/ChuiKinKeungKenny-2526/FYP-A05/blob/main/.github/workflows/apply.yml)：`main`、`workflow_dispatch`、confirm 正好 `APPLY`、GitHub Environment `gcp-apply` 批准。唔好改為喺手提電腦跑 `terraform apply`。`scripts/dispatch-official-apply.sh` 亦唔可以喺本機跑 `terraform plan` 或 `terraform apply`，亦唔可以跳過 Environment 批准。

映像快樂路徑：人手 build 並 push 去已經存在嘅 `hkparking`，pull request 只改 digest，然後上面呢一次官方 apply。同一次 run 會等新 revision Ready，再切 100% 同 tag `cand`，然後開記錄 pull request。唔好為快樂路徑再開第二張 traffic pull request，亦唔好為記錄 pull request 再跑 apply。回滾仍然可以用只改 `backend_traffic_revision` 嘅 pull request，再跑一次官方 apply。細節見 [`CICD_DESIGN.md`](CICD_DESIGN.md)。

## 2. 合併檢查同收緊咗嘅管理員設定

以下喺 2026-11-29（香港時間）已經生效。

`main` 嘅 classic branch protection：

- 必須嘅 GitHub Actions 狀態檢查係 `ci`。呢個係 app_id `15368`，即 `.github/workflows/ci.yml` 入面彙總 job `ci`。
- `strict` 係 false。
- 必須嘅批准審查數目係 1。
- `dismiss_stale_reviews` 係 true。
- `require_code_owner_reviews` 係 false。
- `require_last_push_approval` 係 false。
- 唔准 force push。
- 唔准刪除分支。
- 必須簽名係關閉。
- `restrictions` 係 null。
- ruleset `28319564` 冇改。

大約 20:29（香港時間）起，`enforce_admins` 係 true。普通合併同管理員合併入 `main` 都要有必須嘅批准審查，同埋通過 `ci`。管理員唔可以繞過呢兩項。

Environment `gcp-apply`（id `28895476687`）：

- `can_admins_bypass` 係 false。管理員唔可以跳過呢個 Environment 嘅批准。
- `prevent_self_review` 係 false。名單上嘅 reviewer 仍然可以批准自己觸發嘅 apply run。
- `deployment_branch_policy` 係 null。
- reviewer 維持 `ChancheukMan-2526`、`ChuiKinKeungKenny-2526`、`CobusChan`、`YeeHimChow-2526`。唔好改呢個名單。

## 3. 密鑰備份同還原

桶：`gs://total-velocity-507606-q2-secret-backups`（`asia-east2`）。物件名係 `{secret id}/{version id}/{香港時間戳}`。

官方密鑰只有兩條：`hkparking-internal-api-key`、`hkparking-crowd-ip-hash-secret`。

第一次成功備份（歷史事實）：2026-11-29 19:07（香港時間），execution `hkparking-secret-backup-hsgtb`。物件：

- `hkparking-internal-api-key/2/20261129T190724+0800`
- `hkparking-crowd-ip-hash-secret/2/20261129T190724+0800`

每個 64 bytes。兩條密鑰嘅 disabled version 1 被跳過，唔喺桶入面。

每日工作仍然係香港時間 02:00，名 `hkparking-secret-backup`。實作見 `jobs/secret_backup/backup.py`。物件內容係該版本嘅密鑰位元組本身（`application/octet-stream`），唔係再包一層 JSON。

2026-11-29 20:52（香港時間）只讀桶政策、唔讀物件，`gs://total-velocity-507606-q2-secret-backups` 正好兩條 binding，冇其他：

- `roles/storage.objectCreator` 俾 `serviceAccount:fyp-secret-backup@total-velocity-507606-q2.iam.gserviceaccount.com`
- `roles/storage.objectViewer` 俾 `user:chowenochcyn@gmail.com` 同 `user:goo123123jimmy@gmail.com`

常設物件 list 同 get 就係呢兩位而家嘅專案 Owner 使用者，只喺呢個備份桶。member 必須係 `user:`，唔好係服務帳戶。Plan 同 apply 服務帳戶仍然冇物件讀取。呢份文件唔改 IAM。

Owner 名單如果變咗，先跑 `gcloud projects get-iam-policy total-velocity-507606-q2`，核對邊啲 `user:` 仍然有 `roles/owner`，再改 `secret_backup.tf` 入面嗰條桶層 `objectViewer` binding，經官方 apply 套用。唔好把專案層級嘅 `roles/owner`、`roles/editor` 或 `roles/viewer` 寫返呢個桶政策。唔好喺專案層級授予 `objectViewer`。唔好用 `roles/storage.admin` 或 Editor。唔好俾 `fyp-terraform-plan`、`fyp-terraform-apply`、應用程式 runtime 服務帳戶，或者備份工作帳戶（除咗現有 `roles/storage.objectCreator`）物件 get、list 或 create。

`secret_backup.tf` 而家分開記錄呢兩條 binding。備份工作帳戶嘅 `roles/storage.objectCreator` 維持原樣。兩位 `user:` 嘅 `roles/storage.objectViewer` 用一條只權威於呢個角色嘅桶層 binding，所以之後嘅官方 apply 唔會整桶覆蓋，亦唔會寫走 `objectCreator`。舊嘅整桶政策資源以 `destroy = false` 脫離 state，官方 apply 唔會刪走已經生效嘅政策。呢張改動本身唔改 live IAM（呢兩條 binding 2026-11-29 20:52 香港時間已經喺桶上）。合併之後仍然要經官方 apply，Terraform state 先包含佢哋。套用之後 Terraform 就係呢兩條 binding 嘅來源；如果唔見咗，之後嘅官方 apply 會補返。唔好用一份新政策覆蓋成個桶。

還原只喺官方密鑰遺失或者需要復原時先做。專案擁有者用自己已經有嘅桶層 `objectViewer`（上述兩位其中一位）。唔好用 plan 或 apply 服務帳戶，亦唔好再加暫時授權。

1. 揀一個物件名。第一次成功備份嘅兩個名見上面。之後嘅物件都跟 `{secret id}/{version id}/{香港時間戳}`。時間戳入面嘅 `+0800` 係物件名本身。要先搵名，只列名：`gcloud storage ls --recursive "gs://total-velocity-507606-q2-secret-backups/hkparking-internal-api-key/"`（另一條密鑰換 secret id）。唔好用 `gcloud storage cat`、`gsutil cat` 或其他會把內容印到終端機嘅指令。
2. 下載那一個物件到 git 工作樹以外嘅本機檔。目的地必須係檔案，唔好係 `-`。
3. 用 `gcloud secrets versions add` 把呢個檔原樣加做**現有**密鑰外殼嘅新版本。專案係 `total-velocity-507606-q2`。唔好先 base64，唔好再包一層，唔好打開個檔。
4. 確認新版本嘅 state 係 `ENABLED`。用 `gcloud secrets versions list` 或 `gcloud secrets versions describe`，唔好用 `gcloud secrets versions access`。
5. 刪除本機檔。確認失敗都要先刪除個檔，先至停低。
6. 唔好喺聊天、pull request、Terraform 或文件貼上或印出密鑰內容。
7. 唔好重建密鑰外殼，亦唔好重建 Artifact Registry 嚟還原一條密鑰。

跳過 DISABLED 版本嘅政策生效之後，DISABLED 版本冇備份，桶入面可能冇佢哋。唔好為咗複製而先 enable 一個 DISABLED 版本。

本機檔放喺倉庫外面。下面用已經生效嘅桶層 `objectViewer` 下載同加版本；物件名同密鑰 id 換成你要還原嗰一個，例子用第一次備份嘅 API 密鑰物件。正式服務嘅 `secret_key_ref.version` 係 `latest`（`cloud_run.tf`）。呢個步驟只加版本，唔開新修訂，亦唔改 `backend_secret_reload_ts`。呢段指令唔改桶 IAM。

```bash
umask 077
restore_file="$(mktemp "${TMPDIR:-/tmp}/hkparking-secret-restore.XXXXXX")"
repo_root="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [[ -n "${repo_root}" && "${restore_file}" == "${repo_root}"* ]]; then
  rm -f "${restore_file}"
  printf '%s\n' 'error: restore file is inside the git checkout' >&2
else
  (
    trap 'rm -f "${restore_file}"' EXIT
    secret_id="hkparking-internal-api-key"
    object_name="hkparking-internal-api-key/2/20261129T190724+0800"
    gcloud storage cp \
      "gs://total-velocity-507606-q2-secret-backups/${object_name}" \
      "${restore_file}"
    gcloud secrets versions add "${secret_id}" \
      --project="total-velocity-507606-q2" \
      --data-file="${restore_file}"
    gcloud secrets versions list "${secret_id}" \
      --project="total-velocity-507606-q2" \
      --format="table(name,state)"
  )
fi
```

`versions list` 只顯示版本名同 state。新版本那一行必須係 `ENABLED`。清單或 `versions describe --format='value(state)'` 都唔會印出密鑰內容。上面個程式會刪本機檔；中途失敗都一樣，trap 會刪檔。

## 4. 備份工作嘅格式規則

呢節俾操作者同之後改 `jobs/secret_backup/backup.py` 嘅人。驗證要保持失敗關閉。

Secret Manager 版本資源名係 `projects/{project}/secrets/{secret}/versions/{digits}`。

- `{project}` 可以係專案 id `total-velocity-507606-q2`，亦可以係全數字專案編號 `883749621896`。列出版本時，即使請求用專案 id，回應都可以係專案編號。
- `{secret}` 必須等於而家處理緊嗰條密鑰 id。
- `{digits}` 必須係數字版本 id。
- 拒絕別名，包括 `latest`、空 id，同多出嚟嘅路徑段。

存取版本時仍然用設定入面嘅專案 id 同數字版本 id。

REST JSON 入面 `payload.dataCrc32c` 係 int64 十進位字串，可以安全收窄成 uint32。佢唔係 4 bytes 嘅 base64。JSON 數字亦可以解析。缺值、解析唔到、超出 `0` 至 `4294967295`、或者同內容嘅 CRC32C 唔符，都要失敗關閉。錯誤日誌唔好帶 checksum 本身、密鑰內容或回應 body。

版本狀態：

- `DISABLED`：寫清楚嘅 skip 日誌，而家係 `backup skipped secret={secret id} version={version id} state=DISABLED because it is not accessible`。唔好為咗複製而自動 enable。
- 一條密鑰冇任何 `ENABLED` 版本：失敗。而家嘅失敗句係 `no enabled versions secret={secret id}`。
- `DESTROYED`：唔備份。

日誌可以有成功、失敗或 skip，以及 secret id、version id、state、物件名同位元組數。

## 5. 計劃／apply 對備份桶嘅桶層角色

呢兩項已經授予，而且唔喺 Terraform。apply 身份改唔到自己嘅專案 IAM，所以唔好把呢兩個自訂角色寫返入 Terraform 去「補齊」。

Apply 服務帳戶 `fyp-terraform-apply` 有自訂角色 `projects/total-velocity-507606-q2/roles/fypTfApplyBackupBuckets`，只得：

- `storage.buckets.create`
- `storage.buckets.get`
- `storage.buckets.update`
- `storage.buckets.getIamPolicy`
- `storage.buckets.setIamPolicy`

冇 `storage.objects.get`、`storage.objects.list`、`storage.objects.create`。唔好改用 `roles/storage.admin` 或 Editor。

Plan 服務帳戶 `fyp-terraform-plan` 有自訂角色 `projects/total-velocity-507606-q2/roles/fypTfPlanBackupBuckets`，只得：

- `storage.buckets.get`
- `storage.buckets.getIamPolicy`

冇開桶、更新桶、`setIamPolicy`，亦冇物件權限。

唔好再授予 plan 或 apply 對備份桶嘅物件 get 或 list。備份工作帳戶可以建立物件，唔好再俾佢物件 get 或 list。桶政策唔好寫入專案層級嘅 `roles/owner`、`roles/editor` 或 `roles/viewer`，亦唔好俾 apply、plan 或應用程式 runtime 服務帳戶讀物件。唔好用 `roles/storage.admin` 或 Editor，亦唔好喺專案層級授予 `objectViewer`。常設人類物件讀取係第 3 節嗰兩位而家嘅專案 Owner 使用者、桶層 `roles/storage.objectViewer`，2026-11-29 20:52（香港時間）起已經生效，並且寫喺 `secret_backup.tf`。呢次源碼改動唔改 live IAM；合併後要官方 apply，綁定先入 Terraform state。之後如果唔見咗，官方 apply 會補返同一對 `user:`。唔好覆蓋成個桶政策。
