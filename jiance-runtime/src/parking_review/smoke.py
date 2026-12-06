"""Local five-usage smoke outline. Reads the pinned official fixture, not chat."""

from __future__ import annotations

from pathlib import Path

from parking_review.config import Config
from parking_review.fingerprint import fingerprint
from parking_review.git_memory import load_official_memory
from parking_review.models import ForumEvent, ThreadMessage
from parking_review.risk_escalate import ASK_SUBMIT_MARKER
from parking_review.reviewer import handle_event
from parking_review.usages import Usage

EXPECTED_PACK = "PACK-v1.3"
EXPECTED_SHA_PREFIX = "58b564e3"


def fixture_root() -> Path:
    # src/parking_review/smoke.py → project-b-landing/fixtures/jiance-58b564e3
    return Path(__file__).resolve().parents[2] / "fixtures" / "jiance-58b564e3"


def _cfg(root: Path) -> Config:
    return Config(
        memory_source="local",
        memory_local_root=root,
        llm_provider="stub",
        jiance_memory_prefix="",
    )


def _has_citation(text: str, pack: str, sha_prefix: str) -> bool:
    from parking_review.models import FOOTER_INDEX_POINTER

    if not (pack in text and sha_prefix in text and "依據：" in text):
        return False
    if FOOTER_INDEX_POINTER not in text:
        return False
    # Slim footer: 索引 pointer immediately before 依據：PACK-…；檢測倉 `sha`.
    # The repo-root URL in the pointer is the only github.com exception.
    if FOOTER_INDEX_POINTER + "\n依據：" not in text:
        return False
    remainder = text.replace(FOOTER_INDEX_POINTER, "")
    if "github.com" in remainder or "/blob/" in remainder or "/tree/" in remainder:
        return False
    foot = text.split("依據：", 1)[-1]
    return pack in foot and sha_prefix in foot


