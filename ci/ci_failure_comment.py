#!/usr/bin/env python3
"""Leave one short pull-request comment when the required check `ci` fails.

The workflow that runs this script lives on the default branch and starts
from workflow_run after the workflow named CI completes. It does not create
a check run, so it is not a required status check and cannot block merging.
The comment is assembled from check results and logs. It does not call a model.

Public text is built only from job conclusions, step names, annotations, and
a few sanitized log lines. Tokens, private keys, credential material, HTTP
bodies, and model usage diagnostics are omitted or redacted.
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

_CI_DIR = str(Path(__file__).resolve().parent)
if _CI_DIR not in sys.path:
    sys.path.insert(0, _CI_DIR)

from discord_webhook import (  # noqa: E402
    format_discord_mention,
    parse_github_discord_map,
    send_discord_webhook,
)

EXPECTED_REPO = "ChuiKinKeungKenny-2526/FYP-A05"
REQUIRED_CHECK = "ci"
TRIGGER_WORKFLOW = "CI"
TRIGGER_PATH = ".github/workflows/ci.yml"
MARKER = "<!-- ci-failure-note -->"
BOT_LOGINS = frozenset({"github-actions[bot]", "github-actions"})
IGNORED_JOBS = frozenset({"high-risk", "ai-explain"})
USER_AGENT = "fyp-a05-ci-failure-note"
LOG_CAP = 1_500_000
_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
_TIME = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?Z$")
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s+")
_META = re.compile(
    r'<!-- ci-failure-note-meta run-id="(\d+)" attempt="(\d+)" started="(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)" -->'
)
_CHECK_RUN = re.compile(r"/check-runs/(\d+)$")
_TOKEN_SHAPES = (
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{16,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{16,}"),
    re.compile(r"ya29\.[A-Za-z0-9_\-]+"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    re.compile(r"\bnpm_[A-Za-z0-9]{20,}\b"),
    re.compile(
        r"(?i)\b(token|password|passwd|secret|api[_-]?key|access_token|refresh_token|client_secret|private_key)\b\s*[=:]\s*\S+"
    ),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]+"),
)
_BLOCKED = (
    "usagemetadata",
    "prompttokencount",
    "candidatestokencount",
    "thoughtstokencount",
    "totaltokencount",
    "begin private",
    "begin rsa",
    "begin openssh",
    "begin certificate",
    "access_token",
    "refresh_token",
    "client_secret",
    "private_key",
    "set-cookie",
    "authorization:",
)

Transport = Callable[[str, str], tuple[int, dict[str, str], bytes]]


class ApiError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(newurl, code, msg, headers, fp)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def log(message: str) -> None:
    text = message if isinstance(message, str) else ""
    if unsafe_public_text(text):
        text = "已略過一條日誌。"
    sys.stdout.write(text + "\n")


def as_int(value: object) -> int | None:
    if isinstance(value, bool) or isinstance(value, float):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str) and value.isdigit() and int(value) > 0:
        return int(value)
    return None


def valid_sha(value: object) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value.strip()) is not None


def normalize_time(value: object) -> str:
    if not isinstance(value, str):
        return ""
    match = _TIME.fullmatch(value.strip())
    if match is None:
        return ""
    return match.group(1) + "Z"


def run_url(run_id: int) -> str:
    return "https://github.com/%s/actions/runs/%s" % (EXPECTED_REPO, run_id)


def safe_job_url(value: object, run_id: int) -> str:
    prefix = "https://github.com/%s/actions/runs/%s/job/" % (EXPECTED_REPO, run_id)
    if not isinstance(value, str) or not value.startswith(prefix):
        return ""
    rest = value[len(prefix) :]
    if rest.isdigit():
        return value
    return ""


def _core_line(line: str) -> str:
    return _TS.sub("", line).strip()


def _secret_left(text: str) -> bool:
    for pattern in _TOKEN_SHAPES:
        if pattern.search(text):
            return True
    return False


def unsafe_public_text(text: str) -> bool:
    if not isinstance(text, str) or not text:
        return False
    lowered = text.lower()
    if any(snippet in lowered for snippet in _BLOCKED):
        return True
    return _secret_left(text)


def _omit_line(text: str) -> bool:
    if not text or len(text) > 300:
        return True
    lowered = text.lower()
    if any(snippet in lowered for snippet in _BLOCKED):
        return True
    if "http/1." in lowered or lowered.startswith("http/"):
        return True
    if "<html" in lowered or "<!doctype" in lowered:
        return True
    if ("https://" in lowered or "http://" in lowered) and (
        "sig=" in lowered or "x-amz-signature" in lowered or "x-goog-signature" in lowered
    ):
        return True
    if re.fullmatch(r"[A-Za-z0-9+/=]{40,}", text):
        return True
    if text.startswith("{") and text.endswith("}") and len(text) > 120:
        return True
    return False


def _redact(text: str) -> str:
    cleaned = text
    for pattern in _TOKEN_SHAPES:
        cleaned = pattern.sub("［已略］", cleaned)
    return cleaned


def prepare_line(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    text = _core_line(raw).replace("<!--", "").replace("-->", "")
    if _omit_line(text):
        return None
    text = text.replace("##[error]", "").replace("::error::", "")
    text = " ".join(text.split())
    text = _redact(text)
    if _omit_line(text) or unsafe_public_text(text):
        return None
    if len(text) > 180:
        text = text[:180] + "…"
    return text or None


def public_lines(lines: list[object], limit: int) -> list[str]:
    kept: list[str] = []
    seen: set[str] = set()
    for raw in lines:
        cleaned = prepare_line(raw)
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        kept.append(cleaned)
        if len(kept) >= limit:
            break
    return kept


def _interesting(line: str) -> bool:
    text = _core_line(line)
    if not text or text.startswith("##[group]") or text.startswith("##[endgroup]"):
        return False
    if "##[error]" in text or "::error::" in text:
        return True
    if text.startswith("E ") or text.startswith("E\t") or text.startswith("FAILED"):
        return True
    if text.startswith("Error:") or " error • " in text or text.startswith("error •"):
        return True
    return False


def select_error_lines(text: str) -> list[str]:
    if not isinstance(text, str) or not text:
        return []
    sample = text[:400_000]
    found: list[str] = []
    for line in sample.splitlines():
        if _interesting(line):
            found.append(line)
            if len(found) >= 20:
                break
    return found


def clean_label(value: object, limit: int = 80) -> str:
    if not isinstance(value, str):
        return ""
    text = value.replace("\n", " ").replace("\r", " ").replace("<!--", "").replace("-->", "")
    for char in ("`", "「", "」", "<", ">"):
        text = text.replace(char, "")
    text = " ".join(text.split())
    if _omit_line(text) or unsafe_public_text(text):
        return ""
    text = _redact(text)
    if not text or _omit_line(text) or unsafe_public_text(text):
        return ""
    if len(text) > limit:
        text = text[:limit] + "…"
    return text


def log_text_from_bytes(raw: bytes) -> str:
    if not raw:
        return ""
    if raw[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                parts: list[str] = []
                total = 0
                for info in archive.infolist():
                    if info.is_dir() or info.file_size > 1_000_000:
                        continue
                    if not info.filename.endswith(".txt"):
                        continue
                    chunk = archive.read(info)
                    total += len(chunk)
                    parts.append(chunk.decode("utf-8", errors="replace"))
                    if total > 400_000:
                        break
                return "\n".join(parts)
        except (zipfile.BadZipFile, OSError):
            return ""
    if b"\0" in raw[:200]:
        return ""
    return raw[:400_000].decode("utf-8", errors="replace")


def safe_log_url(location: object) -> str | None:
    if not isinstance(location, str) or not location:
        return None
    parsed = urllib.parse.urlparse(location.strip())
    if parsed.scheme != "https" or not parsed.hostname:
        return None
    if parsed.username or parsed.password:
        return None
    return location.strip()


def next_log_target(status: int, location: object) -> str | None:
    if status not in (301, 302, 303, 307, 308):
        return None
    return safe_log_url(location)


def fetch_log_bytes(transport: Transport, url: str, token: str) -> bytes:
    status, headers, body = transport(url, "Bearer " + token if token else "")
    if status in (301, 302, 303, 307, 308):
        target = next_log_target(status, _header(headers, "Location"))
        if not target:
            return b""
        status, _headers, body = transport(target, "")
    if status != 200 or not isinstance(body, (bytes, bytearray)):
        return b""
    return bytes(body)


def _header(headers: object, name: str) -> str:
    if not isinstance(headers, dict):
        return ""
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == name.lower() and isinstance(value, str):
            return value
    return ""


def is_required_check(name: object) -> bool:
    return isinstance(name, str) and name.strip() == REQUIRED_CHECK


def required_mode(jobs: object) -> str | None:
    if not isinstance(jobs, list):
        return None
    conclusions: list[object] = []
    for job in jobs:
        if isinstance(job, dict) and is_required_check(job.get("name")):
            conclusions.append(job.get("conclusion"))
    if not conclusions:
        return None
    if "failure" in conclusions:
        return "failure"
    if conclusions and all(item == "success" for item in conclusions):
        return "success"
    return None


def workflow_view(event: object) -> dict[str, Any] | None:
    if not isinstance(event, dict):
        return None
    repository = event.get("repository")
    if isinstance(repository, dict):
        name = repository.get("full_name")
        if name and name != EXPECTED_REPO:
            return None
    run = event.get("workflow_run")
    if not isinstance(run, dict):
        return None
    if run.get("name") != TRIGGER_WORKFLOW or run.get("path") != TRIGGER_PATH:
        return None
    if run.get("event") != "pull_request":
        return None
    run_id = as_int(run.get("id"))
    head = run.get("head_sha")
    if run_id is None or not valid_sha(head):
        return None
    attempt = as_int(run.get("run_attempt")) or 1
    started = normalize_time(run.get("run_started_at")) or normalize_time(run.get("created_at"))
    pulls = run.get("pull_requests")
    return {
        "run_id": run_id,
        "attempt": attempt,
        "started": started,
        "head_sha": str(head).strip().lower(),
        "pull_requests": pulls if isinstance(pulls, list) else [],
    }


def _pr_number(item: object, head_sha: str, *, require_head: bool) -> int | None:
    if not isinstance(item, dict):
        return None
    number = as_int(item.get("number"))
    base = item.get("base") if isinstance(item.get("base"), dict) else {}
    if number is None or base.get("ref") != "main":
        return None
    head = item.get("head") if isinstance(item.get("head"), dict) else {}
    pr_sha = head.get("sha")
    if require_head and isinstance(pr_sha, str) and pr_sha.strip() and pr_sha.strip().lower() != head_sha:
        return None
    return number


def _unique(numbers: list[int]) -> list[int]:
    seen: list[int] = []
    for number in numbers:
        if number not in seen:
            seen.append(number)
        if len(seen) >= 20:
            break
    return seen


def resolve_prs(view: dict[str, Any], api: Any) -> list[int]:
    raw = view["pull_requests"]
    if raw:
        numbers = []
        for item in raw:
            number = _pr_number(item, view["head_sha"], require_head=True)
            if number is not None:
                numbers.append(number)
        return _unique(numbers)
    try:
        fetched = api.pulls_for_commit(view["head_sha"])
    except ApiError:
        return []
    if not isinstance(fetched, list):
        return []
    numbers = []
    for item in fetched:
        number = _pr_number(item, view["head_sha"], require_head=False)
        if number is not None:
            numbers.append(number)
    return _unique(numbers)


def _check_run_id(job: dict[str, Any]) -> int | None:
    url = job.get("check_run_url")
    if not isinstance(url, str):
        return None
    match = _CHECK_RUN.search(url)
    if match is None:
        return None
    return int(match.group(1))


def _failed_steps(job: dict[str, Any]) -> list[str]:
    steps = job.get("steps") if isinstance(job.get("steps"), list) else []
    names: list[str] = []
    fallback: list[str] = []
    for step in steps:
        if not isinstance(step, dict) or step.get("conclusion") != "failure":
            continue
        label = clean_label(step.get("name"))
        if not label:
            continue
        fallback.append(label)
        if not label.lower().startswith("post "):
            names.append(label)
    chosen = names or fallback
    return chosen[:4]


def detail_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    failed: list[dict[str, Any]] = []
    required: list[dict[str, Any]] = []
    for job in jobs:
        if job.get("conclusion") != "failure":
            continue
        name = job.get("name")
        if isinstance(name, str) and name.strip() in IGNORED_JOBS:
            continue
        if is_required_check(name):
            required.append(job)
        else:
            failed.append(job)
    return (failed or required)[:6]


def collect_evidence(api: Any, jobs: list[dict[str, Any]], run_id: int) -> tuple[list[str], list[str], str]:
    bullets: list[str] = []
    raw_lines: list[object] = []
    job_url = ""
    for job in detail_jobs(jobs):
        label = clean_label(job.get("name")) or "名稱已略"
        steps = _failed_steps(job)
        if steps:
            bullets.append("工作 `%s` 失敗，步驟「%s」" % (label, "」、「".join(steps)))
        else:
            bullets.append("工作 `%s` 失敗" % label)
        if not job_url:
            job_url = safe_job_url(job.get("html_url"), run_id)
        check_id = _check_run_id(job)
        if check_id is not None:
            try:
                messages = api.list_annotations(check_id)
            except ApiError:
                messages = []
            if isinstance(messages, list):
                for message in messages:
                    if isinstance(message, str):
                        raw_lines.extend(message.splitlines())
        job_id = job.get("id")
        if isinstance(job_id, int):
            try:
                text = api.read_job_log(job_id)
            except ApiError:
                text = ""
            if isinstance(text, str) and text:
                raw_lines.extend(select_error_lines(text))
    if not bullets:
        bullets.append("未能安全咁寫低邊個步驟失敗。")
    return bullets, public_lines(raw_lines, 4), job_url


def meta_line(run_id: int, attempt: int, started: str) -> str:
    stamp = started if _TIME.fullmatch(started) else "1970-01-01T00:00:00Z"
    safe_attempt = attempt if isinstance(attempt, int) and attempt > 0 else 1
    return '<!-- ci-failure-note-meta run-id="%s" attempt="%s" started="%s" -->' % (
        run_id,
        safe_attempt,
        stamp,
    )


def parse_meta(body: str) -> tuple[str, int] | None:
    match = _META.search(body or "")
    if match is None:
        return None
    return match.group(3), int(match.group(2))


def existing_is_newer(body: str, started: str, attempt: int) -> bool:
    parsed = parse_meta(body)
    if parsed is None:
        return False
    old_started, old_attempt = parsed
    # Match meta_line: a missing timestamp is stored as the epoch, so two
    # undated runs still compare by attempt instead of the older note
    # looking newer than an empty string.
    new_started = started if _TIME.fullmatch(started or "") else "1970-01-01T00:00:00Z"
    if old_started != new_started:
        return old_started > new_started
    return old_attempt > attempt


def our_comment(comments: object) -> dict[str, Any] | None:
    if not isinstance(comments, list):
        return None
    found: list[dict[str, Any]] = []
    for item in comments:
        if not isinstance(item, dict):
            continue
        user = item.get("user") if isinstance(item.get("user"), dict) else {}
        login = user.get("login") or ""
        body = item.get("body") or ""
        if login in BOT_LOGINS and isinstance(body, str) and body.lstrip().startswith(MARKER):
            found.append(item)
    if not found:
        return None

    def sort_key(item: dict[str, Any]) -> int:
        number = item.get("id")
        return number if isinstance(number, int) else 10**18

    found.sort(key=sort_key)
    return found[0]


def render_comment(
    *,
    mode: str,
    run_id: int,
    attempt: int,
    started: str,
    head_sha: str,
    bullets: list[str],
    summary: list[str],
    job_url: str,
) -> str:
    short = head_sha[:12]
    lines = [
        MARKER,
        meta_line(run_id, attempt, started),
        "",
    ]
    if mode == "success":
        lines.extend(
            [
                "必需要求嘅檢查 `ci` 已經通過。",
                "",
                "頭：`%s`" % short,
                "",
                "記錄：%s" % run_url(run_id),
                "",
                "之前嘅失敗說明唔再代表而家。如果唔清楚，可以問指定確認人。",
            ]
        )
    else:
        lines.extend(["必需要求嘅檢查 `ci` 失敗。", "", "頭：`%s`" % short, "", "邊度失敗："])
        for bullet in bullets[:6]:
            lines.append("- %s" % bullet)
        if summary:
            lines.extend(["", "摘要："])
            for item in summary[:4]:
                lines.append("- %s" % item)
        lines.extend(["", "記錄：%s" % run_url(run_id)])
        if job_url:
            lines.append("工作記錄：%s" % job_url)
        lines.extend(["", "呢段係照檢查結果同日誌寫低，冇用模型。如果唔清楚點修，可以問指定確認人。"])
    return "\n".join(lines) + "\n"


def _plan_action(existing: dict[str, Any] | None, body: str, mode: str, started: str, attempt: int) -> str:
    if not body.lstrip().startswith(MARKER) or unsafe_public_text(body):
        return "refuse"
    if existing is not None:
        current = existing.get("body") or ""
        if isinstance(current, str) and existing_is_newer(current, started, attempt):
            return "skip"
        if current == body:
            return "skip"
        return "update"
    if mode == "success":
        return "skip"
    return "create"


def failed_check_names(jobs: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for job in detail_jobs(jobs):
        label = clean_label(job.get("name"), limit=60)
        if label and label not in seen:
            seen.add(label)
            names.append(label)
    return names or [REQUIRED_CHECK]


def build_ci_failure_webhook_text(
    *,
    pr_number: int,
    pr_title: str,
    author_login: str,
    failed_checks: list[str],
    mapping: dict[str, str],
) -> str:
    mention = format_discord_mention(author_login, mapping, fallback_label="開 PR 隊員")
    safe_title = clean_label(pr_title, limit=120) or ("PR #%s" % pr_number)
    checks = [clean_label(item, limit=60) for item in failed_checks if clean_label(item, limit=60)]
    checks_text = "、".join(checks[:4]) if checks else REQUIRED_CHECK
    pr_url = "https://github.com/%s/pull/%s" % (EXPECTED_REPO, pr_number)
    lines = [
        "❌ CI 檢查失敗：%s" % mention,
        "PR：#%s %s" % (pr_number, safe_title),
        "連結：%s" % pr_url,
        "失敗檢查：%s" % checks_text,
    ]
    return "\n".join(lines)


def _pr_metadata_for_webhook(api: Any, number: int, event: object) -> tuple[str, str]:
    pr_title = ""
    author_login = ""
    get_pull = getattr(api, "get_pull", None)
    if callable(get_pull):
        try:
            pr = get_pull(number)
        except ApiError:
            pr = None
        if isinstance(pr, dict):
            title_val = pr.get("title")
            if isinstance(title_val, str):
                pr_title = title_val
            user = pr.get("user") if isinstance(pr.get("user"), dict) else {}
            login_val = user.get("login")
            if isinstance(login_val, str):
                author_login = login_val.strip()
    if not author_login and isinstance(event, dict):
        run = event.get("workflow_run") if isinstance(event.get("workflow_run"), dict) else {}
        actor = run.get("actor") if isinstance(run.get("actor"), dict) else {}
        login_val = actor.get("login")
        if isinstance(login_val, str) and login_val.strip() not in BOT_LOGINS:
            author_login = login_val.strip()
    return pr_title, author_login


def notify_ci_failure_discord(
    *,
    event: object,
    api: Any,
    number: int,
    failed_checks: list[str],
    webhook_url: str | None = None,
    raw_map: str | None = None,
    webhook_sender: Callable[[str, str], bool] | None = None,
) -> bool:
    url = (
        os.environ.get("DISCORD_WEBHOOK_CI_FAIL", "")
        if webhook_url is None
        else webhook_url
    ).strip()
    if not url:
        return False
    map_text = os.environ.get("GITHUB_DISCORD_MAP", "") if raw_map is None else raw_map
    mapping = parse_github_discord_map(map_text)
    pr_title, author_login = _pr_metadata_for_webhook(api, number, event)
    text = build_ci_failure_webhook_text(
        pr_number=number,
        pr_title=pr_title,
        author_login=author_login,
        failed_checks=failed_checks,
        mapping=mapping,
    )
    if unsafe_public_text(text):
        log("Webhook 內容唔可以公開，呢次冇傳送。")
        return False
    try:
        if webhook_sender is not None:
            return bool(webhook_sender(url, text))
        return send_discord_webhook(url, text)
    except Exception:
        log("Webhook 傳送唔到（唔影響檢查）。")
        return False


def handle(
    event: object,
    api: Any,
    *,
    webhook_url: str | None = None,
    raw_map: str | None = None,
    webhook_sender: Callable[[str, str], bool] | None = None,
) -> str:
    view = workflow_view(event)
    if view is None:
        log("呢次唔使寫低。")
        return "skip"
    try:
        jobs = api.list_jobs(view["run_id"])
    except ApiError:
        log("讀唔到檢查結果。")
        return "skip"
    mode = required_mode(jobs)
    if mode is None:
        log("呢次唔使寫低。")
        return "skip"
    numbers = resolve_prs(view, api)
    if not numbers:
        log("呢次唔使寫低。")
        return "skip"
    bullets: list[str] = []
    summary: list[str] = []
    job_url = ""
    failed_checks: list[str] = []
    if mode == "failure":
        if not isinstance(jobs, list):
            log("讀唔到檢查結果。")
            return "skip"
        job_dicts = [job for job in jobs if isinstance(job, dict)]
        bullets, summary, job_url = collect_evidence(api, job_dicts, view["run_id"])
        failed_checks = failed_check_names(job_dicts)
    body = render_comment(
        mode=mode,
        run_id=view["run_id"],
        attempt=view["attempt"],
        started=view["started"],
        head_sha=view["head_sha"],
        bullets=bullets,
        summary=summary,
        job_url=job_url,
    )
    if unsafe_public_text(body):
        log("留言內容唔可以公開，呢次冇寫低。")
        return "skip"
    best = "skip"
    rank = {"skip": 0, "refuse": 0, "update": 1, "create": 2}
    for number in numbers:
        action, comment_error = _apply_one_status(
            api, number, body, mode, view["started"], view["attempt"]
        )
        if rank.get(action, 0) > rank.get(best, 0):
            best = action
        if mode == "failure" and (action in ("create", "update") or comment_error):
            notify_ci_failure_discord(
                event=event,
                api=api,
                number=number,
                failed_checks=failed_checks,
                webhook_url=webhook_url,
                raw_map=raw_map,
                webhook_sender=webhook_sender,
            )
    return best


def _apply_one_status(
    api: Any, number: int, body: str, mode: str, started: str, attempt: int
) -> tuple[str, bool]:
    try:
        comments = api.list_comments(number)
    except ApiError:
        log("留言寫唔到。")
        return "skip", True
    existing = our_comment(comments)
    action = _plan_action(existing, body, mode, started, attempt)
    if action in ("skip", "refuse"):
        if action == "refuse":
            log("留言內容唔可以公開，呢次冇寫低。")
        return "skip", False
    try:
        if action == "update":
            api.update_comment(existing.get("id") if existing else 0, body)
            log("已更新 pull request 留言。")
            return "update", False
        api.create_comment(number, body)
        log("已寫低 pull request 留言。")
        return "create", False
    except ApiError:
        log("留言寫唔到。")
        return "skip", True


def _apply_one(api: Any, number: int, body: str, mode: str, started: str, attempt: int) -> str:
    action, _comment_error = _apply_one_status(api, number, body, mode, started, attempt)
    return action


def _read_capped(response: Any, cap: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while total < cap:
        block = response.read(min(65536, cap - total))
        if not block:
            break
        chunks.append(block)
        total += len(block)
    return b"".join(chunks)


class GitHub:
    def __init__(self, repo: str, token: str):
        if repo != EXPECTED_REPO or not token:
            raise ApiError("config")
        self.repo = repo
        self.token = token
        self._page_next: str | None = None

    @classmethod
    def from_env(cls) -> GitHub | None:
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        token = (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
        if repo != EXPECTED_REPO or not token:
            return None
        return cls(repo, token)

    def _request(self, method: str, url: str, payload: dict[str, Any] | None = None) -> Any:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "api.github.com":
            raise ApiError("host")
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": "Bearer " + self.token,
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": USER_AGENT,
                "Content-Type": "application/json",
            },
        )
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(request, timeout=30) as response:
                raw = _read_capped(response, 2_000_000)
                self._page_next = _next_link(response.headers.get("Link"))
                if not raw:
                    return None
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError:
            self._page_next = None
            raise ApiError("http") from None
        except (urllib.error.URLError, json.JSONDecodeError, UnicodeDecodeError):
            self._page_next = None
            raise ApiError("github") from None

    def _url(self, path: str) -> str:
        return "https://api.github.com" + path

    def _transport(self, url: str, authorization: str) -> tuple[int, dict[str, str], bytes]:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ApiError("host")
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if authorization:
            headers["Authorization"] = authorization
        request = urllib.request.Request(url, headers=headers, method="GET")
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(request, timeout=20) as response:
                return response.status, {}, _read_capped(response, LOG_CAP)
        except urllib.error.HTTPError as exc:
            location = ""
            if exc.headers is not None:
                location = exc.headers.get("Location") or ""
            try:
                exc.close()
            except Exception:
                pass
            header_map = {"Location": location} if location else {}
            return exc.code, header_map, b""
        except urllib.error.URLError:
            raise ApiError("network") from None

    def list_jobs(self, run_id: int) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        url: str | None = self._url("/repos/%s/actions/runs/%s/jobs?per_page=100" % (self.repo, run_id))
        for _ in range(5):
            if not url:
                break
            payload = self._request("GET", url)
            jobs = payload.get("jobs") if isinstance(payload, dict) else None
            if not isinstance(jobs, list):
                raise ApiError("jobs")
            rows.extend(item for item in jobs if isinstance(item, dict))
            url = self._page_next
        return rows

    def pulls_for_commit(self, sha: str) -> list[dict[str, Any]]:
        if not valid_sha(sha):
            return []
        payload = self._request("GET", self._url("/repos/%s/commits/%s/pulls" % (self.repo, sha)))
        if not isinstance(payload, list):
            raise ApiError("pulls")
        return [item for item in payload if isinstance(item, dict)]

    def get_pull(self, number: int) -> dict[str, Any]:
        payload = self._request("GET", self._url("/repos/%s/pulls/%s" % (self.repo, number)))
        if not isinstance(payload, dict):
            raise ApiError("pull")
        return payload

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        url: str | None = self._url("/repos/%s/issues/%s/comments?per_page=100" % (self.repo, number))
        for _ in range(10):
            if not url:
                break
            payload = self._request("GET", url)
            if not isinstance(payload, list):
                raise ApiError("comments")
            rows.extend(item for item in payload if isinstance(item, dict))
            url = self._page_next
        return rows

    def create_comment(self, number: int, body: str) -> dict[str, Any]:
        payload = self._request(
            "POST",
            self._url("/repos/%s/issues/%s/comments" % (self.repo, number)),
            {"body": body},
        )
        if not isinstance(payload, dict):
            raise ApiError("comment")
        return payload

    def update_comment(self, comment_id: int, body: str) -> dict[str, Any]:
        payload = self._request(
            "PATCH",
            self._url("/repos/%s/issues/comments/%s" % (self.repo, comment_id)),
            {"body": body},
        )
        if not isinstance(payload, dict):
            raise ApiError("comment")
        return payload

    def list_annotations(self, check_run_id: int) -> list[str]:
        try:
            payload = self._request(
                "GET",
                self._url("/repos/%s/check-runs/%s/annotations" % (self.repo, check_run_id)),
            )
        except ApiError:
            return []
        if not isinstance(payload, list):
            return []
        messages: list[str] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            message = item.get("message")
            level = item.get("annotation_level")
            if isinstance(message, str) and level in (None, "failure"):
                messages.append(message)
        return messages

    def read_job_log(self, job_id: int) -> str:
        url = self._url("/repos/%s/actions/jobs/%s/logs" % (self.repo, job_id))
        try:
            raw = fetch_log_bytes(self._transport, url, self.token)
        except ApiError:
            return ""
        return log_text_from_bytes(raw)


def _next_link(header: object) -> str | None:
    if not isinstance(header, str) or not header:
        return None
    for part in header.split(","):
        if 'rel="next"' not in part:
            continue
        url = part.split(";", 1)[0].strip().strip("<>").strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme == "https" and parsed.hostname == "api.github.com":
            return url
    return None


def load_event() -> dict[str, Any]:
    path = os.environ.get("EVENT_PATH") or os.environ.get("GITHUB_EVENT_PATH") or ""
    if not path:
        return {}
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        return {}
    return payload


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    if argv is None:
        argv = sys.argv
    args = argv[1:]
    if args == ["--self-test"]:
        return _self_test()
    if args:
        sys.stderr.write("usage: ci_failure_comment.py [--self-test]\n")
        return 2
    try:
        event = load_event()
    except (OSError, json.JSONDecodeError):
        log("讀唔到事件。")
        return 0
    api = GitHub.from_env()
    if api is None:
        log("冇用到 GitHub token，呢次冇寫低。")
        return 0
    try:
        handle(event, api)
    except ApiError:
        log("留言寫唔到。")
    return 0


def _self_test() -> int:
    import io as io_mod
    from contextlib import redirect_stdout
    from pathlib import Path

    failed = 0

    def check(name: str, ok: bool) -> None:
        nonlocal failed
        if ok:
            print("SELF-TEST OK: " + name)
            return
        failed += 1
        print("SELF-TEST FAIL: " + name, file=sys.stderr)

    token = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
    private_key = "-----BEGIN PRIVATE KEY-----"
    key_body = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7"
    usage = "usageMetadata promptTokenCount=30 candidatesTokenCount=12"
    bearer = "Authorization: Bearer ya29.supersecretvalue"
    http_body = '{"access_token":"abc123secretvalue","body":"full-http-body"}'
    jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
    signed = "downloaded https://example.com/a.zip?sig=super-secret-sig-value"
    kept = public_lines(
        [
            "flutter analyze 搵到問題",
            usage,
            private_key,
            key_body,
            bearer,
            http_body,
            jwt,
            signed,
            "request failed token=%s but exit 1" % token,
            "Error: " + ("A" * 500) + token,
        ],
        10,
    )
    kept_text = "\n".join(kept)
    check("sanitizer keeps a plain error", "flutter analyze 搵到問題" in kept_text and "exit 1" in kept_text)
    check(
        "sanitizer drops secrets and diagnostics",
        token not in kept_text
        and "BEGIN PRIVATE" not in kept_text
        and key_body not in kept_text
        and "usageMetadata" not in kept_text
        and "promptTokenCount" not in kept_text
        and "ya29." not in kept_text
        and "abc123secretvalue" not in kept_text
        and "full-http-body" not in kept_text
        and jwt not in kept_text
        and "super-secret-sig-value" not in kept_text
        and not unsafe_public_text(kept_text),
    )
    check("public gate blocks a token", unsafe_public_text(MARKER + "\n" + token + "\n"))

    zip_buf = io_mod.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as archive:
        archive.writestr(
            "job/step.txt",
            "\n".join(
                [
                    "noise token=%s" % token,
                    "2026-12-06T03:00:00.0000000Z ##[error]flutter analyze 搵到問題",
                    "2026-12-06T03:00:01.0000000Z ##[error]" + private_key,
                    "2026-12-06T03:00:02.0000000Z ##[error]" + usage,
                ]
            ),
        )
    zipped = public_lines(select_error_lines(log_text_from_bytes(zip_buf.getvalue())), 4)
    zipped_text = "\n".join(zipped)
    check(
        "zip logs keep the error and drop secrets",
        "flutter analyze 搵到問題" in zipped_text and token not in zipped_text and "BEGIN PRIVATE" not in zipped_text and "usageMetadata" not in zipped_text,
    )

    seen: list[tuple[str, str]] = []

    def transport(url: str, authorization: str) -> tuple[int, dict[str, str], bytes]:
        seen.append((url, authorization))
        if url.endswith("/logs"):
            return 302, {"Location": "https://example.com/a.zip?sig=%s" % token}, b""
        return 200, {}, b"##[error]flutter analyze found an issue\n"

    fetched = fetch_log_bytes(transport, "https://api.github.com/logs", token)
    check(
        "log redirect drops the GitHub token",
        len(seen) == 2
        and seen[0][1] == "Bearer " + token
        and seen[1][1] == ""
        and token not in fetched.decode("utf-8")
        and b"flutter analyze found an issue" in fetched,
    )
    seen.clear()

    def blocked(url: str, authorization: str) -> tuple[int, dict[str, str], bytes]:
        seen.append((url, authorization))
        return 302, {"Location": "http://example.com/a.zip"}, b""

    check(
        "insecure log redirect is not followed",
        fetch_log_bytes(blocked, "https://api.github.com/logs", token) == b"" and len(seen) == 1,
    )

    head = "0123456789abcdef0123456789abcdef01234567"
    other = "abcdefabcdefabcdefabcdefabcdefabcdefabcd"

    def make_event(
        workflow: str,
        path: str,
        event_name: str,
        run_id: int,
        started: str,
        pulls: list[dict[str, Any]] | None,
        *,
        sha: str = head,
        repo: str = EXPECTED_REPO,
        conclusion: str = "failure",
    ) -> dict[str, Any]:
        return {
            "repository": {"full_name": repo},
            "workflow_run": {
                "id": run_id,
                "name": workflow,
                "path": path,
                "event": event_name,
                "conclusion": conclusion,
                "head_sha": sha,
                "run_attempt": 1,
                "run_started_at": started,
                "html_url": "https://evil.example/logs?token=%s" % token,
                "pull_requests": pulls if pulls is not None else [],
            },
        }

    def pr(number: int, sha: str = head, base: str = "main") -> dict[str, Any]:
        return {"number": number, "head": {"sha": sha, "ref": "feature"}, "base": {"ref": base, "sha": other}}

    class FakeApi:
        def __init__(self) -> None:
            self.jobs: list[dict[str, Any]] = []
            self.comments: list[dict[str, Any]] = []
            self.commit_prs: list[dict[str, Any]] = []
            self.annotations: dict[int, list[str]] = {}
            self.logs: dict[int, str] = {}
            self.updates: list[int] = []
            self.list_jobs_error = ""
            self.next_id = 1
            self.commit_calls = 0

        def list_jobs(self, _run_id: int) -> list[dict[str, Any]]:
            if self.list_jobs_error:
                raise ApiError(self.list_jobs_error)
            return list(self.jobs)

        def pulls_for_commit(self, _sha: str) -> list[dict[str, Any]]:
            self.commit_calls += 1
            return list(self.commit_prs)

        def get_pull(self, number: int) -> dict[str, Any]:
            return {"number": number, "title": "測試 PR #%s" % number, "user": {"login": "teammate-a"}}

        def list_comments(self, number: int) -> list[dict[str, Any]]:
            return [dict(item) for item in self.comments if item.get("number") == number]

        def create_comment(self, number: int, body: str) -> dict[str, Any]:
            item = {
                "id": self.next_id,
                "number": number,
                "body": body,
                "user": {"login": "github-actions[bot]"},
            }
            self.next_id += 1
            self.comments.append(item)
            return dict(item)

        def update_comment(self, comment_id: int, body: str) -> dict[str, Any]:
            self.updates.append(comment_id)
            for item in self.comments:
                if item.get("id") == comment_id:
                    item["body"] = body
                    return dict(item)
            raise ApiError("missing")

        def list_annotations(self, check_run_id: int) -> list[str]:
            return list(self.annotations.get(check_run_id, []))

        def read_job_log(self, job_id: int) -> str:
            return self.logs.get(job_id, "")

    def ci_jobs(ci_conclusion: str, extra: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        rows = [
            {
                "id": 4,
                "name": REQUIRED_CHECK,
                "conclusion": ci_conclusion,
                "check_run_url": "https://api.github.com/repos/o/r/check-runs/4",
                "html_url": "https://evil.example/job?token=%s" % token,
                "steps": [{"name": "Aggregate path-filtered results", "conclusion": ci_conclusion}],
            }
        ]
        if extra:
            rows.extend(extra)
        return rows

    flutter_job = {
        "id": 8,
        "name": "flutter",
        "conclusion": "failure",
        "check_run_url": "https://api.github.com/repos/o/r/check-runs/8",
        "html_url": "https://github.com/%s/actions/runs/10/job/8" % EXPECTED_REPO,
        "steps": [
            {"name": "flutter analyze", "conclusion": "failure"},
            {"name": "Post Checkout", "conclusion": "failure"},
        ],
    }
    dirty_log = "\n".join(
        [
            "2026-12-06T03:00:00.0000000Z ##[error]flutter analyze 搵到問題",
            "2026-12-06T03:00:01.0000000Z ##[error]" + private_key,
            "2026-12-06T03:00:02.0000000Z ##[error]" + usage,
            "2026-12-06T03:00:03.0000000Z ##[error]" + bearer,
            "2026-12-06T03:00:04.0000000Z ##[error]" + http_body,
            "plain %s" % token,
        ]
    )

    previous_token = os.environ.get("GH_TOKEN")
    os.environ["GH_TOKEN"] = token
    try:
        fake = FakeApi()
        fake.jobs = ci_jobs("failure", [flutter_job, {"id": 9, "name": "server", "conclusion": "success", "steps": []}])
        fake.logs[8] = dirty_log
        fake.annotations[8] = ["flutter analyze 搵到問題", usage]
        event = make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 10, "2026-12-06T03:00:00Z", [pr(7)])
        first = handle(event, fake)
        body = fake.comments[0]["body"]
        check("ci failure creates one comment", first == "create" and len(fake.comments) == 1)
        check("comment has the marker, check name, and run link", body.lstrip().startswith(MARKER) and "必需要求嘅檢查 `ci` 失敗。" in body and run_url(10) in body)
        check("comment names the failed step and stays public", "flutter analyze" in body and "指定確認人" in body and not unsafe_public_text(body))
        check(
            "comment omits secrets, diagnostics, and untrusted urls",
            token not in body
            and "BEGIN PRIVATE" not in body
            and "usageMetadata" not in body
            and "promptTokenCount" not in body
            and "ya29." not in body
            and "abc123secretvalue" not in body
            and "full-http-body" not in body
            and "evil.example" not in body
            and "需要長評" not in body
            and "Kenny" not in body.replace(EXPECTED_REPO, "")
            and "kenny" not in body.replace(EXPECTED_REPO, ""),
        )
        check("safe job log link is kept", ("https://github.com/%s/actions/runs/10/job/8" % EXPECTED_REPO) in body)

        fake.jobs = ci_jobs(
            "failure",
            [
                {
                    "id": 8,
                    "name": "flutter",
                    "conclusion": "failure",
                    "check_run_url": "https://api.github.com/repos/o/r/check-runs/8",
                    "html_url": "https://github.com/%s/actions/runs/10/job/8" % EXPECTED_REPO,
                    "steps": [{"name": "flutter test", "conclusion": "failure"}],
                }
            ],
        )
        event["workflow_run"]["run_started_at"] = "2026-12-06T03:10:00Z"
        second = handle(event, fake)
        check(
            "later ci failure updates the same comment",
            second == "update" and len(fake.comments) == 1 and fake.updates == [1] and "flutter test" in fake.comments[0]["body"],
        )
        third = handle(event, fake)
        check("identical failure does not add a comment", third == "skip" and len(fake.comments) == 1 and fake.updates == [1])

        pass_event = make_event(
            TRIGGER_WORKFLOW,
            TRIGGER_PATH,
            "pull_request",
            11,
            "2026-12-06T04:00:00Z",
            [pr(7)],
            conclusion="success",
        )
        fake.jobs = ci_jobs("success", [{"id": 8, "name": "flutter", "conclusion": "success", "steps": []}])
        fake.logs[8] = dirty_log
        passed = handle(pass_event, fake)
        passed_body = fake.comments[0]["body"]
        check(
            "later ci success updates the failure note",
            passed == "update"
            and len(fake.comments) == 1
            and "必需要求嘅檢查 `ci` 已經通過。" in passed_body
            and "必需要求嘅檢查 `ci` 失敗。" not in passed_body
            and "flutter analyze" not in passed_body
            and "flutter test" not in passed_body
            and token not in passed_body
            and run_url(11) in passed_body
            and "指定確認人" in passed_body
            and "Kenny" not in passed_body.replace(EXPECTED_REPO, "")
            and "kenny" not in passed_body.replace(EXPECTED_REPO, ""),
        )
        again = handle(pass_event, fake)
        check("identical success does not add a comment", again == "skip" and len(fake.comments) == 1)

        fail_again = make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 12, "2026-12-06T05:00:00Z", [pr(7)])
        fake.jobs = ci_jobs("failure", [flutter_job])
        restored = handle(fail_again, fake)
        check(
            "a newer ci failure replaces the pass note",
            restored == "update" and len(fake.comments) == 1 and "必需要求嘅檢查 `ci` 失敗。" in fake.comments[0]["body"],
        )
    finally:
        if previous_token is None:
            os.environ.pop("GH_TOKEN", None)
        else:
            os.environ["GH_TOKEN"] = previous_token

    quiet = FakeApi()
    quiet.jobs = ci_jobs("success")
    success_only = make_event(
        TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 20, "2026-12-06T03:00:00Z", [pr(7)], conclusion="success"
    )
    check("ci success without a note does not create one", handle(success_only, quiet) == "skip" and quiet.comments == [])

    high = FakeApi()
    high.jobs = [{"id": 1, "name": "high-risk", "conclusion": "failure", "steps": [{"name": "Classify", "conclusion": "failure"}]}]
    high_event = make_event("High risk", ".github/workflows/high-risk.yml", "pull_request", 21, "2026-12-06T03:00:00Z", [pr(7)])
    check("high-risk failure does not comment", handle(high_event, high) == "skip" and high.comments == [] and high.commit_calls == 0)

    explain = FakeApi()
    explain.jobs = [{"id": 2, "name": "explain", "conclusion": "failure", "steps": []}]
    explain.annotations[2] = ["需要長評"]
    explain_event = make_event("AI explain", ".github/workflows/ai-explain.yml", "pull_request", 22, "2026-12-06T03:00:00Z", [pr(7)])
    check("ai-explain failure does not comment", handle(explain_event, explain) == "skip" and explain.comments == [])

    mixed = FakeApi()
    mixed.jobs = ci_jobs(
        "success",
        [
            {
                "id": 3,
                "name": "high-risk",
                "conclusion": "failure",
                "check_run_url": "https://api.github.com/repos/o/r/check-runs/3",
                "steps": [{"name": "Classify", "conclusion": "failure"}],
            }
        ],
    )
    mixed.annotations[3] = ["需要長評"]
    mixed.logs[3] = "##[error]需要長評\n" + token
    mixed_event = make_event(
        TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 23, "2026-12-06T03:00:00Z", [pr(7)], conclusion="success"
    )
    check(
        "a passing ci check is not explained as a failure when high-risk fails",
        handle(mixed_event, mixed) == "skip" and mixed.comments == [],
    )

    other_base = FakeApi()
    other_base.jobs = ci_jobs("failure", [flutter_job])
    other_base.commit_prs = [pr(9)]
    other_event = make_event(
        TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 24, "2026-12-06T03:00:00Z", [pr(8, base="develop")]
    )
    check(
        "a pull request that does not target main is ignored",
        handle(other_event, other_base) == "skip" and other_base.comments == [] and other_base.commit_calls == 0,
    )

    fallback = FakeApi()
    fallback.jobs = ci_jobs("failure", [flutter_job])
    fallback.commit_prs = [pr(9)]
    fallback_event = make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 25, "2026-12-06T03:00:00Z", [])
    check(
        "empty pull_requests falls back to the commit",
        handle(fallback_event, fallback) == "create" and fallback.commit_calls == 1 and fallback.comments[0]["number"] == 9,
    )

    mismatch = FakeApi()
    mismatch.jobs = ci_jobs("failure", [flutter_job])
    mismatch.commit_prs = [pr(7)]
    mismatch_event = make_event(
        TRIGGER_WORKFLOW,
        TRIGGER_PATH,
        "pull_request",
        26,
        "2026-12-06T03:00:00Z",
        [pr(7, sha=other)],
    )
    check("a mismatched head sha is ignored", handle(mismatch_event, mismatch) == "skip" and mismatch.comments == [])

    dispatched = FakeApi()
    dispatched.jobs = ci_jobs("failure", [flutter_job])
    dispatch_event = make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "workflow_dispatch", 27, "2026-12-06T03:00:00Z", [pr(7)])
    check("workflow_dispatch is ignored", handle(dispatch_event, dispatched) == "skip" and dispatched.comments == [])

    wrong_repo = FakeApi()
    wrong_repo.jobs = ci_jobs("failure", [flutter_job])
    wrong_event = make_event(
        TRIGGER_WORKFLOW,
        TRIGGER_PATH,
        "pull_request",
        28,
        "2026-12-06T03:00:00Z",
        [pr(7)],
        repo="other/repo",
    )
    check("another repository is ignored", handle(wrong_event, wrong_repo) == "skip" and wrong_repo.comments == [])

    not_ci = FakeApi()
    not_ci.jobs = [{"id": 5, "name": "ci-extra", "conclusion": "failure", "steps": [{"name": "flutter analyze", "conclusion": "failure"}]}]
    not_ci_event = make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 29, "2026-12-06T03:00:00Z", [pr(7)])
    check("a job that is not named ci does not count", handle(not_ci_event, not_ci) == "skip" and not_ci.comments == [])

    owned = FakeApi()
    owned.jobs = ci_jobs("failure", [flutter_job])
    owned.comments = [
        {"id": 1, "number": 7, "body": "<!-- ai-explain -->\n需要長評\n", "user": {"login": "github-actions[bot]"}},
        {"id": 2, "number": 7, "body": MARKER + "\n人手\n", "user": {"login": "someone"}},
    ]
    owned_event = make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 30, "2026-12-06T03:00:00Z", [pr(7)])
    check("only our bot comment is updated", handle(owned_event, owned) == "create")
    check(
        "ai-explain and human comments stay",
        owned.comments[0]["body"].startswith("<!-- ai-explain -->")
        and "需要長評" in owned.comments[0]["body"]
        and owned.comments[1]["body"] == MARKER + "\n人手\n"
        and owned.comments[2]["body"].lstrip().startswith(MARKER)
        and "需要長評" not in owned.comments[2]["body"],
    )

    stale = FakeApi()
    stale.jobs = ci_jobs("failure", [flutter_job])
    stale.comments = [
        {
            "id": 4,
            "number": 7,
            "body": render_comment(
                mode="success",
                run_id=40,
                attempt=1,
                started="2026-12-06T06:00:00Z",
                head_sha=head,
                bullets=[],
                summary=[],
                job_url="",
            ),
            "user": {"login": "github-actions[bot]"},
        }
    ]
    stale_event = make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 31, "2026-12-06T03:00:00Z", [pr(7)])
    before = stale.comments[0]["body"]
    check(
        "an older run does not overwrite a newer note",
        handle(stale_event, stale) == "skip" and stale.updates == [] and stale.comments[0]["body"] == before,
    )

    undated = FakeApi()
    undated.jobs = ci_jobs("failure", [flutter_job])
    undated_event = make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 51, "", [pr(7)])
    check("a run without a timestamp can still comment", handle(undated_event, undated) == "create")
    undated.jobs = ci_jobs(
        "failure",
        [
            {
                "id": 8,
                "name": "flutter",
                "conclusion": "failure",
                "steps": [{"name": "flutter test", "conclusion": "failure"}],
            }
        ],
    )
    undated_event["workflow_run"]["run_attempt"] = 2
    check(
        "a later undated attempt updates the note",
        handle(undated_event, undated) == "update" and len(undated.comments) == 1 and "flutter test" in undated.comments[0]["body"],
    )

    broken = FakeApi()
    broken.list_jobs_error = token
    broken_event = make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 32, "2026-12-06T03:00:00Z", [pr(7)])
    captured = io_mod.StringIO()
    with redirect_stdout(captured):
        broken_result = handle(broken_event, broken)
    check(
        "an API error does not raise or print a token",
        broken_result == "skip" and broken.comments == [] and token not in captured.getvalue(),
    )

    check("marker is distinct from ai-explain", MARKER != "<!-- ai-explain -->" and "ai-explain" not in MARKER)

    repo = Path(__file__).resolve().parents[1]
    workflow = (repo / ".github" / "workflows" / "ci-failure-note.yml").read_text(encoding="utf-8")
    ci_text = (repo / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    production = Path(__file__).read_text(encoding="utf-8").split("def _self_test", 1)[0]

    def on_block(text: str) -> str:
        lines = text.splitlines()
        start = None
        for index, line in enumerate(lines):
            if line.startswith('"on":') or line.startswith("on:"):
                start = index
                break
        if start is None:
            return ""
        end = len(lines)
        for index in range(start + 1, len(lines)):
            if lines[index] and not lines[index].startswith((" ", "#")):
                end = index
                break
        return "\n".join(lines[start:end])

    trigger = on_block(workflow)
    check(
        "workflow runs from main after CI",
        'workflows: ["CI"]' in trigger
        and "types: [completed]" in trigger
        and "workflow_run:" in trigger
        and "pull_request:" not in trigger
        and "workflow_dispatch" not in workflow
        and "github.ref == 'refs/heads/main'" in workflow
        and "github.event.workflow_run.event == 'pull_request'" in workflow,
    )
    check(
        "workflow cannot block merging or call a model",
        "name: 檢查失敗留言" in workflow
        and "\n  ci:" not in workflow
        and "name: ci" not in workflow
        and "checks: write" not in workflow
        and "actions: write" not in workflow
        and "id-token" not in workflow
        and "pull-requests: write" in workflow
        and "actions: read" in workflow
        and "checks: read" in workflow
        and "contents: read" in workflow
        and "google-github-actions" not in workflow
        and "VERTEX" not in workflow
        and "gemini" not in workflow.lower()
        and "environment:" not in workflow
        and "gcp-apply" not in workflow
        and "apply.yml" not in workflow
        and "GITHUB_STATUS_TOKEN" not in workflow
        and "GITHUB_ISSUES_TOKEN" not in workflow
        and "secrets.DISCORD_WEBHOOK_CI_FAIL" in workflow
        and workflow.count("GITHUB_DISCORD_MAP: ${{ secrets.DISCORD_GITHUB_LOGIN_MAP }}") == 1
        and "secrets.GITHUB_DISCORD_MAP" not in workflow
        and "github.token" in workflow
        and "ref: ${{ github.sha }}" in workflow
        and "persist-credentials: false" in workflow
        and "pull_request.head" not in workflow
        and "cancel-in-progress: false" in workflow
        and "擋" in workflow
        and "挡" not in workflow
        and "解釋檢查失敗" in workflow
        and "檨" not in workflow
        and "jiance-runtime" in workflow
        and "ciance-runtime" not in workflow,
    )
    check(
        "required ci workflow does not gain write permission",
        "python3 ci/ci_failure_comment.py --self-test" in ci_text and "pull-requests:" not in ci_text and "checks: write" not in ci_text,
    )
    blob = production + "\n" + workflow

    def aside(text: str) -> str:
        return text.replace(EXPECTED_REPO, "")

    banned_ok = "Kenny" not in aside(blob) and "kenny" not in aside(blob)
    banned_ok = banned_ok and "Kenny" not in aside(ci_text) and "kenny" not in aside(ci_text)
    for banned in ("副駐", "副駞", "副駖", "副駒", "檨", "挡", "强", "失败", "检查", "这个", "评论", "ciance-runtime"):
        if banned in blob or banned in ci_text:
            banned_ok = False
    check(
        "wording stays traditional and does not name a person",
        banned_ok
        and "指定確認人" in production
        and "vertex" not in production.lower()
        and "gemini" not in production.lower()
        and "aiplatform" not in production.lower()
        and "create_check" not in production
        and "ciance-runtime" not in production,
    )

    wh_sent: list[tuple[str, str]] = []
    wh_api = FakeApi()
    wh_api.jobs = ci_jobs("failure", [flutter_job])
    wh_event = make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 77, "2026-12-06T03:00:00Z", [pr(7)])
    wh_action = handle(
        wh_event,
        wh_api,
        webhook_url="https://discord.com/api/webhooks/123456/secret-token",
        raw_map='{"teammate-a": "987654321098765432"}',
        webhook_sender=lambda u, t: wh_sent.append((u, t)) or True,
    )
    check(
        "ci failure sends short discord webhook with mention, pr link, and failed check",
        wh_action == "create"
        and len(wh_sent) == 1
        and "<@987654321098765432>" in wh_sent[0][1]
        and "https://github.com/%s/pull/7" % EXPECTED_REPO in wh_sent[0][1]
        and "flutter" in wh_sent[0][1],
    )

    wh_miss_sent: list[str] = []
    wh_miss_api = FakeApi()
    wh_miss_api.jobs = ci_jobs("failure", [flutter_job])
    handle(
        wh_event,
        wh_miss_api,
        webhook_url="https://discord.com/api/webhooks/123456/secret-token",
        raw_map='{"other-user": "987654321098765432"}',
        webhook_sender=lambda _u, t: wh_miss_sent.append(t) or True,
    )
    check(
        "ci failure webhook falls back to github login when map misses",
        len(wh_miss_sent) == 1 and "teammate-a" in wh_miss_sent[0] and "<@" not in wh_miss_sent[0],
    )

    wh_fail_api = FakeApi()
    wh_fail_api.jobs = ci_jobs("failure", [flutter_job])

    def broken_sender(_u: str, _t: str) -> bool:
        raise RuntimeError("boom")

    wh_fail_action = handle(
        wh_fail_event := make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 78, "2026-12-06T03:00:00Z", [pr(7)]),
        wh_fail_api,
        webhook_url="https://discord.com/api/webhooks/123456/secret-token",
        raw_map="{}",
        webhook_sender=broken_sender,
    )
    check("ci failure webhook failure is non-blocking", wh_fail_action == "create")

    wh_pass_sent: list[str] = []
    wh_pass_api = FakeApi()
    wh_pass_api.jobs = ci_jobs("success", [{"id": 8, "name": "flutter", "conclusion": "success", "steps": []}])
    wh_pass_api.comments = list(wh_fail_api.comments)
    handle(
        make_event(TRIGGER_WORKFLOW, TRIGGER_PATH, "pull_request", 79, "2026-12-06T04:00:00Z", [pr(7)], conclusion="success"),
        wh_pass_api,
        webhook_url="https://discord.com/api/webhooks/123456/secret-token",
        raw_map="{}",
        webhook_sender=lambda _u, t: wh_pass_sent.append(t) or True,
    )
    check("ci success never triggers failure webhook", wh_pass_sent == [])
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
