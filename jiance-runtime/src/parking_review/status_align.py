"""現況板「代碼已入、記憶未確認」窄路（狀態欄 v1）。

狀態欄就係現況板已有嘅 H2「## 代碼已入、記憶未確認」。呢條路唔改呢個標題，
項目只可以係 `ALIGN-###`。v1 的 `what` 永遠係「只入咗 main、未上雲」，
唔會寫成已正式上雲。

觸發要同時滿足：產品 pull request 已合併入 `main`、唔係只改
`jiance檢測倉/` 嘅官方記憶 PR、官方記憶仍然未對齊該改動，
而且合併時間晚於寫入器第一次出現喺產品 `main`。
登陸時間係 `jiance-runtime/src/parking_review/status_align.py`
喺 `main` 最早一次合併入 main 嘅 pull request。`merged_at` 早於或等於
該 `merged_at` 嘅 pull request 全部略過，並且按編號略過登陸 PR 本身。
查唔到所屬 pull request 就當未見登陸，嗰個週期完全唔寫。
14 日回望只補登陸之後嘅空窗（例如服務暫停），唔回望登陸之前嘅歷史。
純測試、改動清單入面有官方記憶檔、讀唔到官方記憶，都保守唔寫。
官方記憶專用 PR（例如 #48、#49）唔觸發。

寫入用 `GITHUB_STATUS_TOKEN`（Secret Manager 名稱 `github-status-token`），
同待確認窄路同一支權杖。唔擴大 `GITHUB_TOKEN` 或 `GITHUB_ISSUES_TOKEN`，
亦唔新建 secret。未設定權杖就略過：唔開 PR、唔寫檔、唔當成確認。

只可以由程式呼叫。模型文字、補充、工具呼叫都唔可以入嚟。
同時只維持一張開住、帶 `<!-- status-align-board -->` 嘅寫入器 pull request。
機械人拒絕推送產品倉 `main`，亦拒絕合併。指定確認人先至可以用「合 PR #N」合併。

呢條路只改 `jiance檢測倉/CURRENT_STATUS.md` 嘅 ALIGN 一節。
待確認、Demo、試行中、已知差距、開放問題、理想／未做、已拍板檔、精煉包戳都唔摸。
寫入前會跑 `scripts/check_memory_schema.py --root jiance檢測倉`。
官方記憶檔入面「寫入尚未上線」呢句唔由呢條路改。
"""

from __future__ import annotations

import base64
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

import yaml

from parking_review.config import (
    DEFAULT_JIANCE_MEMORY_PREFIX,
    DEFAULT_JIANCE_REPO,
    memory_prefix,
    Config,
)
from parking_review import status_pending as sp

log = logging.getLogger(__name__)

STATUS_FILE = sp.STATUS_FILE
ALIGN_SECTION = "代碼已入、記憶未確認"
ALIGN_CATEGORY = ALIGN_SECTION
ALIGN_WHAT = "只入咗 main、未上雲"
MARKER = "<!-- status-align-board -->"
PR_TITLE = "現況板：更新代碼已入、記憶未確認"
COMMIT_MESSAGE = "現況板：更新代碼已入、記憶未確認"
PROGRAM_CALLER = "program"
MODEL_REFUSAL = "模型唔可以呼叫呢個寫入器"
WHO = "第一線"
BLANK_NOTICE = "目前空白。"
ALIGN_LOOKBACK_DAYS = 14
ALIGN_SOURCE_PATH = "jiance-runtime/src/parking_review/status_align.py"
_MAX_PR_PAGES = 3
_MAX_FILE_PAGES = 10
_MAX_COMMIT_PAGES = 5

# 人改過 what 之後，機械人唔覆蓋，亦唔會改寫成已正式上雲。
_CLOUD_CLAIM = "已正式上雲"

_OTHER_SECTIONS = (
    "待確認",
    "Demo 暫用",
    "試行中",
    "已知差距",
    "開放問題",
    "理想／未做",
)
_TEST_SEGMENTS = frozenset({"test", "tests", "androidtest", "integration_test", "__tests__"})
_H2_RE = sp._H2_RE
_ALIGN_ID_RE = re.compile(r"(?m)^id:\s*(ALIGN-\d{3})\s*$")
_OTHER_ID_RE = re.compile(r"(?m)^id:\s*((?:PEND|DEMO|TRIAL|GAP|Q|IDEA|DEC)-\d{3})\s*$")
_PR_MARK_RE = re.compile(r"<!--\s*align-pr:(\d{1,6})\s*-->")
_REV_RE = re.compile(r"^v(\d+)$")
_BLOCK_RE = re.compile(r"(?ms)^###[^\n]*\n.*?^```\s*$")
_ALIGN_H2_RE = re.compile(r"(?ms)^## 代碼已入、記憶未確認[^\n]*\n.*?(?=^## |\Z)")
_REPO_RE = sp._REPO_RE

