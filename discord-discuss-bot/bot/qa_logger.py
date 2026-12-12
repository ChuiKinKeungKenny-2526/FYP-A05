"""Zero-LLM-cost background Q&A JSON logger to Project B GCS."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from bot.config import DEFAULT_PROJECT_B, DEFAULT_QA_LOG_PREFIX, assert_not_product_cloud

log = logging.getLogger(__name__)
HK_TZ = timezone(timedelta(hours=8))

GcsUploader = Callable[[str, str, bytes], None]


def now_hk() -> datetime:
    return datetime.now(HK_TZ)


def build_qa_object_name(prefix: str, message_id: str, dt_hk: datetime | None = None) -> str:
    stamp = (dt_hk or now_hk()).astimezone(HK_TZ)
    clean_prefix = (prefix or DEFAULT_QA_LOG_PREFIX).strip().strip("/") or DEFAULT_QA_LOG_PREFIX
    safe_msg = "".join(ch for ch in str(message_id or "msg") if ch.isalnum() or ch in ("-", "_")) or "msg"
    return f"{clean_prefix}/{stamp.strftime('%Y-%m-%d')}/{stamp.strftime('%H%M%S')}_{safe_msg}.json"


def build_qa_record(
    *,
    timestamp_hk: str,
    channel_id: str,
    message_id: str,
    author_id: str,
    question: str,
    answer: str,
    docs_read: list[str],
    model_rung: str,
    latency_ms: int,
) -> dict[str, Any]:
    return {
        "timestamp_hk": timestamp_hk,
        "channel_id": str(channel_id),
        "message_id": str(message_id),
        "author_id": str(author_id),
        "question": question,
        "answer": answer,
        "docs_read": list(docs_read),
        "model_rung": model_rung,
        "latency_ms": int(latency_ms),
    }


def _default_gcs_upload(project: str) -> GcsUploader:
    def _upload(bucket_name: str, object_name: str, payload: bytes) -> None:
        from google.cloud import storage

        client = storage.Client(project=project)
        blob = client.bucket(bucket_name).blob(object_name)
        blob.upload_from_string(payload, content_type="application/json; charset=utf-8")

    return _upload


class GcsQaLogger:
    """Writes one JSON record per Q&A turn to Project B GCS, non-blocking."""

    def __init__(
        self,
        *,
        bucket: str,
        prefix: str = DEFAULT_QA_LOG_PREFIX,
        project: str = DEFAULT_PROJECT_B,
        uploader: GcsUploader | None = None,
    ) -> None:
        clean_bucket = (bucket or "").strip()
        if clean_bucket.startswith("gs://"):
            clean_bucket = clean_bucket[len("gs://") :].split("/", 1)[0]
        self.bucket = assert_not_product_cloud(clean_bucket, "QA_LOG_GCS_BUCKET")
        self.prefix = (prefix or DEFAULT_QA_LOG_PREFIX).strip().strip("/") or DEFAULT_QA_LOG_PREFIX
        self.project = assert_not_product_cloud(project or DEFAULT_PROJECT_B, "QA_LOG_GCS_PROJECT")
        self._uploader = uploader or _default_gcs_upload(self.project)

    @property
    def enabled(self) -> bool:
        return bool(self.bucket)

    def upload(
        self,
        *,
        channel_id: str,
        message_id: str,
        author_id: str,
        question: str,
        answer: str,
        docs_read: list[str],
        model_rung: str,
        latency_ms: int,
        dt_hk: datetime | None = None,
    ) -> str | None:
        if not self.enabled:
            return None
        stamp = (dt_hk or now_hk()).astimezone(HK_TZ)
        object_name = build_qa_object_name(self.prefix, message_id, stamp)
        record = build_qa_record(
            timestamp_hk=stamp.isoformat(),
            channel_id=channel_id,
            message_id=message_id,
            author_id=author_id,
            question=question,
            answer=answer,
            docs_read=docs_read,
            model_rung=model_rung,
            latency_ms=latency_ms,
        )
        payload = json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8")
        self._uploader(self.bucket, object_name, payload)
        return object_name

    async def log_background(self, **kwargs: Any) -> None:
        if not self.enabled:
            return
        try:
            await asyncio.to_thread(self.upload, **kwargs)
        except Exception as exc:
            log.warning("GCS Q&A log failed (%s); Discord reply unaffected", type(exc).__name__)
