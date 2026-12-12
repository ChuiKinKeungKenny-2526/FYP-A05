"""完整回流：收集、確認掣、升精煉包版本、原討論通知。

指定確認人先發「收集」。系統列出待確認隊列，一次只處理一項。
兩個入口共用允許名單、審計同版本指紋：
（甲）顧問對話入面嘅「收集」；
（乙）只有擁有者可用嘅後備私人頻道確認掣。
私人頻道掣係後備入口嘅實作選擇，唔係第三個入口。細確認頁若日後要做，
必須呼叫同一個 `sync_return_flow`，唔可以另立允許名單。而家唔開公開頁。

撳確認掣或駁回之後，程式開一張對住產品 `main` 嘅 pull request：
更新現況板、升 `pack_version`（唔係只改日期）、駁回時先寫可搜尋嘅已駁回決策。
指定確認人合併之後先至算寫入。機械人拒絕推 `main`、拒絕合併、
唔改硬規則、唔解除 `PACK.md` 嘅 CODEOWNERS 保護。

官方記憶仍然寫完整回流尚未建成。呢個模組唔改嗰句。
第一線、模型、Emoji、讚好、一句「OK」都唔可以確認。
"""

from __future__ import annotations

import base64
import contextvars
import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, unquote, urlparse
from zoneinfo import ZoneInfo

import yaml

from parking_review.config import (
    DEFAULT_JIANCE_MEMORY_PREFIX,
    DEFAULT_JIANCE_REPO,
    join_memory_path,
    memory_prefix,
    Config,
)
from parking_review.confirm_guard import is_short_confirm_only
from parking_review.git_memory import load_official_memory
from parking_review import pack_stamp as ps
from parking_review import status_pending as sp

log = logging.getLogger(__name__)

HK = ZoneInfo("Asia/Hong_Kong")
BUTTON_CALLER = "confirmer-button"
MODEL_REFUSAL = "模型唔可以呼叫呢個寫入器"
SURFACE_ADVISOR = "advisor"
SURFACE_BACKUP = "backup"
MARKER = "<!-- return-flow -->"
NOT_LIVE_SENTENCE = "完整回流（收集／確認\u63a3、出新一版精煉包、原帖通知）仍然尚未建成"
CONFIRM_CONTROL = "確認\u63a3"
BLANK_NOTICE = sp.BLANK_NOTICE
PROGRAM_PATHS = frozenset({"CURRENT_STATUS.md", "DECISIONS.md", "PACK.md"})

_USER_AGENT = "parking-review-bot/0.1 (return flow)"
_GITHUB_ACCEPT = "application/vnd.github+json"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ITEM_RE = re.compile(r"^(PEND|DEMO)-\d{3}$")
_ID_LINE_RE = re.compile(r"(?m)^id:\s*['\"]?([A-Z]+-\d{3})['\"]?\s*$")
_BLOCK_RE = re.compile(r"(?ms)^###[^\n]*\n.*?^```\s*$")
_BUTTON_RE = re.compile(
    r"^rf:([ckv]):((?:PEND|DEMO)-\d{3}):([0-9a-f]{64}|-):([0-9a-f]{12})$"
)
_COLLECT_RE = re.compile(r"^收集[。.!！]?$")
_DISCORD_URL_RE = re.compile(
    r"https://(?:discord\.com|discordapp\.com)/channels/(\d+)/(\d+)(?:/\d+)?"
)
_META_VER_RE = re.compile(
    r"(?m)^(pack_version:\s*)([\"']?)(PACK-v\d+\.\d+)\2(\s*)$"
)
_BODY_VER_RE = re.compile(
    r"(?m)^(\*\*現行版本：)(PACK-v\d+\.\d+)(\*\*[（(]\d{4}-\d{2}-\d{2}[）)][^\n]*)$"
)
_DECISION_FENCE_RE = re.compile(r"(?ms)^###[^\n]*\n.*?^```\s*$")
_LOCAL_URL_RE = re.compile(r"localhost|127\.0\.0\.1|0\.0\.0\.0", re.I)

SURFACE_LABEL = {
    SURFACE_ADVISOR: "顧問對話入面嘅收集",
    SURFACE_BACKUP: "擁有者後備私人頻道" + CONFIRM_CONTROL,
}

SchemaCheck = Callable[[dict[str, str], str, str], tuple[bool, str]]
Transport = sp.Transport
_allowed_paths: contextvars.ContextVar[frozenset[str]] = contextvars.ContextVar(
    "return_flow_allowed_paths",
    default=frozenset(
        join_memory_path(DEFAULT_JIANCE_MEMORY_PREFIX, name) for name in PROGRAM_PATHS
    ),
)


class ReturnFlowRefused(RuntimeError):
    """拒絕寫入。訊息唔可以帶 token，亦唔等於已經寫入。"""


class ReturnFlowError(RuntimeError):
    """GitHub 或格式檢查失敗。訊息唔可以帶 token。"""


@dataclass(frozen=True)
class QueueItem:
    item_id: str
    kind: str
    short_version: str
    body: str
    fingerprint: str
    area: str
    thread_url: str
    links: tuple[str, ...]


@dataclass(frozen=True)
class ButtonSpec:
    label: str
    custom_id: str


@dataclass(frozen=True)
class CollectionCard:
    text: str
    buttons: tuple[ButtonSpec, ...]
    item_id: str = ""
    total: int = 0


@dataclass(frozen=True)
class ButtonPress:
    action: str
    disposition: str
    item_id: str
    fingerprint: str
    body_digest: str


@dataclass(frozen=True)
class Actor:
    discord_user_id: str
    surface: str


@dataclass(frozen=True)
class DecisionPatch:
    status_md: str
    decisions_md: str
    pack_md: str
    item: QueueItem
    decision_id: str
    action: str
    disposition: str


@dataclass(frozen=True)
class ReturnFlowOutcome:
    skipped: bool
    wrote: bool
    reason: str
    pr_number: int = 0
    item_id: str = ""
    action: str = ""
    disposition: str = ""
    notice: str = ""
    thread_url: str = ""
    confirmed: bool = False

    def __post_init__(self) -> None:
        # 開咗 pull request 都未算寫入。指定確認人合併之後先至算。
        object.__setattr__(self, "confirmed", False)


