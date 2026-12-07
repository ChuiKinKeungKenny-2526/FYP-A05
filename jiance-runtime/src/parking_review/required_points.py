"""Situational required points for first-line replies.

Layout and ordinary wording may be natural Cantonese. The program only
checks (and, if needed, restores) points that apply to the current usage
and situation. Unused slots are not filled with placeholder lines.
This is not a second official source and does not lock parameter values.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from parking_review.classmate_ux import supplement_block_index
from parking_review.citations import attach_citation
from parking_review.confirm_guard import CONFIRM_TEMP_GATE
from parking_review.excerpts import board_status_lines
from parking_review.high_risk import screen_paths
from parking_review.interim_guidance import HEADER
from parking_review.models import ForumEvent, OfficialMemory, Reply
from parking_review.suggestion import parse_suggestion
from parking_review.thread_history import is_forum_follow_up
from parking_review.query_topics import (
    BRANCH_NOT_CURRENT,
    CHECK_NEXT_STEP,
    NEED_FULL_CHECK_URL,
    REVIEW_ON_GITHUB,
    asks_board_vs_confirmed,
    asks_branch_not_current,
    asks_check_failure,
    asks_status_writer_howto,
    asks_pack_version_policy,
)
from parking_review.usages import Usage

SCHEMA_CMD = "python3 scripts/check_memory_schema.py"
CONFIRM_PATH = "引用：確認路徑"

_PRODUCT_PR_RE = re.compile(
    r"https://github\.com/[\w.-]+/(?![\w.-]*jiance)[\w.-]+/pull/\d+",
    re.I,
)
_ANY_PR_RE = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+", re.I)
_CI_RE = re.compile(
    r"https://github\.com/[\w.-]+/[\w.-]+/actions/runs/\d+",
    re.I,
)
_DISCORD_RE = re.compile(
    r"https://(?:ptb\.|canary\.)?(?:discord(?:app)?\.com|discord\.gg)/[^\s)>]+",
    re.I,
)


def asks_board_status(text: str) -> bool:
    blob = text or ""
    # 「現況板同已拍板邊個先算官方」由 asks_board_vs_confirmed 答，唔好 dump 庫存。
    if asks_board_vs_confirmed(blob):
        return False
    # 「待確認寫入／ALIGN 寫入點做」由確認路徑答，唔好 dump 現況板清單。
    if asks_status_writer_howto(blob):
        return False
    if any(k in blob for k in ("待確認", "現況板", "Demo 暫用", "有冇待確認", "隊列")):
        return True
    if "ALIGN" not in blob:
        return False
    # ALIGN 上線／poller／文件vs而家 問句由 asks_align_online 處理，唔好當現況板庫存題再 dump。
    online_keys = (
        "係咪已經上線",
        "係咪上線",
        "有冇開",
        "有沒有開",
        "已經上線",
        "已上線",
        "而家係咪",
        "poller",
        "邊句先啱",
        "有冇分別",
        "文件寫法",
        "STATUS_ALIGN",
        "狀態欄寫入",
    )
    if any(k in blob for k in online_keys):
        return False
    return True


def asks_pack_version(text: str) -> bool:
    blob = text or ""
    # 「精煉包日期戳點寫入」由 asks_pack_stamp_howto 答，唔好只回版本號。
    if "日期戳" in blob:
        return False
    # 「可唔可以自己升 PACK」係升版政策，唔好只回而家版本號。
    if asks_pack_version_policy(blob):
        return False
    if "精煉包" in blob or "官方版本" in blob:
        return True
    return bool(re.search(r"\bPACK(?:-v|\s*版本|\.md)?\b", blob, re.I))


def extract_pr_url(text: str) -> str:
    """Return a GitHub pull-request URL from text. Ignore Discord links."""
    cleaned = _DISCORD_RE.sub(" ", text or "")
    product = _PRODUCT_PR_RE.search(cleaned)
    if product:
        return product.group(0)
    any_pr = _ANY_PR_RE.search(cleaned)
    return any_pr.group(0) if any_pr else ""


def extract_ci_url(text: str) -> str:
    """Return a GitHub Actions run URL from text. Ignore Discord links."""
    cleaned = _DISCORD_RE.sub(" ", text or "")
    match = _CI_RE.search(cleaned)
    return match.group(0) if match else ""


def fill_links_from_content(event: ForumEvent) -> ForumEvent:
    """Use links the classmate actually pasted. Never treat a thread URL as CI/PR.

    In a forum follow-up, also recover CI/PR links already pasted in the same thread.
    """
    blob = event.content or ""
    if event.channel_kind == "forum" and event.thread_history:
        prior = "\n".join(m.content or "" for m in event.thread_history)
        blob = blob + "\n" + prior
    if not event.pr_url:
        found = extract_pr_url(blob)
        if found:
            event.pr_url = found
    if not event.ci_url:
        found = extract_ci_url(blob)
        if found:
            event.ci_url = found
    return event


def _looks_like_http(url: str) -> bool:
    return (url or "").startswith("https://") or (url or "").startswith("http://")


def is_discord_url(url: str) -> bool:
    return bool(_DISCORD_RE.search(url or ""))


@dataclass(frozen=True)
class RequiredPoint:
    """A point that must appear when it applies. `needles` are all required."""

    id: str
    needles: tuple[str, ...]
    repair: str = ""


def _points_for(event: ForumEvent, reply: Reply, memory: OfficialMemory) -> list[RequiredPoint]:
    if reply.ignored and not (reply.text or "").strip():
        return []

    points: list[RequiredPoint] = []
    usage = event.usage
    content = event.content or ""

    if reply.confirm_attempt_rejected:
        points.append(
            RequiredPoint(
                "confirm_gate",
                ("唔算確認", "確認路徑"),
                repair=CONFIRM_TEMP_GATE + "\n" + CONFIRM_PATH,
            )
        )
        return points

    if event.channel_kind == "confirmer_thread":
        if reply.confirm_ready:
            points.append(
                RequiredPoint(
                    "confirmer_ready_not_official",
                    ("確認稿", "檢測倉", "合 PR", "唔會寫 GitHub"),
                    repair=(
                        "已把呢份正文標成確認稿，可以開一張只改 jiance檢測倉/ 嘅產品倉 pull request。"
                        "呢個仍然不是確認。機械人唔會寫 GitHub。"
                        "正式確認仍然要指定確認人講「合 PR #N」之後先合併。"
                    ),
                )
            )
        return points

    # Notify / offtopic channels only redirect; do not apply forum usage templates.
    if event.channel_kind != "forum":
        return points

    if usage == Usage.QUERY:
        if asks_board_status(content):
            # Include the board summary (or that there are none). Repair with
            # the same official-board lines the handler would have written.
            status = board_status_lines(memory)
            points.append(
                RequiredPoint(
                    "query_board_status",
                    ("現況板待確認項",),
                    repair="\n".join(status),
                )
            )
        if asks_pack_version(content):
            pack = memory.pack_version or ""
            if pack:
                points.append(
                    RequiredPoint(
                        "query_pack",
                        (pack,),
                        repair=f"而家精煉包係 {pack}。",
                    )
                )

    elif usage == Usage.FEASIBILITY:
        points.append(
            RequiredPoint(
                "feasibility_not_pending",
                ("唔入待確認",),
                repair="呢次係可行性初探，所以今次唔入待確認。",
            )
        )
        feas_risk = screen_paths(event.changed_paths, event.diff_text, event.content)
        if feas_risk.forced:
            points.append(
                RequiredPoint(
                    "feasibility_high_risk",
                    ("高風險",),
                    repair="程式已標呢次為高風險。未確認之前，呢啲改動唔可以入產品倉 main。",
                )
            )
        else:
            points.append(
                RequiredPoint(
                    "feasibility_not_decided",
                    ("唔好當已拍板",),
                    repair="亦唔好當已拍板。",
                )
            )

    elif usage == Usage.SUGGESTION:
        suggestion = parse_suggestion(content)
        follow = is_forum_follow_up(event)
        new_draft = bool(reply.pending_draft or reply.pending_notice)
        if not suggestion.complete and not reply.enter_pending and not follow:
            missing = "、".join(suggestion.missing)
            points.append(
                RequiredPoint(
                    "suggestion_incomplete",
                    ("格式未齊",),
                    repair=(
                        "呢帖係「提交改動建議」，但格式未齊，所以未準備待確認草稿。"
                        + (f"\n仲欠：{missing}。" if missing else "")
                    ),
                )
            )
        elif reply.enter_pending and new_draft:
            points.append(
                RequiredPoint(
                    "suggestion_interim_header",
                    (HEADER,),
                    repair=HEADER,
                )
            )
            points.append(
                RequiredPoint(
                    "suggestion_confirm_path",
                    ("確認路徑",),
                    repair=CONFIRM_PATH,
                )
            )
            if "高風險" in (reply.text or ""):
                points.append(
                    RequiredPoint(
                        "suggestion_interim_high",
                        ("暫行限制-高風險",),
                        repair="引用：確認路徑、暫行限制-高風險",
                    )
                )
            if reply.pending_draft and reply.pending_draft.short_version:
                ver = reply.pending_draft.short_version
                points.append(
                    RequiredPoint(
                        "suggestion_version",
                        (ver,),
                        repair=f"建議版本：{ver}。",
                    )
                )
        elif follow:
            points.append(
                RequiredPoint(
                    "suggestion_followup_not_confirm",
                    ("不是確認",),
                    repair="呢則跟進不是確認，亦唔等於可以改官方記憶。",
                )
            )
            if reply.enter_pending:
                points.append(
                    RequiredPoint(
                        "suggestion_followup_confirm_path",
                        ("確認路徑",),
                        repair=CONFIRM_PATH,
                    )
                )
        elif reply.enter_pending:
            points.append(
                RequiredPoint(
                    "suggestion_interim_header",
                    (HEADER,),
                    repair=HEADER,
                )
            )
            points.append(
                RequiredPoint(
                    "suggestion_confirm_path",
                    ("確認路徑",),
                    repair=CONFIRM_PATH,
                )
            )
            if "高風險" in (reply.text or ""):
                points.append(
                    RequiredPoint(
                        "suggestion_interim_high",
                        ("暫行限制-高風險",),
                        repair="引用：確認路徑、暫行限制-高風險",
                    )
                )
        else:
            points.append(
                RequiredPoint(
                    "suggestion_complete_not_confirm",
                    ("不是確認",),
                    repair="呢個判斷不是確認，亦唔等於可以改官方記憶。",
                )
            )

    elif usage == Usage.REVIEW_PR:
        points.append(
            RequiredPoint(
                "review_on_github",
                ("GitHub 留言",),
                repair=REVIEW_ON_GITHUB,
            )
        )

    if usage in {Usage.QUERY, Usage.EXPLAIN_CI} and asks_branch_not_current(content):
        points.append(
            RequiredPoint(
                "branch_same_pr",
                ("同一張 pull request",),
                repair=BRANCH_NOT_CURRENT,
            )
        )
    elif usage in {Usage.QUERY, Usage.EXPLAIN_CI} and (
        asks_check_failure(content) or usage == Usage.EXPLAIN_CI
    ):
        if not event.ci_url and not event.pr_url:
            points.append(
                RequiredPoint(
                    "explain_need_full_url",
                    ("完整",),
                    repair=NEED_FULL_CHECK_URL,
                )
            )
        else:
            points.append(
                RequiredPoint(
                    "explain_next_step",
                    ("下一步",),
                    repair=CHECK_NEXT_STEP,
                )
            )

    return points


def _insert_before_footer(text: str, repair: str) -> str:
    blob = (text or "").rstrip()
    repair = (repair or "").strip()
    if not repair:
        return text
    pointer = "\n索引："
    if pointer in blob:
        head, tail = blob.split(pointer, 1)
        return head.rstrip() + "\n" + repair + pointer + tail
    marker = "\n依據："
    if marker in blob:
        head, tail = blob.split(marker, 1)
        return head.rstrip() + "\n" + repair + "\n\n依據：" + tail
    idx = supplement_block_index(blob)
    if idx >= 0:
        return blob[:idx].rstrip() + "\n" + repair + blob[idx:]
    return blob + "\n" + repair + "\n"


def _strip_inapplicable(event: ForumEvent, reply: Reply) -> str:
    text = reply.text or ""
    if not reply.enter_pending and HEADER in text:
        text = text.replace(HEADER, "")
        text = re.sub(r"\n{3,}", "\n\n", text)
    # Never leave this awkward unused-slot filler in a sent reply.
    if "未提供結論" in text:
        text = text.replace("目前見到嘅結果係：未提供結論。", "")
        text = text.replace("結果：未提供結論\n", "")
        text = text.replace("未提供結論", "")
        text = re.sub(r"\n{3,}", "\n\n", text)
    if (
        event.usage in {Usage.EXPLAIN_CI, Usage.QUERY, Usage.REVIEW_PR}
        and event.thread_url
        and is_discord_url(event.thread_url)
    ):
        # A Discord thread URL must not be presented as the CI/PR link.
        if event.thread_url in text and event.thread_url not in (event.content or ""):
            text = text.replace(event.thread_url, "")
        if reply.inspect_notice and event.thread_url in reply.inspect_notice:
            reply.inspect_notice = reply.inspect_notice.replace(event.thread_url, "（未有 CI 或 PR 連結）")
    return text


def enforce_required_points(reply: Reply, event: ForumEvent, memory: OfficialMemory) -> Reply:
    """Restore applicable hard phrases if missing. Do not add unused points."""
    if reply.ignored and not (reply.text or "").strip():
        return reply

    text = _strip_inapplicable(event, reply)
    if (text or "").strip() and "依據：" not in text and reply.citation is not None:
        text = attach_citation(text, reply.citation)

    # Work on a shallow copy so inspect_notice edits in _strip stick.
    updated = replace(reply, text=text, inspect_notice=reply.inspect_notice)
    for point in _points_for(event, updated, memory):
        if not all(needle in (updated.text or "") for needle in point.needles):
            if point.repair:
                updated = replace(
                    updated,
                    text=_insert_before_footer(updated.text, point.repair),
                )
    return updated
