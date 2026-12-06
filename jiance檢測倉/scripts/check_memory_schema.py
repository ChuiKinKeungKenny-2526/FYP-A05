#!/usr/bin/env python3
"""檢查本倉官方記憶檔嘅編號、分類、必填欄同連結，以及回覆引用索引係咪齊。唔經語言模型。"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.stderr.write("需要 PyYAML：請先安裝 pyyaml，或使用已有環境。\n")
    sys.exit(2)

PACK_FILE = "PACK.md"
STATUS_FILE = "CURRENT_STATUS.md"
DECISION_FILE = "DECISIONS.md"
REPLY_REFS_FILE = "REPLY_REFS.md"

MEMORY_CATEGORIES = {
    "待確認": "PEND",
    "代碼已入、記憶未確認": "ALIGN",
    "Demo 暫用": "DEMO",
    "試行中": "TRIAL",
    "已知差距": "GAP",
    "開放問題": "Q",
    "理想／未做": "IDEA",
}
PREFIX_TO_CATEGORY = {v: k for k, v in MEMORY_CATEGORIES.items()}
DECISION_STATUSES = {"已拍板", "已駁回", "已取代"}
DECISION_SECTIONS = DECISION_STATUSES
ID_RE = re.compile(r"^(PEND|ALIGN|DEMO|TRIAL|GAP|Q|IDEA|DEC)-(\d{3})$")
REV_RE = re.compile(r"^v\d+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FENCE_RE = re.compile(
    r"^```(pack-meta|memory-item|decision-item)\s*$"
)
HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
LOCAL_URL_RE = re.compile(r"localhost|127\.0\.0\.1|0\.0\.0\.0")
PACK_META_OPEN_RE = re.compile(r"^```pack-meta\s*$")
H2_RE = re.compile(r"^##(?!#)\s+(.+?)\s*$")
REPLY_SECTION_RE = re.compile(r"^(.+)\s+(v(?:0|[1-9]\d*))$")
CANON_VER_RE = re.compile(r"^v(?:0|[1-9]\d*)$")
TABLE_SEP_CELL_RE = re.compile(r"^:?-{3,}:?$")
ALIAS_PAIR_RE = re.compile(r"`([^`]+)`\s*→\s*`([^`]+)`")
DECL_ALIAS_RE = re.compile(r"^特別短名\s*[:：]\s*(.*)$")
DECL_SKIP_RE = re.compile(r"^唔使入索引\s*[:：]\s*(.*)$")
SKIP_EMPTY_TOKENS = {"", "無", "冇", "無。", "冇。", "（無）", "（冇）", "(無)", "(冇)"}
GENERIC_PR_RE = re.compile(r"^(?:產品|檢測倉) PR #(?:\d+|N)$")
GENERIC_CI_RE = re.compile(r"^產品 CI (?:\d+|<run id>|<run_id>)$")
GENERIC_FILE_AT_COMMIT_RE = re.compile(r"^.+\s@\s\S+$")
ORDINARY_SOURCE_RE = re.compile(
    r"^(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.[A-Za-z0-9]+$"
)
INDEX_ID = "倉庫索引"
# 已有嘅特別短名。再加新嘅，就喺 REPLY_REFS.md 寫「特別短名：`短名` → `檔案`」，
# 並且喺「倉庫索引」最新一節重複同一行。
BUILTIN_SPECIAL_ALIASES = (("現況板", "CURRENT_STATUS.md"),)

ALLOWED_AREAS = {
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
}

MEMORY_REQUIRED = ["id", "category", "who", "what", "area", "links", "revision"]
DECISION_REQUIRED = [
    "id",
    "status",
    "title",
    "date",
    "revision",
    "summary",
    "links",
    "supersedes",
    "superseded_by",
]


class CheckError(Exception):
    pass


def load_blocks(path: Path) -> list[tuple[str, int, dict, str]]:
    """Return (kind, start_line, data, section) for each fenced block."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    blocks = []
    i = 0
    section = ""
    while i < len(lines):
        heading = HEADING_RE.match(lines[i])
        if heading:
            section = heading.group(1).strip()
        m = FENCE_RE.match(lines[i])
        if not m:
            i += 1
            continue
        kind = m.group(1)
        start = i + 1
        i += 1
        body_lines = []
        while i < len(lines) and not lines[i].startswith("```"):
            body_lines.append(lines[i])
            i += 1
        if i >= len(lines) or not lines[i].startswith("```"):
            raise CheckError(f"{path.name}:{start}: {kind} 代碼塊未關閉")
        body = "\n".join(body_lines)
        try:
            data = yaml.safe_load(body)
        except yaml.YAMLError as exc:
            raise CheckError(f"{path.name}:{start}: YAML 無法解析：{exc}") from exc
        if not isinstance(data, dict):
            raise CheckError(f"{path.name}:{start}: {kind} 必須係一個對應表")
        blocks.append((kind, start, data, section))
        i += 1
    return blocks


def is_nonempty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def as_id_list(value: object) -> list[str] | None:
    if value is None:
        return []
    if not isinstance(value, list):
        return None
    if not all(isinstance(x, str) and x.strip() for x in value):
        return None
    return [x.strip() for x in value]


def loc(path: Path, line: int, item_id: str | None = None) -> str:
    suffix = f" ({item_id})" if item_id else ""
    return f"{path.name}:{line}{suffix}"