def status_token() -> str:
    """同一支 `GITHUB_STATUS_TOKEN`。唔讀其他權杖。"""
    return sp.status_token()


def scrub_secret(text: str, secret: str = "") -> str:
    return sp.scrub_secret(text, secret)


def hong_kong_today(now: datetime | None = None) -> str:
    return ps.hong_kong_date(now or datetime.now(timezone.utc))


def is_collect_command(text: str) -> bool:
    """「收集」先至列出隊列。呢句本身唔係確認。"""
    return bool(_COLLECT_RE.fullmatch((text or "").strip()))


def is_unofficial_ack(text: str, *, is_reaction: bool = False) -> bool:
    """Emoji、讚好、一句「OK」、打字「確認」永遠唔算確認。"""
    if is_reaction:
        return True
    raw = (text or "").strip()
    if not raw:
        return False
    if raw in {"讚好", "👍", "✅", "✔️", "✔"}:
        return True
    return is_short_confirm_only(raw)


def collect_surface(channel_kind: str) -> str:
    """兩個入口。其他頻道唔係第三個入口。"""
    if channel_kind == "confirmer_thread":
        return SURFACE_ADVISOR
    if channel_kind == "pending_notice":
        return SURFACE_BACKUP
    return ""


def body_digest(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def thread_id_from_url(url: str) -> str:
    match = _DISCORD_URL_RE.search(url or "")
    if not match:
        return ""
    return match.group(2)


def authorize(actor: Actor, confirmer_user_id: str) -> None:
    """兩個入口共用呢一個允許名單。顧問在唔在都唔查。"""
    if actor is None or actor.surface not in {SURFACE_ADVISOR, SURFACE_BACKUP}:
        raise ReturnFlowRefused("唔係兩個允許入口之一")
    expected = (confirmer_user_id or "").strip()
    got = (actor.discord_user_id or "").strip()
    if not expected or got != expected:
        raise ReturnFlowRefused("唔喺允許名單")


def require_single(item_ids: list[str]) -> None:
    if len(item_ids) != 1 or not item_ids[0]:
        raise ReturnFlowRefused("一次只可以處理一項，唔會批量確認")


def audit_fields(
    *,
    actor: Actor,
    item: QueueItem,
    action: str,
    disposition: str,
    now: datetime | None = None,
) -> dict[str, str]:
    """兩個入口同一組審計欄。只係入口名稱唔同。"""
    if action == "confirm":
        action_label = "撳咗" + CONFIRM_CONTROL
        disposition_label = "無"
    elif disposition == "keep":
        action_label = "駁回，保留已做"
        disposition_label = "保留"
    elif disposition == "revert":
        action_label = "駁回，要改返"
        disposition_label = "要改返"
    else:
        raise ReturnFlowRefused("駁回必須講明保留定要改返")
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return {
        "入口": SURFACE_LABEL[actor.surface],
        "動作": action_label,
        "項目": item.item_id,
        "短版本": item.short_version,
        "指紋": item.fingerprint or "無",
        "見過正文": body_digest(item.body),
        "確認人": (actor.discord_user_id or "").strip(),
        "處置": disposition_label,
        "時間": moment.astimezone(HK).isoformat(timespec="seconds"),
    }


def parse_queue(status_md: str, *, today: str) -> list[QueueItem]:
    """待確認項目在前。已過期 Demo 暫用跟住再出現，一次仍然只處理頭一項。"""
    return _pending_items(status_md) + _expired_demos(status_md, today)


def collection_card(status_md: str, *, today: str) -> CollectionCard:
    items = parse_queue(status_md, today=today)
    if not items:
        return CollectionCard(
            text=(
                "待確認隊列而家係空。已過期嘅 Demo 暫用都冇。\n"
                "唔會自動確認，亦唔會批量確認。\n"
                "Emoji、讚好、一句「OK」唔算確認。"
            ),
            buttons=(),
            total=0,
        )
    item = items[0]
    lines = [
        f"待確認隊列：今次只處理第 1 項，共 {len(items)} 項。",
        f"編號：{item.item_id}",
        f"短版本：{item.short_version}",
        "正文：",
        item.body or "（呢項未有正文）",
        "",
        "官方記憶確認係指定確認人自己改檔並合併。打字「確認」、Emoji、讚好、一句「OK」唔算確認。",
        "顧問唔係必要閘口。唔會批量確認。",
        "正文若已改過，舊確認作廢。官方記憶確認係指定確認人自己改檔並合併。指紋若有，會綁死確認人見過嗰份正文。",
    ]
    if item.kind == "demo":
        lines.append("呢個 Demo 暫用已過期。官方記憶確認係指定確認人自己改檔並合併。")
    elif any(other.kind == "demo" for other in items[1:]):
        count = sum(1 for other in items if other.kind == "demo")
        lines.append(f"另外有 {count} 個已過期 Demo 暫用，排喺後面逐項再出現。")
    if len(items) > 1:
        lines.append("其餘項目排喺後面。官方記憶確認係指定確認人自己改檔並合併。")
    buttons = (
        ButtonSpec(CONFIRM_CONTROL, _custom_id("c", item)),
        ButtonSpec("駁回，保留", _custom_id("k", item)),
        ButtonSpec("駁回，要改返", _custom_id("v", item)),
    )
    return CollectionCard(
        text="\n".join(lines),
        buttons=buttons,
        item_id=item.item_id,
        total=len(items),
    )


def parse_button(custom_id: str) -> ButtonPress | None:
    match = _BUTTON_RE.fullmatch((custom_id or "").strip())
    if not match:
        return None
    code, item_id, fingerprint, digest = match.groups()
    if code == "c":
        action, disposition = "confirm", ""
    elif code == "k":
        action, disposition = "reject", "keep"
    else:
        action, disposition = "reject", "revert"
    return ButtonPress(
        action=action,
        disposition=disposition,
        item_id=item_id,
        fingerprint="" if fingerprint == "-" else fingerprint,
        body_digest=digest,
    )


def disposition_sentence(disposition: str) -> str:
    if disposition == "keep":
        return "已經按暫行指引做咗、或者已經入產品 main 嘅普通部份，保留。"
    if disposition == "revert":
        return "已經按暫行指引做咗、或者已經入產品 main 嘅普通部份，要改返。"
    raise ReturnFlowRefused("駁回必須講明保留定要改返")


def origin_notice(
    *,
    item: QueueItem,
    action: str,
    disposition: str,
    pr_number: int,
    decision_id: str = "",
) -> str:
    """原討論通知。駁回要講明已做嘅普通部份係保留定要改返。"""
    version = item.short_version or "未編號"
    if action == "confirm":
        lines = [
            f"回流通知：指定確認人已經對住短版本 {version}（{item.item_id}）撳咗{CONFIRM_CONTROL}。",
        ]
        if item.kind == "demo":
            lines.append("呢個已過期 Demo 暫用留喺現況板。官方記憶確認係指定確認人自己改檔並合併。")
        else:
            lines.append("呢項會喺現況板待確認隊列移除。")
    else:
        lines = [
            f"回流通知：指定確認人已經駁回短版本 {version}（{item.item_id}）。",
            disposition_sentence(disposition),
        ]
        if disposition == "revert":
            lines.append(
                "駁回之後仲有代碼要改返，現況板會留對應項目，並設 revert_remaining: true。"
            )
        else:
            lines.append("呢項唔會長期留喺現況板，會寫入可搜尋嘅決策紀錄。")
        if decision_id:
            lines.append(f"決策編號：{decision_id}。")
    lines.append("新一版精煉包會升 pack_version。硬規則冇改。")
    lines.append(
        f"現況板同已拍板正文要等指定確認人合併產品 PR #{int(pr_number)} 先至算寫入。"
    )
    lines.append("機械人冇合併，亦冇推產品 main。")
    return "\n".join(lines)


def bump_pack_version(pack_md: str) -> str:
    """只升 pack_version。日期戳、硬規則、required_files 保持不變。"""
    meta = _META_VER_RE.search(pack_md or "")
    body = _BODY_VER_RE.search(pack_md or "")
    if not meta or not body:
        raise ReturnFlowRefused("睇唔到 pack_version，拒絕寫入")
    if meta.group(3) != body.group(2):
        raise ReturnFlowRefused("精煉包版本唔一致，拒絕寫入")
    new_version = _next_pack_version(meta.group(3))
    patched, meta_count = _META_VER_RE.subn(
        lambda match: f"{match.group(1)}{match.group(2)}{new_version}{match.group(2)}{match.group(4)}",
        pack_md,
        count=1,
    )
    patched, body_count = _BODY_VER_RE.subn(
        lambda match: f"{match.group(1)}{new_version}{match.group(3)}",
        patched,
        count=1,
    )
    if meta_count != 1 or body_count != 1:
        raise ReturnFlowRefused("pack_version 必須剛好各有一處")
    assert_pack_version_bump_only(pack_md, patched)
    return patched


def assert_pack_version_bump_only(before: str, after: str) -> None:
    if ps._hard_rules(before) != ps._hard_rules(after):
        raise ReturnFlowRefused("拒絕改硬規則")
    if ps._required_files(before) != ps._required_files(after):
        raise ReturnFlowRefused("拒絕改 required_files")
    if ps._stamp_dates(before) != ps._stamp_dates(after):
        raise ReturnFlowRefused("拒絕改日期戳")
    old_meta, old_body = ps._pack_versions(before)
    new_meta, new_body = ps._pack_versions(after)
    if old_meta != old_body or new_meta != new_body:
        raise ReturnFlowRefused("精煉包版本唔一致，拒絕寫入")
    if new_meta != _next_pack_version(old_meta):
        raise ReturnFlowRefused("pack_version 只可以升一個次版本")
    if _mask_pack_version(before) != _mask_pack_version(after):
        raise ReturnFlowRefused("拒絕改版本以外嘅精煉包內容")
    if before.count(NOT_LIVE_SENTENCE) > after.count(NOT_LIVE_SENTENCE):
        raise ReturnFlowRefused("拒絕改官方記憶尚未建成呢句")


def apply_decision(
    status_md: str,
    decisions_md: str,
    pack_md: str,
    press: ButtonPress,
    *,
    today: str,
) -> DecisionPatch:
    """按確認人或駁回，組出三份檔。未呼叫 GitHub。"""
    require_single([press.item_id])
    if not _DATE_RE.fullmatch(today or ""):
        raise ReturnFlowRefused("日期唔合法")
    if press.action == "confirm" and press.disposition:
        raise ReturnFlowRefused(f"{CONFIRM_CONTROL}唔可以同時駁回")
    if press.action == "reject" and press.disposition not in {"keep", "revert"}:
        raise ReturnFlowRefused("駁回必須講明保留定要改返")
    if press.action not in {"confirm", "reject"}:
        raise ReturnFlowRefused("只可以確認或駁回")
    item = _find_item(status_md, press.item_id, today)
    if item is None:
        raise ReturnFlowRefused("隊列已經冇呢一項。官方記憶確認係指定確認人自己改檔並合併。")
    if not _seen_text_matches(item, press):
        raise ReturnFlowRefused("正文已經改過，舊確認作廢。官方記憶確認係指定確認人自己改檔並合併。")

    pack_after = bump_pack_version(pack_md)
    status_after = status_md
    decisions_after = decisions_md
    decision_id = ""
    if item.kind == "pend" or (item.kind == "demo" and press.action == "reject"):
        status_after = _remove_memory_block(status_after, item.item_id)
        if item.kind == "pend":
            status_after = _ensure_pending_blank(status_after)
    if press.action == "reject":
        decisions_after, decision_id = _append_decision(
            decisions_md,
            status_after,
            item,
            press.disposition,
            today,
        )
        if press.disposition == "revert":
            status_after = _append_align(status_after, item, decision_id)
    assert_board_edit(
        status_md,
        status_after,
        item=item,
        action=press.action,
        disposition=press.disposition,
    )
    if press.action == "confirm" and decisions_after != decisions_md:
        raise ReturnFlowRefused("確認唔寫入決策紀錄")
    if press.action == "reject":
        assert_decisions_append_only(decisions_md, decisions_after)
    assert_pack_version_bump_only(pack_md, pack_after)
    return DecisionPatch(
        status_md=status_after,
        decisions_md=decisions_after,
        pack_md=pack_after,
        item=item,
        decision_id=decision_id,
        action=press.action,
        disposition=press.disposition,
    )


def assert_board_edit(
    before: str,
    after: str,
    *,
    item: QueueItem,
    action: str,
    disposition: str,
) -> None:
    left = sp._h2_chunks(before)
    right = sp._h2_chunks(after)
    if set(left) != set(right):
        raise ReturnFlowRefused("拒絕改現況板章節結構")
    mutable = {"待確認", "代碼已入、記憶未確認", "Demo 暫用"}
    for title, chunk in left.items():
        if title in mutable:
            continue
        if right.get(title) != chunk:
            raise ReturnFlowRefused(f"拒絕改動「{title or '前文'}」")
    if before.count(NOT_LIVE_SENTENCE) > after.count(NOT_LIVE_SENTENCE):
        raise ReturnFlowRefused("拒絕改官方記憶尚未建成呢句")

    if item.kind == "pend":
        if _has_id(right.get("待確認", ""), item.item_id):
            raise ReturnFlowRefused("確認或駁回之後應移出待確認")
        for block in sp._parse_blocks(left.get("待確認", "")):
            if block.item_id == item.item_id:
                continue
            if block.raw not in right.get("待確認", ""):
                raise ReturnFlowRefused("拒絕改其他待確認項目")
    elif left.get("待確認", "") != right.get("待確認", ""):
        raise ReturnFlowRefused("拒絕改待確認")

    align_before = left.get("代碼已入、記憶未確認", "")
    align_after = right.get("代碼已入、記憶未確認", "")
    if disposition == "revert":
        if "revert_remaining: true" not in align_after:
            raise ReturnFlowRefused("駁回後要改返必須設 revert_remaining: true")
        for raw, _data in _memory_blocks(align_before):
            if raw not in align_after:
                raise ReturnFlowRefused("拒絕改現有代碼已入項目")
        if "align-pr:" in align_after[len(align_before.rstrip()) :]:
            raise ReturnFlowRefused("回流唔可以佔用狀態欄嘅 align-pr 標記")
    elif align_before != align_after:
        raise ReturnFlowRefused("拒絕改代碼已入、記憶未確認")

    demo_before = left.get("Demo 暫用", "")
    demo_after = right.get("Demo 暫用", "")
    if item.kind == "demo" and action == "reject":
        if _has_id(demo_after, item.item_id):
            raise ReturnFlowRefused("已駁回 Demo 唔應留喺現況板")
        for raw, data in _memory_blocks(demo_before):
            if str(data.get("id") or "") == item.item_id:
                continue
            if raw not in demo_after:
                raise ReturnFlowRefused("拒絕改其他 Demo")
    elif demo_before != demo_after:
        raise ReturnFlowRefused(f"{CONFIRM_CONTROL}唔會延長或改寫 Demo")


def assert_decisions_append_only(before: str, after: str) -> str:
    if before == after:
        raise ReturnFlowRefused("駁回必須寫入決策紀錄")
    old_ids = _dec_ids(before)
    new_ids = _dec_ids(after)
    added = new_ids - old_ids
    if len(added) != 1 or (old_ids - new_ids):
        raise ReturnFlowRefused("只可以新增一條已駁回決策")
    for raw in _decision_raws(before):
        if raw not in after:
            raise ReturnFlowRefused("拒絕改已有決策")
    decision_id = next(iter(added))
    block = _decision_block(after, decision_id)
    if "status: 已駁回" not in block:
        raise ReturnFlowRefused("新決策必須係已駁回")
    if "status: 已拍板" in block:
        raise ReturnFlowRefused("機械人唔可以寫已拍板結論")
    try:
        start, end = _section_span(after, "已駁回")
    except ReturnFlowRefused as exc:
        raise ReturnFlowRefused("決策檔缺少「已駁回」節") from exc
    if decision_id not in after[start:end]:
        raise ReturnFlowRefused("已駁回決策必須寫入已駁回節")
    return decision_id


def github_write_guard(method: str, url: str, payload: dict[str, Any] | None = None) -> None:
    """讀取可以睇 main。寫入只可以係三份允許檔嘅分支。合併同推 main 一律擋。"""
    verb = (method or "").upper()
    path = urlparse(url or "").path
    if sp._MERGE_RE.search(path):
        raise ReturnFlowRefused("拒絕合併產品倉")
    if verb == "GET":
        return
    if verb not in {"PUT", "POST", "PATCH"}:
        raise ReturnFlowRefused("拒絕呢個 GitHub 寫入方法")
    contents = sp._CONTENTS_RE.search(path)
    if contents:
        _assert_allowed_file(unquote(contents.group(1)))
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
            raise ReturnFlowRefused("產品倉 pull request 只可以對住 main 開，但唔合併")
        return
    if re.search(r"/pulls/\d+$", path) and verb == "PATCH":
        if payload:
            for key in ("head", "base", "state", "merge"):
                if key in payload:
                    raise ReturnFlowRefused("拒絕改產品倉 pull request 嘅合併狀態")
        return
    raise ReturnFlowRefused("拒絕回流寫入範圍以外嘅請求")


def check_patched_tree(root: Path, changed: dict[str, str]) -> tuple[bool, str]:
    """喺官方記憶資料夾套上補丁，再跑格式檢查。"""
    if not root.is_dir():
        return False, "官方記憶資料夾唔喺樹入面"
    try:
        for name, text in changed.items():
            if name not in PROGRAM_PATHS:
                raise ReturnFlowRefused("拒絕寫入允許範圍以外嘅檔案")
            if name == "CODEOWNERS":
                raise ReturnFlowRefused("拒絕改 CODEOWNERS，唔解除精煉包保護")
            target = root / name
            if not target.is_file():
                return False, f"官方樹缺少 {name}"
            original = target.read_text(encoding="utf-8")
            if name == "PACK.md":
                assert_pack_version_bump_only(original, text)
            target.write_text(text, encoding="utf-8")
    except ReturnFlowRefused as exc:
        return False, str(exc)
    return sp.run_official_checker(root)


def official_return_schema_check(
    changed: dict[str, str],
    repo: str,
    ref: str,
    token: str,
    prefix: str | None = None,
) -> tuple[bool, str]:
    folder = DEFAULT_JIANCE_MEMORY_PREFIX if prefix is None else memory_prefix(prefix)
    try:
        blob = sp._fetch_tarball(repo, ref, token)
        import tempfile

        with tempfile.TemporaryDirectory(prefix="return-flow-schema-") as tmp:
            extracted = sp._extract_tarball(blob, Path(tmp))
            root = extracted / folder if folder else extracted
            return check_patched_tree(root, changed)
    except (ReturnFlowError, ReturnFlowRefused, sp.StatusPendingError, sp.StatusPendingRefused, OSError) as exc:
        return False, scrub_secret(str(exc), token)


def sync_from_model_text(text: str, **_ignored: Any) -> ReturnFlowOutcome:
    """模型句子唔可以啟動寫入。參數入面嘅文字唔會寫入，亦唔會回顯。"""
    _ = text
    return ReturnFlowOutcome(skipped=True, wrote=False, reason=MODEL_REFUSAL)


def sync_return_flow(
    press: ButtonPress,
    *,
    actor: Actor,
    config: Config | None = None,
    caller: str = "",
    confirmer_user_id: str = "",
    token: str | None = None,
    transport: Transport | None = None,
    schema_check: SchemaCheck | None = None,
    now: datetime | None = None,
) -> ReturnFlowOutcome:
    """寫入或略過。任何失敗都返回結果，唔拋成已寫入，亦唔寫 main。"""
    if caller != BUTTON_CALLER:
        return ReturnFlowOutcome(skipped=True, wrote=False, reason=MODEL_REFUSAL)
    secret = status_token() if token is None else (token or "")
    secret = secret.strip()
    try:
        authorize(actor, confirmer_user_id)
        require_single([press.item_id])
        if is_unofficial_ack(press.action, is_reaction=False) and press.action not in {
            "confirm",
            "reject",
        }:
            raise ReturnFlowRefused("Emoji、讚好、一句「OK」唔算確認")
        if not secret:
            return ReturnFlowOutcome(
                skipped=True,
                wrote=False,
                reason="GITHUB_STATUS_TOKEN 未設定，略過回流寫入",
            )
        return _sync(
            press,
            actor,
            config,
            secret,
            transport,
            schema_check,
            now,
        )
    except (ReturnFlowRefused, ReturnFlowError, sp.StatusPendingRefused, sp.StatusPendingError) as exc:
        reason = scrub_secret(str(exc), secret)
        log.warning("回流未寫入（未合併）：%s", reason)
        return ReturnFlowOutcome(skipped=True, wrote=False, reason=reason)
    except Exception as exc:
        reason = scrub_secret(type(exc).__name__, secret)
        log.warning("回流未寫入（未合併）：%s", reason)
        return ReturnFlowOutcome(skipped=True, wrote=False, reason=reason)


def load_status_for_collect(config: Config) -> str:
    """收集時讀當下現況板。寫入時會再讀 GitHub，正文不一致就作廢。"""
    memory = load_official_memory(config)
    return memory.files["CURRENT_STATUS.md"]


def _sync(
    press: ButtonPress,
    actor: Actor,
    config: Config | None,
    secret: str,
    transport: Transport | None,
    schema_check: SchemaCheck | None,
    now: datetime | None,
) -> ReturnFlowOutcome:
    repo = DEFAULT_JIANCE_REPO
    if config is not None and (config.jiance_repo or "").strip():
        repo = config.jiance_repo.strip()
    if not sp._REPO_RE.match(repo):
        raise ReturnFlowRefused("倉庫名唔合法")
    prefix = DEFAULT_JIANCE_MEMORY_PREFIX if config is None else config.jiance_memory_prefix
    today = hong_kong_today(now)
    paths = {name: join_memory_path(prefix, name) for name in PROGRAM_PATHS}
    token = _allowed_paths.set(frozenset(paths.values()))
    try:
        return _sync_bound(press, actor, repo, prefix, paths, secret, transport, schema_check, now, today)
    finally:
        _allowed_paths.reset(token)


def _sync_bound(
    press: ButtonPress,
    actor: Actor,
    repo: str,
    prefix: str,
    paths: dict[str, str],
    secret: str,
    transport: Transport | None,
    schema_check: SchemaCheck | None,
    now: datetime | None,
    today: str,
) -> ReturnFlowOutcome:
    base_sha = _commit_sha(repo, "main", secret, transport)
    current: dict[str, str] = {}
    blobs: dict[str, str] = {}
    for name, path in paths.items():
        text, blob_sha = _read_file(repo, path, base_sha, secret, transport)
        current[name] = text
        blobs[name] = blob_sha
    patch = apply_decision(
        current["CURRENT_STATUS.md"],
        current["DECISIONS.md"],
        current["PACK.md"],
        press,
        today=today,
    )
    changed: dict[str, str] = {}
    if patch.status_md != current["CURRENT_STATUS.md"]:
        changed["CURRENT_STATUS.md"] = patch.status_md
    if patch.decisions_md != current["DECISIONS.md"]:
        changed["DECISIONS.md"] = patch.decisions_md
    changed["PACK.md"] = patch.pack_md
    open_pr = _find_open_pr(repo, secret, transport)
    if open_pr is not None:
        number = int(open_pr.get("number") or 0)
        return ReturnFlowOutcome(
            skipped=True,
            wrote=False,
            reason=(
                f"已有一張未合併嘅回流 pull request #{number}，"
                "一次只處理一項，唔會批量確認"
            ),
            pr_number=number,
            item_id=patch.item.item_id,
            action=patch.action,
            disposition=patch.disposition,
            thread_url=patch.item.thread_url,
        )
    checker = schema_check or (
        lambda files, slug, ref: official_return_schema_check(files, slug, ref, secret, prefix)
    )
    ok, message = checker(changed, repo, base_sha)
    if not ok:
        reason = scrub_secret(message or "格式檢查未過", secret)
        raise ReturnFlowError(f"格式檢查未過，未寫入產品倉：{reason}")
    audit = audit_fields(
        actor=actor,
        item=patch.item,
        action=patch.action,
        disposition=patch.disposition,
        now=now,
    )
    branch = _new_branch_name(patch.item.item_id)
    _require_writable_branch(branch)
    _create_branch(repo, branch, base_sha, secret, transport)
    for name, text in changed.items():
        _put_file(
            repo,
            paths[name],
            branch,
            text,
            blobs[name],
            _commit_message(name),
            secret,
            transport,
        )
    body = _pr_body(patch, audit)
    number = _open_pr(repo, branch, _pr_title(patch), body, secret, transport)
    notice = origin_notice(
        item=patch.item,
        action=patch.action,
        disposition=patch.disposition,
        pr_number=number,
        decision_id=patch.decision_id,
    )
    log.info("回流已開啟產品倉 pull request #%s（未合併，唔算寫入完成）", number)
    return ReturnFlowOutcome(
        skipped=False,
        wrote=True,
        reason="已開啟產品倉 pull request，未合併",
        pr_number=number,
        item_id=patch.item.item_id,
        action=patch.action,
        disposition=patch.disposition,
        notice=notice,
        thread_url=patch.item.thread_url,
    )


def _pending_items(status_md: str) -> list[QueueItem]:
    try:
        start, end = _section_span(status_md, "待確認")
    except ReturnFlowRefused:
        return []
    items: list[QueueItem] = []
    for block in sp._parse_blocks(status_md[start:end]):
        items.append(_item_from_pending(block))
    return items


def _expired_demos(status_md: str, today: str) -> list[QueueItem]:
    try:
        start, end = _section_span(status_md, "Demo 暫用")
    except ReturnFlowRefused:
        return []
    items: list[QueueItem] = []
    for raw, data in _memory_blocks(status_md[start:end]):
        if str(data.get("category") or "").strip() != "Demo 暫用":
            continue
        item_id = str(data.get("id") or "").strip()
        if not item_id.startswith("DEMO-"):
            continue
        until = data.get("until_when")
        until_text = until.strip() if isinstance(until, str) else ""
        if not _DATE_RE.fullmatch(until_text) or until_text >= today:
            continue
        links = _link_tuple(data.get("links"))
        items.append(
            QueueItem(
                item_id=item_id,
                kind="demo",
                short_version=str(data.get("revision") or "v1").strip() or "v1",
                body=str(data.get("what") or "").strip(),
                fingerprint="",
                area=_safe_area(str(data.get("area") or "")),
                thread_url=_discord_link(links),
                links=links,
            )
        )
        _ = raw
    return items


def _item_from_pending(block: sp._Block) -> QueueItem:
    links = _link_tuple(block.data.get("links"))
    return QueueItem(
        item_id=block.item_id,
        kind="pend",
        short_version=_short_version(block),
        body=str(block.data.get("what") or "").strip(),
        fingerprint=block.fingerprint,
        area=_safe_area(str(block.data.get("area") or "")),
        thread_url=_discord_link(links),
        links=links,
    )


def _find_item(status_md: str, item_id: str, today: str) -> QueueItem | None:
    if not _ITEM_RE.fullmatch(item_id or ""):
        return None
    for item in parse_queue(status_md, today=today):
        if item.item_id == item_id:
            return item
    return None


def _seen_text_matches(item: QueueItem, press: ButtonPress) -> bool:
    if (item.fingerprint or "") != (press.fingerprint or ""):
        return False
    digest = body_digest(item.body)
    shown = (press.body_digest or "").strip().lower()
    if len(shown) < 12 or not digest.startswith(shown):
        return False
    return True


def _short_version(block: sp._Block) -> str:
    if block.short_key:
        return block.short_key
    heading = block.raw.splitlines()[0] if block.raw else ""
    found = re.search(r"建議\s+(v[0-9][A-Za-z0-9._-]*)", heading)
    if found:
        return found.group(1)
    revision = (block.revision or "").strip()
    return revision or "未編號"


def _custom_id(code: str, item: QueueItem) -> str:
    fingerprint = item.fingerprint or "-"
    digest = body_digest(item.body)[:12]
    return f"rf:{code}:{item.item_id}:{fingerprint}:{digest}"


def _next_pack_version(current: str) -> str:
    match = re.fullmatch(r"PACK-v(\d+)\.(\d+)", (current or "").strip())
    if not match:
        raise ReturnFlowRefused("pack_version 格式唔合法，拒絕寫入")
    return f"PACK-v{match.group(1)}.{int(match.group(2)) + 1}"


def _mask_pack_version(text: str) -> str:
    masked, meta_count = _META_VER_RE.subn(
        lambda match: f"{match.group(1)}{match.group(2)}PACK-vX.Y{match.group(2)}{match.group(4)}",
        text or "",
        count=1,
    )
    masked, body_count = _BODY_VER_RE.subn(
        lambda match: f"{match.group(1)}PACK-vX.Y{match.group(3)}",
        masked,
        count=1,
    )
    if meta_count != 1 or body_count != 1:
        raise ReturnFlowRefused("pack_version 必須剛好各有一處")
    return masked


def _remove_memory_block(text: str, item_id: str) -> str:
    for match in _BLOCK_RE.finditer(text or ""):
        raw = match.group(0)
        if _has_id(raw, item_id):
            updated = text[: match.start()] + text[match.end() :]
            return re.sub(r"\n{3,}", "\n\n", updated)
    raise ReturnFlowRefused("隊列已經冇呢一項。官方記憶確認係指定確認人自己改檔並合併。")


def _ensure_pending_blank(text: str) -> str:
    start, end = _section_span(text, "待確認")
    body = text[start:end]
    if re.search(r"(?m)^id:\s*PEND-\d{3}\s*$", body):
        return text
    if BLANK_NOTICE in body:
        return text
    if body.strip():
        new_body = body.rstrip() + "\n\n" + BLANK_NOTICE + "\n\n"
    else:
        new_body = "\n" + BLANK_NOTICE + "\n\n"
    return text[:start] + new_body + text[end:]


def _append_decision(
    decisions_md: str,
    status_md: str,
    item: QueueItem,
    disposition: str,
    today: str,
) -> tuple[str, str]:
    try:
        start, end = _section_span(decisions_md, "已駁回")
    except ReturnFlowRefused as exc:
        raise ReturnFlowRefused("決策檔缺少「已駁回」節") from exc
    decision_id = _next_id(decisions_md + "\n" + status_md, "DEC")
    block = _render_decision(decision_id, item, disposition, today)
    body = decisions_md[start:end].rstrip() + "\n\n" + block
    if not body.endswith("\n"):
        body += "\n"
    updated = decisions_md[:start] + body + "\n" + decisions_md[end:]
    return updated, decision_id


def _append_align(status_md: str, item: QueueItem, decision_id: str) -> str:
    start, end = _section_span(status_md, "代碼已入、記憶未確認")
    align_id = _next_id(status_md, "ALIGN")
    block = _render_align(align_id, item, decision_id)
    body = status_md[start:end].rstrip() + "\n\n" + block
    if not body.endswith("\n"):
        body += "\n"
    return status_md[:start] + body + "\n" + status_md[end:]


def _render_decision(decision_id: str, item: QueueItem, disposition: str, today: str) -> str:
    summary = _yaml_double(
        f"指定確認人駁回咗 {item.item_id}（短版本 {item.short_version}）。"
        f"{disposition_sentence(disposition)}"
        f"建議正文：{_one_line(item.body)}"
    )
    link_lines = ["  - HARNESS.md", "  - CURRENT_STATUS.md"]
    if item.thread_url.startswith("https://") and not _LOCAL_URL_RE.search(item.thread_url):
        link_lines.append(f"  - {item.thread_url}")
    return (
        f"### {decision_id} 駁回 {item.item_id}\n"
        "\n"
        "```decision-item\n"
        f"id: {decision_id}\n"
        "status: 已駁回\n"
        f"title: 駁回 {item.item_id}\n"
        f'date: "{today}"\n'
        "revision: v1\n"
        "supersedes: []\n"
        "superseded_by: null\n"
        f"summary: {summary}\n"
        "links:\n"
        + "\n".join(link_lines)
        + "\n```\n"
    )


def _render_align(align_id: str, item: QueueItem, decision_id: str) -> str:
    what = (
        f"駁回 {item.item_id} 之後仲有代碼要改返。"
        "已經按暫行指引做咗、或者已經入產品 main 嘅普通部份，要改返。"
    )
    return (
        f"### {align_id} 駁回後要改返 {item.item_id}\n"
        "\n"
        f"<!-- return-flow-align:{item.item_id} -->\n"
        "```memory-item\n"
        f"id: {align_id}\n"
        "category: 代碼已入、記憶未確認\n"
        "who: 第一線\n"
        f"what: {what}\n"
        f"area: {item.area}\n"
        "until_when: null\n"
        "links:\n"
        "  - HARNESS.md\n"
        f"  - {decision_id}\n"
        "revert_remaining: true\n"
        f"related_decision: {decision_id}\n"
        "revision: v1\n"
        "```\n"
    )


def _section_span(text: str, title: str) -> tuple[int, int]:
    matches = list(sp._H2_RE.finditer(text or ""))
    for index, match in enumerate(matches):
        line_end = text.find("\n", match.start())
        if line_end < 0:
            line_end = len(text)
        heading = text[match.start() : line_end][3:].strip()
        if heading != title:
            continue
        body_start = line_end + 1 if line_end < len(text) else len(text)
        body_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        return body_start, body_end
    raise ReturnFlowRefused(f"缺少「{title}」節")


def _memory_blocks(body: str) -> list[tuple[str, dict[str, Any]]]:
    found: list[tuple[str, dict[str, Any]]] = []
    for match in _BLOCK_RE.finditer(body or ""):
        raw = match.group(0)
        fence = re.search(r"(?s)```memory-item\n(.*?)```", raw)
        if not fence:
            continue
        try:
            data = yaml.safe_load(fence.group(1)) or {}
        except yaml.YAMLError:
            continue
        if isinstance(data, dict):
            found.append((raw, data))
    return found


def _decision_raws(text: str) -> list[str]:
    raws: list[str] = []
    for match in _DECISION_FENCE_RE.finditer(text or ""):
        raw = match.group(0)
        if "```decision-item" in raw:
            raws.append(raw)
    return raws


def _decision_block(text: str, decision_id: str) -> str:
    for raw in _decision_raws(text):
        if _has_id(raw, decision_id):
            return raw
    raise ReturnFlowRefused("搵唔到新決策")


def _dec_ids(text: str) -> set[str]:
    return {item for item in _ID_LINE_RE.findall(text or "") if item.startswith("DEC-")}


def _has_id(text: str, item_id: str) -> bool:
    return bool(re.search(rf"(?m)^id:\s*['\"]?{re.escape(item_id)}['\"]?\s*$", text or ""))


def _next_id(blob: str, prefix: str) -> str:
    numbers = [int(item) for item in re.findall(rf"{prefix}-(\d{{3}})", blob or "")]
    nxt = (max(numbers) + 1) if numbers else 1
    if nxt > 999:
        raise ReturnFlowRefused("編號已滿")
    return f"{prefix}-{nxt:03d}"


def _safe_area(area: str) -> str:
    cleaned = (area or "").strip()
    if cleaned in sp.ALLOWED_AREAS:
        return cleaned
    return "審查流程"


def _link_tuple(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    links: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if text and text not in links:
            links.append(text)
    return tuple(links)


def _discord_link(links: tuple[str, ...]) -> str:
    for link in links:
        if _DISCORD_URL_RE.search(link):
            return link
    return ""


def _one_line(text: str, limit: int = 240) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").replace("\r", " ").replace("\n", " ")).strip()
    cleaned = scrub_secret(cleaned)
    cleaned = cleaned.replace("@everyone", "@\u200beveryone").replace("@here", "@\u200bhere")
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1] + "…"
    return cleaned


def _yaml_double(text: str) -> str:
    escaped = (text or "").replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _pr_title(patch: DecisionPatch) -> str:
    if patch.action == "confirm":
        verb = CONFIRM_CONTROL
    else:
        verb = "駁回"
    return f"回流：{verb} {patch.item.item_id}（未合併）"


def _pr_body(patch: DecisionPatch, audit: dict[str, str]) -> str:
    lines = [
        "呢張係完整回流程式路徑，唔係機械人自行確認。",
        f"指定確認人已經撳{CONFIRM_CONTROL}或駁回。寫入要等指定確認人合併先至算數。",
        "官方記憶仍然寫完整回流尚未建成。呢張 pull request 唔改呢句。",
        "機械人拒絕合併，拒絕推產品 main，唔解除 CODEOWNERS，唔改硬規則。",
        "新一版精煉包只升 pack_version，唔係只改日期。",
        "",
        "審計：",
    ]
    for key, value in audit.items():
        lines.append(f"- {key}：{value}")
    if patch.action == "reject":
        lines.extend(["", disposition_sentence(patch.disposition)])
    lines.extend(["", MARKER])
    return "\n".join(lines)


def _commit_message(name: str) -> str:
    if name == "PACK.md":
        return "回流：升精煉包版本"
    if name == "DECISIONS.md":
        return "回流：記下已駁回"
    return "回流：更新現況板"


def _new_branch_name(item_id: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    suffix = re.sub(r"[^a-z0-9]", "", (item_id or "").lower()) or "item"
    return f"return-flow/{suffix}-{stamp}"


def _require_writable_branch(ref: str) -> None:
    try:
        sp.assert_writable_branch(ref)
    except sp.StatusPendingRefused as exc:
        raise ReturnFlowRefused("拒絕寫入產品倉 main") from exc


def _assert_allowed_file(path: str) -> None:
    name = unquote((path or "").strip().lstrip("/"))
    base = name.rsplit("/", 1)[-1]
    if base == "CODEOWNERS" or name.endswith("/CODEOWNERS"):
        raise ReturnFlowRefused("拒絕改 CODEOWNERS，唔解除精煉包保護")
    if name not in _allowed_paths.get():
        raise ReturnFlowRefused("拒絕寫入允許範圍以外嘅檔案")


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
            _require_writable_branch(head)
            found.append(item)
        if len(batch) < 100:
            break
    if not found:
        return None
    found.sort(key=lambda item: int(item.get("number") or 0))
    return found[0]


def _commit_sha(repo: str, ref: str, token: str, transport: Transport | None) -> str:
    url = f"https://api.github.com/repos/{repo}/commits/{quote(ref, safe='')}"
    payload = _json_request("GET", url, None, token, transport)
    if not isinstance(payload, dict) or not payload.get("sha"):
        raise ReturnFlowError("讀唔到產品倉 commit")
    return str(payload["sha"])


def _read_file(
    repo: str,
    path: str,
    ref: str,
    token: str,
    transport: Transport | None,
) -> tuple[str, str]:
    encoded = "/".join(quote(part, safe="") for part in path.split("/"))
    url = (
        f"https://api.github.com/repos/{repo}/contents/{encoded}"
        f"?ref={quote(ref, safe='')}"
    )
    payload = _json_request("GET", url, None, token, transport)
    if not isinstance(payload, dict):
        raise ReturnFlowError("讀唔到官方記憶檔")
    encoded_body = str(payload.get("content") or "")
    try:
        text = base64.b64decode(encoded_body.replace("\n", "")).decode("utf-8")
    except (ValueError, UnicodeError) as exc:
        raise ReturnFlowError("官方記憶檔解唔開") from exc
    blob_sha = str(payload.get("sha") or "")
    if not blob_sha:
        raise ReturnFlowError("官方記憶檔缺少 blob 識別")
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


def _put_file(
    repo: str,
    path: str,
    branch: str,
    text: str,
    blob_sha: str,
    message: str,
    token: str,
    transport: Transport | None,
) -> None:
    _require_writable_branch(branch)
    _assert_allowed_file(path)
    encoded = "/".join(quote(part, safe="") for part in path.split("/"))
    url = f"https://api.github.com/repos/{repo}/contents/{encoded}"
    _json_request(
        "PUT",
        url,
        {
            "message": message,
            "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
            "sha": blob_sha,
            "branch": branch,
        },
        token,
        transport,
    )


def _open_pr(repo: str, branch: str, title: str, body: str, token: str, transport: Transport | None) -> int:
    _require_writable_branch(branch)
    url = f"https://api.github.com/repos/{repo}/pulls"
    payload = _json_request(
        "POST",
        url,
        {"title": title, "head": branch, "base": "main", "body": body},
        token,
        transport,
    )
    if not isinstance(payload, dict):
        raise ReturnFlowError("開唔到產品倉 pull request")
    try:
        number = int(payload.get("number") or 0)
    except (TypeError, ValueError):
        number = 0
    if number <= 0:
        raise ReturnFlowError("產品倉 pull request 缺少編號")
    return number


def _json_request(
    method: str,
    url: str,
    payload: dict[str, Any] | None,
    token: str,
    transport: Transport | None,
) -> Any:
    github_write_guard(method, url, payload)
    status, raw = sp._send(method, url, payload, token, transport)
    if status >= 400:
        raise ReturnFlowError(f"HTTP {status}")
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise ReturnFlowError("GitHub 回應唔係 JSON") from exc
