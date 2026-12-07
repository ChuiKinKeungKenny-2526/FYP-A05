"""產品倉現況板「待確認」窄路。

第一線真正為指定確認人記下待確認項目之後，先只改
`jiance檢測倉/CURRENT_STATUS.md` 嘅「## 待確認」節（`PEND-###`），
跑官方 `scripts/check_memory_schema.py`（`--root` 係官方記憶資料夾），
再開或更新一張只改呢個檔嘅產品倉 pull request。

呢條路唔係官方確認。指定確認人先至可以用「合 PR #N」合併。
機械人拒絕推送產品倉 `main`，亦拒絕合併。

寫入用 `GITHUB_STATUS_TOKEN`（Secret Manager 名稱 `github-status-token`）。
呢支權杖需要產品倉 `contents:write` 同 `pull_requests:write`。
唔好改用 `github-token` 或 `github-issues-token`。
未設定呢個 token 就略過：唔開 PR、唔寫檔、唔當成確認。

審查模型唔可以呼叫呢條路。只可以由機械人喺程式已經記下待確認之後排程。
"""

from __future__ import annotations

import base64
import contextvars
import json
import logging
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, unquote, urlparse

import yaml

from parking_review.config import (
    DEFAULT_JIANCE_MEMORY_PREFIX,
    DEFAULT_JIANCE_REPO,
    join_memory_path,
    memory_prefix,
    Config,
    secret_from_env,
)

log = logging.getLogger(__name__)

STATUS_BASENAME = "CURRENT_STATUS.md"
STATUS_FILE = join_memory_path(DEFAULT_JIANCE_MEMORY_PREFIX, STATUS_BASENAME)
_status_path: contextvars.ContextVar[str] = contextvars.ContextVar(
    "status_contents_path",
    default=STATUS_FILE,
)
PENDING_SECTION = "待確認"
PENDING_CATEGORY = "待確認"
MARKER = "<!-- status-pending-board -->"
PR_TITLE = "現況板待確認：更新待確認項目"
COMMIT_MESSAGE = "現況板待確認：更新待確認項目"
BLANK_NOTICE = "目前空白。尚未有已提交、等指定確認人處理嘅建議。"
PROTECTED_BRANCHES = frozenset({"main", "master"})
WHO = "第一線"
DEFAULT_AREA = "審查流程"

# 同檢測倉 scripts/check_memory_schema.py 嘅 ALLOWED_AREAS 一致。
ALLOWED_AREAS = (
    "攝取",
    "資料生命週期",
    "Artifact Registry",
    "Cloud Run",
    "API",
    "App",
    "CI/CD",
    "官方記憶",
    "審查流程",
    "Discord",
    "密鑰",
    "Terraform",
    "其他",
)

# 已拍板同其他官方記憶檔。呢條路連同 PACK 戳、CODEOWNERS 都唔寫。
DECIDED_PATHS = frozenset(
    {
        "MASTER_DESIGN.md",
        "EDGE_CASES.md",
        "DECISIONS.md",
        "HARNESS.md",
        "PACK.md",
        "CODEOWNERS",
        "README.md",
        "DISCORD_USAGE.md",
        "REPLY_REFS.md",
        "scripts/check_memory_schema.py",
    }
)

_USER_AGENT = "parking-review-bot/0.1 (status pending board)"
_GITHUB_ACCEPT = "application/vnd.github+json"
_H2_RE = re.compile(r"(?m)^## (?!#)")
_PEND_ID_RE = re.compile(r"(?m)^id:\s*(PEND-\d{3})\s*$")
_REV_RE = re.compile(r"^v(\d+)$")
_FP_RE = re.compile(r"<!--\s*pend-fp:([0-9a-f]{64})\s*-->", re.I)
_VER_RE = re.compile(r"<!--\s*pend-ver:([A-Za-z0-9._-]{1,40})\s*-->")
_BLOCK_RE = re.compile(r"(?ms)^###[^\n]*\n.*?^```\s*$")
_LOCAL_URL_RE = re.compile(r"localhost|127\.0\.0\.1|0\.0\.0\.0", re.I)
_SECRET_RE = re.compile(
    r"(?i)(ghp_[A-Za-z0-9]+|github_pat_[A-Za-z0-9_]+|ya29\.[A-Za-z0-9._\-]+|Bearer\s+\S+)"
)
_TOKEN_QUERY_RE = re.compile(r"(?i)(token|authorization|password|secret)=([^&\s]+)")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_MERGE_RE = re.compile(r"/merges?/?$")
_CONTENTS_RE = re.compile(r"/contents/(.+)$")

SchemaCheck = Callable[[str, str, str], tuple[bool, str]]
Transport = Callable[[str, str, dict[str, Any] | None, str], tuple[int, bytes]]


