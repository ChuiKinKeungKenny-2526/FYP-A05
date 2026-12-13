# 討論機械人部署手冊（Project B `parking-discuss-bot-test`）

呢份手冊俾雲端部署代理／操作人員喺 **Project B（`fyp-a05-jiance-review`，`asia-east2`）** 部署 B 線唯讀 Discord 討論機械人，配合 A 線單向 Webhook。

Discord 伺服器「泊車副駕 官方」用三個普通文字頻道：`#計劃討論`、`#檢查通知`、`#待確認通知`。正式繼續用機械人「泊車副駕 測試」。討論去 `#計劃討論`。要機械人答，就 @ 佢，或者回覆佢之前嘅訊息。`#檢查通知` 喺 CI 失敗時有短通知。`#待確認通知` 只限指定確認人。

---

## 一、強制安全與隔離守則（部署前必讀）

1. **討論機械人係獨立服務，覆蓋對象只限呢個服務**
   - Cloud Run 服務名係 **`parking-discuss-bot-test`**。
   - **絕對唔好覆蓋**線上 `parking-review-bot`，亦唔好修改產品專案 `total-velocity-507606-q2`。
   - 討論機械人只授權 `#計劃討論`。CI 失敗短通知 webhook 指向 `#檢查通知`。擋合併通知 webhook 指向 `#待確認通知`。
2. **Secret Manager 密鑰**
   - Discord Token 放喺 Secret Manager secret **`discord-discuss-bot-test-token`**。
   - **嚴禁**將任何 Bot Token、Webhook URL 或 Secret 真實數值貼入聊天、程式碼、YAML、或者文件。
3. **Discord 最小權限原則**
   - 機械人 **唔好畀 Discord 管理員（Administrator）權限**。
   - 只授權最小權限：**`View Channels`**、**`Send Messages`**、**`Read Message History`**、**`Send Messages in Threads`**。
   - 頻道覆寫只授權 **`#計劃討論`**。
   - 喺 Discord Developer Portal 開啟 **`MESSAGE CONTENT INTENT`**。機械人只會於 `ALLOWED_CHANNEL_IDS` 入面被 @，或者有人回覆佢之前嘅訊息時先回應。@ 同名角色亦算叫佢。
4. **B 線零 GitHub 寫入權限**
   - **唔好**為 `parking-discuss-bot-test` 綁定 `GITHUB_STATUS_TOKEN`、`GITHUB_ISSUES_TOKEN` 或任何 GitHub 寫入權杖。B 線只唯讀公開倉 `ChuiKinKeungKenny-2526/FYP-A05`（`main`）。
5. **現行機械人同頻道**
   - 正式用法係機械人「泊車副駕 測試」，頻道係 `#計劃討論`、`#檢查通知`、`#待確認通知`。

---

## 二、建立監察雲（Project B）Q&A 紀錄 GCS Bucket（零額外 LLM 成本）

Bot 會喺每次成功回覆 Discord 之後，用純 Python 背景非同步寫入一筆 UTF-8 JSON 到 `{prefix}/{YYYY-MM-DD}/{HHMMSS}_{message_id}.json`。**只放 Project B `fyp-a05-jiance-review`（`asia-east2`），絕對唔掂 `total-velocity-507606-q2`。**

```bash
# 1. 設定 Project B（確認唔係產品專案）
gcloud config set project fyp-a05-jiance-review

# 2. 喺 asia-east2 建立私有 GCS Bucket（統一桶層存取 + 防止公開存取）
gcloud storage buckets create gs://fyp-a05-jiance-qa-logs \
  --project=fyp-a05-jiance-review \
  --location=asia-east2 \
  --uniform-bucket-level-access \
  --public-access-prevention

# 3. 只為呢個 Bucket 授予現有 Service Account 最小寫入權限（objectCreator）
gcloud storage buckets add-iam-policy-binding gs://fyp-a05-jiance-qa-logs \
  --member="serviceAccount:parking-review-sa@fyp-a05-jiance-review.iam.gserviceaccount.com" \
  --role="roles/storage.objectCreator"
```