def normalize_related_decision(value: object) -> str | None:
    """Strip whitespace; treat missing, empty, or null as omitted."""
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text == "" or text == "null":
        return None
    return text


def related_decision_error(value: object, known_decision_ids: set[str]) -> str | None:
    """If related_decision is present, it must be an existing DEC-###. Field itself is optional."""
    if value is not None and not isinstance(value, str):
        return f"related_decision 必須係 DEC-### 編號，實際係 {value!r}"
    text = normalize_related_decision(value)
    if text is None:
        return None
    if not ID_RE.match(text) or not text.startswith("DEC-"):
        return f"related_decision 必須係 DEC-### 編號，實際係 {text}"
    if text not in known_decision_ids:
        return f"related_decision 指向唔存在嘅決策 {text}"
    return None


def pack_body_outside_meta(text: str) -> str:
    """Return PACK.md text with pack-meta fences removed, for visible-version checks."""
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        if PACK_META_OPEN_RE.match(lines[i]):
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                i += 1
            if i < len(lines) and lines[i].startswith("```"):
                i += 1
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def strip_fenced_blocks(text: str) -> tuple[str, str | None]:
    """Blank out fenced blocks while keeping line numbers. Error if a fence stays open."""
    lines = text.splitlines()
    out: list[str] = []
    in_fence = False
    open_line = 0
    for idx, line in enumerate(lines, start=1):
        if line.startswith("```"):
            if not in_fence:
                in_fence = True
                open_line = idx
            else:
                in_fence = False
            out.append("")
            continue
        out.append("" if in_fence else line)
    if in_fence:
        return "\n".join(out), f"代碼塊由第 {open_line} 行起未關閉"
    return "\n".join(out), None


def version_number(version: str) -> int | None:
    if not CANON_VER_RE.fullmatch(version):
        return None
    return int(version[1:])


def is_generic_short_form(token: str) -> bool:
    """產品 PR、產品 CI、檢測倉 PR、檔名 @ commit。呢啲唔使逐個開新編號。"""
    text = token.strip().strip("`").strip()
    if text == "檔名 @ commit":
        return True
    if GENERIC_PR_RE.fullmatch(text):
        return True
    if GENERIC_CI_RE.fullmatch(text):
        return True
    if GENERIC_FILE_AT_COMMIT_RE.fullmatch(text):
        return True
    return False


def is_ordinary_product_source(token: str) -> bool:
    """同學上載嘅普通產品倉源碼檔，唔使喺最新版表另開一行。"""
    text = token.strip().strip("`").strip()
    if "://" in text or re.search(r"\s", text):
        return False
    return ORDINARY_SOURCE_RE.fullmatch(text) is not None


def citation_needs_new_index_row(token: str) -> bool:
    """False for forms that already resolve without a new 最新版 row.

    The checker never invents rows from other tokens either. Special aliases
    belong inside the latest 倉庫索引 section, not as their own table id.
    """
    return not (is_generic_short_form(token) or is_ordinary_product_source(token))


def is_safe_repo_path(path: str) -> bool:
    if not path or path.startswith("/") or "\\" in path:
        return False
    parts = Path(path).parts
    return ".." not in parts and path not in {".", ""}


def split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if not stripped.startswith("|"):
        return []
    body = stripped.strip("|")
    return [cell.strip() for cell in body.split("|")]


def is_table_separator(cells: list[str]) -> bool:
    return bool(cells) and all(TABLE_SEP_CELL_RE.fullmatch(cell) for cell in cells)


def parse_h2_sections(visible: str) -> list[tuple[str, int, str]]:
    """Return (heading, line_number, body) for each level-2 heading."""
    lines = visible.splitlines()
    headings: list[tuple[str, int]] = []
    for idx, line in enumerate(lines):
        match = H2_RE.match(line)
        if match:
            headings.append((match.group(1).strip(), idx + 1))
    sections: list[tuple[str, int, str]] = []
    for pos, (title, line_no) in enumerate(headings):
        start = line_no
        end = headings[pos + 1][1] - 1 if pos + 1 < len(headings) else len(lines)
        body = "\n".join(lines[start:end])
        sections.append((title, line_no, body))
    return sections


def parse_latest_rows(body: str, body_start_line: int) -> tuple[list[tuple[str, str, str, int]], list[str]]:
    """Parse the 最新版 table. Row line numbers are absolute."""
    errors: list[str] = []
    lines = body.splitlines()
    header_idx = None
    columns: dict[str, int] = {}
    for idx, line in enumerate(lines):
        cells = split_table_row(line)
        if not cells:
            continue
        if is_table_separator(cells):
            continue
        if {"編號", "版本", "範圍"}.issubset(set(cells)):
            header_idx = idx
            columns = {name: cells.index(name) for name in ("編號", "版本", "範圍")}
            break
    if header_idx is None:
        errors.append("最新版節冇「編號、版本、範圍」表")
        return [], errors
    rows: list[tuple[str, str, str, int]] = []
    for idx in range(header_idx + 1, len(lines)):
        line = lines[idx]
        if not line.strip():
            if rows:
                break
            continue
        cells = split_table_row(line)
        if not cells:
            if rows:
                break
            continue
        if is_table_separator(cells):
            continue
        line_no = body_start_line + idx
        width = max(columns.values()) + 1
        if len(cells) < width:
            errors.append(f"第 {line_no} 行：最新版表欄位唔齊")
            continue
        item_id = cells[columns["編號"]].strip()
        version = cells[columns["版本"]].strip()
        scope = cells[columns["範圍"]].strip()
        if not item_id:
            errors.append(f"第 {line_no} 行：最新版表編號空白")
            continue
        if version_number(version) is None:
            errors.append(
                f"第 {line_no} 行：版本要寫成 v 加數字（例如 v1），實際係 {version!r}"
            )
            continue
        if not scope:
            errors.append(f"第 {line_no} 行：最新版表「{item_id}」嘅範圍空白")
        rows.append((item_id, version, scope, line_no))
    if not rows and not any("編號空白" in item or "版本要寫成" in item for item in errors):
        errors.append("最新版表沒有任何編號")
    return rows, errors


