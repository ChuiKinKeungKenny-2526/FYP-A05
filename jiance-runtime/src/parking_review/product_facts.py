"""Summarise official docs when a classmate asks for facts.

Retrieval aid only. It does not confirm, does not edit approved text, and
does not publish a second official baseline. Live cloud numbers are not
restated as verified.

The programmatic query path must answer these questions itself. A later model
supplement is told to keep the program reply, so a board-only fallback would
become the visible answer.
"""

from __future__ import annotations

import re

from parking_review.config import PRODUCT_DOC_FILES, Config
from parking_review.excerpts import _strip_urls, tokenize
from parking_review.git_memory import ProductDocSnapshot, load_product_snapshot
from parking_review.models import OfficialMemory

_LIVE_RE = re.compile(
    r"(sha256:|dest-[0-9a-f]{5,}|\b\d{5}-[a-z0-9]{3}\b|"
    r"流量.{0,12}\d{1,3}\s*%|\d{1,3}\s*%.{0,12}流量)",
    re.I,
)

DISCLAIMER = "下面係按官方文件摘出嘅摘要，唔係第二份官方基線，亦唔係確認。"

# Only for document claims about what is live or not-yet-built, or a documented
# 「而家」gap. Approved rules (confirm path, usage tags, high-risk list) do not use this.
DOC_RECORD = "呢啲係文件紀錄，唔係今次核實嘅即時現況。"

BOARD_ONLY_FALLBACK = "請直接睇現況板原文"

_USAGE_ITEM_RE = re.compile(r"^\s*\d+\.\s+\*\*(.+?)\*\*")

_IMPLEMENT_ZH = ("點樣實作", "產品點樣實作", "點樣做 App", "點樣做App")
_IMPLEMENT_EN = ("how to implement", "how is it implemented", "how to build")
_ITEM_ID_RE = re.compile(r"\b(IDEA-\d{3})\b")
_WHAT_RE = re.compile(r"^what:\s*(.*)$")
# 「已經在用」係官方用來寫已上線嘅講法，要入已上線，唔好因為冇「已上線」三字就漏。
_LIVE_MARKS = ("已上線", "部份已上線", "已經完成", "已經在用")
_PENDING_MARKS = ("尚未建成", "尚未上線", "未建成", "未整好")


def _explicit_user_inventory(text: str) -> bool:
    blob = text or ""
    lower = blob.lower()
    if any(
        k in blob
        for k in (
            "使用者功能",
            "用戶功能",
            "用家功能",
            "功能清單",
            "功能總表",
            "現有功能",
            "現有嘅功能",
        )
    ):
        return True
    return bool(
        re.search(r"\bfunctions?\b", lower)
        and any(k in lower for k in ("app", "user", "current", "list"))
    )


def asks_built_status(text: str) -> bool:
    """True when the classmate asks what is already live or not yet built."""
    blob = text or ""
    lower = blob.lower()
    if any(
        k in blob
        for k in ("已上線", "尚未建成", "尚未上線", "未建成", "邊啲未做", "邊啲已經做好", "邊啲未整好")
    ):
        return True
    return any(
        k in lower
        for k in ("not yet built", "already live", "which are live", "what is live", "not built yet")
    )


def asks_user_functions(text: str) -> bool:
    """True when the classmate asks which user-facing functions exist now."""
    blob = text or ""
    # REPLY_REFS「最新版／功能總表」題由目錄說明處理，唔好當用家功能總表倒出。
    if ("REPLY_REFS" in blob or "回覆索引" in blob) and any(
        k in blob for k in ("最新版", "功能總表", "總表", "目錄", "係咪", "是不是", "完整")
    ):
        if not any(k in blob for k in ("用家功能", "使用者功能", "用戶功能")):
            return False
    if asks_built_status(blob) and not _explicit_user_inventory(blob):
        return False
    if _explicit_user_inventory(blob):
        return True
    if "功能" in blob and any(
        k in blob
        for k in ("邊啲", "哪些", "有咩", "有冇", "列出", "而家", "目前", "清單", "總表", "幾多")
    ):
        return True
    # 「App 有冇 X」未必帶「功能」二字；仍應走官方用家功能摘錄，唔好發明標籤。
    if re.search(r"(App|應用|程式)", blob, re.I) and any(
        k in blob for k in ("有冇", "有咩", "有沒有", "哪些", "邊啲")
    ):
        return True
    return False


