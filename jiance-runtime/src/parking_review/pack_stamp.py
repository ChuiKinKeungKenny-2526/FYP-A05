"""精煉包日期戳窄路。

精煉包版本戳喺官方記憶屬於回流。完整回流係確認或駁回之後更新現況板、
出新一版精煉包、再喺原帖通知。收集／確認掣同原帖通知都未建成。
呢條路只做窄路日期戳，唔做嗰兩節，亦唔自動升 pack_version。

觸發：指定確認人合併一張只改官方記憶資料夾嘅產品 pull request，而且確實改到
已拍板正文，或者改到 `PACK.md` 硬規則、`required_files`、或日期戳以外嘅精煉包正文。
已拍板正文係官方記憶資料夾入面嘅 `MASTER_DESIGN.md`、`EDGE_CASES.md`、
`DECISIONS.md`、`HARNESS.md`、`DISCORD_USAGE.md`、`REPLY_REFS.md`、
`README.md`、`CODEOWNERS`、`scripts/check_memory_schema.py`。
`jiance-runtime/README.md` 唔算觸發檔。

寫入只可以改兩處，而且要一齊對齊：pack-meta 嘅 `issued_on`，同正文
「現行版本」括號入面嘅日期。日期係該次合併當日嘅香港日期
（`Asia/Hong_Kong`），唔用 UTC 日曆。`pack_version` 保持檔案入面當下字串。

唔改硬規則、`required_files`、其他精煉包正文，亦唔改其他官方記憶檔。
唔解除 `PACK.md` 嘅 CODEOWNERS 保護。唔自行合併。「合 PR #N」只可以由
指定確認人使用。唔喺 Discord 原帖發通知。
唔觸及只改 `CURRENT_STATUS.md` 嘅 ALIGN／PEND 寫入器 pull request，
亦唔觸及只改現況板嘅官方記憶 pull request。
若日期戳已經係該次合併嘅香港日期，或者確認人已經喺同一張官方記憶
pull request 自己改咗戳，就跳過，唔開空 pull request。

寫入用 `GITHUB_STATUS_TOKEN`（Secret Manager 名稱 `github-status-token`），
同現況板窄路同一支權杖。未設定權杖就略過：唔開 pull request、唔寫入、唔算確認。
機械人拒絕推送產品倉 `main`，亦拒絕合併。

模型文字同 Discord 訊息處理唔可以呼叫呢條路。只可以由程式排程觸發。
官方文字「精煉包版本戳寫入仍然尚未上線」唔由呢條路改，亦唔等於已經上線。

只記寫入器第一次出現喺產品 `main` 之後先合併嘅官方記憶 pull request。
登陸以本檔喺 `main` 最早一次合併入 main 嘅 pull request 為準。
查唔到就當未見登陸，嗰個週期完全唔寫。14 日回望只補登陸之後嘅空窗。
"""

from __future__ import annotations

import base64
import contextvars
import json
import logging
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, unquote, urlparse
from zoneinfo import ZoneInfo

from parking_review.config import (
    DEFAULT_JIANCE_MEMORY_PREFIX,
    DEFAULT_JIANCE_REPO,
    join_memory_path,
    memory_prefix,
    Config,
)
from parking_review import status_pending as sp

log = logging.getLogger(__name__)

PACK_BASENAME = "PACK.md"
STATUS_BASENAME = "CURRENT_STATUS.md"
PACK_PATH = join_memory_path(DEFAULT_JIANCE_MEMORY_PREFIX, PACK_BASENAME)
SOURCE_PATH = "jiance-runtime/src/parking_review/pack_stamp.py"
MARKER = "<!-- pack-stamp-date -->"
PR_TITLE = "精煉包：只更新日期戳"
COMMIT_MESSAGE = "精煉包：只更新日期戳"
PROGRAM_CALLER = "program"
MODEL_REFUSAL = "模型唔可以呼叫呢個寫入器"
LOOKBACK_DAYS = 14
HK = ZoneInfo("Asia/Hong_Kong")

# 已拍板正文，路徑相對官方記憶資料夾。現況板唔算。
# README.md 同 CODEOWNERS 只係呢個資料夾入面嗰份。
RATIFIED_FILES = frozenset(
    {
        "MASTER_DESIGN.md",
        "EDGE_CASES.md",
        "DECISIONS.md",
        "HARNESS.md",
        "DISCORD_USAGE.md",
        "REPLY_REFS.md",
        "README.md",
        "CODEOWNERS",
        "scripts/check_memory_schema.py",
    }
)