def parse_declared_aliases(visible: str) -> tuple[list[tuple[str, str, int]], list[str]]:
    found: list[tuple[str, str, int]] = []
    errors: list[str] = []
    for idx, line in enumerate(visible.splitlines(), start=1):
        match = DECL_ALIAS_RE.match(line.strip())
        if not match:
            continue
        pairs = ALIAS_PAIR_RE.findall(match.group(1))
        if not pairs:
            errors.append(f"第 {idx} 行：特別短名要寫成 `短名` → `檔案`")
            continue
        for alias, target in pairs:
            alias = alias.strip()
            target = target.strip()
            if is_generic_short_form(alias) or is_ordinary_product_source(alias):
                errors.append(
                    f"第 {idx} 行：「{alias}」係通用短寫法或普通源碼檔，唔使當特別短名，亦唔使開新編號"
                )
                continue
            if not is_safe_repo_path(target):
                errors.append(f"第 {idx} 行：特別短名「{alias}」指向嘅路徑唔合法：{target}")
                continue
            found.append((alias, target, idx))
    return found, errors


def parse_skip_index(visible: str) -> tuple[list[str], list[str]]:
    skipped: list[str] = []
    errors: list[str] = []
    for idx, line in enumerate(visible.splitlines(), start=1):
        match = DECL_SKIP_RE.match(line.strip())
        if not match:
            continue
        raw = match.group(1).strip()
        if raw in SKIP_EMPTY_TOKENS:
            continue
        tokens = re.findall(r"`([^`]+)`", raw)
        if not tokens:
            tokens = [part.strip() for part in re.split(r"[、,，]", raw) if part.strip()]
        for token in tokens:
            token = token.strip()
            if token in SKIP_EMPTY_TOKENS:
                continue
            if not is_safe_repo_path(token):
                errors.append(f"第 {idx} 行：唔使入索引嘅路徑唔合法：{token}")
                continue
            skipped.append(token)
    return skipped, errors


def section_documents_filename_at_commit(section_body: str) -> bool:
    if "檔名 @ commit" in section_body:
        return True
    return re.search(r"`[^`\n]+?\s@\s[^`\n]+`", section_body) is not None