def asks_api_inventory(text: str) -> bool:
    """True when the classmate asks which or how many product APIs the plan lists."""
    blob = text or ""
    lower = blob.lower()
    if any(
        k in blob
        for k in (
            "幾多個 API",
            "幾多個API",
            "有幾多個 API",
            "有幾多 API",
            "要幾多個 API",
            "要幾多個API",
            "邊啲 API",
            "邊啲API",
            "API 清單",
            "API清單",
            "有邊幾個端點",
            "端點清單",
            "有幾多個端點",
            "有邊幾個 API",
            "有邊幾個API",
            "邊幾個 API",
            "邊幾個API",
            "幾多 API",
            "幾多API",
        )
    ):
        return True
    if re.search(r"\bapis?\b", lower) and any(
        k in lower for k in ("how many", "list all", "which ", "what are", "endpoints")
    ):
        return True
    if "endpoint" in lower and any(k in lower for k in ("how many", "list", "which", "what")):
        return True
    return False


def asks_usage_tags(text: str) -> bool:
    """True when the classmate asks which forum usage tags exist."""
    blob = text or ""
    lower = blob.lower()
    if any(
        k in blob
        for k in (
            "用法標籤",
            "有邊啲用法",
            "邊幾個用法",
            "有邊幾個用法",
            "五個用法",
            "五種用法",
            "三個用法",
            "三種用法",
            "三個標籤",
            "兩個用法",
            "兩種用法",
            "兩個標籤",
            "邊啲用法",
        )
    ):
        return True
    if "標籤" in blob and "用法" in blob:
        return True
    if any(k in lower for k in ("usage tag", "usage tags", "which usage", "what usages")):
        return True
    return False


def asks_fact_sheet(text: str) -> bool:
    blob = text or ""
    return any(
        (
            asks_user_functions(blob),
            asks_api_inventory(blob),
            asks_usage_tags(blob),
            asks_built_status(blob),
        )
    )


def explicit_implement_ask(text: str) -> bool:
    """True only for a real「點樣實作」ask, not a plain inventory question."""
    blob = text or ""
    if any(k in blob for k in _IMPLEMENT_ZH):
        return True
    lower = blob.lower()
    return any(k in lower for k in _IMPLEMENT_EN)


def tip_label(ref: str, sha: str) -> str:
    """Short index for the ref that was actually read. No hardcoded commit."""
    name = (ref or "main").strip() or "main"
    shown = "main" if name == "main" else name
    raw = (sha or "").strip()
    if re.fullmatch(r"[0-9a-fA-F]{7,40}", raw):
        return f"{shown} 尖 `{raw[:8]}`"
    return f"{shown} 尖（今次讀到嘅檔，未另記 commit）"


def _heading(line: str) -> tuple[int, str] | None:
    match = re.match(r"^(#{1,6})\s+(.*?)\s*$", (line or "").strip())
    if not match:
        return None
    return len(match.group(1)), match.group(2).strip()


def section_lines(markdown: str, title: str, *, any_heading: bool = False) -> list[str]:
    """Body under the first heading that starts with `title`. Fences omitted."""
    lines = (markdown or "").splitlines()
    start: int | None = None
    level: int | None = None
    for index, raw in enumerate(lines):
        parsed = _heading(raw)
        if not parsed:
            continue
        lvl, heading = parsed
        if heading == title or heading.startswith(title):
            start = index + 1
            level = lvl
            break
    if start is None or level is None:
        return []
    body: list[str] = []
    fence = False
    for raw in lines[start:]:
        stripped = raw.strip()
        if stripped.startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        parsed = _heading(raw)
        if parsed and (any_heading or parsed[0] <= level):
            break
        body.append(raw)
    return body


_BACKEND_RE = re.compile(
    r"(POST\s+/v\d|/v1/|session_id|rating_tag|perk_status|\bHTTP\b|LEGACY_ENTRY|"
    r"getTodayTrips|confirmParkedCandidate|submitTripReport|submit_trip_report)",
    re.I,
)
_USER_CUE = ("畫面", "口播", "語音", "定位", "行程", "模式", "導航", "手動", "確認", "取消")