class StatusPendingRefused(RuntimeError):
    """拒絕寫入。訊息唔可以帶 token，亦唔係確認。"""


class StatusPendingError(RuntimeError):
    """GitHub 或格式檢查失敗。訊息唔可以帶 token，亦唔係確認。"""


@dataclass(frozen=True)
class PendingRecord:
    """程式已經為指定確認人記下嘅一項。唔包含個人名。"""

    fingerprint: str
    short_version: str
    want: str
    impact: str
    usage: str
    links: tuple[str, ...]
    thread_url: str = ""


@dataclass(frozen=True)
class StatusPendingOutcome:
    skipped: bool
    wrote: bool
    reason: str
    pr_number: int = 0
    updated_existing_pr: bool = False
    item_id: str = ""
    confirmed: bool = False

    def __post_init__(self) -> None:
        # 呢條路永遠唔係官方確認，呼叫方唔可以改成已確認。
        object.__setattr__(self, "confirmed", False)


@dataclass(frozen=True)
class _Block:
    start: int
    end: int
    item_id: str
    revision: str
    fingerprint: str
    short_key: str
    data: dict[str, Any]
    raw: str


def status_contents_path(config: Config | None = None) -> str:
    """GitHub contents path of the pending board."""
    if config is None:
        prefix = DEFAULT_JIANCE_MEMORY_PREFIX
    else:
        prefix = config.jiance_memory_prefix
    return join_memory_path(prefix, STATUS_BASENAME)


def status_token() -> str:
    """讀 `GITHUB_STATUS_TOKEN`。

    Secret Manager 名稱仍然係 `github-status-token`。
    呢支權杖需要產品倉 `contents:write` 同 `pull_requests:write`。
    唔讀 `GITHUB_TOKEN`，亦唔讀 `GITHUB_ISSUES_TOKEN`。
    永遠唔好記錄返回值。
    """
    return secret_from_env("GITHUB_STATUS_TOKEN")


def scrub_secret(text: str, secret: str = "") -> str:
    """抹走 token、Bearer 同網址入面嘅憑證。"""
    out = text or ""
    if secret:
        out = out.replace(secret, "［已隱藏］")
    out = _SECRET_RE.sub("［已隱藏］", out)
    out = _TOKEN_QUERY_RE.sub(r"\1=［已隱藏］", out)
    return out


def pending_was_recorded(reply: Any) -> bool:
    """程式真係記下待確認先算。模型一句話、已經入隊列、確認人討論都唔算。"""
    return record_from_reply(reply) is not None


def record_from_reply(reply: Any, event: Any = None) -> PendingRecord | None:
    """由第一線回覆抽出待確認紀錄。未真正記下就返回 None。"""
    if reply is None or not getattr(reply, "enter_pending", False):
        return None
    draft = getattr(reply, "pending_draft", None)
    if draft is None:
        return None
    if not (getattr(reply, "pending_notice", "") or "").strip():
        return None
    fingerprint = re.sub(r"[^0-9a-f]", "", str(getattr(draft, "fingerprint", "") or "").lower())
    if len(fingerprint) != 64:
        fingerprint = ""
    short_version = _safe_version(str(getattr(draft, "short_version", "") or ""))
    if not fingerprint and not short_version:
        return None
    body = str(getattr(draft, "body", "") or "")
    want = _one_line(_field(body, "想改") or str(getattr(draft, "title", "") or ""))
    impact = _one_line(_field(body, "影響"))
    usage = _one_line(_field(body, "用法"))
    links = tuple(_https_links(body))
    thread_url = ""
    if event is not None:
        thread_url = str(getattr(event, "thread_url", "") or "")
    return PendingRecord(
        fingerprint=fingerprint,
        short_version=short_version,
        want=want,
        impact=impact,
        usage=usage,
        links=links,
        thread_url=thread_url,
    )


def sections_outside_pending_equal(before: str, after: str) -> bool:
    """待確認以外嘅每個二級節，包括前文，必須逐字相同。"""
    left = _h2_chunks(before)
    right = _h2_chunks(after)
    if PENDING_SECTION not in left or PENDING_SECTION not in right:
        return False
    if set(left) != set(right):
        return False
    for title, chunk in left.items():
        if title == PENDING_SECTION:
            continue
        if right.get(title) != chunk:
            return False
    return True


def assert_pending_only_text(before: str, after: str) -> None:
    if not sections_outside_pending_equal(before, after):
        raise StatusPendingRefused("拒絕改動待確認以外嘅現況板內容")
    pending = _h2_chunks(after).get(PENDING_SECTION, "")
    if _PEND_ID_RE.search(pending) is None and before != after:
        raise StatusPendingRefused("待確認節以外唔可以新增其他編號")
    for title in _h2_chunks(after):
        if title == PENDING_SECTION or not title:
            continue
        if title in {"代碼已入、記憶未確認", "Demo 暫用", "試行中", "已知差距", "開放問題", "理想／未做"}:
            if _h2_chunks(before).get(title) != _h2_chunks(after).get(title):
                raise StatusPendingRefused(f"拒絕改動「{title}」")