_pack_path: contextvars.ContextVar[str] = contextvars.ContextVar(
    "pack_stamp_contents_path",
    default=PACK_PATH,
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISSUED_RE = re.compile(
    r'(?m)^(issued_on:\s*)(["\']?)(?P<date>\d{4}-\d{2}-\d{2})\2[ \t]*$'
)
_VERSION_LINE_RE = re.compile(
    r"(?m)^(\*\*現行版本：[^*]+?\*\*[（(])(?P<date>\d{4}-\d{2}-\d{2})([）)])"
)
_PACK_VERSION_RE = re.compile(r"(?m)^pack_version:\s*(\S+)\s*$")
_BODY_VERSION_RE = re.compile(r"\*\*現行版本：([^*]+)\*\*")
_VERSION_TOKEN_RE = re.compile(r"PACK-v\d+\.\d+")
_HARD_RE = re.compile(r"(?ms)^## 硬規則[^\n]*\n.*?(?=^## |\Z)")
_REQUIRED_RE = re.compile(r"(?ms)^required_files:\n(?:[ \t]+- [^\n]+\n)+")
_OWNER_RE = re.compile(r"(?<![A-Za-z0-9])@([A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?)")
_MAX_PR_PAGES = 3
_MAX_FILE_PAGES = 10
_MAX_COMMIT_PAGES = 5

SchemaCheck = Callable[[str, str, str], tuple[bool, str]]
Transport = sp.Transport
Fetch = Callable[[str], Any]


class PackStampRefused(RuntimeError):
    """拒絕寫入。訊息唔可以帶 token，亦唔係確認。"""


class PackStampError(RuntimeError):
    """GitHub 或格式檢查失敗。訊息唔可以帶 token，亦唔係確認。"""


@dataclass(frozen=True)
class WriterLanding:
    merged_at: datetime
    number: int


@dataclass(frozen=True)
class OfficialMemoryChange:
    """程式由 GitHub 讀到嘅已合併官方記憶 PR。唔係模型句子。"""

    number: int
    title: str
    html_url: str
    paths: tuple[str, ...]
    merged_at: datetime
    merged_by: str
    base_ref: str = "main"
    merged: bool = True
    pack_patch: str | None = None
    pack_patch_missing: bool = False


@dataclass(frozen=True)
class ChangeClass:
    kind: str
    reason: str
    number: int = 0


@dataclass(frozen=True)
class ChosenStamp:
    issued_on: str
    pr_number: int
    merged_at: datetime


@dataclass(frozen=True)
class PackStampOutcome:
    skipped: bool
    wrote: bool
    reason: str
    pr_number: int = 0
    updated_existing_pr: bool = False
    confirmed: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "confirmed", False)


def pack_contents_path(config: Config | None = None) -> str:
    if config is None:
        prefix = DEFAULT_JIANCE_MEMORY_PREFIX
    else:
        prefix = config.jiance_memory_prefix
    return join_memory_path(prefix, PACK_BASENAME)


def status_token() -> str:
    """同一支 `GITHUB_STATUS_TOKEN`。唔讀其他權杖。"""
    return sp.status_token()


def scrub_secret(text: str, secret: str = "") -> str:
    return sp.scrub_secret(text, secret)


def hong_kong_date(moment: datetime) -> str:
    """合併時間轉成香港日曆。唔用 UTC 嗰日。"""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(HK).date().isoformat()


def confirmer_logins_from_codeowners(text: str) -> frozenset[str]:
    """指定確認人就係官方記憶 CODEOWNERS 入面嘅 @登入。唔寫死第二個名單。"""
    found = []
    for login in _OWNER_RE.findall(text or ""):
        key = _norm_login(login)
        if key and key not in found:
            found.append(key)
    return frozenset(found)


def sync_from_model_text(text: str, **_ignored: Any) -> PackStampOutcome:
    """模型句子唔可以啟動寫入。參數入面嘅文字唔會寫入，亦唔會回顯。"""
    _ = text
    return PackStampOutcome(skipped=True, wrote=False, reason=MODEL_REFUSAL)


def classify_change(
    change: OfficialMemoryChange,
    *,
    confirmers: frozenset[str],
    prefix: str = DEFAULT_JIANCE_MEMORY_PREFIX,
) -> ChangeClass:
    """分四類：略過、要寫日期、確認人已經改戳、淨係改戳。"""
    number = int(change.number or 0) if change is not None else 0
    if change is None or not change.merged or number <= 0:
        return ChangeClass("ignore", "未合併入 main", number)
    if (change.base_ref or "").strip() != "main":
        return ChangeClass("ignore", "唔係合併入 main", number)
    paths = tuple((path or "").strip() for path in change.paths if (path or "").strip())
    if not paths:
        return ChangeClass("ignore", "睇唔到改動檔，保守唔寫", number)
    if any(not _safe_rel(path) for path in paths):
        return ChangeClass("ignore", "改動路徑不安全，保守唔寫", number)
    rels = [_memory_rel(path, prefix) for path in paths]
    if any(rel is None for rel in rels):
        return ChangeClass("ignore", "唔係只改官方記憶", number)
    clean = [rel for rel in rels if rel]
    if len(clean) != len(rels):
        return ChangeClass("ignore", "改動路徑不安全，保守唔寫", number)
    login = _norm_login(change.merged_by)
    if not login:
        return ChangeClass("ignore", "睇唔到合併人，保守唔寫", number)
    allowed = {_norm_login(item) for item in confirmers if _norm_login(item)}
    if not allowed or login not in allowed:
        return ChangeClass("ignore", "唔係指定確認人合併", number)
    if clean and all(rel == STATUS_BASENAME for rel in clean):
        return ChangeClass("ignore", "只改現況板，唔更新精煉包日期戳", number)

    ratified = any(rel in RATIFIED_FILES for rel in clean)
    pack_in_diff = PACK_BASENAME in clean
    if pack_in_diff and (change.pack_patch is None or change.pack_patch_missing):
        return ChangeClass("ignore", "睇唔到精煉包改動，保守唔寫", number)
    stamp = False
    other = False
    if pack_in_diff:
        stamp, other = analyze_pack_patch(change.pack_patch or "")
    if stamp and (other or ratified):
        return ChangeClass("stamp_owned", "確認人已經自己改咗精煉包日期戳", number)
    if stamp:
        return ChangeClass("stamp_only", "只改日期戳，唔再寫", number)
    if other or ratified:
        return ChangeClass("substantive", "要更新精煉包日期戳", number)
    return ChangeClass("ignore", "未改已拍板正文或精煉包日期戳以外嘅正文", number)


