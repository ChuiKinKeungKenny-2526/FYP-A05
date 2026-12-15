# 只用於 Project B。唔好把密鑰寫入映像。
# 建置語境係產品倉入面嘅 `jiance-runtime/` 資料夾。
FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY src /app/src
ENV PYTHONPATH=/app/src
ENV MEMORY_SOURCE=github
ENV LLM_PROVIDER=stub

# 只有運行時由 Secret Manager 注入 Discord token，先會啟動 Gateway。
CMD ["python3", "-m", "parking_review", "bot"]