def _balanced_ticks(text: str) -> bool:
    return text.count("`") % 2 == 0


def _clip_complete(text: str, limit: int) -> str:
    """Keep a complete sentence or clause. Drop a cut that would open a backtick."""
    if len(text) <= limit and _balanced_ticks(text):
        return text
    best = ""
    buf = ""
    for ch in text:
        buf += ch
        if ch in "。！？；":
            if len(buf) <= limit and _balanced_ticks(buf):
                best = buf.strip()
            else:
                break
    if best:
        return best
    buf = ""
    for ch in text:
        buf += ch
        if ch in "，、":
            if len(buf) <= limit and _balanced_ticks(buf):
                best = buf.strip()
            else:
                break
    return best


def _cell(text: str, limit: int = 180) -> str:
    cleaned = _strip_urls(text or "").replace("|", "／")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned or _LIVE_RE.search(cleaned):
        return ""
    clipped = _clip_complete(cleaned, limit)
    if not clipped or not _balanced_ticks(clipped):
        return ""
    return clipped


def _points(markdown: str, title: str, *, limit: int = 6) -> list[str]:
    bullets: list[str] = []
    prose: list[str] = []
    for raw in section_lines(markdown, title):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("|"):
            continue
        if line.startswith(("- ", "* ")):
            cell = _cell(line[2:])
            if cell:
                bullets.append(cell)
        elif re.match(r"^\d+\.\s+", line):
            cell = _cell(re.sub(r"^\d+\.\s+", "", line))
            if cell:
                bullets.append(cell)
        else:
            cell = _cell(line)
            if cell:
                prose.append(cell)
        if len(bullets) >= limit:
            break
    chosen = bullets or prose
    return chosen[:limit]


def _table(rows: list[tuple[str, str]], headers: tuple[str, str] = ("來源", "要點")) -> list[str]:
    if not rows:
        return []
    left, right = headers
    lines = [f"| {left} | {right} |", "| --- | --- |"]
    for source, point in rows:
        lines.append(f"| {source} | {point} |")
    return lines


def _plan_gap_lines(markdown: str) -> list[str]:
    """Documented plan-vs-now gap. Not a second baseline and not a live probe."""
    lines = [
        "上面係計劃寫低嘅端點，唔等於而家全部用得成。",
    ]
    bullet = ""
    for raw in (markdown or "").splitlines():
        line = raw.strip().lstrip("-").strip()
        if "crowd-report" not in line and "眾包黃旗" not in line:
            continue
        cleaned = _strip_urls(line).replace("|", "／")
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned and _balanced_ticks(cleaned) and not _LIVE_RE.search(cleaned):
            bullet = cleaned
            break
    if bullet:
        lines.append(bullet)
        lines.append(DOC_RECORD)
    else:
        lines.append("今次讀到嘅 docs/OFFICIAL_STATUS.md 未見眾包端點差距，所以未另寫而家係咪用得成。")
    return lines


def _api_routes(markdown: str) -> list[str]:
    found: list[str] = []
    for raw in (markdown or "").splitlines():
        match = re.search(
            r"`?(POST|GET|PUT|DELETE|PATCH)\s+(/v1/[A-Za-z0-9_./{}-]+)`?",
            raw,
        )
        if not match:
            continue
        item = f"{match.group(1)} {match.group(2)}"
        if item not in found:
            found.append(item)
    return found


def _intro(markdown: str, title: str) -> str:
    for raw in section_lines(markdown, title, any_heading=True):
        cell = _cell(raw, limit=160)
        if cell:
            return cell
    return ""


def _cite_loaded(docs: ProductDocSnapshot, paths: tuple[str, ...]) -> str:
    loaded = [path for path in paths if (docs.files.get(path) or "").strip()]
    if not loaded:
        return ""
    return f"依據：{'、'.join(loaded)} @ {tip_label(docs.ref, docs.commit_sha)}。"


def _missing_product_line() -> str:
    return (
        "今次未讀到產品倉官方文件，所以未做呢項摘要。"
        "唔好當成檢測倉冇清單。"
        "短索引仍然係 README.md、docs/UNIFIED_BASELINE.md、docs/OFFICIAL_STATUS.md。"
    )


