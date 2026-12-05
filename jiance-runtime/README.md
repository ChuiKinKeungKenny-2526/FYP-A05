# jiance-runtime

呢個資料夾係泊車副駕第一線審查機械人 `parking-review-bot` 嘅運行源碼，用 prefix 放喺產品倉入面，同 `jiance檢測倉/` 並列。

佢**唔係**官方記憶。官方記憶仍然只住喺檢測倉，機械人繼續只讀檢測倉。呢個資料夾亦**唔經**產品 official apply；部署只去獨立審查專案 Project B（`fyp-a05-jiance-review`，地區 `asia-east2`）嘅 Cloud Run 同 Artifact Registry。密鑰只住 Project B Secret Manager，唔入 git。

## 呢一批對齊邊個線上映像

2026-12-06 核對，源碼對齊當時已經運行、而且 100% 流量嘅映像，唔改機械人行為，亦唔喺呢一批部署：

- 服務修訂：`parking-review-bot-00026-lzh`
- 映像：`asia-east2-docker.pkg.dev/fyp-a05-jiance-review/review/parking-review:20261201-2025`
- digest：`sha256:41013a3f82752526b77fdf880bbfeef609eec3350df48d47a64bc02ef1a71ba1`

舊嘅本機草稿測試並無一併放入，因為有部份同呢個線上映像唔一致。

## 本機檢查（唔使 token）

喺呢個資料夾入面：

```sh
export PYTHONPATH=src
python3 -m parking_review smoke
```

冇 `DISCORD_BOT_TOKEN` 就唔會啟動 Discord Gateway。
