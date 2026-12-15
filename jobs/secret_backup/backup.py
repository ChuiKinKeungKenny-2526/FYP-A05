"""Copy enabled Secret Manager versions into the backup bucket.

This source is embedded in the Cloud Run job. It must not contain secret values.
Logs may include success, failure, or skip, plus secret id, version id, state,
object name, and byte size only. Payloads, checksums, tokens, and response
bodies are not logged.

Object names are {secret_id}/{version_id}/{timestamp}. The timestamp is Hong
Kong local time (UTC+8, no daylight saving) so a 02:00 schedule is readable.
Destroyed versions are skipped. Disabled versions are not accessed: Secret
Manager will not return them until they are enabled again, and this job does
not enable, disable, or destroy any version. A disabled version does not by
itself fail the job. A secret with no enabled version fails closed, because
there is nothing that can be backed up. Enabled versions are copied.

A version name must be projects/{project}/secrets/{secret}/versions/{digits}.
The project segment may be the configured project id or an all-digit project
number. Secret Manager list responses use the project number even when the
request used the project id. The secret segment must be the secret being
listed. Aliases such as latest, empty ids, and extra path segments are
rejected. Access still uses the configured project id and the numeric version id.
"""

import base64
import binascii
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone

METADATA_TOKEN_URL = (
    "http://metadata.google.internal/computeMetadata/v1/"
    "instance/service-accounts/default/token"
)
SECRET_API = "https://secretmanager.googleapis.com/v1"
STORAGE_UPLOAD = "https://storage.googleapis.com/upload/storage/v1/b"
ALLOWED_HOSTS = {
    "metadata.google.internal",
    "secretmanager.googleapis.com",
    "storage.googleapis.com",
}
HKT = timezone(timedelta(hours=8))
MAX_BODY = 1024 * 1024
MAX_PAGES = 20

Http = Callable[[str, str, str, bytes | None, dict[str, str] | None], tuple[int, bytes]]


class BackupError(Exception):
    """Failure whose message is safe to log."""