def _user_visible(text: str) -> bool:
    """User-facing prose. Backend route contracts are not user functions."""
    if not text or _BACKEND_RE.search(text):
        return False
    return any(cue in text for cue in _USER_CUE)


def _user_sentences(markdown: str, title: str, *, limit: int = 4) -> list[str]:
    found: list[str] = []
    for raw in section_lines(markdown, title):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("|"):
            continue
        if line.startswith(("- ", "* ")):
            line = line[2:].strip()
        elif re.match(r"^\d+\.\s+", line):
            line = re.sub(r"^\d+\.\s+", "", line)
        pieces = re.split(r"(?<=。)", line) if "。" in line else [line]
        for piece in pieces:
            cell = _cell(piece)
            if cell and _user_visible(cell):
                found.append(cell)
            if len(found) >= limit:
                return found
    return found


def _user_rows(docs: ProductDocSnapshot) -> list[tuple[str, str]]:
    """README capabilities a driver can see. Not the Backend API contract."""
    rows: list[tuple[str, str]] = []
    readme = docs.files.get("README.md") or ""
    intro = _intro(readme, "泊車副駕")
    if intro and _user_visible(intro):
        rows.append(("README.md「泊車副駕」", intro))
    for point in _user_sentences(readme, "模式", limit=4):
        rows.append(("README.md「模式」", point))
    for point in _user_sentences(readme, "而家點行", limit=3):
        rows.append(("README.md「而家點行」", point))
    for point in _user_sentences(readme, "已知限制", limit=3):
        if any(cue in point for cue in ("畫面", "口播", "手動", "確認")):
            rows.append(("README.md「已知限制」", point))
    return rows[:12]


def _status_bucket(text: str) -> str:
    """Separate live from not-yet-built. A mixed sentence is not forced into one pile."""
    blob = text or ""
    live = any(mark in blob for mark in _LIVE_MARKS)
    pending = any(mark in blob for mark in _PENDING_MARKS)
    if live and pending:
        return ""
    if live:
        return "已上線"
    if pending:
        return "尚未建成"
    return ""


def _unwrap_what(raw: str) -> str:
    text = (raw or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1].strip()
    return text


def _idea_items(markdown: str) -> list[tuple[str, str, str]]:
    """One row per item heading under 理想／未做.

    The paragraph before the first item is a lead-in, not a feature.
    Item bodies stay inside the memory fence; only the heading and ``what``
    are used, so the same id is not also listed from the lead-in.
    """
    lines = (markdown or "").splitlines()
    start: int | None = None
    level: int | None = None
    for index, raw in enumerate(lines):
        parsed = _heading(raw)
        if parsed and (parsed[1] == "理想／未做" or parsed[1].startswith("理想／未做")):
            start = index + 1
            level = parsed[0]
            break
    if start is None or level is None:
        return []
    items: list[tuple[str, str, str]] = []
    current_id = ""
    current_heading = ""
    current_what = ""
    in_fence = False

    def _flush() -> None:
        nonlocal current_id, current_heading, current_what
        if current_id:
            items.append((current_id, current_heading, current_what))
        current_id = ""
        current_heading = ""
        current_what = ""

    for raw in lines[start:]:
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            if current_id and not current_what:
                match = _WHAT_RE.match(stripped)
                if match:
                    current_what = _unwrap_what(match.group(1))
            continue
        parsed = _heading(raw)
        if parsed and parsed[0] <= level:
            break
        if parsed and parsed[0] == level + 1:
            _flush()
            heading = parsed[1]
            match = _ITEM_ID_RE.search(heading)
            current_id = match.group(1) if match else heading
            current_heading = heading
    _flush()
    return items


def _built_rows(docs: ProductDocSnapshot, memory: OfficialMemory) -> list[tuple[str, str]]:
    live: list[tuple[str, str]] = []
    pending: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(key: str, kind: str, text: str) -> None:
        token = re.sub(r"\s+", "", key or "")
        cell = _cell(text, limit=220)
        if not token or not kind or not cell or token in seen:
            return
        dest = live if kind == "已上線" else pending
        if len(dest) >= 16:
            return
        seen.add(token)
        dest.append((kind, cell))

    for item_id, heading, what in _idea_items(memory.text("CURRENT_STATUS.md")):
        # Heading wins. A what-line that also says 未上線 must not drop「已經在用」.
        bucket = _status_bucket(heading) or _status_bucket(what)
        if bucket:
            _add(item_id, bucket, heading)
    status = docs.files.get("docs/OFFICIAL_STATUS.md") or ""
    for point in _points(status, "未整好", limit=12):
        if point.startswith("下列") or point.startswith("以下係"):
            continue
        match = _ITEM_ID_RE.search(point)
        if match and match.group(1) in seen:
            continue
        _add(point, "尚未建成", point)
    return live + pending


