# jiance-runtime

呢個資料夾係泊車副駕第一線審查機械人 `parking-review-bot` 嘅運行源碼，用 prefix 放喺產品倉入面，同 `jiance檢測倉/` 並列。

佢**唔係**官方記憶。官方記憶仍然只住喺檢測倉，機械人繼續只讀檢測倉。呢個資料夾亦**唔經**產品 official apply；部署只去獨立審查專案 Project B（`fyp-a05-jiance-review`，地區 `asia-east2`）嘅 Cloud Run 同 Artifact Registry。密鑰只住 Project B Secret Manager，唔入 git。

## 線上映像

2026-12-06 11:20 香港時間，停自動開帖改動已經部署到 Project B，並承接 100% 流量。當時核對到嘅線上映像係：

- 服務：`parking-review-bot`（專案 `fyp-a05-jiance-review`，地區 `asia-east2`）
- 就緒修訂：`parking-review-bot-00027-nw4`（Ready 2026-12-06 11:20:07 HKT），100% 流量
- 映像：`asia-east2-docker.pkg.dev/fyp-a05-jiance-review/review/parking-review:20261206-1119`
- digest：`sha256:989cd0a24123620aa06ff3d66e36a7f2688dc72c173339beb3d7e420f2ccf982`

線上行為同呢份源碼一致：第一線唔再自動開「請審查、準備入 main」論壇帖。人手仍然可以自己用呢個標籤開帖；可選 `GITHUB_TOKEN` 仍然只讀。

舊嘅本機草稿測試並無一併放入，因為有部份同當初對齊嘅線上映像 `parking-review:20261201-2025`（修訂 `parking-review-bot-00026-lzh`）唔一致。

## 自動開審查帖

第一線唔再自動開官方論壇帖「請審查、準備入 main」。五個討論用法照樣回覆。人手仍然可以自己用「請審查、準備入 main」標籤開帖，標籤保留。

可選 `GITHUB_TOKEN` 仍然只讀，只用嚟提高 GitHub 讀取限額。呢個機械人唔會寫 GitHub pull request 評論。

## 本機檢查（唔使 token）

喺呢個資料夾入面：

```sh
export PYTHONPATH=src
python3 -m parking_review smoke
```

冇 `DISCORD_BOT_TOKEN` 就唔會啟動 Discord Gateway。