SchemaCheck = sp.SchemaCheck
Transport = sp.Transport
Fetch = Callable[[str], Any]


class StatusAlignRefused(RuntimeError):
    """拒絕寫入。訊息唔可以帶 token，亦唔係確認。"""


class StatusAlignError(RuntimeError):
    """GitHub 或格式檢查失敗。訊息唔可以帶 token，亦唔係確認。"""


@dataclass(frozen=True)
class WriterLanding:
    """寫入器第一次合併入 main 嘅 pull request。"""

    merged_at: datetime
    number: int


@dataclass(frozen=True)
class MergedProductChange:
    """程式由 GitHub 讀到嘅已合併產品 PR。唔係模型句子。"""

    number: int
    title: str
    html_url: str
    paths: tuple[str, ...]
    memory_text: str
    base_ref: str = "main"
    merged: bool = True


@dataclass(frozen=True)
class AlignTrigger:
    trigger: bool
    reason: str


@dataclass(frozen=True)
class StatusAlignOutcome:
    skipped: bool
    wrote: bool
    reason: str
    pr_number: int = 0
    updated_existing_pr: bool = False
    item_id: str = ""
    confirmed: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "confirmed", False)


@dataclass(frozen=True)
class _Block:
    start: int
    end: int
    item_id: str
    revision: str
    pr_number: int
    data: dict[str, Any]
    raw: str


def status_token() -> str:
    """同一支 `GITHUB_STATUS_TOKEN`。唔讀其他權杖。"""
    return sp.status_token()


def scrub_secret(text: str, secret: str = "") -> str:
    return sp.scrub_secret(text, secret)


def sync_from_model_text(text: str, **_ignored: Any) -> StatusAlignOutcome:
    """模型句子唔可以啟動寫入。參數入面嘅文字唔會寫入，亦唔會回顯。"""
    _ = text
    return StatusAlignOutcome(skipped=True, wrote=False, reason=MODEL_REFUSAL)


def should_trigger(
    change: MergedProductChange,
    *,
    prefix: str = DEFAULT_JIANCE_MEMORY_PREFIX,
) -> AlignTrigger:
    """保守閘。未同時滿足條件就唔寫。"""
    if change is None or not change.merged or int(change.number or 0) <= 0:
        return AlignTrigger(False, "未合併入 main")
    if (change.base_ref or "").strip() != "main":
        return AlignTrigger(False, "唔係合併入 main")
    paths = tuple((path or "").strip() for path in change.paths if (path or "").strip())
    if not paths:
        return AlignTrigger(False, "睇唔到改動檔，保守唔寫")
    if any(not _safe_rel(path) for path in paths):
        return AlignTrigger(False, "改動路徑不安全，保守唔寫")
    folder = memory_prefix(prefix)
    if all(_is_memory_path(path, folder) for path in paths):
        return AlignTrigger(False, "官方記憶專用 PR，唔觸發")
    if any(_is_memory_path(path, folder) for path in paths):
        return AlignTrigger(False, "呢張 PR 有改官方記憶，保守唔當未對齊")
    product = [path for path in paths if not _is_test_path(path)]
    if not product:
        return AlignTrigger(False, "純測試，唔開 ALIGN")
    if not (change.memory_text or "").strip():
        return AlignTrigger(False, "未讀到官方記憶，保守唔寫")
    if _memory_cites_pr_outside_align(change.memory_text, int(change.number)):
        return AlignTrigger(False, "官方記憶已經記低呢張 PR，保守唔當未對齊")
    return AlignTrigger(True, "官方記憶仍未對齊")


def sections_outside_align_equal(before: str, after: str) -> bool:
    """ALIGN 以外嘅每個二級節，包括前文，必須逐字相同。"""
    left = _h2_chunks(before)
    right = _h2_chunks(after)
    if ALIGN_SECTION not in left or ALIGN_SECTION not in right:
        return False
    if set(left) != set(right):
        return False
    for title, chunk in left.items():
        if title == ALIGN_SECTION:
            continue
        if right.get(title) != chunk:
            return False
    return True


def assert_align_only_text(before: str, after: str) -> None:
    if not sections_outside_align_equal(before, after):
        raise StatusAlignRefused("拒絕改動代碼已入、記憶未確認以外嘅現況板內容")
    left = _h2_chunks(before)
    right = _h2_chunks(after)
    for title in _OTHER_SECTIONS:
        if left.get(title) != right.get(title):
            raise StatusAlignRefused(f"拒絕改動「{title}」")
    before_align = left.get(ALIGN_SECTION, "")
    align = right.get(ALIGN_SECTION, "")
    if _OTHER_ID_RE.findall(align) != _OTHER_ID_RE.findall(before_align):
        raise StatusAlignRefused("代碼已入節只可以有 ALIGN 編號")
    for item_id in _ALIGN_ID_RE.findall(align):
        if not item_id.startswith("ALIGN-"):
            raise StatusAlignRefused("代碼已入節只可以有 ALIGN 編號")