def usage_labels_from_memory(memory: OfficialMemory) -> list[str]:
    """Numbered bold labels under DISCORD_USAGE「開帖時點揀用法」. Not a second list."""
    body = "\n".join(section_lines(memory.text("DISCORD_USAGE.md"), "開帖時點揀用法"))
    labels: list[str] = []
    for line in body.splitlines():
        match = _USAGE_ITEM_RE.match(line)
        if not match:
            continue
        label = match.group(1).strip()
        if label and label not in labels:
            labels.append(label)
    return labels


def _usage_rows(memory: OfficialMemory) -> list[tuple[str, str]]:
    text = memory.text("DISCORD_USAGE.md")
    rows = [("DISCORD_USAGE.md", label) for label in usage_labels_from_memory(memory)]
    if rows and "唔屬同學用法" in text:
        rows.append(("DISCORD_USAGE.md", "收集／確認唔屬同學用法"))
    return rows


def fact_sheet_answer(
    memory: OfficialMemory, corpus: str, config: Config | None
) -> tuple[list[str], list[str]]:
    """Lines and citation files for an explicit fact question. Empty if none."""
    want_user = asks_user_functions(corpus)
    want_api = asks_api_inventory(corpus)
    want_usage = asks_usage_tags(corpus)
    want_built = asks_built_status(corpus)
    if not (want_user or want_api or want_usage or want_built):
        return [], []

    wanted: list[str] = []
    if want_user:
        wanted.append("docs/USER_FUNCTIONS.md")
    if want_api or want_built:
        wanted.extend(PRODUCT_DOC_FILES)
    docs = ProductDocSnapshot()
    if wanted:
        docs = load_product_snapshot(
            config or Config.from_env(), tuple(dict.fromkeys(wanted))
        )

    blocks: list[str] = [DISCLAIMER]
    files: list[str] = []
    memory_tip = tip_label(getattr(memory, "ref", "") or "main", memory.commit_sha)

    if want_user:
        article = (docs.files.get("docs/USER_FUNCTIONS.md") or "").strip()
        if article:
            blocks.append("使用者功能（官方文件摘錄）：")
            blocks.append(article)
            cite = _cite_loaded(docs, ("docs/USER_FUNCTIONS.md",))
            if cite:
                blocks.append(cite)
            files.append("docs/USER_FUNCTIONS.md")
        else:
            blocks.append(
                "未能準確回答。今次未讀到 docs/USER_FUNCTIONS.md，所以未摘使用者功能。唔好估。"
            )

    if want_api:
        routes = _api_routes(docs.files.get("README.md") or "")
        cited_api: list[str] = []
        if routes:
            blocks.append(f"產品倉 README.md「Backend API」寫低 {len(routes)} 個端點：")
            blocks.extend(_table([("README.md", route) for route in routes]))
            cited_api.append("README.md")
            status_text = docs.files.get("docs/OFFICIAL_STATUS.md") or ""
            gap = _plan_gap_lines(status_text)
            blocks.extend(gap)
            if any("crowd-report" in line or "眾包" in line for line in gap):
                cited_api.append("docs/OFFICIAL_STATUS.md")
        else:
            blocks.append("今次讀到嘅 README.md 未見 /v1/ 端點清單。唔好當成檢測倉冇清單。")
        cite = _cite_loaded(docs, tuple(cited_api))
        if cite:
            blocks.append(cite)
        for path in cited_api:
            if path not in files:
                files.append(path)

    if want_usage:
        rows = _usage_rows(memory)
        if rows:
            blocks.append("Discord 現行頻道（DISCORD_USAGE.md 摘錄）：")
            blocks.extend(_table(rows))
            blocks.append(f"依據：DISCORD_USAGE.md @ {memory_tip}。")
            if "DISCORD_USAGE.md" not in files:
                files.append("DISCORD_USAGE.md")
        else:
            current = ""
            for raw in (memory.text("DISCORD_USAGE.md") or "").splitlines():
                line = raw.strip().lstrip("*").strip()
                if line.startswith("Discord 用嚟傾偈"):
                    current = line
                    break
            if current:
                blocks.append(current)
                blocks.append(f"依據：DISCORD_USAGE.md @ {memory_tip}。")
                if "DISCORD_USAGE.md" not in files:
                    files.append("DISCORD_USAGE.md")
            else:
                blocks.append("今次未讀到 DISCORD_USAGE.md，所以未另寫第二份清單。")

    if want_built:
        rows = _built_rows(docs, memory)
        if rows:
            blocks.append("已上線／尚未建成：")
            blocks.extend(_table(rows, ("狀態", "要點")))
            blocks.append(DOC_RECORD)
        else:
            blocks.append(_missing_product_line())
        basis = [f"現況板 @ {memory_tip}"]
        status_points = _points(docs.files.get("docs/OFFICIAL_STATUS.md") or "", "未整好", limit=12)
        row_text = "\n".join(point for _kind, point in rows)
        status_used = any(point in row_text for point in status_points)
        if status_used:
            basis.append(
                f"docs/OFFICIAL_STATUS.md @ {tip_label(docs.ref, docs.commit_sha)}"
            )
        blocks.append("依據：" + "；".join(basis) + "。")
        if "CURRENT_STATUS.md" not in files:
            files.append("CURRENT_STATUS.md")
        if status_used and "docs/OFFICIAL_STATUS.md" not in files:
            files.append("docs/OFFICIAL_STATUS.md")

    return blocks, files


