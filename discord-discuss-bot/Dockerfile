# Project B (fyp-a05-jiance-review) only. Never bake secrets into this image.
FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY bot /app/bot

ENV PYTHONUNBUFFERED=1
ENV PORT=8080

CMD ["python3", "-m", "bot.main"]