def assert_status_file_only(path: str) -> None:
    """只准寫現況板。已拍板檔同任何其他路徑都拒絕。"""
    try:
        sp.assert_write_path(path)
    except sp.StatusPendingRefused as exc:
        raise StatusAlignRefused("拒絕寫入已拍板或其他檔案") from exc


def github_write_guard(method: str, url: str, payload: dict[str, Any] | None = None) -> None:
    """沿用待確認窄路嘅 GitHub 閘。讀取可以睇 main；寫入同合併一律擋。"""
    try:
        sp.guarded_github_request(method, url, payload)
    except sp.StatusPendingRefused as exc:
        raise StatusAlignRefused(scrub_secret(str(exc))) from exc


def apply_align_patch(status_md: str, change: MergedProductChange) -> str:
    """只改「代碼已入、記憶未確認」：新增或更新一個 `ALIGN-###`。"""
    if change is None or int(change.number or 0) <= 0:
        raise StatusAlignRefused("產品 PR 編號無效")
    _assert_fixed_what(ALIGN_WHAT)
    start, end = _align_body_span(status_md)
    old_body = status_md[start:end]
    new_body = _upsert_align_body(status_md, old_body, change)
    patched = status_md[:start] + new_body + status_md[end:]
    assert_align_only_text(status_md, patched)
    assert_status_file_only(sp._status_path.get())
    _assert_written_items(patched, change.number)
    return patched


def run_official_checker(root: Path) -> tuple[bool, str]:
    """同待確認窄路一樣，喺官方記憶資料夾根跑格式檢查。"""
    return sp.run_official_checker(root)


def sync_recorded_align(
    change: MergedProductChange,
    config: Config | None = None,
    *,
    caller: str = "",
    token: str | None = None,
    transport: Transport | None = None,
    schema_check: SchemaCheck | None = None,
) -> StatusAlignOutcome:
    """寫入或略過。任何失敗都返回結果，唔拋成確認，亦唔寫 main。"""
    if caller != PROGRAM_CALLER:
        return StatusAlignOutcome(skipped=True, wrote=False, reason=MODEL_REFUSAL)
    secret = status_token() if token is None else (token or "")
    secret = secret.strip()
    try:
        return _sync(change, config, secret, transport, schema_check)
    except (StatusAlignRefused, StatusAlignError, sp.StatusPendingRefused, sp.StatusPendingError) as exc:
        reason = scrub_secret(str(exc), secret)
        log.warning("代碼已入、記憶未確認未寫入（唔係確認）：%s", reason)
        return StatusAlignOutcome(skipped=True, wrote=False, reason=reason)
    except Exception as exc:
        reason = scrub_secret(type(exc).__name__, secret)
        log.warning("代碼已入、記憶未確認未寫入（唔係確認）：%s", reason)
        return StatusAlignOutcome(skipped=True, wrote=False, reason=reason)


def run_status_align_cycle(
    config: Config | None = None,
    *,
    token: str | None = None,
    fetch: Fetch | None = None,
    memory_text: str | None = None,
    transport: Transport | None = None,
    schema_check: SchemaCheck | None = None,
    now: datetime | None = None,
    landing_at: datetime | None = None,
    landing_pr: int | None = None,
) -> list[StatusAlignOutcome]:
    """程式一個週期。呼叫方固定係程式，唔接收模型句子。

    `landing_at`、`landing_pr` 同 `fetch` 都可以注入。未注入登陸時間時，先向
    GitHub 查寫入器檔案喺 main 最早一次合併入 main 嘅 pull request。
    查唔到就當未見登陸，嗰個週期完全唔寫。
    """
    secret = status_token() if token is None else (token or "")
    secret = secret.strip()
    if not secret:
        return [
            StatusAlignOutcome(
                skipped=True,
                wrote=False,
                reason="GITHUB_STATUS_TOKEN 未設定，略過現況板寫入",
            )
        ]
    cfg = config or Config()
    getter = fetch or _default_fetch
    try:
        blob = memory_text if memory_text is not None else _load_memory_blob(cfg)
        if not (blob or "").strip():
            return [StatusAlignOutcome(skipped=True, wrote=False, reason="未讀到官方記憶，保守唔寫")]
        repo = cfg.jiance_repo or DEFAULT_JIANCE_REPO
        if landing_at is not None:
            resolved = _as_utc(landing_at)
            skip_number = int(landing_pr or 0)
        else:
            landing = resolve_writer_landing(repo, getter)
            if landing is None:
                resolved = None
                skip_number = 0
            else:
                resolved = _as_utc(landing.merged_at)
                skip_number = landing.number if landing_pr is None else int(landing_pr)
        if resolved is None or skip_number < 0:
            return [
                StatusAlignOutcome(
                    skipped=True,
                    wrote=False,
                    reason="未見寫入器登陸 main，保守唔寫",
                )
            ]
        changes = list_merged_product_changes(
            repo,
            fetch=getter,
            memory_text=blob,
            now=now,
            base=cfg.jiance_ref or "main",
            landing_at=resolved,
            landing_pr=skip_number,
        )
    except (StatusAlignError, StatusAlignRefused, sp.StatusPendingError, sp.StatusPendingRefused) as exc:
        return [StatusAlignOutcome(skipped=True, wrote=False, reason=scrub_secret(str(exc), secret))]
    except Exception as exc:
        return [StatusAlignOutcome(skipped=True, wrote=False, reason=scrub_secret(type(exc).__name__, secret))]

    outcomes: list[StatusAlignOutcome] = []
    for change in changes:
        decision = should_trigger(change, prefix=cfg.jiance_memory_prefix)
        if not decision.trigger:
            outcomes.append(StatusAlignOutcome(skipped=True, wrote=False, reason=decision.reason))
            continue
        outcomes.append(
            sync_recorded_align(
                change,
                cfg,
                caller=PROGRAM_CALLER,
                token=secret,
                transport=transport,
                schema_check=schema_check,
            )
        )
    return outcomes


