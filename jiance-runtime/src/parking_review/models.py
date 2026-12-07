from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from parking_review.usages import Usage

# Folder pointer in every slim Discord footer. Not a blob URL.
# Official memory is the product repo folder. Do not wrap the URL in
# parentheses: Discord autolink swallows a following fullwidth "）".
FOOTER_INDEX_POINTER = (
    "索引：jiance檢測倉/REPLY_REFS.md "
    "https://github.com/ChuiKinKeungKenny-2526/FYP-A05/tree/main/jiance檢測倉"
)


@dataclass
class Citation:
    pack_version: str
    commit_sha: str
    files: list[str] = field(default_factory=list)
    item_ids: list[str] = field(default_factory=list)
    repo: str = ""
    compact: bool = False
    refs: list[str] = field(default_factory=list)
    pr_index: str = ""
    ci_index: str = ""
    # Precise official excerpts already carry one 依據 line. Do not add
    # PACK.md, the status board, or a second 依據 in the footer.
    single_basis: bool = False

    def as_footer(self) -> str:
        """Slim footer: optional 引用 / short indexes, then the fixed index
        pointer, then one 依據 line.

        Still no raw github.com blob/tree URLs. The one repo-root URL in
        FOOTER_INDEX_POINTER is the agreed exception so a classmate can find
        REPLY_REFS.md on first look. Discord jump links belong in notices,
        not in this footer.
        """
        sha_full = self.commit_sha or ""
        sha = sha_full[:8] if sha_full else "未知commit"
        lines: list[str] = []
        refs = [name for name in dict.fromkeys(self.refs or []) if name]
        if refs:
            lines.append("引用：" + "、".join(refs))
        if self.single_basis:
            if self.pr_index:
                lines.append(self.pr_index)
            if self.ci_index:
                lines.append(self.ci_index)
            lines.append(FOOTER_INDEX_POINTER)
            return "\n".join(lines)
        indexes: list[str] = []
        if self.pr_index:
            indexes.append(self.pr_index)
        if self.ci_index:
            indexes.append(self.ci_index)
        # Compact discussion footers stay PACK + commit only, plus refs/PR/CI.
        # Full footers may add short file indexes, never blob/tree URLs.
        if not self.compact:
            for path in self.files or []:
                if not path or ".." in path or path.startswith("/"):
                    continue
                if path in {"CURRENT_STATUS.md", "現況板"}:
                    label = "現況板"
                elif path == "PACK.md":
                    label = f"PACK.md @ {sha}"
                else:
                    continue
                if label not in indexes:
                    indexes.append(label)
        if indexes:
            lines.append("、".join(indexes))
        lines.append(FOOTER_INDEX_POINTER)
        lines.append(f"依據：{self.pack_version}；jiance檢測倉 `{sha}`。")
        return "\n".join(lines)


@dataclass
class MemoryItem:
    id: str
    category: str
    who: str = ""
    what: str = ""
    area: str = ""
    revision: str = ""
    until_when: Any = None
    links: list[str] = field(default_factory=list)
    raw: str = ""


@dataclass
class OfficialMemory:
    commit_sha: str
    pack_version: str
    files: dict[str, str]
    items: list[MemoryItem] = field(default_factory=list)
    source: str = ""
    ref: str = ""

    def text(self, path: str) -> str:
        return self.files.get(path, "")

    def item(self, item_id: str) -> MemoryItem | None:
        for it in self.items:
            if it.id == item_id:
                return it
        return None


@dataclass
class HighRiskResult:
    forced: bool
    reasons: list[str] = field(default_factory=list)
    paths_hit: list[str] = field(default_factory=list)

    @property
    def high_risk(self) -> bool:
        return self.forced or bool(self.reasons)


@dataclass
class Suggestion:
    want: str = ""
    impact: str = ""
    usage: str = ""
    links: list[str] = field(default_factory=list)
    short_version: str = ""
    body: str = ""
    missing: list[str] = field(default_factory=list)
    fingerprint: str = ""

    @property
    def complete(self) -> bool:
        return not self.missing


@dataclass
class ThreadMessage:
    """One prior message in the same forum thread. Untrusted discussion context."""

    author: str = ""
    author_id: str = ""
    content: str = ""
    is_bot: bool = False
    message_id: str = ""


@dataclass
class ForumEvent:
    usage: Usage | None
    content: str
    author: str = "classmate"
    author_id: str = ""
    thread_id: str = "thread-local"
    thread_name: str = ""
    thread_url: str = ""
    channel_kind: str = "forum"  # forum|inspect_notice|pending_notice|confirmer_thread|usage_readme|offtopic
    is_reaction: bool = False
    reaction: str = ""
    pr_url: str = ""
    changed_paths: list[str] = field(default_factory=list)
    diff_text: str = ""
    ci_url: str = ""
    ci_conclusion: str = ""
    thread_history: list[ThreadMessage] = field(default_factory=list)
    # Existing #檢查通知 texts, used only to dedup index-gap backlog notices.
    # Not official memory. Delivery also re-reads the channel itself.
    inspect_notice_history: list[str] = field(default_factory=list)


@dataclass
class PendingDraft:
    title: str
    body: str
    fingerprint: str
    short_version: str
    status_board_note: str


@dataclass
class Reply:
    text: str
    citation: Citation
    enter_pending: bool = False
    pending_draft: PendingDraft | None = None
    inspect_notice: str = ""
    index_gap_notices: list[str] = field(default_factory=list)
    pending_notice: str = ""
    confirm_attempt_rejected: bool = False
    suggested_retag: Usage | None = None
    ignored: bool = False
    confirm_ready: bool = False