_DEFAULT_DOC_PATHS = (
    "docs/USER_FUNCTIONS.md",
    "README.md",
    "docs/OFFICIAL_STATUS.md",
)


def _paragraphs(markdown: str) -> list[str]:
    """Split markdown into short answer-sized paragraphs."""
    chunks: list[str] = []
    buf: list[str] = []
    for raw in (markdown or "").splitlines():
        line = raw.strip()
        if not line:
            if buf:
                chunks.append(" ".join(buf))
                buf = []
            continue
        if line.startswith("#"):
            if buf:
                chunks.append(" ".join(buf))
                buf = []
            title = line.lstrip("#").strip()
            if title:
                chunks.append(title)
            continue
        if line.startswith("|") or line.startswith("```"):
            continue
        if line.startswith(("- ", "* ")):
            line = line[2:].strip()
        elif re.match(r"^\d+\.\s+", line):
            line = re.sub(r"^\d+\.\s+", "", line)
        if line:
            buf.append(line)
    if buf:
        chunks.append(" ".join(buf))
    return [c for c in chunks if len(c) >= 12]


def default_official_doc_answer(
    memory: OfficialMemory, corpus: str, config: Config | None
) -> tuple[list[str], list[str]]:
    """When specialized routers miss, answer from official/product docs with citations.

    Confirm / merge / write-已拍板 must already have been rejected upstream.
    This is not a second official baseline and must not invent live cloud numbers.
    """
    cfg = config or Config.from_env()
    docs = load_product_snapshot(cfg, _DEFAULT_DOC_PATHS)
    q = tokenize(corpus)
    scored: list[tuple[int, str, str]] = []
    for path in _DEFAULT_DOC_PATHS:
        body = (docs.files.get(path) or "").strip()
        if not body:
            continue
        for para in _paragraphs(body):
            if _LIVE_RE.search(para):
                continue
            overlap = len(q & tokenize(para))
            # Prefer product-purpose intros even with weak overlap.
            boost = 0
            if path == "docs/USER_FUNCTIONS.md" and any(
                k in para for k in ("泊車副駕", "香港用車", "Flutter", "行程狀態")
            ):
                boost = 1
            score = overlap + boost
            if score <= 0:
                continue
            cell = _cell(para, limit=180)
            if cell:
                scored.append((score, path, cell))
    scored.sort(key=lambda row: (-row[0], row[1], row[2]))

    picked: list[tuple[str, str]] = []
    seen: set[str] = set()
    for _score, path, cell in scored:
        key = cell[:40]
        if key in seen:
            continue
        seen.add(key)
        picked.append((path, cell))
        if len(picked) >= 4:
            break

    blocks: list[str] = [DISCLAIMER]
    files: list[str] = []
    if picked:
        blocks.append("按題目喺官方／產品文件搵到嘅摘錄（唔係第二份官方基線）：")
        for path, cell in picked:
            blocks.append(f"• {path}：{cell}")
            if path not in files:
                files.append(path)
    else:
        # Still answer with a short official intro + directory pointers.
        intro = ""
        for path in ("docs/USER_FUNCTIONS.md", "README.md"):
            body = (docs.files.get(path) or "").strip()
            for para in _paragraphs(body):
                if any(k in para for k in ("泊車副駕", "香港用車", "停車場")):
                    intro = _cell(para, limit=180)
                    if intro:
                        if path not in files:
                            files.append(path)
                        break
            if intro:
                break
        blocks.append(
            "未命中更窄嘅專門路由；下面用官方／產品文件作答，唔另開第二份基準，亦唔係確認。"
        )
        if intro:
            blocks.append(intro)
        else:
            blocks.append(_missing_product_line())
        blocks.append(
            "可以再收窄：用家功能睇 docs/USER_FUNCTIONS.md；"
            "而家／尚未建成睇 docs/OFFICIAL_STATUS.md 同現況板；"
            "確認手續睇確認路徑。REPLY_REFS.md「最新版」表只係目錄，唔係功能總表。"
        )
        for path in ("docs/USER_FUNCTIONS.md", "docs/OFFICIAL_STATUS.md", "README.md"):
            if (docs.files.get(path) or "").strip() and path not in files:
                files.append(path)

    joined = "\n".join(blocks)
    if any(k in joined for k in ("已上線", "尚未建成", "尚未上線", "而家")):
        if DOC_RECORD not in blocks:
            blocks.append(DOC_RECORD)

    cite = _cite_loaded(docs, tuple(files))
    if cite:
        blocks.append(cite)
    elif files:
        # Fall back to memory tip when product tip missing.
        tip = tip_label(getattr(memory, "ref", "") or "main", memory.commit_sha)
        blocks.append(f"依據：{'、'.join(files)} @ {tip}。")

    if not any((docs.files.get(path) or "").strip() for path in _DEFAULT_DOC_PATHS):
        # Absolute miss: keep empty so caller may use last-resort text.
        return [], []
    return blocks, files