def check_reply_refs(
    text: str,
    required_files: list[str] | None = None,
    root: Path | None = None,
    label: str = REPLY_REFS_FILE,
) -> tuple[list[str], int]:
    """Check REPLY_REFS completeness. Return (errors, latest-row count).

    The 最新版 table is the only source of named reply-ref ids. Generic short
    forms and ordinary product source files do not create rows. Model-free.
    """
    required = [item.strip() for item in (required_files or []) if item.strip()]
    visible, fence_error = strip_fenced_blocks(text)
    errors: list[str] = []
    if fence_error:
        errors.append(f"{label}: {fence_error}")
        return errors, 0

    sections = parse_h2_sections(visible)
    latest_sections = [(title, line_no, body) for title, line_no, body in sections if title == "最新版"]
    if not latest_sections:
        errors.append(f"{label}: 缺少「## 最新版」")
        return errors, 0
    if len(latest_sections) > 1:
        errors.append(f"{label}: 「## 最新版」只可以有一節")
    _, latest_line, latest_body = latest_sections[0]
    rows, row_errors = parse_latest_rows(latest_body, latest_line + 1)
    errors.extend(f"{label}: {item}" if not item.startswith(label) else item for item in row_errors)

    seen_ids: dict[str, int] = {}
    latest_by_id: dict[str, tuple[str, int]] = {}
    for item_id, version, _scope, line_no in rows:
        if item_id in seen_ids:
            errors.append(
                f"{label}:{line_no}: 最新版表編號「{item_id}」重複（第 {seen_ids[item_id]} 行已有）"
            )
            continue
        seen_ids[item_id] = line_no
        latest_by_id[item_id] = (version, line_no)

    body_sections: dict[tuple[str, str], int] = {}
    for title, line_no, _body in sections:
        if title == "最新版":
            continue
        match = REPLY_SECTION_RE.fullmatch(title)
        if not match:
            continue
        sec_id, sec_ver = match.group(1).strip(), match.group(2)
        body_sections[(sec_id, sec_ver)] = line_no

    for item_id, (version, line_no) in latest_by_id.items():
        number = version_number(version)
        if number is None:
            continue
        if (item_id, version) not in body_sections:
            errors.append(
                f"{label}:{line_no}: 最新版表有「{item_id} {version}」，"
                f"但冇對應節「## {item_id} {version}」"
            )
        for older in range(1, number):
            older_ver = f"v{older}"
            if (item_id, older_ver) not in body_sections:
                errors.append(
                    f"{label}:{line_no}: 「{item_id}」最新係 {version}，"
                    f"但舊版節「## {item_id} {older_ver}」唔存在（舊版本要保留）"
                )

    for (sec_id, sec_ver), line_no in body_sections.items():
        listed = latest_by_id.get(sec_id)
        if listed is None:
            if citation_needs_new_index_row(sec_id):
                errors.append(
                    f"{label}:{line_no}: 節「## {sec_id} {sec_ver}」唔喺最新版表；"
                    "最新版表先至係編號清單"
                )
            continue
        listed_ver, _listed_line = listed
        listed_num = version_number(listed_ver)
        sec_num = version_number(sec_ver)
        if listed_num is not None and sec_num is not None and sec_num > listed_num:
            errors.append(
                f"{label}:{line_no}: 「{sec_id}」正文有 {sec_ver}，但最新版表只列 {listed_ver}"
            )

    declarations, decl_errors = parse_declared_aliases(visible)
    errors.extend(f"{label}: {item}" for item in decl_errors)
    skipped, skip_errors = parse_skip_index(visible)
    errors.extend(f"{label}: {item}" for item in skip_errors)

    index_latest = latest_by_id.get(INDEX_ID)
    index_body = ""
    if index_latest is not None:
        index_key = (INDEX_ID, index_latest[0])
        if index_key in body_sections:
            for title, _line_no, body in sections:
                if title == f"{INDEX_ID} {index_latest[0]}":
                    index_body = body
                    break
    elif declarations or BUILTIN_SPECIAL_ALIASES:
        errors.append(
            f"{label}: 有特別短名，但最新版表冇「{INDEX_ID}」，無從核對最新一節"
        )

    required_aliases: list[tuple[str, str, int | None]] = [
        (alias, target, None) for alias, target in BUILTIN_SPECIAL_ALIASES
    ]
    seen_pairs = {(alias, target) for alias, target, _line in required_aliases}
    for alias, target, line_no in declarations:
        if (alias, target) in seen_pairs:
            continue
        seen_pairs.add((alias, target))
        required_aliases.append((alias, target, line_no))
    for alias, target, line_no in required_aliases:
        needle = f"`{alias}` → `{target}`"
        if needle not in index_body:
            prefix = f"{label}:{line_no}" if line_no else label
            errors.append(
                f"{prefix}: 特別短名「{alias}」要出現喺「{INDEX_ID}」最新一節，"
                f"寫成 {needle}"
            )

    alias_targets: set[str] = set()
    for alias, target in ALIAS_PAIR_RE.findall(index_body):
        alias = alias.strip()
        target = target.strip()
        if is_generic_short_form(alias) or is_ordinary_product_source(alias):
            continue
        if not is_safe_repo_path(target):
            errors.append(f"{label}: 特別短名「{alias}」指向嘅路徑唔合法：{target}")
            continue
        alias_targets.add(target)
        if root is not None and not (root / target).is_file():
            errors.append(
                f"{label}: 特別短名「{alias}」指向嘅檔案不存在：{target}"
            )
    if root is not None:
        for alias, target, line_no in declarations:
            if target in alias_targets:
                continue
            if not (root / target).is_file():
                errors.append(
                    f"{label}:{line_no}: 特別短名「{alias}」指向嘅檔案不存在：{target}"
                )

    generic_files = section_documents_filename_at_commit(index_body)
    skip_set = set(skipped)
    for rel in required:
        if rel in alias_targets or rel in skip_set:
            continue
        if generic_files:
            continue
        errors.append(
            f"{label}: 必填檔 `{rel}` 未有特別短名，亦未標「唔使入索引」。"
            "只靠「檔名 @ commit」引用嘅檔，要喺倉庫索引最新一節寫明呢種短寫法"
        )

    return errors, len(latest_by_id)