def _sync(
    change: MergedProductChange,
    config: Config | None,
    secret: str,
    transport: Transport | None,
    schema_check: SchemaCheck | None,
) -> StatusAlignOutcome:
    decision = should_trigger(
        change,
        prefix=DEFAULT_JIANCE_MEMORY_PREFIX if config is None else config.jiance_memory_prefix,
    )
    if not decision.trigger:
        return StatusAlignOutcome(skipped=True, wrote=False, reason=decision.reason)
    if not secret:
        return StatusAlignOutcome(
            skipped=True,
            wrote=False,
            reason="GITHUB_STATUS_TOKEN 未設定，略過現況板寫入",
        )
    repo = DEFAULT_JIANCE_REPO
    if config is not None and (config.jiance_repo or "").strip():
        repo = config.jiance_repo.strip()
    if not _REPO_RE.match(repo):
        raise StatusAlignRefused("倉庫名唔合法")
    prefix = DEFAULT_JIANCE_MEMORY_PREFIX if config is None else config.jiance_memory_prefix
    path_token = sp._status_path.set(sp.status_contents_path(config))
    try:
        open_pr = _find_open_pr(repo, secret, transport)
        if open_pr is not None:
            head = sp.branch_name(str((open_pr.get("head") or {}).get("ref") or ""))
            sp.assert_writable_branch(head)
            read_ref = head
            try:
                pr_number = int(open_pr.get("number") or 0)
            except (TypeError, ValueError):
                pr_number = 0
            if pr_number <= 0:
                raise StatusAlignError("產品倉 pull request 缺少編號")
        else:
            read_ref = "main"
            pr_number = 0

        base_sha = sp._commit_sha(repo, read_ref, secret, transport)
        original, blob_sha = sp._read_status(repo, base_sha, secret, transport)
        patched = apply_align_patch(original, change)
        assert_align_only_text(original, patched)
        if patched == original:
            return StatusAlignOutcome(
                skipped=True,
                wrote=False,
                reason="代碼已入內容未變",
                pr_number=pr_number,
                item_id=_item_id_for(change, original),
            )

        checker = schema_check or (
            lambda text, slug, ref: sp.official_schema_check(text, slug, ref, secret, prefix)
        )
        ok, message = checker(patched, repo, base_sha)
        if not ok:
            reason = scrub_secret(message or "格式檢查未過", secret)
            raise StatusAlignError(f"格式檢查未過，未寫入產品倉：{reason}")

        item_id = _item_id_for(change, patched)
        body = _pr_body(patched)
        if pr_number:
            _put_status(repo, head, patched, blob_sha, secret, transport)
            _patch_pr_body(repo, pr_number, body, secret, transport)
            log.info(
                "代碼已入、記憶未確認已更新產品倉 pull request #%s（未合併，唔係確認）",
                pr_number,
            )
            return StatusAlignOutcome(
                skipped=False,
                wrote=True,
                reason="已更新同一張產品倉 pull request",
                pr_number=pr_number,
                updated_existing_pr=True,
                item_id=item_id,
            )

        branch = _new_branch_name(item_id)
        sp.assert_writable_branch(branch)
        sp._create_branch(repo, branch, base_sha, secret, transport)
        _put_status(repo, branch, patched, blob_sha, secret, transport)
        number = _open_pr(repo, branch, body, secret, transport)
        log.info("代碼已入、記憶未確認已開啟產品倉 pull request #%s（未合併，唔係確認）", number)
        return StatusAlignOutcome(
            skipped=False,
            wrote=True,
            reason="已開啟產品倉 pull request",
            pr_number=number,
            updated_existing_pr=False,
            item_id=item_id,
        )
    finally:
        sp._status_path.reset(path_token)


