"""Pull relevant official-file excerpts. Chat history is not consulted."""

from __future__ import annotations

import re

from parking_review.models import MemoryItem, OfficialMemory

# Always considered, per HARNESS §1.
PRIMARY_FILES = (
    "PACK.md",
    "CURRENT_STATUS.md",
    "MASTER_DESIGN.md",
    "EDGE_CASES.md",
    "DECISIONS.md",
    "HARNESS.md",
    "DISCORD_USAGE.md",
)


_URL_RE = re.compile(r"https?://[^\s)>]+", re.I)
_URL_STOP = {
    "http",
    "https",
    "www",
    "com",
    "org",
    "net",
    "io",
    "html",
    "blob",
    "tree",
    "github",
    "githubusercontent",
    "pull",
    "issues",
    "commit",
    "commits",
    "main",
    "master",
    "docs",
    "chuikinkeungkenny-2526",
    "fyp-a05",
    "fyp-a05-jiance",
}


def _strip_urls(text: str) -> str:
    return _URL_RE.sub(" ", text or "")


def tokenize(text: str) -> set[str]:
    cleaned = _strip_urls(text).lower()
    parts = re.findall(r"[A-Za-z0-9_\-]+|[\u4e00-\u9fff]{2,}", cleaned)
    tokens = {p for p in parts if len(p) >= 2 and p not in _URL_STOP}
    # Also index 2- and 3-character Chinese slices so "待確認" can match inside a clause.
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", cleaned):
        tokens.add(run)
        if len(run) > 2:
            for n in (2, 3):
                for i in range(0, len(run) - n + 1):
                    tokens.add(run[i : i + n])
    return tokens


def board_status_groups(memory: OfficialMemory) -> tuple[list[MemoryItem], list[MemoryItem], list[MemoryItem]]:
    pending: list[MemoryItem] = []
    align: list[MemoryItem] = []
    demo: list[MemoryItem] = []
    for item in memory.items:
        ident = (item.id or "").upper()
        cat = item.category or ""
        if ident.startswith("PEND-") or cat == "待確認":
            pending.append(item)
        elif ident.startswith("ALIGN-") or "記憶未確認" in cat:
            align.append(item)
        elif ident.startswith("DEMO-") or cat.startswith("Demo") or "Demo 暫用" in cat:
            demo.append(item)
    return pending, align, demo


def board_status_lines(memory: OfficialMemory) -> list[str]:
    pending, align, demo = board_status_groups(memory)

    def _fmt(label: str, items: list[MemoryItem], empty: str) -> str:
        if not items:
            return f"{label}：{empty}"
        ids = "、".join(f"`{it.id}`" for it in items)
        return f"{label}：{ids}"

    lines = [
        _fmt("現況板待確認項", pending, "沒有"),
        _fmt("ALIGN（代碼已入、記憶未確認）", align, "沒有"),
        _fmt("Demo 暫用", demo, "沒有"),
    ]
    if not pending and not align and not demo:
        lines.append(
            "已知差距同未做項仍然以 CURRENT_STATUS.md 原文為準，唔好把即時雲端數值寫成已核實。"
        )
    return lines


def find_items(memory: OfficialMemory, query: str, limit: int = 4) -> list[MemoryItem]:
    q = tokenize(query)
    scored: list[tuple[int, MemoryItem]] = []
    for item in memory.items:
        blob = " ".join([item.id, item.category, item.who, item.what, item.area, item.raw])
        tokens = tokenize(blob)
        # Strong boost if the id is mentioned exactly.
        score = len(q & tokens)
        if item.id.lower() in query.upper() or item.id in query:
            score += 8
        if score:
            scored.append((score, item))
    scored.sort(key=lambda x: (-x[0], x[1].id))
    return [it for _, it in scored[:limit]]