def assert_write_path(path: str) -> None:
    """只准寫現況板。已拍板檔同任何其他路徑都拒絕。"""
    name = unquote((path or "").strip().lstrip("/"))
    allowed = _status_path.get()
    base = name.rsplit("/", 1)[-1]
    if base in DECIDED_PATHS or name != allowed:
        raise StatusPendingRefused("拒絕寫入已拍板或其他檔案")


def branch_name(ref: str) -> str:
    name = (ref or "").strip()
    if name.startswith("refs/heads/"):
        name = name[len("refs/heads/") :]
    return name.strip("/")


def assert_writable_branch(ref: str) -> None:
    name = branch_name(ref)
    if not name or name in PROTECTED_BRANCHES or name.startswith("main/") or name.startswith("master/"):
        raise StatusPendingRefused("拒絕寫入產品倉 main")


def guarded_github_request(method: str, url: str, payload: dict[str, Any] | None = None) -> None:
    """寫入前最後一道閘。讀取可以睇 main；寫入同合併一律擋。"""
    verb = (method or "").upper()
    path = urlparse(url or "").path
    if _MERGE_RE.search(path):
        raise StatusPendingRefused("拒絕合併檢測倉")
    if verb == "GET":
        return
    if verb not in {"PUT", "POST", "PATCH"}:
        raise StatusPendingRefused("拒絕呢個 GitHub 寫入方法")
    contents = _CONTENTS_RE.search(path)
    if contents:
        file_path = unquote(contents.group(1))
        assert_write_path(file_path)
        branch = ""
        if payload:
            branch = str(payload.get("branch") or "")
        assert_writable_branch(branch)
        return
    if path.endswith("/git/refs"):
        ref = str((payload or {}).get("ref") or "")
        assert_writable_branch(ref)
        return
    if re.search(r"/git/refs/heads/", path):
        ref = unquote(path.split("/git/refs/", 1)[-1])
        assert_writable_branch(ref)
        return
    if path.rstrip("/").endswith("/pulls") and verb == "POST":
        head = str((payload or {}).get("head") or "")
        base = str((payload or {}).get("base") or "")
        assert_writable_branch(head)
        if branch_name(base) != "main":
            raise StatusPendingRefused("只改 jiance檢測倉/ 嘅產品倉 pull request 只可以對住 main 開，但唔合併")
        return
    if re.search(r"/pulls/\d+$", path) and verb == "PATCH":
        # 只更新說明。唔改 head、唔合併。
        if payload:
            for key in ("head", "base", "state", "merge"):
                if key in payload:
                    raise StatusPendingRefused("拒絕改呢張只改 jiance檢測倉/ 嘅產品倉 pull request 嘅合併狀態")
        return
    raise StatusPendingRefused("拒絕檢測倉寫入範圍以外嘅請求")


def apply_pending_patch(status_md: str, record: PendingRecord) -> str:
    """只改「待確認」節：新增或更新一個 `PEND-###`。"""
    start, end = _pending_body_span(status_md)
    old_body = status_md[start:end]
    new_body = _upsert_pending_body(status_md, old_body, record)
    patched = status_md[:start] + new_body + status_md[end:]
    assert_pending_only_text(status_md, patched)
    assert_write_path(_status_path.get())
    return patched