def self_check() -> list[str]:
    """Small built-in checks; run as part of the normal invocation, no extra test runner."""
    failures: list[str] = []
    should_block = [
        "https://127.0.0.1/health",
        "https://0.0.0.0:8080/",
        "https://localhost/admin",
    ]
    should_allow = [
        "https://github.com/ChuiKinKeungKenny-2526/FYP-A05/tree/main/jiance檢測倉",
        "https://example.com/docs",
    ]
    for url in should_block:
        if not LOCAL_URL_RE.search(url):
            failures.append(f"self-check: 應拒絕本機網址但漏咗：{url}")
    for url in should_allow:
        if LOCAL_URL_RE.search(url):
            failures.append(f"self-check: 誤把公開網址當成本機：{url}")
    sample = (
        "```pack-meta\n"
        "pack_version: PACK-v9.9\n"
        "```\n"
        "\n"
        "**現行版本：PACK-v1.0**\n"
    )
    body = pack_body_outside_meta(sample)
    if "PACK-v9.9" in body:
        failures.append("self-check: pack-meta 入面嘅版本不應算正文出現")
    if "PACK-v1.0" not in body:
        failures.append("self-check: 正文可見版本應被計入")
    known_decs = {"DEC-001", "DEC-012"}
    if related_decision_error(None, known_decs) is not None:
        failures.append("self-check: 未填 related_decision 不應報錯")
    if related_decision_error("DEC-001", known_decs) is not None:
        failures.append("self-check: 已存在嘅 DEC-001 應通過")
    if related_decision_error("PEND-001", known_decs) is None:
        failures.append("self-check: 非 DEC 編號嘅 related_decision 應失敗")
    if related_decision_error("not-an-id", known_decs) is None:
        failures.append("self-check: 格式唔啱嘅 related_decision 應失敗")
    if related_decision_error("DEC-999", known_decs) is None:
        failures.append("self-check: 唔存在嘅 DEC 編號應失敗")
    if related_decision_error(" DEC-001 ", known_decs) is not None:
        failures.append("self-check: 前後空白嘅有效 DEC 應通過")
    rejected_sample = {"DEC-012"}
    padded = normalize_related_decision(" DEC-012 ")
    if padded != "DEC-012" or padded not in rejected_sample:
        failures.append("self-check: 前後空白嘅已駁回 DEC 應視為同一編號")
    if normalize_related_decision(None) is not None or normalize_related_decision("  ") is not None:
        failures.append("self-check: 空白或未填嘅 related_decision 應視為省略")

    exempt = [
        "產品 PR #12",
        "產品 PR #N",
        "產品 CI 123456789",
        "產品 CI <run id>",
        "檢測倉 PR #5",
        "檢測倉 PR #N",
        "PACK.md @ c17abb36",
        "檔名 @ commit",
        "src/app.py",
        "pkg/server.go",
    ]
    for token in exempt:
        if citation_needs_new_index_row(token):
            failures.append(f"self-check: 通用短寫法唔應要求新編號：{token}")
    if not citation_needs_new_index_row("現況板"):
        failures.append("self-check: 樣本短名唔應被當成通用短寫法")

    valid = "\n".join(
        [
            "特別短名：`現況板` → `CURRENT_STATUS.md`",
            "唔使入索引：無",
            "",
            "## 最新版",
            "",
            "| 編號 | 版本 | 範圍 |",
            "|---|---|---|",
            "| 倉庫索引 | v2 | 短寫法 |",
            "| 確認路徑 | v1 | 點樣確認 |",
            "",
            "## 倉庫索引 v1",
            "",
            "舊版保留。",
            "",
            "## 倉庫索引 v2",
            "",
            "- `產品 PR #12` → 產品倉 `/pull/12`",
            "- `產品 CI 123456789` → 產品倉 `/actions/runs/123456789`",
            "- `檢測倉 PR #5` → 檢測倉 `/pull/5`",
            "- `PACK.md @ c17abb36` → 檢測倉 `/blob/c17abb36/PACK.md`",
            "- `現況板` → `CURRENT_STATUS.md`",
            "- 檔案用「檔名 @ commit」",
            "- 同學上載 `src/app.py` 唔使新編號",
            "",
            "## 確認路徑 v1",
            "",
            "確認步驟。",
            "",
        ]
    )
    valid_errors, valid_count = check_reply_refs(
        valid,
        required_files=["CURRENT_STATUS.md", "README.md", "src/app.py"],
    )
    if valid_errors or valid_count != 2:
        failures.append(
            "self-check: 齊全嘅回覆引用索引應通過，實際係 "
            + "; ".join(valid_errors)
        )
    for token in ("產品 PR #12", "產品 CI 123456789", "檢測倉 PR #5", "src/app.py"):
        if any(token in item and "編號" in item for item in valid_errors):
            failures.append(f"self-check: 不應要求為「{token}」開新編號")

    missing_section = "\n".join(
        [
            "## 最新版",
            "",
            "| 編號 | 版本 | 範圍 |",
            "|---|---|---|",
            "| 確認路徑 | v1 | 點樣確認 |",
            "",
        ]
    )
    missing_errors, _ = check_reply_refs(missing_section, required_files=[])
    if not any("確認路徑 v1" in item and "冇對應節" in item for item in missing_errors):
        failures.append("self-check: 缺少正文節應失敗")

    dropped_old = "\n".join(
        [
            "## 最新版",
            "",
            "| 編號 | 版本 | 範圍 |",
            "|---|---|---|",
            "| 倉庫索引 | v2 | 短寫法 |",
            "",
            "## 倉庫索引 v2",
            "",
            "只有新版，舊版被刪走。",
            "",
        ]
    )
    dropped_errors, _ = check_reply_refs(dropped_old, required_files=[])
    if not any("倉庫索引" in item and "v1" in item and "舊版本要保留" in item for item in dropped_errors):
        failures.append("self-check: 刪走舊版節應失敗")

    kept_old = dropped_old.replace(
        "## 倉庫索引 v2",
        "## 倉庫索引 v1\n\n舊版。\n\n## 倉庫索引 v2",
        1,
    )
    kept_errors, _ = check_reply_refs(kept_old, required_files=[])
    if any("舊版本要保留" in item or "冇對應節" in item for item in kept_errors):
        failures.append(
            "self-check: 保留舊版節應通過，實際係 " + "; ".join(kept_errors)
        )

    gap = "\n".join(
        [
            "## 最新版",
            "",
            "| 編號 | 版本 | 範圍 |",
            "|---|---|---|",
            "| 倉庫索引 | v3 | 短寫法 |",
            "",
            "## 倉庫索引 v1",
            "",
            "最舊。",
            "",
            "## 倉庫索引 v3",
            "",
            "跳過 v2。",
            "",
        ]
    )
    gap_errors, _ = check_reply_refs(gap, required_files=[])
    if not any("v2" in item and "舊版本要保留" in item for item in gap_errors):
        failures.append("self-check: 跳過中間舊版應失敗")

    alias_missing = valid.replace("- `現況板` → `CURRENT_STATUS.md`\n", "")
    alias_errors, _ = check_reply_refs(
        alias_missing,
        required_files=["CURRENT_STATUS.md"],
    )
    if not any("現況板" in item and "倉庫索引" in item for item in alias_errors):
        failures.append("self-check: 特別短名唔喺倉庫索引最新節應失敗")

    no_generic = "\n".join(
        [
            "## 最新版",
            "",
            "| 編號 | 版本 | 範圍 |",
            "|---|---|---|",
            "| 倉庫索引 | v1 | 短寫法 |",
            "",
            "## 倉庫索引 v1",
            "",
            "冇通用檔名短寫法。",
            "",
        ]
    )
    unmarked_errors, _ = check_reply_refs(no_generic, required_files=["CODEOWNERS"])
    if not any("CODEOWNERS" in item and "唔使入索引" in item for item in unmarked_errors):
        failures.append("self-check: 未標明嘅必填檔應失敗")
    marked = "唔使入索引：`CODEOWNERS`\n" + no_generic
    marked_errors, _ = check_reply_refs(marked, required_files=["CODEOWNERS"])
    if any("CODEOWNERS" in item for item in marked_errors):
        failures.append(
            "self-check: 標咗唔使入索引不應再失敗，實際係 " + "; ".join(marked_errors)
        )

    newer_than_table = valid.replace(
        "## 確認路徑 v1\n",
        "## 確認路徑 v1\n\n步驟。\n\n## 確認路徑 v9\n\n表未更新。\n",
        1,
    )
    newer_errors, _ = check_reply_refs(newer_than_table, required_files=[])
    if not any("確認路徑" in item and "v9" in item for item in newer_errors):
        failures.append("self-check: 正文版本新過最新版表應失敗")

    unknown = valid + "\n## 神秘編號 v1\n\n未入表。\n"
    unknown_errors, _ = check_reply_refs(unknown, required_files=[])
    if not any("神秘編號" in item for item in unknown_errors):
        failures.append("self-check: 表以外嘅編號節應失敗")

    missing_file_errors, _ = check_reply_refs(
        valid,
        required_files=["CURRENT_STATUS.md"],
        root=Path("/tmp/reply-refs-missing-root"),
    )
    if not any("CURRENT_STATUS.md" in item and "不存在" in item for item in missing_file_errors):
        failures.append("self-check: 特別短名指向唔存在嘅檔應失敗")

    generic_alias = "特別短名：`產品 PR #3` → `README.md`\n" + valid
    generic_alias_errors, _ = check_reply_refs(generic_alias, required_files=[])
    if not any("產品 PR #3" in item and "通用短寫法" in item for item in generic_alias_errors):
        failures.append("self-check: 通用短寫法唔應登記成特別短名")
    return failures