def _default_fetch(url: str) -> Any:
    from parking_review.github_events import github_api_get_json

    return github_api_get_json(url)


def _load_memory_blob(config: Config) -> str:
    from parking_review.git_memory import load_official_memory

    memory = load_official_memory(config)
    parts: list[str] = []
    for name in sorted(memory.files):
        parts.append(memory.files[name])
    return "\n".join(parts)


def _pull_files(repo: str, number: int, fetch: Fetch) -> list[str]:
    paths: list[str] = []
    for page in range(1, _MAX_FILE_PAGES + 1):
        url = (
            f"https://api.github.com/repos/{repo}/pulls/{int(number)}/files"
            f"?per_page=100&page={page}"
        )
        data = fetch(url)
        if not data:
            break
        if not isinstance(data, list):
            raise StatusAlignError("GitHub 改動檔清單唔係清單")
        for item in data:
            if not isinstance(item, dict):
                continue
            name = str(item.get("filename") or "").strip()
            if name:
                paths.append(name)
        if len(data) < 100:
            break
    return paths


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _earliest_main_merge(pulls: Any) -> tuple[datetime, int] | None:
    """最早一次合併入 main 嘅 (merged_at, 編號)。唔係清單或冇 merged_at 就係查唔到。"""
    if not isinstance(pulls, list):
        return None
    found: list[tuple[datetime, int]] = []
    for item in pulls:
        if not isinstance(item, dict):
            continue
        base = item.get("base") if isinstance(item.get("base"), dict) else {}
        base_ref = str(base.get("ref") or "").strip()
        if base_ref and base_ref != "main":
            continue
        merged = _parse_merged_at(str(item.get("merged_at") or ""))
        try:
            number = int(item.get("number") or 0)
        except (TypeError, ValueError):
            number = 0
        if merged is None or number <= 0:
            continue
        found.append((merged, number))
    if not found:
        return None
    return min(found)


def _parse_merged_at(value: str) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def resolve_writer_landing(repo: str, fetch: Fetch, *, ref: str = "main") -> WriterLanding | None:
    """寫入器檔案第一次合併入 main 嘅 pull request。

    先取該路徑喺 `ref` 上最舊嘅 commit，再取所屬、合併入 main 嘅 pull request。
    `/commits/{sha}/pulls` 失敗、唔係清單，或者搵唔到合併入 main 嘅 `merged_at`，
    就傳回 None。
    呼叫方可以注入 `fetch`。測試注入之後就唔打真實 GitHub。
    """
    slug = (repo or DEFAULT_JIANCE_REPO).strip() or DEFAULT_JIANCE_REPO
    if not _REPO_RE.match(slug):
        raise StatusAlignRefused("倉庫名唔合法")
    branch = (ref or "main").strip() or "main"
    oldest: dict[str, Any] | None = None
    for page in range(1, _MAX_COMMIT_PAGES + 1):
        url = (
            f"https://api.github.com/repos/{slug}/commits"
            f"?path={quote(ALIGN_SOURCE_PATH, safe='/')}"
            f"&sha={quote(branch, safe='')}"
            f"&per_page=100&page={page}"
        )
        batch = fetch(url)
        if not batch:
            break
        if not isinstance(batch, list):
            raise StatusAlignError("GitHub commit 清單唔係清單")
        tail = batch[-1]
        if isinstance(tail, dict):
            oldest = tail
        if len(batch) < 100:
            break
    if not oldest:
        return None
    sha = str(oldest.get("sha") or "").strip()
    if not sha:
        return None
    try:
        pulls = fetch(f"https://api.github.com/repos/{slug}/commits/{quote(sha, safe='')}/pulls")
    except Exception as exc:
        log.warning("讀唔到登陸 commit 所屬 pull request（%s），當未見登陸", type(exc).__name__)
        return None
    if not isinstance(pulls, list):
        return None
    merged = _earliest_main_merge(pulls)
    if merged is None:
        return None
    return WriterLanding(merged_at=merged[0], number=merged[1])