def analyze_pack_patch(patch: str) -> tuple[bool, bool]:
    """回傳 (日期戳有改，日期戳以外有改)。"""
    removed_norm: list[str] = []
    added_norm: list[str] = []
    removed_dates: list[str] = []
    added_dates: list[str] = []
    other = False
    for sign, line in _diff_changed_lines(patch or ""):
        normalized = _normalize_stamp_line(line)
        if normalized is None:
            other = True
            continue
        date = _line_stamp_date(line)
        if date is None:
            other = True
            continue
        if sign == "-":
            removed_norm.append(normalized)
            removed_dates.append(date)
        else:
            added_norm.append(normalized)
            added_dates.append(date)
    if removed_norm != added_norm:
        other = True
    return removed_dates != added_dates, other


def choose_stamp_update(
    changes: list[OfficialMemoryChange],
    *,
    confirmers: frozenset[str],
    prefix: str = DEFAULT_JIANCE_MEMORY_PREFIX,
) -> tuple[ChosenStamp | None, list[ChangeClass]]:
    """最新一次實質官方記憶合併先決定日期。確認人同張 PR 改過戳就唔寫。"""
    notes: list[ChangeClass] = []
    ranked: list[tuple[OfficialMemoryChange, str]] = []
    ordered = sorted(changes or [], key=lambda item: (_as_utc(item.merged_at), item.number))
    for change in ordered:
        decision = classify_change(change, confirmers=confirmers, prefix=prefix)
        notes.append(decision)
        if decision.kind in {"substantive", "stamp_owned"}:
            ranked.append((change, decision.kind))
    if not ranked:
        return None, notes
    latest, kind = ranked[-1]
    if kind == "stamp_owned":
        return None, notes
    when = _as_utc(latest.merged_at)
    return ChosenStamp(hong_kong_date(when), int(latest.number), when), notes


def assert_pack_stamp_only(before: str, after: str) -> None:
    """前後只可以差在兩處日期。版本、硬規則、required_files 必須相同。"""
    if _mask_stamp_dates(before) != _mask_stamp_dates(after):
        raise PackStampRefused("拒絕改日期戳以外嘅精煉包內容")
    if _hard_rules(before) != _hard_rules(after):
        raise PackStampRefused("拒絕改硬規則")
    if _required_files(before) != _required_files(after):
        raise PackStampRefused("拒絕改 required_files")
    if _pack_versions(before) != _pack_versions(after):
        raise PackStampRefused("拒絕改 pack_version")
    if _version_tokens(before) != _version_tokens(after):
        raise PackStampRefused("拒絕改 pack_version")


def assert_pack_only(path: str) -> None:
    """只准寫精煉包。CODEOWNERS、現況板、已拍板檔都拒絕。"""
    name = unquote((path or "").strip().lstrip("/"))
    allowed = _pack_path.get()
    base = name.rsplit("/", 1)[-1]
    if base == "CODEOWNERS":
        raise PackStampRefused("拒絕改 CODEOWNERS，唔解除精煉包保護")
    if name != allowed or base != PACK_BASENAME:
        raise PackStampRefused("只可以寫精煉包日期戳")


def github_write_guard(method: str, url: str, payload: dict[str, Any] | None = None) -> None:
    """讀取可以睇 main。寫入只可以係精煉包分支。合併同推 main 一律擋。"""
    verb = (method or "").upper()
    path = urlparse(url or "").path
    if sp._MERGE_RE.search(path):
        raise PackStampRefused("拒絕合併產品倉")
    if verb == "GET":
        return
    if verb not in {"PUT", "POST", "PATCH"}:
        raise PackStampRefused("拒絕呢個 GitHub 寫入方法")
    contents = sp._CONTENTS_RE.search(path)
    if contents:
        assert_pack_only(unquote(contents.group(1)))
        _require_writable_branch(str((payload or {}).get("branch") or ""))
        return
    if path.endswith("/git/refs"):
        _require_writable_branch(str((payload or {}).get("ref") or ""))
        return
    if re.search(r"/git/refs/heads/", path):
        _require_writable_branch(unquote(path.split("/git/refs/", 1)[-1]))
        return
    if path.rstrip("/").endswith("/pulls") and verb == "POST":
        _require_writable_branch(str((payload or {}).get("head") or ""))
        if sp.branch_name(str((payload or {}).get("base") or "")) != "main":
            raise PackStampRefused("產品倉 pull request 只可以對住 main 開，但唔合併")
        return
    if re.search(r"/pulls/\d+$", path) and verb == "PATCH":
        if payload:
            for key in ("head", "base", "state", "merge"):
                if key in payload:
                    raise PackStampRefused("拒絕改產品倉 pull request 嘅合併狀態")
        return
    raise PackStampRefused("拒絕精煉包日期戳寫入範圍以外嘅請求")


