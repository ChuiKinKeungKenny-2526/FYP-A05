from __future__ import annotations

from dataclasses import replace

from parking_review.classmate_ux import supplement_block_index
from parking_review.config import DEFAULT_JIANCE_REPO, split_github_memory_source
from parking_review.models import Citation, FOOTER_INDEX_POINTER, ForumEvent, OfficialMemory, Reply
from parking_review.notifications import plan_index_gap_notice
from parking_review.reply_refs import (
    FALLBACK_MARK,
    IndexGap,
    gap_key,
    index_markdown,
    is_known_short_id,
    official_blob_url,
    resolve_latest_ref,
    rewrite_cite_lines,
    official_url_count,
    resolve_cite,
    sanitize_non_footer_github_urls,
    short_github_index,
)


def make_citation(
    memory: OfficialMemory,
    files: list[str],
    item_ids: list[str] | None = None,
    *,
    compact: bool = False,
    refs: list[str] | None = None,
    pr_url: str = "",
    ci_url: str = "",
    single_basis: bool = False,
) -> Citation:
    ordered = []
    for path in files:
        if path and path not in ordered:
            ordered.append(path)
    # Footers no longer dump every grounding file. Keep PACK.md only when it
    # should appear as a short index (`PACK.md @ sha`), not as a raw URL.
    repo, _prefix = _memory_location(memory)
    return Citation(
        pack_version=memory.pack_version,
        commit_sha=memory.commit_sha,
        files=ordered,
        item_ids=[] if compact else list(dict.fromkeys(item_ids or [])),
        repo=repo,
        compact=compact,
        refs=list(dict.fromkeys(name for name in (refs or []) if name)),
        pr_index=short_github_index(pr_url) if pr_url else "",
        ci_index=short_github_index(ci_url) if ci_url else "",
        single_basis=single_basis,
    )


def attach_citation(text: str, citation: Citation) -> str:
    body = (text or "").rstrip()
    footer = citation.as_footer()
    if footer in body:
        return body + "\n"
    return body + "\n\n" + footer + "\n"


def insert_before_footer(text: str, block: str) -> str:
    blob = (text or "").rstrip()
    repair = (block or "").strip()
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


def _memory_location(memory: OfficialMemory) -> tuple[str, str]:
    source = memory.source or ""
    if source.startswith("github:"):
        repo, prefix = split_github_memory_source(source)
        return repo or DEFAULT_JIANCE_REPO, prefix
    return DEFAULT_JIANCE_REPO, ""


def _memory_repo(memory: OfficialMemory) -> str:
    return _memory_location(memory)[0]


def _is_footer_index_line(line: str) -> bool:
    """True if this line is only short footer indexes, not body prose."""
    from parking_review.reply_refs import is_allowed_ref_token, is_generic_short_form

    parts = [p.strip() for p in (line or "").split("、") if p.strip()]
    if not parts:
        return False
    for part in parts:
        if part in {"現況板"} or is_allowed_ref_token(part) or is_generic_short_form(part):
            continue
        return False
    return True


def _strip_footer(text: str) -> str:
    blob = (text or "").rstrip()
    if FOOTER_INDEX_POINTER in blob:
        head = blob.split(FOOTER_INDEX_POINTER, 1)[0].rstrip()
    elif "\n依據：" in blob:
        head = blob.split("\n依據：", 1)[0].rstrip()
    else:
        return blob
    lines = head.splitlines()
    while lines:
        last = lines[-1].strip()
        if not last:
            lines.pop()
            continue
        if last.startswith("引用：") or _is_footer_index_line(last):
            lines.pop()
            continue
        break
    return "\n".join(lines).rstrip()


def _reattach_footer(text: str, citation: Citation) -> str:
    return attach_citation(_strip_footer(text), citation)


def apply_index_policy(reply: Reply, event: ForumEvent, memory: OfficialMemory) -> Reply:
    """Keep known short ids short; fall back once, and plan a #檢查通知.

    Does not write GitHub, open an official-memory PR, or edit REPLY_REFS.md.
    """
    if reply.ignored and not (reply.text or "").strip():
        return reply

    index_md = index_markdown(memory)
    cite = reply.citation
    gaps: list[IndexGap] = []
    text = reply.text or ""

    if cite is not None:
        kept_refs: list[str] = []
        for ref in cite.refs or []:
            resolved_name = resolve_latest_ref(ref, index_md)
            if is_known_short_id(resolved_name, index_md):
                if resolved_name not in kept_refs:
                    kept_refs.append(resolved_name)
            else:
                resolved = resolve_cite(ref, reply_refs_md=index_md)
                if resolved.gap:
                    gaps.append(resolved.gap)
                else:
                    gaps.append(
                        IndexGap(
                            key=gap_key(_memory_repo(memory), ref),
                            short_name=ref,
                            url="",
                        )
                    )
        files = list(cite.files or [])
        dropped_board = False
        if not cite.compact and not is_known_short_id("現況板", index_md):
            if any(path in {"CURRENT_STATUS.md", "現況板"} for path in files):
                files = [path for path in files if path not in {"CURRENT_STATUS.md", "現況板"}]
                dropped_board = True
                sha = (memory.commit_sha or "main").strip() or "main"
                repo, prefix = _memory_location(memory)
                url = official_blob_url(repo, sha, "CURRENT_STATUS.md", prefix=prefix)
                resolved = resolve_cite("現況板", url=url, reply_refs_md=index_md)
                if resolved.gap:
                    gaps.append(resolved.gap)
                elif resolved.text:
                    # Should not happen when the alias is unknown, but keep safe.
                    pass
        cite_changed = kept_refs != list(cite.refs or []) or dropped_board
        if cite_changed:
            cite = replace(cite, refs=kept_refs, files=files)
            text = _reattach_footer(text, cite)
        text = rewrite_cite_lines(text, index_md)

    # Insert at most one fallback URL + mark for the first gap that has a URL.
    text = sanitize_non_footer_github_urls(text, FOOTER_INDEX_POINTER)
    fallback_inserted = FALLBACK_MARK in text
    for gap in gaps:
        if not gap.url:
            continue
        if fallback_inserted:
            break
        if official_url_count(text, ignore_pointer=FOOTER_INDEX_POINTER) >= 1 and FALLBACK_MARK in text:
            break
        text = insert_before_footer(text, f"{gap.url}\n{FALLBACK_MARK}")
        fallback_inserted = True

    # After insertion, drop any extra official URLs in the body (no dump).
    text = sanitize_non_footer_github_urls(text, FOOTER_INDEX_POINTER)
    # sanitize keeps the marked URL and would drop extras. If two marks slipped
    # in, keep the first block only.
    if text.count(FALLBACK_MARK) > 1:
        head, rest = text.split(FALLBACK_MARK, 1)
        text = head + FALLBACK_MARK + rest.replace(FALLBACK_MARK, "")

    history = list(event.inspect_notice_history or [])
    notices: list[str] = []
    for gap in gaps:
        notice = plan_index_gap_notice(gap, history, reply_jump=event.thread_url or "")
        if notice:
            notices.append(notice)
            history.append(notice)

    pending = rewrite_cite_lines(reply.pending_notice or "", index_md)
    return replace(
        reply,
        text=text,
        citation=cite if cite is not None else reply.citation,
        pending_notice=pending,
        index_gap_notices=notices,
    )