def run_official_checker(root: Path) -> tuple[bool, str]:
    """喺官方記憶資料夾根跑 `scripts/check_memory_schema.py`。"""
    script = root / "scripts" / "check_memory_schema.py"
    if not script.is_file():
        return False, "官方格式檢查腳本唔喺檢測倉樹入面"
    env = os.environ.copy()
    for key in list(env):
        upper = key.upper()
        if "TOKEN" in upper or "SECRET" in upper or "PASSWORD" in upper or upper.endswith("_KEY"):
            env.pop(key, None)
    try:
        proc = subprocess.run(
            [sys.executable, str(script), "--root", str(root)],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, scrub_secret(f"格式檢查未能執行：{type(exc).__name__}")
    message = scrub_secret((proc.stderr or proc.stdout or "").strip())
    if len(message) > 500:
        message = message[:500] + "…"
    if proc.returncode != 0:
        return False, message or f"格式檢查失敗，退出碼 {proc.returncode}"
    return True, message or "格式檢查通過"


def official_schema_check(
    patched: str,
    repo: str,
    ref: str,
    token: str,
    prefix: str | None = None,
) -> tuple[bool, str]:
    """下載該 ref 嘅產品倉樹，喺官方記憶資料夾跑檢查。

    `--root` 係前綴目錄，唔係成個產品倉根。
    """
    folder = DEFAULT_JIANCE_MEMORY_PREFIX if prefix is None else memory_prefix(prefix)
    try:
        blob = _fetch_tarball(repo, ref, token)
        with tempfile.TemporaryDirectory(prefix="jiance-schema-") as tmp:
            extracted = _extract_tarball(blob, Path(tmp))
            root = extracted / folder if folder else extracted
            if not root.is_dir():
                return False, "官方記憶資料夾唔喺樹入面"
            target = root / STATUS_BASENAME
            if not target.is_file():
                return False, "官方樹缺少現況板"
            target.write_text(patched, encoding="utf-8")
            return run_official_checker(root)
    except (StatusPendingError, StatusPendingRefused, OSError) as exc:
        return False, scrub_secret(str(exc), token)


def sync_recorded_pending(
    reply: Any,
    event: Any = None,
    config: Config | None = None,
    *,
    token: str | None = None,
    transport: Transport | None = None,
    schema_check: SchemaCheck | None = None,
) -> StatusPendingOutcome:
    """寫入或略過。任何失敗都返回結果，唔拋成確認，亦唔寫 main。"""
    secret = status_token() if token is None else (token or "")
    secret = secret.strip()
    try:
        return _sync(reply, event, config, secret, transport, schema_check)
    except (StatusPendingRefused, StatusPendingError) as exc:
        reason = scrub_secret(str(exc), secret)
        log.warning("現況板待確認未寫入（唔係確認）：%s", reason)
        return StatusPendingOutcome(skipped=True, wrote=False, reason=reason)
    except Exception as exc:
        reason = scrub_secret(f"{type(exc).__name__}", secret)
        log.warning("現況板待確認未寫入（唔係確認）：%s", reason)
        return StatusPendingOutcome(skipped=True, wrote=False, reason=reason)


def schedule_status_pending(reply: Any, event: Any, config: Config) -> None:
    """Discord 回覆之後排程。未記低、冇 token、冇事件迴圈都只係略過。"""
    if record_from_reply(reply, event) is None:
        return
    if not status_token():
        log.info(
            "現況板待確認略過：GITHUB_STATUS_TOKEN 未設定"
            "（產品倉 contents:write 同 pull_requests:write）。呢個略過唔係確認。"
        )
        return
    try:
        import asyncio

        loop = asyncio.get_running_loop()
    except RuntimeError:
        log.warning("現況板待確認：沒有事件迴圈，略過（唔係確認）")
        return

    async def _run() -> None:
        try:
            outcome = await asyncio.to_thread(sync_recorded_pending, reply, event, config)
        except Exception as exc:
            log.warning("現況板待確認失敗（唔係確認）(%s)", type(exc).__name__)
            return
        if outcome.wrote:
            log.info(
                "現況板待確認已寫入產品倉 pull request #%s（未合併，唔係確認）",
                outcome.pr_number,
            )
        else:
            log.info("現況板待確認略過（唔係確認）：%s", outcome.reason)

    loop.create_task(_run(), name="status-pending-board")


def _sync(
    reply: Any,
    event: Any,
    config: Config | None,
    secret: str,
    transport: Transport | None,
    schema_check: SchemaCheck | None,
) -> StatusPendingOutcome:
    record = record_from_reply(reply, event)
    if record is None:
        return StatusPendingOutcome(skipped=True, wrote=False, reason="未有新嘅待確認項目")
    if not secret:
        return StatusPendingOutcome(
            skipped=True,
            wrote=False,
            reason="GITHUB_STATUS_TOKEN 未設定，略過現況板寫入",
        )
    repo = DEFAULT_JIANCE_REPO
    if config is not None and (config.jiance_repo or "").strip():
        repo = config.jiance_repo.strip()
    if not _REPO_RE.match(repo):
        raise StatusPendingRefused("倉庫名唔合法")
    prefix = DEFAULT_JIANCE_MEMORY_PREFIX if config is None else config.jiance_memory_prefix
    path_token = _status_path.set(status_contents_path(config))
    try:

        open_pr = _find_open_pr(repo, secret, transport)
        head = ""
        if open_pr is not None:
            head = branch_name(str((open_pr.get("head") or {}).get("ref") or ""))
            assert_writable_branch(head)
            read_ref = head
            try:
                pr_number = int(open_pr.get("number") or 0)
            except (TypeError, ValueError):
                pr_number = 0
            if pr_number <= 0:
                raise StatusPendingError("只改 jiance檢測倉/ 嘅產品倉 pull request 缺少編號")
        else:
            read_ref = "main"
            pr_number = 0

        base_sha = _commit_sha(repo, read_ref, secret, transport)
        original, blob_sha = _read_status(repo, base_sha, secret, transport)
        patched = apply_pending_patch(original, record)
        assert_pending_only_text(original, patched)
        if patched == original:
            return StatusPendingOutcome(
                skipped=True,
                wrote=False,
                reason="待確認內容未變",
                pr_number=pr_number,
                item_id=_item_id_for(record, original),
            )

        checker = schema_check or (
            lambda text, slug, ref: official_schema_check(text, slug, ref, secret, prefix)
        )
        ok, message = checker(patched, repo, base_sha)
        if not ok:
            reason = scrub_secret(message or "格式檢查未過", secret)
            raise StatusPendingError(f"格式檢查未過，未寫入產品倉：{reason}")

        item_id = _item_id_for(record, patched)
        body = _pr_body(patched)
        if pr_number:
            _put_status(repo, head, patched, blob_sha, secret, transport)
            _patch_pr_body(repo, pr_number, body, secret, transport)
            log.info("現況板待確認已更新產品倉 pull request #%s（未合併，唔係確認）", pr_number)
            return StatusPendingOutcome(
                skipped=False,
                wrote=True,
                reason="已更新同一張產品倉 pull request",
                pr_number=pr_number,
                updated_existing_pr=True,
                item_id=item_id,
            )

        branch = _new_branch_name(item_id)
        assert_writable_branch(branch)
        _create_branch(repo, branch, base_sha, secret, transport)
        _put_status(repo, branch, patched, blob_sha, secret, transport)
        number = _open_pr(repo, branch, body, secret, transport)
        log.info("現況板待確認已開啟產品倉 pull request #%s（未合併，唔係確認）", number)
        return StatusPendingOutcome(
            skipped=False,
            wrote=True,
            reason="已開啟產品倉 pull request",
            pr_number=number,
            updated_existing_pr=False,
            item_id=item_id,
        )
    finally:
        _status_path.reset(path_token)


def _h2_chunks(text: str) -> dict[str, str]:
    matches = list(_H2_RE.finditer(text or ""))
    chunks: dict[str, str] = {}
    if not matches:
        chunks[""] = text or ""
        return chunks
    if matches[0].start() > 0:
        chunks[""] = text[: matches[0].start()]
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        chunk = text[match.start() : end]
        title = chunk.splitlines()[0][3:].strip()
        chunks[title] = chunk
    return chunks


def _pending_body_span(text: str) -> tuple[int, int]:
    matches = list(_H2_RE.finditer(text or ""))
    for index, match in enumerate(matches):
        line_end = text.find("\n", match.start())
        if line_end < 0:
            line_end = len(text)
        title = text[match.start() : line_end][3:].strip()
        if title != PENDING_SECTION:
            continue
        body_start = line_end + 1 if line_end < len(text) else len(text)
        body_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        return body_start, body_end
    raise StatusPendingRefused("現況板缺少「待確認」節")


def _upsert_pending_body(full: str, body: str, record: PendingRecord) -> str:
    blocks = _parse_blocks(body)
    match = _match_block(blocks, record)
    if match is not None:
        data = _item_data(match.item_id, match.revision, record)
        if _same_item(match.data, data):
            return body
        revision = _bump_revision(match.revision)
        rendered = _render_block(match.item_id, revision, record)
        return body[: match.start] + rendered + body[match.end :]
    cleaned = _drop_blank_notice(body).rstrip()
    item_id = _next_pend_id(full)
    rendered = _render_block(item_id, "v1", record).rstrip() + "\n"
    if cleaned:
        return cleaned + "\n\n" + rendered + "\n"
    return "\n" + rendered + "\n"


def _parse_blocks(body: str) -> list[_Block]:
    blocks: list[_Block] = []
    for match in _BLOCK_RE.finditer(body):
        raw = match.group(0)
        fence = re.search(r"(?s)```memory-item\n(.*?)```", raw)
        if not fence:
            continue
        try:
            data = yaml.safe_load(fence.group(1)) or {}
        except yaml.YAMLError:
            continue
        if not isinstance(data, dict):
            continue
        item_id = str(data.get("id") or "").strip()
        if not item_id.startswith("PEND-"):
            continue
        fp_match = _FP_RE.search(raw)
        ver_match = _VER_RE.search(raw)
        blocks.append(
            _Block(
                start=match.start(),
                end=match.end(),
                item_id=item_id,
                revision=str(data.get("revision") or "v1").strip(),
                fingerprint=(fp_match.group(1).lower() if fp_match else ""),
                short_key=(ver_match.group(1) if ver_match else ""),
                data=data,
                raw=raw,
            )
        )
    return blocks


def _match_block(blocks: list[_Block], record: PendingRecord) -> _Block | None:
    if record.fingerprint:
        for block in blocks:
            if block.fingerprint == record.fingerprint:
                return block
        return None
    if record.short_version:
        found = [block for block in blocks if block.short_key == record.short_version]
        if len(found) == 1:
            return found[0]
    return None


def _item_data(item_id: str, revision: str, record: PendingRecord) -> dict[str, Any]:
    return {
        "id": item_id,
        "category": PENDING_CATEGORY,
        "who": WHO,
        "what": _build_what(record),
        "area": _choose_area(record),
        "until_when": None,
        "links": _board_links(record),
        "revision": revision,
    }


def _same_item(old: dict[str, Any], new: dict[str, Any]) -> bool:
    old_links = [str(x) for x in (old.get("links") or [])]
    new_links = [str(x) for x in (new.get("links") or [])]
    return (
        str(old.get("category") or "") == str(new.get("category") or "")
        and str(old.get("who") or "") == str(new.get("who") or "")
        and str(old.get("what") or "") == str(new.get("what") or "")
        and str(old.get("area") or "") == str(new.get("area") or "")
        and old_links == new_links
    )


class _Dumper(yaml.SafeDumper):
    """清單縮排對齊現況板現有 memory-item。"""

    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


def _render_block(item_id: str, revision: str, record: PendingRecord) -> str:
    data = _item_data(item_id, revision, record)
    dumped = yaml.dump(
        data,
        Dumper=_Dumper,
        allow_unicode=True,
        sort_keys=False,
        width=1000,
        default_flow_style=False,
    ).strip() + "\n"
    marker = _identity_comment(record)
    version = record.short_version or "未編號"
    heading = f"### {item_id} 建議 {version}"
    return f"{heading}\n\n{marker}\n```memory-item\n{dumped}```\n"


def _identity_comment(record: PendingRecord) -> str:
    if record.fingerprint:
        return f"<!-- pend-fp:{record.fingerprint} -->"
    return f"<!-- pend-ver:{record.short_version} -->"


def _build_what(record: PendingRecord) -> str:
    parts: list[str] = []
    if record.short_version:
        parts.append(f"建議版本 {record.short_version}")
    if record.want:
        parts.append(f"想改：{record.want}")
    if record.impact:
        parts.append(f"影響邊度：{record.impact}")
    if record.usage:
        parts.append(f"用法：{record.usage}")
    parts.append("尚未由指定確認人合併，唔係官方確認")
    return _one_line("。".join(parts) + "。")


def _choose_area(record: PendingRecord) -> str:
    blob = f"{record.impact}\n{record.usage}"
    hits = [area for area in ALLOWED_AREAS if area and area in blob]
    if len(hits) == 1:
        return hits[0]
    return DEFAULT_AREA


def _board_links(record: PendingRecord) -> list[str]:
    links = ["HARNESS.md"]
    for link in list(record.links) + _https_links(record.thread_url):
        if link not in links:
            links.append(link)
    return links


def _drop_blank_notice(body: str) -> str:
    kept = [line for line in body.splitlines() if line.strip() != BLANK_NOTICE]
    return "\n".join(kept)


def _next_pend_id(full: str) -> str:
    numbers = [int(item.split("-", 1)[1]) for item in _PEND_ID_RE.findall(full or "")]
    nxt = (max(numbers) + 1) if numbers else 1
    if nxt > 999:
        raise StatusPendingRefused("待確認編號已滿")
    return f"PEND-{nxt:03d}"


def _bump_revision(revision: str) -> str:
    match = _REV_RE.match((revision or "").strip())
    if not match:
        return "v2"
    return f"v{int(match.group(1)) + 1}"


def _item_id_for(record: PendingRecord, text: str) -> str:
    try:
        start, end = _pending_body_span(text)
        body = text[start:end]
    except StatusPendingRefused:
        body = text
    for block in _parse_blocks(body):
        if record.fingerprint and block.fingerprint == record.fingerprint:
            return block.item_id
        if not record.fingerprint and record.short_version and block.short_key == record.short_version:
            return block.item_id
    return ""


def _pend_summaries(text: str) -> list[tuple[str, str]]:
    try:
        start, end = _pending_body_span(text)
    except StatusPendingRefused:
        return []
    out: list[tuple[str, str]] = []
    for block in _parse_blocks(text[start:end]):
        out.append((block.item_id, block.revision if _REV_RE.match(block.revision) else "v1"))
    return out


def _pr_body(patched: str) -> str:
    lines = [
        "現況板只更新「待確認」節嘅 PEND 項目。",
        "ALIGN、DEMO、IDEA、GAP 同其他節冇改。已拍板檔冇改。精煉包冇改戳。",
        "",
        "呢張 pull request 唔係官方確認。指定確認人如果同意，先用「合 PR #N」合併。",
        "機械人唔會合併產品倉 main。",
        "",
        "待確認編號：",
    ]
    summaries = _pend_summaries(patched)
    if not summaries:
        lines.append("- （未見 PEND 編號）")
    else:
        for item_id, revision in summaries:
            lines.append(f"- {item_id}（{revision}）")
    lines.extend(["", MARKER])
    return "\n".join(lines)


def _new_branch_name(item_id: str) -> str:
    from datetime import datetime, timezone

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    suffix = item_id.lower().replace("-", "") if item_id else "pend"
    return f"status-pending/{suffix}-{stamp}"


def _find_open_pr(repo: str, token: str, transport: Transport | None) -> dict[str, Any] | None:
    found: list[dict[str, Any]] = []
    for page in range(1, 4):
        url = (
            f"https://api.github.com/repos/{repo}/pulls"
            f"?state=open&base=main&per_page=100&page={page}"
        )
        batch = _json_request("GET", url, None, token, transport)
        if not isinstance(batch, list) or not batch:
            break
        for item in batch:
            if not isinstance(item, dict):
                continue
            if MARKER not in str(item.get("body") or ""):
                continue
            head = branch_name(str((item.get("head") or {}).get("ref") or ""))
            if head in PROTECTED_BRANCHES:
                raise StatusPendingRefused("拒絕寫入產品倉 main")
            if _is_our_pr(item):
                found.append(item)
        if len(batch) < 100:
            break
    if not found:
        return None
    found.sort(key=lambda item: int(item.get("number") or 0))
    return found[0]


def _is_our_pr(item: dict[str, Any]) -> bool:
    if str(item.get("state") or "open") not in {"open", ""}:
        return False
    if MARKER not in str(item.get("body") or ""):
        return False
    base = branch_name(str((item.get("base") or {}).get("ref") or ""))
    head = branch_name(str((item.get("head") or {}).get("ref") or ""))
    if base != "main":
        return False
    if head in PROTECTED_BRANCHES or not head:
        return False
    return True


def _commit_sha(repo: str, ref: str, token: str, transport: Transport | None) -> str:
    if branch_name(ref) in PROTECTED_BRANCHES and ref not in {"main", "master"}:
        raise StatusPendingRefused("拒絕寫入產品倉 main")
    # 讀 main 或分支頭只係讀取。
    url = f"https://api.github.com/repos/{repo}/commits/{quote(ref, safe='')}"
    payload = _json_request("GET", url, None, token, transport)
    if not isinstance(payload, dict) or not payload.get("sha"):
        raise StatusPendingError("讀唔到檢測倉 commit")
    return str(payload["sha"])


def _contents_api_path() -> str:
    return "/".join(quote(part, safe="") for part in _status_path.get().split("/"))


def _read_status(repo: str, ref: str, token: str, transport: Transport | None) -> tuple[str, str]:
    url = (
        f"https://api.github.com/repos/{repo}/contents/{_contents_api_path()}"
        f"?ref={quote(ref, safe='')}"
    )
    payload = _json_request("GET", url, None, token, transport)
    if not isinstance(payload, dict):
        raise StatusPendingError("讀唔到現況板")
    encoded = str(payload.get("content") or "")
    try:
        text = base64.b64decode(encoded).decode("utf-8")
    except (ValueError, UnicodeError) as exc:
        raise StatusPendingError("現況板內容解唔開") from exc
    blob_sha = str(payload.get("sha") or "")
    if not blob_sha:
        raise StatusPendingError("現況板缺少 blob 識別")
    return text, blob_sha


def _create_branch(repo: str, branch: str, sha: str, token: str, transport: Transport | None) -> None:
    assert_writable_branch(branch)
    url = f"https://api.github.com/repos/{repo}/git/refs"
    _json_request(
        "POST",
        url,
        {"ref": f"refs/heads/{branch}", "sha": sha},
        token,
        transport,
    )


def _put_status(
    repo: str,
    branch: str,
    text: str,
    blob_sha: str,
    token: str,
    transport: Transport | None,
) -> None:
    assert_writable_branch(branch)
    assert_write_path(_status_path.get())
    url = f"https://api.github.com/repos/{repo}/contents/{_contents_api_path()}"
    _json_request(
        "PUT",
        url,
        {
            "message": COMMIT_MESSAGE,
            "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
            "sha": blob_sha,
            "branch": branch,
        },
        token,
        transport,
    )


def _open_pr(repo: str, branch: str, body: str, token: str, transport: Transport | None) -> int:
    assert_writable_branch(branch)
    url = f"https://api.github.com/repos/{repo}/pulls"
    payload = _json_request(
        "POST",
        url,
        {"title": PR_TITLE, "head": branch, "base": "main", "body": body},
        token,
        transport,
    )
    if not isinstance(payload, dict):
        raise StatusPendingError("開唔到只改 jiance檢測倉/ 嘅產品倉 pull request")
    try:
        number = int(payload.get("number") or 0)
    except (TypeError, ValueError):
        number = 0
    if number <= 0:
        raise StatusPendingError("只改 jiance檢測倉/ 嘅產品倉 pull request 缺少編號")
    return number


def _patch_pr_body(repo: str, number: int, body: str, token: str, transport: Transport | None) -> None:
    if number <= 0:
        raise StatusPendingError("只改 jiance檢測倉/ 嘅產品倉 pull request 編號無效")
    url = f"https://api.github.com/repos/{repo}/pulls/{number}"
    _json_request("PATCH", url, {"body": body, "title": PR_TITLE}, token, transport)


def _json_request(
    method: str,
    url: str,
    payload: dict[str, Any] | None,
    token: str,
    transport: Transport | None,
) -> Any:
    guarded_github_request(method, url, payload)
    status, raw = _send(method, url, payload, token, transport)
    if status >= 400:
        raise StatusPendingError(f"HTTP {status}")
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise StatusPendingError("GitHub 回應唔係 JSON") from exc


def _send(
    method: str,
    url: str,
    payload: dict[str, Any] | None,
    token: str,
    transport: Transport | None,
) -> tuple[int, bytes]:
    if transport is not None:
        try:
            return transport(method, url, payload, token)
        except StatusPendingRefused:
            raise
        except Exception as exc:
            raise StatusPendingError(scrub_secret(type(exc).__name__, token)) from None
    return _urllib_json(method, url, payload, token)


def _urllib_json(method: str, url: str, payload: dict[str, Any] | None, token: str) -> tuple[int, bytes]:
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": _GITHUB_ACCEPT,
        "Authorization": f"Bearer {token}",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return int(getattr(resp, "status", 200) or 200), resp.read()
    except urllib.error.HTTPError as exc:
        code = int(getattr(exc, "code", 0) or 0)
        raise StatusPendingError(f"HTTP {code}") from None
    except urllib.error.URLError:
        raise StatusPendingError("網絡錯誤") from None


def _fetch_tarball(repo: str, ref: str, token: str) -> bytes:
    url = f"https://api.github.com/repos/{repo}/tarball/{quote(ref, safe='')}"
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": _GITHUB_ACCEPT,
        "Authorization": f"Bearer {token}",
    }
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        code = int(getattr(exc, "code", 0) or 0)
        raise StatusPendingError(f"HTTP {code}") from None
    except urllib.error.URLError:
        raise StatusPendingError("網絡錯誤") from None