def apply_pack_stamp(pack_md: str, issued_on: str) -> str:
    """只改 `issued_on` 同「現行版本」括號入面嘅日期。兩處寫同一個香港日期。"""
    target = _assert_date(issued_on)
    before_versions = _pack_versions(pack_md)
    before_tokens = _version_tokens(pack_md)
    before_hard = _hard_rules(pack_md)
    before_required = _required_files(pack_md)
    before_mask = _mask_stamp_dates(pack_md)
    if _stamp_dates(pack_md) == (target, target):
        return pack_md

    def issued_sub(match: re.Match[str]) -> str:
        return f"{match.group(1)}{match.group(2)}{target}{match.group(2)}"

    def version_sub(match: re.Match[str]) -> str:
        return f"{match.group(1)}{target}{match.group(3)}"

    patched, issued_count = _ISSUED_RE.subn(issued_sub, pack_md, count=1)
    patched, version_count = _VERSION_LINE_RE.subn(version_sub, patched, count=1)
    if issued_count != 1 or version_count != 1:
        raise PackStampRefused("精煉包日期戳必須剛好各有一處")
    if _stamp_dates(patched) != (target, target):
        raise PackStampRefused("日期戳未對齊")
    if _mask_stamp_dates(patched) != before_mask:
        raise PackStampRefused("拒絕改日期戳以外嘅精煉包內容")
    if _hard_rules(patched) != before_hard:
        raise PackStampRefused("拒絕改硬規則")
    if _required_files(patched) != before_required:
        raise PackStampRefused("拒絕改 required_files")
    if _pack_versions(patched) != before_versions or _version_tokens(patched) != before_tokens:
        raise PackStampRefused("拒絕改 pack_version")
    assert_pack_stamp_only(pack_md, patched)
    return patched


def check_patched_pack(root: Path, patched: str) -> tuple[bool, str]:
    """把補丁寫入樹入面嘅 PACK.md，再跑官方格式檢查。"""
    if not root.is_dir():
        return False, "官方記憶資料夾唔喺樹入面"
    target = root / PACK_BASENAME
    if not target.is_file():
        return False, "官方樹缺少精煉包"
    original = target.read_text(encoding="utf-8")
    try:
        assert_pack_stamp_only(original, patched)
    except PackStampRefused as exc:
        return False, str(exc)
    target.write_text(patched, encoding="utf-8")
    return sp.run_official_checker(root)


def official_pack_schema_check(
    patched: str,
    repo: str,
    ref: str,
    token: str,
    prefix: str | None = None,
) -> tuple[bool, str]:
    """下載該 ref 嘅樹，對補丁後嘅 PACK.md 跑格式檢查。"""
    folder = DEFAULT_JIANCE_MEMORY_PREFIX if prefix is None else memory_prefix(prefix)
    try:
        blob = sp._fetch_tarball(repo, ref, token)
        with tempfile.TemporaryDirectory(prefix="pack-stamp-schema-") as tmp:
            extracted = sp._extract_tarball(blob, Path(tmp))
            root = extracted / folder if folder else extracted
            return check_patched_pack(root, patched)
    except (PackStampError, PackStampRefused, sp.StatusPendingError, sp.StatusPendingRefused, OSError) as exc:
        return False, scrub_secret(str(exc), token)


def sync_pack_stamp(
    issued_on: str,
    *,
    source_pr: int,
    config: Config | None = None,
    caller: str = "",
    token: str | None = None,
    transport: Transport | None = None,
    schema_check: SchemaCheck | None = None,
) -> PackStampOutcome:
    """寫入或略過。任何失敗都返回結果，唔拋成確認，亦唔寫 main。"""
    if caller != PROGRAM_CALLER:
        return PackStampOutcome(skipped=True, wrote=False, reason=MODEL_REFUSAL)
    secret = status_token() if token is None else (token or "")
    secret = secret.strip()
    try:
        return _sync(issued_on, int(source_pr or 0), config, secret, transport, schema_check)
    except (PackStampRefused, PackStampError, sp.StatusPendingRefused, sp.StatusPendingError) as exc:
        reason = scrub_secret(str(exc), secret)
        log.warning("精煉包日期戳未寫入（唔係確認）：%s", reason)
        return PackStampOutcome(skipped=True, wrote=False, reason=reason)
    except Exception as exc:
        reason = scrub_secret(type(exc).__name__, secret)
        log.warning("精煉包日期戳未寫入（唔係確認）：%s", reason)
        return PackStampOutcome(skipped=True, wrote=False, reason=reason)