def check_links(
    path: Path,
    line: int,
    item_id: str,
    links: object,
    root: Path,
    known_ids: set[str],
    errors: list[str],
) -> None:
    if not isinstance(links, list):
        errors.append(f"{loc(path, line, item_id)}: links 必須係清單")
        return
    for raw in links:
        if not isinstance(raw, str) or not raw.strip():
            errors.append(f"{loc(path, line, item_id)}: links 內有空白或非字串項目")
            continue
        link = raw.strip()
        if link.startswith("http://"):
            errors.append(f"{loc(path, line, item_id)}: 唔接受未加密網址：{link}")
            continue
        if link.startswith("https://"):
            if LOCAL_URL_RE.search(link):
                errors.append(f"{loc(path, line, item_id)}: 唔接受本機網址：{link}")
            continue
        target = link.split("#", 1)[0].strip()
        if not target:
            continue
        if ID_RE.match(target):
            if target not in known_ids:
                errors.append(
                    f"{loc(path, line, item_id)}: 連結編號搵唔到：{target}"
                )
            continue
        file_path = root / target
        if not file_path.exists():
            errors.append(
                f"{loc(path, line, item_id)}: 連結檔案不存在：{target}"
            )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="檢查 FYP-A05 檢測倉官方記憶檔格式同回覆引用索引（唔經模型）。"
    )
    parser.add_argument(
        "--root",
        default=".",
        help="倉庫根目錄（預設為當前目錄）",
    )
    args = parser.parse_args()
    self_failures = self_check()
    if self_failures:
        print("格式檢查腳本自檢失敗：", file=sys.stderr)
        for item in self_failures:
            print(f"- {item}", file=sys.stderr)
        return 2
    root = Path(args.root).resolve()
    errors: list[str] = []

    pack_path = root / PACK_FILE
    status_path = root / STATUS_FILE
    decision_path = root / DECISION_FILE
    for required in (pack_path, status_path, decision_path):
        if not required.is_file():
            errors.append(f"缺少必要檔案：{required.name}")
    if errors:
        for item in errors:
            print(item, file=sys.stderr)
        return 1

    try:
        pack_blocks = load_blocks(pack_path)
        status_blocks = load_blocks(status_path)
        decision_blocks = load_blocks(decision_path)
    except CheckError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    required_rel_files: list[str] = []
    pack_metas = [b for b in pack_blocks if b[0] == "pack-meta"]
    if len(pack_metas) != 1:
        errors.append(f"{PACK_FILE}: 必須剛好有一個 pack-meta 區塊")
    else:
        _, line, meta, _ = pack_metas[0]
        version = meta.get("pack_version")
        if not is_nonempty_str(version):
            errors.append(f"{loc(pack_path, line)}: pack_version 必填")
        elif not re.fullmatch(r"PACK-v\d+\.\d+", str(version).strip()):
            errors.append(
                f"{loc(pack_path, line)}: pack_version 格式應為 PACK-v主.次，實際係 {version}"
            )
        issued = meta.get("issued_on")
        if not is_nonempty_str(issued) or not DATE_RE.match(str(issued).strip()):
            errors.append(f"{loc(pack_path, line)}: issued_on 必須係 YYYY-MM-DD")
        files = meta.get("required_files")
        if isinstance(files, list):
            required_rel_files = [rel.strip() for rel in files if isinstance(rel, str)]
        if not isinstance(files, list) or not files:
            errors.append(f"{loc(pack_path, line)}: required_files 必須係非空清單")
        else:
            for rel in files:
                if not isinstance(rel, str) or not (root / rel).exists():
                    errors.append(
                        f"{loc(pack_path, line)}: required_files 缺少檔案：{rel}"
                    )
        pack_text = pack_path.read_text(encoding="utf-8")
        pack_body = pack_body_outside_meta(pack_text)
        if is_nonempty_str(version) and str(version).strip() not in pack_body:
            errors.append(f"{PACK_FILE}: 正文未出現 pack_version {version}")

    memory_items: list[tuple[Path, int, dict, str]] = []
    decision_items: list[tuple[Path, int, dict, str]] = []
    for kind, line, data, section in status_blocks:
        if kind != "memory-item":
            errors.append(f"{loc(status_path, line)}: 現況板只接受 memory-item")
            continue
        memory_items.append((status_path, line, data, section))
    for kind, line, data, section in decision_blocks:
        if kind != "decision-item":
            errors.append(f"{loc(decision_path, line)}: 決策檔只接受 decision-item")
            continue
        decision_items.append((decision_path, line, data, section))
    for kind, line, _, _ in pack_blocks:
        if kind != "pack-meta":
            errors.append(f"{loc(pack_path, line)}: PACK.md 只接受 pack-meta 區塊")

    known_ids: set[str] = set()
    id_owner: dict[str, str] = {}

    def register_id(path: Path, line: int, item_id: object) -> str | None:
        if not is_nonempty_str(item_id) or not ID_RE.match(str(item_id).strip()):
            errors.append(
                f"{loc(path, line)}: id 格式必須係 前綴-三位數字，實際係 {item_id!r}"
            )
            return None
        item_id = str(item_id).strip()
        if item_id in known_ids:
            errors.append(
                f"{loc(path, line, item_id)}: 編號重複，已見於 {id_owner[item_id]}"
            )
            return item_id
        known_ids.add(item_id)
        id_owner[item_id] = loc(path, line, item_id)
        return item_id

    parsed_memory: list[tuple[Path, int, dict, str, str]] = []
    for path, line, data, section in memory_items:
        item_id = register_id(path, line, data.get("id"))
        if item_id:
            parsed_memory.append((path, line, data, section, item_id))
    parsed_decisions: list[tuple[Path, int, dict, str, str]] = []
    for path, line, data, section in decision_items:
        item_id = register_id(path, line, data.get("id"))
        if item_id:
            parsed_decisions.append((path, line, data, section, item_id))

    for path, line, data, section, item_id in parsed_memory:
        missing = [k for k in MEMORY_REQUIRED if k not in data]
        if missing:
            errors.append(
                f"{loc(path, line, item_id)}: 缺少必填欄：{', '.join(missing)}"
            )
        category = data.get("category")
        if category not in MEMORY_CATEGORIES:
            errors.append(
                f"{loc(path, line, item_id)}: 不接受嘅 category：{category!r}"
            )
        else:
            expected_prefix = MEMORY_CATEGORIES[category]
            if not item_id.startswith(expected_prefix + "-"):
                errors.append(
                    f"{loc(path, line, item_id)}: 編號前綴應為 {expected_prefix}，以符合 {category}"
                )
            if section != category:
                errors.append(
                    f"{loc(path, line, item_id)}: 出現喺「{section}」節，但 category 係「{category}」"
                )
        for field in ("who", "what", "area"):
            if not is_nonempty_str(data.get(field)):
                errors.append(f"{loc(path, line, item_id)}: {field} 必填且不能空白")
        if is_nonempty_str(data.get("area")) and data["area"].strip() not in ALLOWED_AREAS:
            errors.append(
                f"{loc(path, line, item_id)}: 不接受嘅 area：{data['area']!r}"
            )
        if not is_nonempty_str(data.get("revision")) or not REV_RE.match(
            str(data.get("revision")).strip()
        ):
            errors.append(
                f"{loc(path, line, item_id)}: revision 必須係 v 加數字，例如 v1"
            )
        until_when = data.get("until_when")
        if category == "Demo 暫用":
            if not is_nonempty_str(until_when):
                errors.append(
                    f"{loc(path, line, item_id)}: Demo 暫用必須填 until_when（用到幾時）"
                )
        elif until_when not in (None, "", "null"):
            if not is_nonempty_str(until_when):
                errors.append(
                    f"{loc(path, line, item_id)}: until_when 若有值必須係字串，或用 null"
                )
        check_links(path, line, item_id, data.get("links"), root, known_ids, errors)
        if data.get("revert_remaining") not in (None, True, False):
            errors.append(
                f"{loc(path, line, item_id)}: revert_remaining 只可以係 true／false 或省略"
            )

    decisions_by_id: dict[str, dict] = {}
    for path, line, data, section, item_id in parsed_decisions:
        decisions_by_id[item_id] = data
        missing = [k for k in DECISION_REQUIRED if k not in data]
        if missing:
            errors.append(
                f"{loc(path, line, item_id)}: 缺少必填欄：{', '.join(missing)}"
            )
        if not item_id.startswith("DEC-"):
            errors.append(f"{loc(path, line, item_id)}: 決策編號前綴必須係 DEC")
        status = data.get("status")
        if status not in DECISION_STATUSES:
            errors.append(f"{loc(path, line, item_id)}: 不接受嘅 status：{status!r}")
        elif section != status:
            errors.append(
                f"{loc(path, line, item_id)}: 出現喺「{section}」節，但 status 係「{status}」"
            )
        for field in ("title", "summary"):
            if not is_nonempty_str(data.get(field)):
                errors.append(f"{loc(path, line, item_id)}: {field} 必填且不能空白")
        date = data.get("date")
        if not is_nonempty_str(date) or not DATE_RE.match(str(date).strip()):
            errors.append(f"{loc(path, line, item_id)}: date 必須係 YYYY-MM-DD")
        if not is_nonempty_str(data.get("revision")) or not REV_RE.match(
            str(data.get("revision")).strip()
        ):
            errors.append(
                f"{loc(path, line, item_id)}: revision 必須係 v 加數字，例如 v1"
            )
        if as_id_list(data.get("supersedes")) is None:
            errors.append(f"{loc(path, line, item_id)}: supersedes 必須係編號清單")
        superseded_by = data.get("superseded_by")
        if superseded_by is not None and not is_nonempty_str(superseded_by):
            errors.append(
                f"{loc(path, line, item_id)}: superseded_by 必須係編號或 null"
            )
        if status != "已取代" and superseded_by not in (None,):
            errors.append(
                f"{loc(path, line, item_id)}: 只有已取代紀錄先可以填 superseded_by"
            )
        if status == "已取代" and not is_nonempty_str(superseded_by):
            errors.append(
                f"{loc(path, line, item_id)}: 已取代紀錄必須填 superseded_by"
            )
        check_links(path, line, item_id, data.get("links"), root, known_ids, errors)

    for path, line, data, section, item_id in parsed_decisions:
        supersedes = as_id_list(data.get("supersedes")) or []
        for old_id in supersedes:
            if old_id not in known_ids:
                errors.append(
                    f"{loc(path, line, item_id)}: supersedes 指向唔存在嘅 {old_id}"
                )
                continue
            if not old_id.startswith("DEC-"):
                errors.append(
                    f"{loc(path, line, item_id)}: supersedes 只能指向 DEC 編號"
                )
                continue
            old = decisions_by_id.get(old_id)
            if not old:
                continue
            if old.get("superseded_by") != item_id:
                errors.append(
                    f"{loc(path, line, item_id)}: {old_id} 嘅 superseded_by 應為 {item_id}"
                )
            if old.get("status") != "已取代":
                errors.append(
                    f"{loc(path, line, item_id)}: 被取代嘅 {old_id} 狀態應為已取代"
                )
        superseded_by = data.get("superseded_by")
        if is_nonempty_str(superseded_by):
            new_id = str(superseded_by).strip()
            if new_id not in known_ids:
                errors.append(
                    f"{loc(path, line, item_id)}: superseded_by 指向唔存在嘅 {new_id}"
                )
            else:
                new = decisions_by_id.get(new_id, {})
                new_supersedes = as_id_list(new.get("supersedes")) or []
                if item_id not in new_supersedes:
                    errors.append(
                        f"{loc(path, line, item_id)}: {new_id} 嘅 supersedes 應包含 {item_id}"
                    )

    decision_ids = {item_id for _, _, _, _, item_id in parsed_decisions}
    rejected_ids = {
        item_id
        for _, _, data, _, item_id in parsed_decisions
        if data.get("status") == "已駁回"
    }
    for path, line, data, section, item_id in parsed_memory:
        rel_err = related_decision_error(data.get("related_decision"), decision_ids)
        if rel_err:
            errors.append(f"{loc(path, line, item_id)}: {rel_err}")
        links = data.get("links") if isinstance(data.get("links"), list) else []
        mentioned = {
            str(x).strip()
            for x in links
            if isinstance(x, str) and str(x).strip() in rejected_ids
        }
        rel_id = normalize_related_decision(data.get("related_decision"))
        if rel_id is not None and rel_id in rejected_ids:
            mentioned.add(rel_id)
        if mentioned and not data.get("revert_remaining") is True:
            errors.append(
                f"{loc(path, line, item_id)}: 已駁回項目唔應留喺現況板，"
                "除非 revert_remaining 為 true，而且仲有代碼要改返"
            )

    reply_ref_count = 0
    reply_path = root / REPLY_REFS_FILE
    if reply_path.is_file():
        reply_errors, reply_ref_count = check_reply_refs(
            reply_path.read_text(encoding="utf-8"),
            required_files=required_rel_files,
            root=root,
        )
        errors.extend(reply_errors)

    if errors:
        print(f"格式檢查失敗，共 {len(errors)} 項：", file=sys.stderr)
        for item in errors:
            print(f"- {item}", file=sys.stderr)
        return 1

    print(
        "格式檢查通過："
        f" pack={pack_path.name}"
        f" memory_items={len(parsed_memory)}"
        f" decisions={len(parsed_decisions)}"
        f" unique_ids={len(known_ids)}"
        f" reply_refs={reply_ref_count}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
