"""Fixed-format change suggestions (MASTER_DESIGN.md §4, DISCORD_USAGE.md)."""

from __future__ import annotations

import re

from parking_review.fingerprint import fingerprint, parse_short_version
from parking_review.models import Suggestion

FIELD_HELP = (
    "建議請用固定格式，至少包括：\n"
    "1. 失敗咗乜／想改乜\n"
    "2. 影響邊度\n"
    "3. 屬邊種用法\n"
    "4. 連到相關帖或 PR\n"
    "5. 建議版本（短版本號，例如 v3）"
)

_LABELS = {
    "want": re.compile(
        r"(?:失敗咗乜／想改乜|失敗咗乜|想改乜|想改|改動內容|建議內容)\s*[：:]\s*(.+)",
        re.I,
    ),
    "impact": re.compile(r"(?:影響邊度|影響面|影響)\s*[：:]\s*(.+)", re.I),
    "usage": re.compile(r"(?:屬邊種用法|用法)\s*[：:]\s*(.+)", re.I),
    "links": re.compile(r"(?:連到相關帖或\s*PR|相關帖或\s*PR|連到|連結)\s*[：:]\s*(.+)", re.I),
    "version": re.compile(r"(?:建議版本|短版本號|版本)\s*[：:]\s*(.+)", re.I),
}


def _first_line_after(pattern: re.Pattern[str], text: str) -> str:
    match = pattern.search(text)
    if not match:
        return ""
    value = match.group(1).strip()
    # Stop at the next labelled field on the same or following text.
    value = re.split(
        r"\n\s*(?:失敗咗乜|想改乜|想改|影響|用法|連到|連結|版本|建議版本)\s*[：:]",
        value,
        maxsplit=1,
    )[0]
    return value.strip(" 　-•")


def parse_suggestion(text: str) -> Suggestion:
    raw = (text or "").strip()
    want = _first_line_after(_LABELS["want"], raw)
    impact = _first_line_after(_LABELS["impact"], raw)
    usage = _first_line_after(_LABELS["usage"], raw)
    links_raw = _first_line_after(_LABELS["links"], raw)
    version_raw = _first_line_after(_LABELS["version"], raw)

    links: list[str] = []
    if links_raw:
        links = [p.strip(" ，,。;；") for p in re.split(r"[\s,，;；]+", links_raw) if p.strip()]
    for url in re.findall(r"https://[^\s)>]+", raw):
        if url not in links:
            links.append(url)

    short = parse_short_version(version_raw) or parse_short_version(raw)

    missing: list[str] = []
    if not want:
        missing.append("失敗咗乜／想改乜")
    if not impact:
        missing.append("影響邊度")
    if not usage:
        missing.append("屬邊種用法")
    if not links:
        missing.append("連到相關帖或 PR")
    if not short:
        missing.append("建議版本（短版本號，例如 v3）")

    body_parts = [
        f"想改：{want}" if want else "",
        f"影響：{impact}" if impact else "",
        f"用法：{usage}" if usage else "",
        f"連到：{', '.join(links)}" if links else "",
        f"版本：{short}" if short else "",
    ]
    body = "\n".join(p for p in body_parts if p) or raw
    return Suggestion(
        want=want,
        impact=impact,
        usage=usage,
        links=links,
        short_version=short,
        body=body,
        missing=missing,
        fingerprint=fingerprint(body),
    )