def run_pack_stamp_cycle(
    config: Config | None = None,
    *,
    token: str | None = None,
    fetch: Fetch | None = None,
    transport: Transport | None = None,
    schema_check: SchemaCheck | None = None,
    now: datetime | None = None,
    landing_at: datetime | None = None,
    landing_pr: int | None = None,
    confirmer_logins: frozenset[str] | None = None,
) -> list[PackStampOutcome]:
    """程式一個週期。呼叫方固定係程式，唔接收模型句子。"""
    secret = status_token() if token is None else (token or "")
    secret = secret.strip()
    if not secret:
        return [
            PackStampOutcome(
                skipped=True,
                wrote=False,
                reason="GITHUB_STATUS_TOKEN 未設定，略過精煉包日期戳",
            )
        ]
    cfg = config or Config()
    getter = fetch or _default_fetch
    prefix = cfg.jiance_memory_prefix or DEFAULT_JIANCE_MEMORY_PREFIX
    repo = (cfg.jiance_repo or DEFAULT_JIANCE_REPO).strip() or DEFAULT_JIANCE_REPO
    try:
        if not sp._REPO_RE.match(repo):
            raise PackStampRefused("倉庫名唔合法")
        owners = confirmer_logins
        if owners is None:
            owners = load_confirmer_logins(repo, getter, prefix)
        if not owners:
            return [
                PackStampOutcome(
                    skipped=True,
                    wrote=False,
                    reason="睇唔到指定確認人，保守唔寫",
                )
            ]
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
                PackStampOutcome(
                    skipped=True,
                    wrote=False,
                    reason="未見寫入器登陸 main，保守唔寫",
                )
            ]
        changes = list_official_memory_merges(
            repo,
            fetch=getter,
            landing_at=resolved,
            now=now,
            base=cfg.jiance_ref or "main",
            landing_pr=skip_number,
            prefix=prefix,
        )
    except (PackStampError, PackStampRefused, sp.StatusPendingError, sp.StatusPendingRefused) as exc:
        return [PackStampOutcome(skipped=True, wrote=False, reason=scrub_secret(str(exc), secret))]
    except Exception as exc:
        return [PackStampOutcome(skipped=True, wrote=False, reason=scrub_secret(type(exc).__name__, secret))]

    chosen, notes = choose_stamp_update(changes, confirmers=owners, prefix=prefix)
    if chosen is None:
        reasons = [item.reason for item in notes if item.kind != "substantive"]
        if any(item.kind == "stamp_owned" for item in notes) and not any(
            "自己改咗" in reason for reason in reasons
        ):
            reasons.append("確認人已經自己改咗精煉包日期戳")
        if not reasons:
            reasons = ["未見要更新日期戳嘅官方記憶合併"]
        return [PackStampOutcome(skipped=True, wrote=False, reason=reason) for reason in reasons]
    return [
        sync_pack_stamp(
            chosen.issued_on,
            source_pr=chosen.pr_number,
            config=cfg,
            caller=PROGRAM_CALLER,
            token=secret,
            transport=transport,
            schema_check=schema_check,
        )
    ]


def resolve_writer_landing(repo: str, fetch: Fetch, *, ref: str = "main") -> WriterLanding | None:
    """寫入器檔案第一次合併入 main 嘅 pull request。查唔到就當未見登陸。"""
    slug = (repo or DEFAULT_JIANCE_REPO).strip() or DEFAULT_JIANCE_REPO
    if not sp._REPO_RE.match(slug):
        raise PackStampRefused("倉庫名唔合法")
    branch = (ref or "main").strip() or "main"
    oldest: dict[str, Any] | None = None
    for page in range(1, _MAX_COMMIT_PAGES + 1):
        url = (
            f"https://api.github.com/repos/{slug}/commits"
            f"?path={quote(SOURCE_PATH, safe='/')}"
            f"&sha={quote(branch, safe='')}"
            f"&per_page=100&page={page}"
        )
        batch = fetch(url)
        if not batch:
            break
        if not isinstance(batch, list):
            raise PackStampError("GitHub commit 清單唔係清單")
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


def load_confirmer_logins(repo: str, fetch: Fetch, prefix: str) -> frozenset[str]:
    path = join_memory_path(prefix, "CODEOWNERS")
    encoded = "/".join(quote(part, safe="") for part in path.split("/"))
    url = f"https://api.github.com/repos/{repo}/contents/{encoded}?ref=main"
    payload = fetch(url)
    if not isinstance(payload, dict):
        return frozenset()
    encoded_body = str(payload.get("content") or "")
    try:
        text = base64.b64decode(encoded_body).decode("utf-8")
    except (ValueError, UnicodeError):
        return frozenset()
    return confirmer_logins_from_codeowners(text)


def list_official_memory_merges(
    repo: str,
    *,
    fetch: Fetch,
    landing_at: datetime,
    now: datetime | None = None,
    days: int = LOOKBACK_DAYS,
    base: str = "main",
    landing_pr: int = 0,
    prefix: str = DEFAULT_JIANCE_MEMORY_PREFIX,
) -> list[OfficialMemoryChange]:
    """讀登陸之後、而且喺回望窗內合併入 main 嘅 pull request。"""
    slug = (repo or DEFAULT_JIANCE_REPO).strip() or DEFAULT_JIANCE_REPO
    if not sp._REPO_RE.match(slug):
        raise PackStampRefused("倉庫名唔合法")
    base_ref = (base or "main").strip() or "main"
    if base_ref != "main":
        raise PackStampRefused("只睇合併入 main")
    landing = _as_utc(landing_at)
    window = max(1, int(days))
    current = _as_utc(now) or datetime.now(timezone.utc)
    found: list[OfficialMemoryChange] = []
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
            raise PackStampError("GitHub pull request 清單唔係清單")
        for item in batch:
            if not isinstance(item, dict):
                continue
            change = _change_from_pull(item, slug)
            if change is None or change.base_ref != base_ref or not change.merged:
                continue
            if landing_pr > 0 and change.number == landing_pr:
                continue
            merged_at = _as_utc(change.merged_at)
            if merged_at <= landing or merged_at < current - timedelta(days=window):
                continue
            try:
                paths, patch, missing = _pull_files(slug, change.number, fetch, prefix)
            except Exception as exc:
                log.warning(
                    "讀唔到產品 PR #%s 嘅改動檔，保守跳過（%s）",
                    change.number,
                    type(exc).__name__,
                )
                continue
            found.append(
                OfficialMemoryChange(
                    number=change.number,
                    title=change.title,
                    html_url=change.html_url,
                    paths=paths,
                    merged_at=merged_at,
                    merged_by=change.merged_by,
                    base_ref=change.base_ref,
                    merged=True,
                    pack_patch=patch,
                    pack_patch_missing=missing,
                )
            )
        if len(batch) < 100:
            break
    found.sort(key=lambda item: (item.merged_at, item.number))
    return found