> 若果需要暫時關閉紀錄，將 `QA_LOG_GCS_BUCKET` 留空即可（程式會靜默略過，唔會報錯）。

---

## 三、Secret Manager、映像建置與 Cloud Run 部署指令

### 1. 存入機械人 Token（本機／安全終端機人手輸入，唔好留喺 shell history 或檔案）

```bash
gcloud secrets create discord-discuss-bot-test-token \
  --project=fyp-a05-jiance-review \
  --replication-policy=automatic

# 用 stdin 寫入（勿把真實 token 貼入對話或腳本）
printf '%s' "<PASTE_BOT_TOKEN_MANUALLY>" | \
  gcloud secrets versions add discord-discuss-bot-test-token \
  --project=fyp-a05-jiance-review \
  --data-file=-

gcloud secrets add-iam-policy-binding discord-discuss-bot-test-token \
  --project=fyp-a05-jiance-review \
  --member="serviceAccount:parking-review-sa@fyp-a05-jiance-review.iam.gserviceaccount.com" \
  --role="roles/secretmanager.secretAccessor"
```

### 2. 建置容器映像並部署 `parking-discuss-bot-test`

```bash
# 喺產品倉根目錄下執行（建置語境為 discord-discuss-bot/）
gcloud builds submit discord-discuss-bot \
  --project=fyp-a05-jiance-review \
  --tag=asia-east2-docker.pkg.dev/fyp-a05-jiance-review/review/parking-discuss-bot-test:v1

gcloud run deploy parking-discuss-bot-test \
  --project=fyp-a05-jiance-review \
  --region=asia-east2 \
  --image=asia-east2-docker.pkg.dev/fyp-a05-jiance-review/review/parking-discuss-bot-test:v1 \
  --service-account=parking-review-sa@fyp-a05-jiance-review.iam.gserviceaccount.com \
  --min-instances=1 \
  --max-instances=1 \
  --no-cpu-throttling \
  --no-allow-unauthenticated \
  --set-secrets="DISCORD_BOT_TOKEN=discord-discuss-bot-test-token:latest" \
  --set-env-vars="ALLOWED_CHANNEL_IDS=<PLAN_CHANNEL_ID>,DOCS_REPO=ChuiKinKeungKenny-2526/FYP-A05,DOCS_REF=main,VERTEX_PRIMARY_PROJECT=fyp-a05-jiance-review,VERTEX_STANDBY_PROJECT=fyp-a05-jiance-standby,VERTEX_MODEL=gemini-4-hydrogen,QA_LOG_GCS_BUCKET=fyp-a05-jiance-qa-logs,QA_LOG_GCS_PREFIX=qa-logs,QA_LOG_GCS_PROJECT=fyp-a05-jiance-review"
```

`<PLAN_CHANNEL_ID>` 係 `#計劃討論` 嘅頻道 ID。呢份文件唔寫真實 ID 或 token。

---

## 四、環境變數與 GitHub Repo Secrets 清單

### Cloud Run（`parking-discuss-bot-test`）

| 變數／密鑰 | 來源 | 用途／建議值 |
|---|---|---|
| `DISCORD_BOT_TOKEN` | Secret Manager (`discord-discuss-bot-test-token:latest`) | 機械人「泊車副駕 測試」嘅 Token |
| `ALLOWED_CHANNEL_IDS` | 環境變數 | `#計劃討論` 頻道 ID（逗號分隔） |
| `DOCS_REPO` | 環境變數 | `ChuiKinKeungKenny-2526/FYP-A05` |
| `DOCS_REF` | 環境變數 | `main` |
| `VERTEX_PRIMARY_PROJECT` | 環境變數 | `fyp-a05-jiance-review`（global） |
| `VERTEX_STANDBY_PROJECT` | 環境變數 | `fyp-a05-jiance-standby`（global；429 第二級備援） |
| `VERTEX_MODEL` | 環境變數 | `gemini-4-hydrogen` |
| `QA_LOG_GCS_BUCKET` | 環境變數 | `fyp-a05-jiance-qa-logs`（留空則停用） |
| `QA_LOG_GCS_PREFIX` | 環境變數 | `qa-logs`（預設） |
| `QA_LOG_GCS_PROJECT` | 環境變數 | `fyp-a05-jiance-review` |
| `PORT` | Cloud Run 自動注入 | `8080`（HTTP health check `/healthz`） |