def list_merged_product_changes(
    repo: str,
    *,
    fetch: Fetch,
    memory_text: str,
    landing_at: datetime,
    now: datetime | None = None,
    days: int = ALIGN_LOOKBACK_DAYS,
    base: str = "main",
    landing_pr: int = 0,
) -> list[MergedProductChange]:
    """讀登陸之後、而且喺回望窗內合併入 main 嘅產品 PR。

    讀取走現有只讀路徑，唔用狀態欄權杖。`merged_at` 早於或等於 `landing_at` 嘅略過。
    `landing_pr` 大於 0 時，再按編號略過登陸 pull request 本身。
    """
    slug = (repo or DEFAULT_JIANCE_REPO).strip() or DEFAULT_JIANCE_REPO
    if not _REPO_RE.match(slug):
        raise StatusAlignRefused("倉庫名唔合法")
    base_ref = (base or "main").strip() or "main"
    if base_ref != "main":
        raise StatusAlignRefused("只睇合併入 main")
    landing = _as_utc(landing_at)
    if landing is None:
        raise StatusAlignRefused("未見寫入器登陸時間")
    window = max(1, int(days))
    current = _as_utc(now) or datetime.now(timezone.utc)
    found: list[tuple[datetime, MergedProductChange]] = []
    for page in range(1, _MAX_PR_PAGES + 1):
        url = (
            f"https://api.github.com/repos/{slug}/pulls"
            f"?state=closed&base={quote(base_ref, safe='')}&sort=updated&direction=desc"
            f"&per_page=100&page={page}"
        )
        batch = fetch(url)
        if not batch:
            break
        if not isinstance(batch, list):
            raise StatusAlignError("GitHub pull request 清單唔係清單")
        for item in batch:
            if not isinstance(item, dict):
                continue
            merged_at = _parse_merged_at(str(item.get("merged_at") or ""))
            merged = bool(item.get("merged")) or merged_at is not None
            base = item.get("base") if isinstance(item.get("base"), dict) else {}
            base_name = str(base.get("ref") or "").strip() or "main"
            if base_name != base_ref or not merged or merged_at is None:
                continue
            try:
                number = int(item.get("number") or 0)
            except (TypeError, ValueError):
                number = 0
            if number <= 0:
                continue
            if landing_pr > 0 and number == landing_pr:
                continue
            if merged_at <= landing or merged_at < current - timedelta(days=window):
                continue
            try:
                paths = _pull_files(slug, number, fetch)
            except Exception as exc:
                log.warning(
                    "讀唔到產品 PR #%s 嘅改動檔，保守跳過（%s）",
                    number,
                    type(exc).__name__,
                )
                continue
            html = str(item.get("html_url") or "").strip()
            if not html:
                html = f"https://github.com/{slug}/pull/{number}"
            found.append(
                (
                    merged_at,
                    MergedProductChange(
                        number=number,
                        title=str(item.get("title") or "").strip(),
                        html_url=html,
                        paths=tuple(paths),
                        memory_text=memory_text,
                        base_ref=base_name,
                        merged=True,
                    ),
                )
            )
        if len(batch) < 100:
            break
    found.sort(key=lambda item: (item[0], item[1].number))
    return [item[1] for item in found]


def _h2_chunks(text: str) -> dict[str, str]:
    return sp._h2_chunks(text)


def _align_body_span(text: str) -> tuple[int, int]:
    matches = list(_H2_RE.finditer(text or ""))
    for index, match in enumerate(matches):
        line_end = text.find("\n", match.start())
        if line_end < 0:
            line_end = len(text)
        title = text[match.start() : line_end][3:].strip()
        if title != ALIGN_SECTION:
            continue
        body_start = line_end + 1 if line_end < len(text) else len(text)
        body_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        return body_start, body_end
    raise StatusAlignRefused("現況板缺少「代碼已入、記憶未確認」節")


def _upsert_align_body(full: str, body: str, change: MergedProductChange) -> str:
    blocks = _parse_blocks(body)
    match = _match_block(blocks, change.number)
    if match is not None:
        existing = str(match.data.get("what") or "")
        if existing != ALIGN_WHAT or _CLOUD_CLAIM in existing:
            raise StatusAlignRefused("現有項目 what 已被改寫，機械人拒絕覆蓋")
        data = _item_data(match.item_id, match.revision, change)
        if _same_item(match.data, data):
            return body
        revision = _bump_revision(match.revision)
        rendered = _render_block(match.item_id, revision, change)
        return body[: match.start] + rendered + body[match.end :]
    cleaned = _drop_blank_notice(body).rstrip()
    item_id = _next_align_id(full)
    rendered = _render_block(item_id, "v1", change).rstrip() + "\n"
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
        if not item_id.startswith("ALIGN-"):
            continue
        if str(data.get("category") or "").strip() != ALIGN_CATEGORY:
            continue
        mark = _PR_MARK_RE.search(raw)
        try:
            pr_number = int(mark.group(1)) if mark else 0
        except (TypeError, ValueError):
            pr_number = 0
        blocks.append(
            _Block(
                start=match.start(),
                end=match.end(),
                item_id=item_id,
                revision=str(data.get("revision") or "v1").strip(),
                pr_number=pr_number,
                data=data,
                raw=raw,
            )
        )
    return blocks


def _match_block(blocks: list[_Block], pr_number: int) -> _Block | None:
    if pr_number <= 0:
        return None
    for block in blocks:
        if block.pr_number == pr_number:
            return block
    return None