def _sync(
    issued_on: str,
    source_pr: int,
    config: Config | None,
    secret: str,
    transport: Transport | None,
    schema_check: SchemaCheck | None,
) -> PackStampOutcome:
    target = _assert_date(issued_on)
    if source_pr <= 0:
        raise PackStampRefused("官方記憶 pull request 編號無效")
    if not secret:
        return PackStampOutcome(
            skipped=True,
            wrote=False,
            reason="GITHUB_STATUS_TOKEN 未設定，略過精煉包日期戳",
        )
    repo = DEFAULT_JIANCE_REPO
    if config is not None and (config.jiance_repo or "").strip():
        repo = config.jiance_repo.strip()
    if not sp._REPO_RE.match(repo):
        raise PackStampRefused("倉庫名唔合法")
    prefix = DEFAULT_JIANCE_MEMORY_PREFIX if config is None else config.jiance_memory_prefix
    path_token = _pack_path.set(pack_contents_path(config))
    try:
        open_pr = _find_open_pr(repo, secret, transport)
        if open_pr is not None:
            head = sp.branch_name(str((open_pr.get("head") or {}).get("ref") or ""))
            _require_writable_branch(head)
            read_ref = head
            try:
                pr_number = int(open_pr.get("number") or 0)
            except (TypeError, ValueError):
                pr_number = 0
            if pr_number <= 0:
                raise PackStampError("產品倉 pull request 缺少編號")
        else:
            read_ref = "main"
            pr_number = 0

        base_sha = _commit_sha(repo, read_ref, secret, transport)
        original, blob_sha = _read_pack(repo, base_sha, secret, transport)
        patched = apply_pack_stamp(original, target)
        assert_pack_stamp_only(original, patched)
        if patched == original:
            return PackStampOutcome(
                skipped=True,
                wrote=False,
                reason="日期戳已經係呢次合併嘅香港日期",
                pr_number=pr_number,
            )

        checker = schema_check or (
            lambda text, slug, ref: official_pack_schema_check(text, slug, ref, secret, prefix)
        )
        ok, message = checker(patched, repo, base_sha)
        if not ok:
            reason = scrub_secret(message or "格式檢查未過", secret)
            raise PackStampError(f"格式檢查未過，未寫入產品倉：{reason}")

        body = _pr_body(target, source_pr)
        if pr_number:
            _put_pack(repo, head, patched, blob_sha, secret, transport)
            _patch_pr_body(repo, pr_number, body, secret, transport)
            log.info("精煉包日期戳已更新產品倉 pull request #%s（未合併，唔係確認）", pr_number)
            return PackStampOutcome(
                skipped=False,
                wrote=True,
                reason="已更新同一張產品倉 pull request",
                pr_number=pr_number,
                updated_existing_pr=True,
            )

        branch = _new_branch_name()
        _require_writable_branch(branch)
        _create_branch(repo, branch, base_sha, secret, transport)
        _put_pack(repo, branch, patched, blob_sha, secret, transport)
        number = _open_pr(repo, branch, body, secret, transport)
        log.info("精煉包日期戳已開啟產品倉 pull request #%s（未合併，唔係確認）", number)
        return PackStampOutcome(
            skipped=False,
            wrote=True,
            reason="已開啟產品倉 pull request",
            pr_number=number,
            updated_existing_pr=False,
        )
    finally:
        _pack_path.reset(path_token)


def _default_fetch(url: str) -> Any:
    from parking_review.github_events import github_api_get_json

    return github_api_get_json(url)


def _change_from_pull(item: dict[str, Any], repo: str) -> OfficialMemoryChange | None:
    merged_at = _parse_time(str(item.get("merged_at") or ""))
    merged = bool(item.get("merged")) or merged_at is not None
    base = item.get("base") if isinstance(item.get("base"), dict) else {}
    base_name = str(base.get("ref") or "").strip() or "main"
    merger = item.get("merged_by") if isinstance(item.get("merged_by"), dict) else {}
    try:
        number = int(item.get("number") or 0)
    except (TypeError, ValueError):
        number = 0
    if number <= 0 or not merged or merged_at is None:
        return None
    html = str(item.get("html_url") or "").strip()
    if not html:
        html = f"https://github.com/{repo}/pull/{number}"
    return OfficialMemoryChange(
        number=number,
        title=str(item.get("title") or "").strip(),
        html_url=html,
        paths=(),
        merged_at=merged_at,
        merged_by=str(merger.get("login") or "").strip(),
        base_ref=base_name,
        merged=True,
    )