def _crc32c(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0x82F63B78
            else:
                crc >>= 1
    return crc ^ 0xFFFFFFFF


def _check_url(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if host not in ALLOWED_HOSTS:
        raise BackupError("request failed http=0")
    if host == "metadata.google.internal":
        if parts.scheme != "http":
            raise BackupError("request failed http=0")
        return
    if parts.scheme != "https":
        raise BackupError("request failed http=0")


def _read_capped(stream: object, limit: int) -> bytes:
    read = getattr(stream, "read")
    data = read(limit + 1)
    if not isinstance(data, bytes):
        raise BackupError("response was not json")
    if len(data) > limit:
        raise BackupError("response too large")
    return data


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
        raise BackupError(f"request failed http={code}")


_OPENER = urllib.request.build_opener(_NoRedirect)


def default_http(
    method: str,
    url: str,
    token: str,
    body: bytes | None,
    headers: dict[str, str] | None,
) -> tuple[int, bytes]:
    _check_url(url)
    hdrs = {"Accept": "application/json"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    if headers:
        hdrs.update(headers)
    request = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with _OPENER.open(request, timeout=30) as response:
            return response.status, _read_capped(response, MAX_BODY)
    except BackupError:
        raise
    except urllib.error.HTTPError as exc:
        try:
            exc.read(MAX_BODY)
        except Exception:
            pass
        return exc.code, b""
    except urllib.error.URLError:
        raise BackupError("request failed http=0") from None


def _call(
    http: Http,
    method: str,
    url: str,
    token: str,
    body: bytes | None,
    headers: dict[str, str] | None,
) -> tuple[int, bytes]:
    _check_url(url)
    return http(method, url, token, body, headers)


def _ok(status: int) -> bool:
    return 200 <= status < 300


def _parse_object(raw: bytes) -> dict:
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise BackupError("response was not json") from None
    if not isinstance(parsed, dict):
        raise BackupError("response was not json")
    return parsed


def _require(value: str, label: str, pattern: str) -> str:
    if re.fullmatch(pattern, value) is None:
        raise BackupError(f"invalid {label}")
    return value


def _stamp(now: datetime) -> str:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(HKT).strftime("%Y%m%dT%H%M%S+0800")


def fetch_token(http: Http) -> str:
    status, raw = _call(
        http,
        "GET",
        METADATA_TOKEN_URL,
        "",
        None,
        {"Metadata-Flavor": "Google"},
    )
    if not _ok(status):
        raise BackupError(f"metadata token failed http={status}")
    try:
        parsed = _parse_object(raw)
        token = parsed["access_token"]
    except (BackupError, KeyError, TypeError):
        raise BackupError("metadata token response was unusable") from None
    if not isinstance(token, str) or not token:
        raise BackupError("metadata token response was unusable")
    return token


def _parse_version_name(name: str, project: str, secret: str) -> str:
    """Return the numeric version id from a Secret Manager version resource name.

    Accept only projects/{project}/secrets/{this secret}/versions/{digits}.
    The project segment is the configured project id or an all-digit project
    number. Any other project string, a different secret, or a non-numeric
    version segment (including latest and path segments) is rejected.
    """
    match = re.fullmatch(
        r"^projects/(?:" + re.escape(project) + r"|[0-9]+)/secrets/"
        + re.escape(secret)
        + r"/versions/([0-9]+)$",
        name,
    )
    if match is None:
        raise BackupError(f"unexpected version id secret={secret}")
    return match.group(1)


def _list_versions(http: Http, token: str, project: str, secret: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    page = ""
    for _ in range(MAX_PAGES):
        url = f"{SECRET_API}/projects/{project}/secrets/{secret}/versions?pageSize=100"
        if page:
            url += "&pageToken=" + urllib.parse.quote(page, safe="")
        status, raw = _call(http, "GET", url, token, None, None)
        if not _ok(status):
            raise BackupError(f"list versions failed secret={secret} http={status}")
        try:
            parsed = _parse_object(raw)
        except BackupError:
            raise BackupError(f"list versions failed secret={secret} http={status}") from None
        versions = parsed.get("versions") or []
        if not isinstance(versions, list):
            raise BackupError(f"list versions failed secret={secret} http={status}")
        for item in versions:
            if not isinstance(item, dict):
                raise BackupError(f"list versions failed secret={secret} http={status}")
            state = item.get("state")
            name = item.get("name")
            if state == "DESTROYED":
                continue
            if state not in ("ENABLED", "DISABLED") or not isinstance(name, str):
                raise BackupError(f"unexpected version state secret={secret}")
            version_id = _parse_version_name(name, project, secret)
            found.append((version_id, state))
        next_page = parsed.get("nextPageToken") or ""
        if not isinstance(next_page, str):
            raise BackupError(f"list versions failed secret={secret} http={status}")
        if not next_page:
            return found
        page = next_page
    raise BackupError(f"list versions failed secret={secret} http=0")


def _parse_crc32c(value: object) -> int:
    """Parse SecretPayload.dataCrc32c as a uint32.

    AccessSecretVersion encodes the CRC32C as an int64 decimal string (the
    value can be downconverted to uint32). A JSON number is accepted as well.
    Missing callers are handled separately. Unparseable and out-of-range
    values fail closed, and the field value is not included in the error.
    """
    if isinstance(value, bool):
        raise BackupError("access payload checksum invalid")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value):
        try:
            parsed = int(value)
        except ValueError:
            raise BackupError("access payload checksum invalid") from None
    else:
        raise BackupError("access payload checksum invalid")
    if parsed < 0 or parsed > 0xFFFFFFFF:
        raise BackupError("access payload checksum invalid")
    return parsed


def _payload_from_access(parsed: dict) -> bytes:
    payload = parsed.get("payload")
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), str):
        raise BackupError("access response missing payload")
    try:
        data = base64.b64decode(payload["data"], validate=True)
    except (ValueError, binascii.Error):
        raise BackupError("access payload was not valid base64") from None
    if "dataCrc32c" not in payload or payload.get("dataCrc32c") in (None, ""):
        raise BackupError("access payload missing checksum")
    expected = _parse_crc32c(payload.get("dataCrc32c"))
    if expected != (_crc32c(data) & 0xFFFFFFFF):
        raise BackupError("access payload checksum mismatch")
    return data


def _verify_upload(raw: bytes, payload: bytes, secret: str, version_id: str, object_name: str) -> None:
    where = f"secret={secret} version={version_id} object={object_name}"
    try:
        meta = _parse_object(raw)
    except BackupError:
        raise BackupError(f"upload verify failed {where}") from None
    if "size" not in meta or not isinstance(meta.get("md5Hash"), str):
        raise BackupError(f"upload verify failed {where}")
    try:
        size = int(meta["size"])
    except (TypeError, ValueError):
        raise BackupError(f"upload verify failed {where}") from None
    if size != len(payload):
        raise BackupError(f"size mismatch {where}")
    expected = base64.b64encode(hashlib.md5(payload).digest()).decode("ascii")
    if meta["md5Hash"] != expected:
        raise BackupError(f"checksum mismatch {where}")


def _backup_one(
    http: Http,
    token: str,
    project: str,
    bucket: str,
    secret: str,
    version_id: str,
    state: str,
    stamp: str,
) -> None:
    access_url = f"{SECRET_API}/projects/{project}/secrets/{secret}/versions/{version_id}:access"
    status, raw = _call(http, "GET", access_url, token, None, None)
    if not _ok(status):
        raise BackupError(f"access failed secret={secret} version={version_id} http={status}")
    try:
        parsed = _parse_object(raw)
        data = _payload_from_access(parsed)
    except BackupError as exc:
        raise BackupError(f"{exc} secret={secret} version={version_id}") from None
    object_name = f"{secret}/{version_id}/{stamp}"
    quoted = urllib.parse.quote(object_name, safe="")
    upload_url = f"{STORAGE_UPLOAD}/{bucket}/o?uploadType=media&name={quoted}"
    status, raw = _call(
        http,
        "POST",
        upload_url,
        token,
        data,
        {"Content-Type": "application/octet-stream", "Cache-Control": "no-store"},
    )
    if not _ok(status):
        raise BackupError(
            f"upload failed secret={secret} version={version_id} object={object_name} http={status}"
        )
    _verify_upload(raw, data, secret, version_id, object_name)
    print(
        f"backup ok secret={secret} version={version_id} state={state} "
        f"object={object_name} bytes={len(data)}",
        flush=True,
    )


def backup_versions(
    *,
    project: str,
    bucket: str,
    secrets: list[str],
    http: Http,
    token: str,
    now: datetime,
) -> list[str]:
    project = _require(project, "project", r"[a-z][a-z0-9-]{4,61}[a-z0-9]")
    bucket = _require(bucket, "bucket", r"[a-z0-9][a-z0-9._-]{1,220}[a-z0-9]")
    stamp = _stamp(now)
    failures: list[str] = []
    for secret in secrets:
        try:
            _require(secret, "secret id", r"[A-Za-z0-9_-]{1,128}")
            versions = _list_versions(http, token, project, secret)
        except BackupError as exc:
            failures.append(str(exc))
            print(f"backup failed: {exc}", flush=True)
            continue
        if not versions:
            message = f"no undestroyed versions secret={secret}"
            failures.append(message)
            print(f"backup failed: {message}", flush=True)
            continue
        saw_enabled = False
        for version_id, state in versions:
            if state == "DISABLED":
                print(
                    f"backup skipped secret={secret} version={version_id} "
                    f"state=DISABLED because it is not accessible",
                    flush=True,
                )
                continue
            if state != "ENABLED":
                message = f"unexpected version state secret={secret}"
                failures.append(message)
                print(f"backup failed: {message}", flush=True)
                continue
            saw_enabled = True
            try:
                _backup_one(http, token, project, bucket, secret, version_id, state, stamp)
            except BackupError as exc:
                failures.append(str(exc))
                print(f"backup failed: {exc}", flush=True)
        if not saw_enabled:
            message = f"no enabled versions secret={secret}"
            failures.append(message)
            print(f"backup failed: {message}", flush=True)
    return failures


def _secret_ids(raw: str) -> list[str]:
    secrets: list[str] = []
    seen: set[str] = set()
    for item in raw.split(","):
        secret = item.strip()
        if secret and secret not in seen:
            seen.add(secret)
            secrets.append(secret)
    return secrets


def main(
    environ: Mapping[str, str] | None = None,
    http: Http | None = None,
    now: datetime | None = None,
    token: str | None = None,
) -> int:
    env = environ if environ is not None else os.environ
    project = (env.get("PROJECT_ID") or "").strip()
    bucket = (env.get("BACKUP_BUCKET") or "").strip()
    secrets = _secret_ids(env.get("SECRET_IDS") or "")
    if not project or not bucket or not secrets:
        print(
            "backup failed: missing PROJECT_ID, BACKUP_BUCKET, or SECRET_IDS",
            flush=True,
        )
        return 2
    if http is None:
        http = default_http
    if now is None:
        now = datetime.now(timezone.utc)
    try:
        if token is None:
            token = fetch_token(http)
        failures = backup_versions(
            project=project,
            bucket=bucket,
            secrets=secrets,
            http=http,
            token=token,
            now=now,
        )
    except BackupError as exc:
        print(f"backup failed: {exc}", flush=True)
        return 1
    except Exception as exc:
        print(f"backup failed: unexpected error type={type(exc).__name__}", flush=True)
        return 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