def _extract_tarball(blob: bytes, dest: Path) -> Path:
    import io

    try:
        archive = tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz")
    except tarfile.TarError as exc:
        raise StatusPendingError("官方樹解唔開") from exc
    dest_resolved = dest.resolve()
    with archive:
        for member in archive.getmembers():
            name = member.name
            if not name or name.startswith("/") or ".." in Path(name).parts:
                raise StatusPendingRefused("官方樹路徑不安全")
            target = (dest_resolved / name).resolve()
            if target != dest_resolved and dest_resolved not in target.parents:
                raise StatusPendingRefused("官方樹路徑不安全")
            if member.issym() or member.islnk():
                raise StatusPendingRefused("官方樹路徑不安全")
        archive.extractall(dest_resolved, filter="data")
    children = [p for p in dest_resolved.iterdir() if p.is_dir()]
    if len(children) != 1:
        raise StatusPendingError("官方樹結構唔符合預期")
    return children[0]


def _field(body: str, label: str) -> str:
    prefix = label + "："
    for line in (body or "").splitlines():
        stripped = line.strip()
        if stripped.startswith(prefix):
            return stripped[len(prefix) :].strip()
    return ""


def _one_line(text: str) -> str:
    cleaned = (text or "").replace("\r", " ").replace("\n", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = _SECRET_RE.sub("［已隱藏］", cleaned)
    cleaned = cleaned.replace("@everyone", "@\u200beveryone").replace("@here", "@\u200bhere")
    if len(cleaned) > 400:
        cleaned = cleaned[:399] + "…"
    return cleaned


def _safe_version(raw: str) -> str:
    text = (raw or "").strip()
    if re.fullmatch(r"v[0-9][A-Za-z0-9._-]{0,20}", text):
        return text
    return ""


def _https_links(text: str) -> list[str]:
    found: list[str] = []
    for match in re.findall(r"https://[^\s)>]+", text or ""):
        link = match.rstrip("，,。;；")
        if _LOCAL_URL_RE.search(link):
            continue
        if link not in found:
            found.append(link)
    return found