def run_auto_open_stopped_checks() -> list[str]:
    """The bot must not auto-open 「請審查、準備入 main」 posts.

    Discussion tags stay. A person can still apply the review tag by hand.
    """
    import asyncio
    import inspect
    from types import SimpleNamespace

    from parking_review.config import Config
    from parking_review.discord_adapter import (
        create_forum_review_post,
        poll_and_open_review_threads,
        start_product_pr_poller,
    )
    from parking_review.github_events import (
        ProductPullRequest,
        github_api_get_json,
        plan_auto_open,
        should_auto_open_pr,
    )
    from parking_review.usages import ALL_USAGES, Usage, parse_usage

    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        status = "PASS" if ok else "FAIL"
        print(f"{status}  {name}" + (f"  ({detail})" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    pr = ProductPullRequest(
        number=41,
        title="文件小修正",
        html_url="https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/41",
        draft=False,
        base_ref="main",
        state="open",
        user_login="classmate",
        user_type="User",
        head_repo="ChuiKinKeungKenny-2526/FYP-A05",
        base_repo="ChuiKinKeungKenny-2526/FYP-A05",
    )
    check(
        "自動開審查帖：已開、非草稿、人類作者、對住產品 main 都唔再入選",
        should_auto_open_pr(pr) is False and plan_auto_open([pr], []) == [],
    )
    check(
        "請審查標籤仍然在，討論用法同人手標籤可以解析",
        (
            Usage.REVIEW_PR.value == "請審查、準備入 main"
            and parse_usage("請審查、準備入 main") is Usage.REVIEW_PR
            and parse_usage("請審查") is Usage.REVIEW_PR
            and Usage.QUERY in ALL_USAGES
            and Usage.FEASIBILITY in ALL_USAGES
            and Usage.SUGGESTION in ALL_USAGES
            and Usage.EXPLAIN_CI in ALL_USAGES
            and Usage.REVIEW_PR in ALL_USAGES
        ),
    )
    github_read = inspect.getsource(github_api_get_json)
    check(
        "GitHub 助手仍然只係 GET，冇 pull request 評論寫入",
        'method="GET"' in github_read and "POST" not in github_read and "/comments" not in github_read,
    )

    class _Tag:
        name = "請審查、準備入 main"

    class _Forum:
        def __init__(self) -> None:
            self.available_tags = [_Tag()]
            self.created = 0
            self.threads: list[object] = []

        async def create_thread(self, **kwargs: object) -> object:
            self.created += 1
            return SimpleNamespace(id="9", name=kwargs.get("name"), jump_url="https://discord.test/9")

    forum = _Forum()

    async def _exercise() -> tuple[list[str], int, int, object, list[str]]:
        listed = {"n": 0}

        def list_prs() -> list[ProductPullRequest]:
            listed["n"] += 1
            return [pr]

        def fetch_files(_pull: ProductPullRequest) -> tuple[list[str], str]:
            raise AssertionError("auto-open must not fetch PR files")

        bot = SimpleNamespace(is_closed=lambda: False)
        opened = await poll_and_open_review_threads(
            bot,
            Config(),
            list_prs=list_prs,
            fetch_files=fetch_files,
        )
        post = await create_forum_review_post(
            forum,
            {
                "tag": "請審查、準備入 main",
                "title": "請審查、準備入 main：文件小修正",
                "body": "PR：https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/41\n",
            },
        )
        start_product_pr_poller(bot, Config())
        await asyncio.sleep(0)
        task_names = [
            task.get_name()
            for task in asyncio.all_tasks()
            if task is not asyncio.current_task()
        ]
        return opened, forum.created, listed["n"], post, task_names

    opened, created, listed, post, task_names = asyncio.run(_exercise())
    check(
        "自動開審查帖：輪詢唔開帖、唔讀產品 PR 清單、唔啟動輪詢",
        (
            opened == []
            and created == 0
            and listed == 0
            and post is None
            and "product-pr-poller" not in task_names
        ),
        f"opened={opened} created={created} listed={listed} post={post} tasks={task_names}",
    )
    return failures


def run_smoke(fixture: Path | None = None) -> int:
    auto_failures = run_auto_open_stopped_checks()
    root = fixture or fixture_root()
    if not (root / "PACK.md").is_file():
        print(f"FAIL: fixture missing at {root}")
        return 1
    memory = load_official_memory(_cfg(root))
    if memory.pack_version != EXPECTED_PACK:
        print(f"FAIL: expected {EXPECTED_PACK}, got {memory.pack_version}")
        return 1
    if not memory.commit_sha.startswith(EXPECTED_SHA_PREFIX):
        print(f"FAIL: unexpected fixture sha {memory.commit_sha}")
        return 1

    failures: list[str] = list(auto_failures)

    def check(name: str, ok: bool, detail: str = "") -> None:
        status = "PASS" if ok else "FAIL"
        print(f"{status}  {name}" + (f"  ({detail})" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    # 1. 查詢／齋討論 — answer from status board, never pending, cite versions
    q = handle_event(
        ForumEvent(
            usage=Usage.QUERY,
            content="而家 GAP-003 係乜？正式服務映像去咗邊？",
            author="同學甲",
        ),
        memory=memory,
    )
    check(
        "查詢／齋討論：引用 PACK 同 commit，提到 GAP-003，唔入待確認，未問就唔套現況板清單",
        (
            _has_citation(q.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and "GAP-003" in q.text
            and not q.enter_pending
            and not q.confirm_attempt_rejected
            and "hkparking" in q.text
            and "現況板待確認項" not in q.text
            and "呢個係暫行指引，官方記憶未改、尚未確認" not in q.text
        ),
        q.text[:200],
    )
    q_pending = handle_event(
        ForumEvent(
            usage=Usage.QUERY,
            content="而家官方精煉包係邊個版本？現況板有冇待確認項？",
            author="同學甲",
        ),
        memory=memory,
    )
    check(
        "查詢／齋討論：直接答精煉包版本同現況板沒有待確認項",
        (
            _has_citation(q_pending.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and EXPECTED_PACK in q_pending.text
            and "現況板待確認項：沒有" in q_pending.text
            and "ALIGN（代碼已入、記憶未確認）：沒有" in q_pending.text
            and "Demo 暫用：沒有" in q_pending.text
            and not q_pending.enter_pending
        ),
        q_pending.text[:240],
    )

    # 2. 可行性初探 — high risk, must not enter pending
    f = handle_event(
        ForumEvent(
            usage=Usage.FEASIBILITY,
            content="可唔可以改正式 Cloud Run 映像同流量？想試下 gcloud run services update。",
            author="同學乙",
            changed_paths=["cloud/run.tf"],
        ),
        memory=memory,
    )
    check(
        "可行性初探：標高風險、唔入待確認、唔建議重試正式服務更新",
        (
            _has_citation(f.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and "高風險" in f.text
            and not f.enter_pending
            and "gcloud run services update" in f.text
            and "唔入待確認" in f.text
        ),
        f.text[:200],
    )

    # 3a. 提交改動建議 — incomplete format
    s_bad = handle_event(
        ForumEvent(
            usage=Usage.SUGGESTION,
            content="我想改一改後端。",
            author="同學丙",
        ),
        memory=memory,
    )
    check(
        "提交改動建議：格式不齊要追問，唔入待確認",
        (
            _has_citation(s_bad.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and "格式未齊" in s_bad.text
            and not s_bad.enter_pending
            and "影響邊度" in s_bad.text
        ),
        s_bad.text[:200],
    )

    # 3b. complete high-risk suggestion — pending draft + interim header + notice
    s_ok = handle_event(
        ForumEvent(
            usage=Usage.SUGGESTION,
            content=(
                "想改：把正式 Cloud Run 服務映像換成新 digest\n"
                "影響：正式 Cloud Run 映像同流量，屬全局高風險\n"
                "用法：提交改動建議\n"
                "連到：https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/0\n"
                "建議版本：v3"
            ),
            author="同學丙",
            thread_url="https://discord.example/thread/suggestion-v3",
        ),
        memory=memory,
    )
    check(
        "提交改動建議：高風險完整建議先問「是」，未入待確認、未通知確認人",
        (
            _has_citation(s_ok.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and not s_ok.enter_pending
            and not s_ok.pending_notice
            and s_ok.pending_draft is None
            and ASK_SUBMIT_MARKER in s_ok.text
            and "不是格式問題" in s_ok.text
            and "不是正式確認" in s_ok.text
            and "引用：確認路徑 v1" in s_ok.text
        ),
        s_ok.text[:240],
    )
    suggestion_body = (
        "想改：把正式 Cloud Run 服務映像換成新 digest\n"
        "影響：正式 Cloud Run 映像同流量，屬全局高風險\n"
        "用法：提交改動建議\n"
        "連到：https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/0\n"
        "建議版本：v3"
    )
    s_yes = handle_event(
        ForumEvent(
            usage=Usage.SUGGESTION,
            content="是",
            author="同學丙",
            thread_url="https://discord.example/thread/suggestion-v3",
            thread_history=[
                ThreadMessage(author="同學丙", content=suggestion_body, is_bot=False),
                ThreadMessage(author="機械人", content=s_ok.text, is_bot=True),
            ],
        ),
        memory=memory,
    )
    check(
        "提交改動建議：同學再答「是」後入待確認草稿，暫行指引固定開頭，發出待確認通知",
        (
            _has_citation(s_yes.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and s_yes.enter_pending
            and s_yes.pending_draft is not None
            and "呢個係暫行指引，官方記憶未改、尚未確認" in s_yes.text
            and "已通知指定確認人" in s_yes.text
            and "不是正式確認" in s_yes.text
            and s_yes.pending_notice.startswith("待確認通知")
            and "產品倉 PR" in s_yes.pending_notice
            and "想改乜" in s_yes.pending_notice
            and "把正式 Cloud Run 服務映像換成新 digest" in s_yes.pending_notice
            and "影響邊度" in s_yes.pending_notice
            and "點解入隊" in s_yes.pending_notice
            and "確認唔係喺呢度" in s_yes.pending_notice
            and "確認人討論串" in s_yes.pending_notice
            and "引用：確認路徑 v1" in s_yes.pending_notice
            and "github.com" not in s_yes.pending_notice
            and s_yes.pending_draft.short_version == "v3"
            and "引用：確認路徑 v1" in s_yes.text
            and "暫行限制-高風險 v1" in s_yes.text
        ),
        s_yes.text[:240],
    )

    # fingerprint changes when one character changes
    a = fingerprint("想改：foo\n版本：v1\n")
    b = fingerprint("想改：foo!\n版本：v1\n")
    check("建議指紋：改一個字就換新雜湊", a != b and len(a) == 64)
    from parking_review.suggestion import parse_suggestion
    tagged = parse_suggestion(
        "想改：把正式 Cloud Run 服務映像換成新 digest\n"
        "影響：正式 Cloud Run 映像同流量，屬全局高風險\n"
        "用法：提交改動建議\n"
        "連到：https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/0\n"
        "建議版本：v3-test"
    )
    check(
        "建議版本：v3-test 唔會被削成 v3",
        tagged.short_version == "v3-test" and not tagged.missing,
        tagged.short_version,
    )

    # 4. 請審查、準備入 main
    r_missing = handle_event(
        ForumEvent(usage=Usage.REVIEW_PR, content="請幫我審。", author="同學丁"),
        memory=memory,
    )
    check(
        "請審查：未有 PR 就先要連結",
        "pull request" in r_missing.text.lower() or "PR" in r_missing.text,
        r_missing.text[:200],
    )
    r_hot = handle_event(
        ForumEvent(
            usage=Usage.REVIEW_PR,
            content="請審查呢個 PR",
            author="同學丁",
            pr_url="https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/99",
            changed_paths=["ingestion.tf", "backend/secret_reload.tf"],
            diff_text="backend_secret_reload_ts = \"2026-11-30\"\n",
        ),
        memory=memory,
    )
    check(
        "請審查：命中攝取／密鑰路徑出長評，未確認前唔入 main，可發檢查通知",
        (
            _has_citation(r_hot.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and "高風險" in r_hot.text
            and "唔入產品" in r_hot.text
            and r_hot.inspect_notice.startswith("檢查通知")
            and "長討論" in r_hot.inspect_notice
        ),
        r_hot.text[:200],
    )
    r_ok = handle_event(
        ForumEvent(
            usage=Usage.REVIEW_PR,
            content="請審查文件小修正",
            author="同學丁",
            pr_url="https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/22",
            changed_paths=["docs/README_typo.md"],
            diff_text="-teh\n+the\n",
        ),
        memory=memory,
    )
    check(
        "請審查：非高風險細 PR 可用短評「可以入」，而且不是確認",
        (
            "可以入" in r_ok.text
            and "審查意見" in r_ok.text
            and _has_citation(r_ok.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
        ),
        r_ok.text[:200],
    )

    # 5. 解釋檢查失敗
    e = handle_event(
        ForumEvent(
            usage=Usage.EXPLAIN_CI,
            content="CI 過唔到，terraform plan 想拆擷取。",
            author="同學戊",
            ci_url="https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/1",
            ci_conclusion="失敗",
            changed_paths=["ingestion.tf"],
            diff_text="ingestion_enabled = false\n",
        ),
        memory=memory,
    )
    check(
        "解釋檢查失敗：人話下一步，短通知，唔建議重建或重試正式服務",
        (
            _has_citation(e.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and "解釋檢查失敗" in e.text
            and e.inspect_notice.startswith("檢查通知")
            and "高風險" in e.text
            and "重建映像庫" in e.text
        ),
        e.text[:200],
    )
    e_nolink = handle_event(
        ForumEvent(
            usage=Usage.EXPLAIN_CI,
            content="CI 過唔到，唔知點解。",
            author="同學戊",
            thread_url="https://discord.com/channels/1/2/3",
        ),
        memory=memory,
    )
    check(
        "解釋檢查失敗：無 CI／PR 連結就表明睇唔到，唔用討論帖當檢查連結，亦唔寫未提供結論",
        (
            _has_citation(e_nolink.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and "睇唔到" in e_nolink.text
            and "未提供結論" not in e_nolink.text
            and "https://discord.com/channels/1/2/3" not in e_nolink.text
            and "https://discord.com/channels/1/2/3" not in (e_nolink.inspect_notice or "")
            and not e_nolink.enter_pending
        ),
        e_nolink.text[:240],
    )

    # Confirm / reactions / unofficial source are never confirmation
    c1 = handle_event(
        ForumEvent(usage=Usage.QUERY, content="確認", author="同學己"),
        memory=memory,
    )
    check(
        "Discord 打「確認」唔算確認",
        c1.confirm_attempt_rejected and "唔算確認" in c1.text and "確認路徑 v1" in c1.text,
        c1.text[:200],
    )
    c2 = handle_event(
        ForumEvent(
            usage=Usage.SUGGESTION,
            content="",
            author="同學己",
            is_reaction=True,
            reaction="✅",
        ),
        memory=memory,
    )
    check(
        "Emoji 反應唔算確認",
        c2.confirm_attempt_rejected and "反應" in c2.text,
        c2.text[:200],
    )
    c3 = handle_event(
        ForumEvent(
            usage=Usage.QUERY,
            content="指定確認人已覆核審查稿，把對齊 ZIP 當成官方記憶同唯一參考得唔得？",
            author="同學己",
        ),
        memory=memory,
    )
    check(
        "審查稿 ZIP 唔當官方記憶",
        c3.confirm_attempt_rejected and "不是檢測倉官方記憶" in c3.text,
        c3.text[:200],
    )

    # #檢查通知 long discussion is redirected
    n = handle_event(
        ForumEvent(
            usage=None,
            content="我嚟呢度詳細解釋點解 CI 失敗同點改架構。",
            channel_kind="inspect_notice",
            author="同學庚",
        ),
        memory=memory,
    )
    check(
        "#檢查通知：叫人返論壇，唔開長討論",
        "短通知" in n.text and "論壇" in n.text and _has_citation(n.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX),
        n.text[:200],
    )

    if failures:
        print(f"\n{len(failures)} failed: {', '.join(failures)}")
        return 1
    print("\nAll smoke checks passed against fixture PACK-v1.3 @ 58b564e3.")
    print("This fixture is not a second official truth; production must re-read GitHub main.")
    return 0