def _pull_files(
    repo: str,
    number: int,
    fetch: Fetch,
    prefix: str,
) -> tuple[tuple[str, ...], str | None, bool]:
    paths: list[str] = []
    patch: str | None = None
    missing = False
    seen_pack = False
    for page in range(1, _MAX_FILE_PAGES + 1):
        url = (
            f"https://api.github.com/repos/{repo}/pulls/{int(number)}/files"
            f"?per_page=100&page={page}"
        )
        data = fetch(url)
        if not data:
            break
        if not isinstance(data, list):
            raise PackStampError("GitHub 改動檔清單唔係清單")
        for item in data:
            if not isinstance(item, dict):
                continue
            name = str(item.get("filename") or "").strip()
            if not name:
                continue
            paths.append(name)
            if _memory_rel(name, prefix) == PACK_BASENAME:
                seen_pack = True
                if "patch" not in item or item.get("patch") is None:
                    missing = True
                    patch = None
                else:
                    patch = str(item.get("patch") or "")
                    missing = False
        if len(data) < 100:
            break
    if not seen_pack:
        return tuple(paths), None, False
    return tuple(paths), patch, missing


def _diff_changed_lines(patch: str) -> list[tuple[str, str]]:
    changed: list[tuple[str, str]] = []
    for line in (patch or "").splitlines():
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith("+"):
            changed.append(("+", line[1:]))
        elif line.startswith("-"):
            changed.append(("-", line[1:]))
    return changed


def _line_stamp_date(line: str) -> str | None:
    stripped = (line or "").strip()
    issued = _ISSUED_RE.match(stripped)
    if issued:
        return issued.group("date")
    version = _VERSION_LINE_RE.match(stripped)
    if version:
        return version.group("date")
    return None


def _normalize_stamp_line(line: str) -> str | None:
    stripped = (line or "").strip()
    if _ISSUED_RE.match(stripped):
        return _ISSUED_RE.sub(
            lambda match: f"{match.group(1)}{match.group(2)}DATE{match.group(2)}",
            stripped,
            count=1,
        )
    if _VERSION_LINE_RE.match(stripped):
        return _VERSION_LINE_RE.sub(
            lambda match: f"{match.group(1)}DATE{match.group(3)}",
            stripped,
            count=1,
        )
    return None


def _assert_date(value: str) -> str:
    text = (value or "").strip()
    if not _DATE_RE.fullmatch(text):
        raise PackStampRefused("日期必須係 YYYY-MM-DD")
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise PackStampRefused("日期必須係 YYYY-MM-DD") from exc
    return text


def _stamp_dates(text: str) -> tuple[str, str]:
    issued = list(_ISSUED_RE.finditer(text or ""))
    version = list(_VERSION_LINE_RE.finditer(text or ""))
    if len(issued) != 1 or len(version) != 1:
        raise PackStampRefused("精煉包日期戳必須剛好各有一處")
    return issued[0].group("date"), version[0].group("date")


def _mask_stamp_dates(text: str) -> str:
    issued = list(_ISSUED_RE.finditer(text or ""))
    version = list(_VERSION_LINE_RE.finditer(text or ""))
    if len(issued) != 1 or len(version) != 1:
        raise PackStampRefused("精煉包日期戳必須剛好各有一處")

    def issued_sub(match: re.Match[str]) -> str:
        return f"{match.group(1)}{match.group(2)}YYYY-MM-DD{match.group(2)}"

    def version_sub(match: re.Match[str]) -> str:
        return f"{match.group(1)}YYYY-MM-DD{match.group(3)}"

    masked, issued_count = _ISSUED_RE.subn(issued_sub, text, count=1)
    masked, version_count = _VERSION_LINE_RE.subn(version_sub, masked, count=1)
    if issued_count != 1 or version_count != 1:
        raise PackStampRefused("精煉包日期戳必須剛好各有一處")
    return masked


def _hard_rules(text: str) -> str:
    found = list(_HARD_RE.finditer(text or ""))
    if len(found) != 1:
        raise PackStampRefused("睇唔到硬規則，拒絕寫入")
    return found[0].group(0)


def _required_files(text: str) -> str:
    found = list(_REQUIRED_RE.finditer(text or ""))
    if len(found) != 1:
        raise PackStampRefused("睇唔到 required_files，拒絕寫入")
    return found[0].group(0)


def _pack_versions(text: str) -> tuple[str, str]:
    meta = _PACK_VERSION_RE.search(text or "")
    body = _BODY_VERSION_RE.search(text or "")
    if not meta or not body:
        raise PackStampRefused("睇唔到 pack_version，拒絕寫入")
    return meta.group(1).strip(), body.group(1).strip()


def _version_tokens(text: str) -> list[str]:
    return _VERSION_TOKEN_RE.findall(text or "")


def _memory_rel(path: str, prefix: str) -> str | None:
    clean = (path or "").replace("\\", "/").lstrip("/")
    root = memory_prefix(prefix)
    if not root:
        return clean
    if clean == root:
        return ""
    if clean.startswith(root + "/"):
        return clean[len(root) + 1 :]
    return None