def official_rule_floor(
    memory: OfficialMemory, config: Config | None
) -> tuple[list[str], list[str]]:
    """Raise the programmatic floor under short settled-rule answers.

    Used when format-example / REPLY_REFS directory answers would otherwise be a
    one-liner if Vertex is busy. Not a second baseline.
    """
    cfg = config or Config.from_env()
    docs = load_product_snapshot(
        cfg, ("docs/USER_FUNCTIONS.md", "docs/OFFICIAL_STATUS.md", "README.md")
    )
    blocks: list[str] = []
    files: list[str] = []
    intro = ""
    src_path = ""
    for path in ("docs/USER_FUNCTIONS.md", "README.md"):
        body = (docs.files.get(path) or "").strip()
        for para in _paragraphs(body):
            if any(k in para for k in ("泊車副駕", "香港用車", "行程狀態")):
                intro = _cell(para, limit=160)
                if intro:
                    src_path = path
                    if path not in files:
                        files.append(path)
                    break
        if intro:
            break
    if intro and src_path:
        blocks.append("官方／產品文件摘錄（輔助說明上面決定次序，唔係第二份基準）：")
        blocks.append(f"• {src_path}：{intro}")
        blocks.append(DOC_RECORD)
        cite = _cite_loaded(docs, tuple(files))
        if cite:
            blocks.append(cite)
        return blocks, files
    tip = tip_label(getattr(memory, "ref", "") or "main", memory.commit_sha)
    blocks.append(
        f"短索引：docs/USER_FUNCTIONS.md、docs/OFFICIAL_STATUS.md、README.md、現況板 @ {tip}。"
        "格式例子同 REPLY_REFS「最新版」表都唔可以代替呢啲官方文件。"
    )
    return blocks, ["docs/USER_FUNCTIONS.md", "docs/OFFICIAL_STATUS.md"]