def _item_data(item_id: str, revision: str, change: MergedProductChange) -> dict[str, Any]:
    what = _assert_fixed_what(ALIGN_WHAT)
    return {
        "id": item_id,
        "category": ALIGN_CATEGORY,
        "who": WHO,
        "what": what,
        "area": _choose_area(change.paths),
        "until_when": None,
        "links": _board_links(change),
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


def _render_block(item_id: str, revision: str, change: MergedProductChange) -> str:
    data = _item_data(item_id, revision, change)
    dumped = yaml.dump(
        data,
        Dumper=_Dumper,
        allow_unicode=True,
        sort_keys=False,
        width=1000,
        default_flow_style=False,
    ).strip() + "\n"
    marker = f"<!-- align-pr:{int(change.number)} -->"
    heading = f"### {item_id} 產品 PR #{int(change.number)}"
    return f"{heading}\n\n{marker}\n```memory-item\n{dumped}```\n"


def _assert_fixed_what(what: object) -> str:
    text = str(what or "")
    if text != ALIGN_WHAT or _CLOUD_CLAIM in text or "已經正式上雲" in text:
        raise StatusAlignRefused("what 只可以係「只入咗 main、未上雲」")
    return ALIGN_WHAT


def _assert_written_items(text: str, pr_number: int) -> None:
    try:
        start, end = _align_body_span(text)
    except StatusAlignRefused:
        raise
    for block in _parse_blocks(text[start:end]):
        if block.pr_number != pr_number:
            continue
        _assert_fixed_what(block.data.get("what"))
        if _CLOUD_CLAIM in block.raw.split("```memory-item", 1)[-1]:
            raise StatusAlignRefused("what 只可以係「只入咗 main、未上雲」")


def _choose_area(paths: tuple[str, ...]) -> str:
    hits: list[str] = []
    for path in paths:
        if _is_test_path(path) or _is_memory_path(path, DEFAULT_JIANCE_MEMORY_PREFIX):
            continue
        area = _area_for_path(path)
        if area not in hits:
            hits.append(area)
    if len(hits) == 1:
        return hits[0]
    return "其他"


def _area_for_path(path: str) -> str:
    clean = path.replace("\\", "/").lstrip("/")
    if clean.startswith("android/") or clean.startswith("lib/"):
        return "App"
    if clean.startswith(".github/") or clean.endswith(".yml") or clean.endswith(".yaml"):
        return "CI/CD"
    if clean.startswith("jiance-runtime/"):
        return "審查流程"
    if clean.startswith("terraform/") or clean.endswith(".tf"):
        return "Terraform"
    return "其他"


def _board_links(change: MergedProductChange) -> list[str]:
    links = ["HARNESS.md"]
    link = _https_pr_link(change)
    if link and link not in links:
        links.append(link)
    return links


def _https_pr_link(change: MergedProductChange) -> str:
    link = (change.html_url or "").strip()
    if not link:
        link = f"https://github.com/{DEFAULT_JIANCE_REPO}/pull/{int(change.number)}"
    if not link.startswith("https://") or sp._LOCAL_URL_RE.search(link):
        return ""
    if sp._SECRET_RE.search(link):
        return ""
    return link


def _drop_blank_notice(body: str) -> str:
    if BLANK_NOTICE not in body:
        return body
    return body.replace(BLANK_NOTICE, "", 1)


def _next_align_id(full: str) -> str:
    numbers = [int(item.split("-", 1)[1]) for item in _ALIGN_ID_RE.findall(full or "")]
    nxt = (max(numbers) + 1) if numbers else 1
    if nxt > 999:
        raise StatusAlignRefused("代碼已入編號已滿")
    return f"ALIGN-{nxt:03d}"


def _bump_revision(revision: str) -> str:
    match = _REV_RE.match((revision or "").strip())
    if not match:
        return "v2"
    return f"v{int(match.group(1)) + 1}"


def _item_id_for(change: MergedProductChange, text: str) -> str:
    try:
        start, end = _align_body_span(text)
        body = text[start:end]
    except StatusAlignRefused:
        body = text
    for block in _parse_blocks(body):
        if block.pr_number == change.number:
            return block.item_id
    return ""


def _align_summaries(text: str) -> list[tuple[str, str]]:
    try:
        start, end = _align_body_span(text)
    except StatusAlignRefused:
        return []
    out: list[tuple[str, str]] = []
    for block in _parse_blocks(text[start:end]):
        revision = block.revision if _REV_RE.match(block.revision) else "v1"
        out.append((block.item_id, revision))
    return out


def _pr_body(patched: str) -> str:
    lines = [
        "現況板只更新「代碼已入、記憶未確認」節嘅 ALIGN 項目。",
        "待確認、Demo 暫用、試行中、已知差距、開放問題、理想／未做都冇改。",
        "已拍板檔冇改。精煉包冇改戳。",
        "",
        "每一項 what 固定為「只入咗 main、未上雲」。",
        "呢張 pull request 唔係官方確認。指定確認人如果同意，先用「合 PR #N」合併。",
        "機械人唔會合併產品倉 main。",
        "",
        "代碼已入編號：",
    ]
    summaries = _align_summaries(patched)
    if not summaries:
        lines.append("- （未見 ALIGN 編號）")
    else:
        for item_id, revision in summaries:
            lines.append(f"- {item_id}（{revision}）")
    lines.extend(["", MARKER])
    return "\n".join(lines)


def _new_branch_name(item_id: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    suffix = item_id.lower().replace("-", "") if item_id else "align"
    return f"status-align/{suffix}-{stamp}"


def _find_open_pr(repo: str, token: str, transport: Transport | None) -> dict[str, Any] | None:
    found: list[dict[str, Any]] = []
    for page in range(1, 4):
        url = (
            f"https://api.github.com/repos/{repo}/pulls"
            f"?state=open&base=main&per_page=100&page={page}"
        )
        batch = sp._json_request("GET", url, None, token, transport)
        if not isinstance(batch, list) or not batch:
            break
        for item in batch:
            if not isinstance(item, dict):
                continue
            if MARKER not in str(item.get("body") or ""):
                continue
            head = sp.branch_name(str((item.get("head") or {}).get("ref") or ""))
            if head in sp.PROTECTED_BRANCHES:
                raise StatusAlignRefused("拒絕寫入產品倉 main")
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
    base = sp.branch_name(str((item.get("base") or {}).get("ref") or ""))
    head = sp.branch_name(str((item.get("head") or {}).get("ref") or ""))
    if base != "main":
        return False
    if head in sp.PROTECTED_BRANCHES or not head:
        return False
    return True


def _put_status(
    repo: str,
    branch: str,
    text: str,
    blob_sha: str,
    token: str,
    transport: Transport | None,
) -> None:
    sp.assert_writable_branch(branch)
    assert_status_file_only(sp._status_path.get())
    url = f"https://api.github.com/repos/{repo}/contents/{sp._contents_api_path()}"
    sp._json_request(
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
    sp.assert_writable_branch(branch)
    url = f"https://api.github.com/repos/{repo}/pulls"
    payload = sp._json_request(
        "POST",
        url,
        {"title": PR_TITLE, "head": branch, "base": "main", "body": body},
        token,
        transport,
    )
    if not isinstance(payload, dict):
        raise StatusAlignError("開唔到產品倉 pull request")
    try:
        number = int(payload.get("number") or 0)
    except (TypeError, ValueError):
        number = 0
    if number <= 0:
        raise StatusAlignError("產品倉 pull request 缺少編號")
    return number


def _patch_pr_body(repo: str, number: int, body: str, token: str, transport: Transport | None) -> None:
    if number <= 0:
        raise StatusAlignError("產品倉 pull request 編號無效")
    url = f"https://api.github.com/repos/{repo}/pulls/{number}"
    sp._json_request("PATCH", url, {"body": body, "title": PR_TITLE}, token, transport)


def _memory_cites_pr_outside_align(memory_text: str, number: int) -> bool:
    visible = _ALIGN_H2_RE.sub("", memory_text or "")
    return _mentions_exact_pr(visible, number)


def _mentions_exact_pr(text: str, number: int) -> bool:
    n = str(int(number))
    patterns = (
        rf"產品\s*PR\s*#\s*{n}(?!\d)",
        rf"(?<![A-Za-z0-9_])PR\s*#\s*{n}(?!\d)",
        rf"/pull/{n}(?!\d)",
        rf"align-pr:\s*{n}(?!\d)",
    )
    return any(re.search(pattern, text or "") for pattern in patterns)


def _is_memory_path(path: str, folder: str) -> bool:
    clean = path.replace("\\", "/").lstrip("/")
    root = memory_prefix(folder)
    if not root:
        return False
    return clean == root or clean.startswith(root + "/")


def _is_test_path(path: str) -> bool:
    clean = path.replace("\\", "/").strip().lstrip("/")
    if not clean or not _safe_rel(clean):
        return False
    parts = [part for part in clean.split("/") if part]
    if any(part.lower() in _TEST_SEGMENTS for part in parts[:-1]):
        return True
    name = parts[-1].lower() if parts else ""
    if name.startswith("test_") or name.endswith("_test.py") or name.endswith("_test.dart"):
        return True
    if name.endswith("test.kt"):
        return True
    return False


def _safe_rel(path: str) -> bool:
    clean = (path or "").replace("\\", "/").strip()
    if not clean or clean.startswith("/") or ".." in Path(clean).parts:
        return False
    return True