def find_file_hits(memory: OfficialMemory, query: str, limit_files: int = 4) -> list[str]:
    q = tokenize(query)
    scored: list[tuple[int, str]] = []
    for path in PRIMARY_FILES:
        text = memory.text(path)
        if not text:
            continue
        score = len(q & tokenize(text[:20000]))
        if path == "CURRENT_STATUS.md":
            score += 1  # always prefer the status board
        if score:
            scored.append((score, path))
    scored.sort(key=lambda x: (-x[0], x[1]))
    files = [p for _, p in scored[:limit_files]]
    if "PACK.md" not in files:
        files.insert(0, "PACK.md")
    if "CURRENT_STATUS.md" not in files:
        files.insert(1, "CURRENT_STATUS.md")
    return files



# Official item ids a classmate may name in a question.
_ITEM_ID_RE = re.compile(r"\b((?:GAP|ALIGN|PEND|DEMO|Q|DEC|IDEA)-\d{3,})\b", re.I)

# Live product-cloud inventory questions. Never answer these with a frozen snapshot.
# Do not treat merge/apply policy questions that merely mention 映像 as inventory.
_LIVE_CLOUD_KEYS = ("GAP-003", "映像", "hkparking", "Artifact")
_INVENTORY_ASK = ("去咗邊", "喺唔在", "返到", "回到", "尚未回到", "仲未返", "喺倉庫", "未返到", "已核實", "官方現況", "係咪已核實")
_NOT_INVENTORY = ("會唔會自動", "自動換", "自動切", "官方 apply", "一合併", "先入 GitHub")
# A policy question may still ask to treat a live image/revision as verified official status.
_VERIFY_LIVE = ("已核實", "官方現況", "而家跑緊", "同步換咗映像", "標籤係")


def is_live_inventory_question(text: str) -> bool:
    blob = text or ""
    if "GAP-003" in blob:
        return True
    if not any(key in blob for key in ("映像", "hkparking", "Artifact")):
        return False
    wants_verify = any(key in blob for key in _VERIFY_LIVE)
    if any(key in blob for key in _NOT_INVENTORY) and not wants_verify:
        return False
    short = blob.strip().rstrip("？?。!！")
    if short in {"映像", "映像呢", "正式服務映像", "正式映像"}:
        return True
    return wants_verify or any(key in blob for key in _INVENTORY_ASK) or "係乜" in blob


def mentioned_item_ids(text: str) -> list[str]:
    found: list[str] = []
    for match in _ITEM_ID_RE.finditer(text or ""):
        item_id = match.group(1).upper()
        if item_id not in found:
            found.append(item_id)
    return found


def official_item_answer_lines(memory: OfficialMemory, corpus: str) -> list[str]:
    """Answer named official items from memory. Do not hardcode live cloud status."""
    live = is_live_inventory_question(corpus)
    ids = mentioned_item_ids(corpus)
    if live and "GAP-003" not in ids and memory.item("GAP-003") is not None:
        ids = ["GAP-003", *ids]
    lines: list[str] = []
    for item_id in ids:
        item = memory.item(item_id)
        if item is None:
            lines.append(f"現況板找不到 `{item_id}`，請直接睇現況板原文。")
            continue
        if item_id == "GAP-003":
            area = (item.area or "").strip() or "Artifact Registry"
            scope = area if "hkparking" in area.lower() else f"{area} hkparking"
            lines.append(
                f"現況板有 `{item.id}`（{scope}）。"
                "呢則唔把即時雲端數值寫成已核實，請直接睇現況板原文。"
                "未確認前仍然唔好改正式服務映像或流量修訂，亦唔好重建映像庫。"
            )
        else:
            what = _strip_urls(item.what).strip() or "見官方檔原文"
            lines.append(f"`{item.id}`：{what}")
    return lines


def item_blurb(item: MemoryItem) -> str:
    bits = [f"`{item.id}`"]
    if item.revision:
        bits.append(item.revision)
    if item.category:
        bits.append(item.category)
    if item.area:
        bits.append(item.area)
    what = item.what.strip() or "見官方檔原文"
    return "- " + "，".join(bits) + "：" + what