### GitHub Repo Secrets / Variables（A 線單向 Webhook）

| 類型 | 名稱 | 對應頻道 |
|---|---|---|
| Repository Secret | `DISCORD_WEBHOOK_CI_FAIL` | `#檢查通知` Webhook URL |
| Repository Secret | `DISCORD_WEBHOOK_HIGH_RISK` | `#待確認通知` Webhook URL |
| Repository Secret | `DISCORD_GITHUB_LOGIN_MAP` | 4 人 JSON 映射 `{"github_login": "discord_user_id"}`。GitHub Actions 唔接受以 `GITHUB_` 開頭嘅 Secret 名稱，所以密鑰要用呢個名。`ai-explain.yml` 同 `ci-failure-note.yml` 會把呢個 Secret 注入環境變數 `GITHUB_DISCORD_MAP`，程式繼續讀呢個環境變數。 |
| Repository Variable（可選） | `PROJECT_B_STANDBY_ID` | 未確認 GitHub Actions WIF 身份獲授權存取 `fyp-a05-jiance-standby` 前留空，否則撞 429 切換時會中 403 而提早中斷、去唔到 `primary eu` |

---

## 五、驗收

1. **CI 失敗短通知（`#檢查通知`）**
   - 開一張對住 `main` 嘅 pull request，故意令 `ci`（例如 `flutter` 或 `server`）失敗。
   - PR 上保留 `ci-failure-note.yml` 嘅去重留言。GitHub 留言先係紀錄。
   - `#檢查通知` 收到一條短通知，包含 `<@開 PR 隊員>`（或退回 GitHub 帳號名）、PR 標題、PR 連結、失敗檢查名稱。

2. **擋合併通知（`#待確認通知`）**
   - 開一張觸及 `ingestion.tf`（或模擬 `ordinary_high_risk`／`maximum_risk`）嘅 pull request。PR 加上 `needs-confirmer` label。`#待確認通知` 收到 @ 指定確認人、PR 連結，同 3 行廣東話 AI 審查摘要（寫明「呢個係 AI 意見，唔係確認」）。
   - 另開一張觸發 `needs_long_review` 嘅 pull request。「需要長評」唔加 `needs-confirmer`，亦唔推 `#待確認通知`。
   - 模型全掛時，檢查仍然失敗即關閉，`#待確認通知` 仍然收到 PR 連結，唔作摘要。

3. **`#計劃討論` 四類問題同 GCS Q&A 紀錄**
   - 喺 `#計劃討論` 發一句冇 @ 機械人、亦冇回覆機械人嘅訊息，機械人唔答。
   - 喺其他頻道 @ 機械人，機械人唔答。
   - 喺 `#計劃討論` @ 機械人，或者回覆佢之前嘅訊息，實測 4 類問題：
     1. 第 1 級（事實／現況）：直接答重點。
     2. 第 2 級（機制／架構，如兜路扣分、參考剩餘、端雲分工）：自然香港廣東話 350–450 字（白話結論 → 設計原因 → 3 步例子 → 現況與目標分別）。
     3. 第 3 級（方案比較／取捨）：列優缺點及對現況／目標影響。
     4. 第 4 級（開放腦暴）：先對齊硬邊界再俾建議。
   - 有讀檔嘅回覆最尾附上 `📎 參考：檔名1、檔名2`，現況與目標設計分得清楚。
   - `gs://fyp-a05-jiance-qa-logs/qa-logs/{YYYY-MM-DD}/` 有對應 `{HHMMSS}_{message_id}.json`，9 個欄位齊全，唔含任何 Token 或密鑰。