def _safe_rel(path: str) -> bool:
    clean = (path or "").replace("\\", "/").strip()
    if not clean or clean.startswith("/") or ".." in Path(clean).parts:
        return False
    return True


def _norm_login(value: str) -> str:
    return (value or "").strip().lstrip("@").lower()


def _as_utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_time(value: str) -> datetime | None:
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


def _earliest_main_merge(pulls: Any) -> tuple[datetime, int] | None:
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
        merged = _parse_time(str(item.get("merged_at") or ""))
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


def _require_writable_branch(ref: str) -> None:
    try:
        sp.assert_writable_branch(ref)
    except sp.StatusPendingRefused as exc:
        raise PackStampRefused("拒絕寫入產品倉 main") from exc


def _pr_body(issued_on: str, source_pr: int) -> str:
    lines = [
        "呢張係程式路徑，唔係官方確認。",
        "官方文字仍然寫「精煉包版本戳寫入仍然尚未上線」。",
        f"只改精煉包日期戳，對齊產品 PR #{int(source_pr)} 合併當日嘅香港日期 {issued_on}。",
        "issued_on 同「現行版本」括號入面嘅日期會一齊改，pack_version 保持不變。",
        "唔改硬規則，唔改 required_files，唔改其他官方記憶檔。",
        "指定確認人如果同意，先用「合 PR #N」合併。",
        "機械人唔會合併產品倉 main。",
        "",
        MARKER,
    ]
    return "\n".join(lines)


def _new_branch_name() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"pack-stamp/date-{stamp}"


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
            head = sp.branch_name(str((item.get("head") or {}).get("ref") or ""))
            if head in sp.PROTECTED_BRANCHES:
                raise PackStampRefused("拒絕寫入產品倉 main")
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


def _contents_api_path() -> str:
    return "/".join(quote(part, safe="") for part in _pack_path.get().split("/"))


def _commit_sha(repo: str, ref: str, token: str, transport: Transport | None) -> str:
    if sp.branch_name(ref) in sp.PROTECTED_BRANCHES and ref not in {"main", "master"}:
        raise PackStampRefused("拒絕寫入產品倉 main")
    url = f"https://api.github.com/repos/{repo}/commits/{quote(ref, safe='')}"
    payload = _json_request("GET", url, None, token, transport)
    if not isinstance(payload, dict) or not payload.get("sha"):
        raise PackStampError("讀唔到產品倉 commit")
    return str(payload["sha"])


def _read_pack(repo: str, ref: str, token: str, transport: Transport | None) -> tuple[str, str]:
    url = (
        f"https://api.github.com/repos/{repo}/contents/{_contents_api_path()}"
        f"?ref={quote(ref, safe='')}"
    )
    payload = _json_request("GET", url, None, token, transport)
    if not isinstance(payload, dict):
        raise PackStampError("讀唔到精煉包")
    encoded = str(payload.get("content") or "")
    try:
        text = base64.b64decode(encoded).decode("utf-8")
    except (ValueError, UnicodeError) as exc:
        raise PackStampError("精煉包內容解唔開") from exc
    blob_sha = str(payload.get("sha") or "")
    if not blob_sha:
        raise PackStampError("精煉包缺少 blob 識別")
    return text, blob_sha


def _create_branch(repo: str, branch: str, sha: str, token: str, transport: Transport | None) -> None:
    _require_writable_branch(branch)
    url = f"https://api.github.com/repos/{repo}/git/refs"
    _json_request(
        "POST",
        url,
        {"ref": f"refs/heads/{branch}", "sha": sha},
        token,
        transport,
    )


def _put_pack(
    repo: str,
    branch: str,
    text: str,
    blob_sha: str,
    token: str,
    transport: Transport | None,
) -> None:
    _require_writable_branch(branch)
    assert_pack_only(_pack_path.get())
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
    _require_writable_branch(branch)
    url = f"https://api.github.com/repos/{repo}/pulls"
    payload = _json_request(
        "POST",
        url,
        {"title": PR_TITLE, "head": branch, "base": "main", "body": body},
        token,
        transport,
    )
    if not isinstance(payload, dict):
        raise PackStampError("開唔到產品倉 pull request")
    try:
        number = int(payload.get("number") or 0)
    except (TypeError, ValueError):
        number = 0
    if number <= 0:
        raise PackStampError("產品倉 pull request 缺少編號")
    return number


def _patch_pr_body(repo: str, number: int, body: str, token: str, transport: Transport | None) -> None:
    if number <= 0:
        raise PackStampError("產品倉 pull request 編號無效")
    url = f"https://api.github.com/repos/{repo}/pulls/{number}"
    _json_request("PATCH", url, {"body": body, "title": PR_TITLE}, token, transport)


def _json_request(
    method: str,
    url: str,
    payload: dict[str, Any] | None,
    token: str,
    transport: Transport | None,
) -> Any:
    github_write_guard(method, url, payload)
    try:
        status, raw = sp._send(method, url, payload, token, transport)
    except sp.StatusPendingRefused as exc:
        raise PackStampRefused(scrub_secret(str(exc), token)) from exc
    except sp.StatusPendingError as exc:
        raise PackStampError(scrub_secret(str(exc), token)) from exc
    if status >= 400:
        raise PackStampError(f"HTTP {status}")
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise PackStampError("GitHub 回應唔係 JSON") from exc
