"""Local five-usage smoke outline. Reads the pinned official fixture, not chat."""

from __future__ import annotations

from pathlib import Path

from parking_review.config import Config
from parking_review.fingerprint import fingerprint
from parking_review.git_memory import load_official_memory
from parking_review.models import ForumEvent, ThreadMessage
from parking_review.risk_escalate import ASK_SUBMIT_MARKER
from parking_review.reviewer import _handle_query, handle_event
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
        "同學用法係兩個標籤；舊標籤只可以解析做轉介，唔列入同學用法",
        (
            tuple(ALL_USAGES) == (Usage.FEASIBILITY, Usage.SUGGESTION)
            and parse_usage("查詢／齋討論") is Usage.QUERY
            and parse_usage("請審查、準備入 main") is Usage.REVIEW_PR
            and parse_usage("解釋檢查失敗") is Usage.EXPLAIN_CI
            and Usage.QUERY not in ALL_USAGES
            and Usage.REVIEW_PR not in ALL_USAGES
            and Usage.EXPLAIN_CI not in ALL_USAGES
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


def run_fact_reply_checks() -> list[str]:
    """Program path must summarise explicit fact questions, not only point at the board."""
    import inspect

    from parking_review.config import Config
    from parking_review.git_memory import git_ref_commit, parse_pack_version
    from parking_review.models import FOOTER_INDEX_POINTER, OfficialMemory
    from parking_review.product_facts import _api_routes, asks_user_functions
    from parking_review.prompts import SYSTEM_RULES
    from parking_review.query_topics import asks_confirm_path, asks_product_howto
    from parking_review.reviewer import _forum_enrich_user_prompt

    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        status = "PASS" if ok else "FAIL"
        print(f"{status}  {name}" + (f"  ({detail})" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    repo = Path(__file__).resolve().parents[3]
    memory_dir = repo / "jiance檢測倉"
    sha = git_ref_commit(repo, "main")
    names = ("PACK.md", "CURRENT_STATUS.md", "DISCORD_USAGE.md", "HARNESS.md", "REPLY_REFS.md")
    files = {name: (memory_dir / name).read_text(encoding="utf-8") for name in names}
    memory = OfficialMemory(
        commit_sha=sha or "local-unknown",
        pack_version=parse_pack_version(files["PACK.md"]),
        files=files,
        ref="main",
        source="local-check",
    )
    cfg = Config(
        memory_source="local",
        memory_local_root=repo,
        jiance_memory_prefix="jiance檢測倉",
        llm_provider="stub",
        product_ref="main",
        jiance_ref="main",
    )
    fallback = "喺而家呢版現況板未對到更貼題嘅答案。請直接睇現況板原文。"

    def ask(content: str):
        # Substance inventory still exercised via _handle_query.
        # Discord leftover QUERY tag is retired (see ask_live_query).
        from parking_review.citations import apply_index_policy
        from parking_review.reviewer import enforce_required_points

        event = ForumEvent(usage=Usage.QUERY, content=content, author="同學")
        reply = _handle_query(event, memory, cfg)
        return apply_index_policy(enforce_required_points(reply, event, memory), event, memory)

    def ask_live_query(content: str):
        return handle_event(
            ForumEvent(usage=Usage.QUERY, content=content, author="同學"),
            config=cfg,
            memory=memory,
        )

    def body(text: str) -> str:
        return (text or "").replace(FOOTER_INDEX_POINTER, "")

    unasked = ask("而家 GAP-003 係乜？正式服務映像去咗邊？")
    check(
        "未問就唔套現況板清單",
        "現況板待確認項" not in unasked.text and not unasked.enter_pending,
        unasked.text[:180],
    )

    def table_cells(text: str) -> list[str]:
        cells: list[str] = []
        for line in (text or "").splitlines():
            if not line.startswith("|"):
                continue
            if set(line.replace("|", "").replace("-", "").replace(":", "").strip()) <= {" "}:
                continue
            parts = [part.strip() for part in line.strip().strip("|").split("|")]
            if parts and parts[0] in {"來源", "狀態", "用家見到"}:
                continue
            cells.extend(part for part in parts if part)
        return cells

    def cells_intact(text: str) -> bool:
        cells = table_cells(text)
        return bool(cells) and all(cell.count("`") % 2 == 0 and "…" not in cell for cell in cells)

    functions = ask("List all Current functions of the app (user)")
    check(
        "英文功能清單：用家短文摘錄，一個依據，唔好退路",
        (
            fallback not in functions.text
            and "行程狀態" in functions.text
            and "行車狀態" not in functions.text
            and "基本定位" not in functions.text
            and ("模式" in functions.text or "正常" in functions.text)
            and "POST /v1/" not in functions.text
            and "元件齊、路徑打通" not in functions.text
            and "docs/USER_FUNCTIONS.md" in functions.text
            and functions.text.count("依據：") == 1
            and "PACK.md @" not in functions.text
            and "現況板" not in functions.text
            and "docs/UNIFIED_BASELINE.md" not in functions.text
            and "main 尖" in functions.text
            and (not sha or sha[:8] in functions.text)
            and "第二份官方基線" in functions.text
            and "亦唔係確認" in functions.text
            and "github.com" not in body(functions.text)
            and "/blob/" not in body(functions.text)
            and "/tree/" not in body(functions.text)
            and not functions.enter_pending
            and asks_user_functions("List all Current functions of the app (user)")
            and not asks_product_howto("List all Current functions of the app (user)")
        ),
        functions.text[:240],
    )

    readme = (repo / "README.md").read_text(encoding="utf-8")
    routes = _api_routes(readme)
    api = ask("成個計劃要幾多個 API？")
    check(
        "計劃 API：寫低端點數量，唔好退路",
        (
            fallback not in api.text
            and bool(routes)
            and f"{len(routes)} 個端點" in api.text
            and all(route in api.text for route in routes)
            and "唔等於而家全部用得成" in api.text
            and "POST /v1/feedback/crowd-report" in api.text
            and "App 而家亦未送" in api.text
            and "X-Load-Balancer-Client-IP" in api.text
            and "呢啲係文件紀錄，唔係今次核實嘅即時現況" in api.text
            and "README.md" in api.text
            and "docs/OFFICIAL_STATUS.md" in api.text
            and "docs/UNIFIED_BASELINE.md" not in api.text
            and api.text.count("依據：") == 1
            and "github.com" not in body(api.text)
        ),
        api.text[:240],
    )

    built = ask("而家有邊啲功能已經上線、邊啲尚未建成？")
    built_rows = [
        line
        for line in built.text.splitlines()
        if line.startswith("| 已上線 |") or line.startswith("| 尚未建成 |")
    ]
    check(
        "已上線／尚未建成：分得清、句子完整，唔好退路",
        (
            fallback not in built.text
            and "| 已上線 |" in built.text
            and "| 尚未建成 |" in built.text
            and cells_intact(built.text)
            and "現況板待確認項" not in built.text
            and "呢啲係文件紀錄，唔係今次核實嘅即時現況" in built.text
            and "github.com" not in body(built.text)
            and "/blob/" not in body(built.text)
            and "下列除" not in built.text
            and sum("IDEA-003" in line for line in built_rows) == 1
            and sum(line.startswith("| 已上線 |") and "IDEA-001" in line for line in built_rows) == 1
            and "已經在用" in next(line for line in built_rows if "IDEA-001" in line)
            and sum(line.startswith("| 已上線 |") and "IDEA-005" in line for line in built_rows) == 1
            and any(line.startswith("| 尚未建成 |") and "Cloud Armor" in line for line in built_rows)
        ),
        built.text[:240],
    )

    tags = ask("Discord 而家有邊幾個用法標籤？")
    check(
        "用法標籤：按 DISCORD_USAGE 摘要，唔好退路",
        (
            fallback not in tags.text
            and all(label in tags.text for label in (
                "可行性初探",
                "提交改動建議",
            ))
            and "請審查、準備入 main" not in tags.text
            and "解釋檢查失敗" not in tags.text
            and "收集／確認唔屬同學用法" in tags.text
            and "DISCORD_USAGE.md" in tags.text
            and "|" in tags.text
            and "未經今次核實" not in tags.text
            and "未必準確" not in tags.text
        ),
        tags.text[:240],
    )

    live_q = ask_live_query("電車資料點攞？")
    check(
        "退役查詢／齋討論：完整退役殼，唔傾庫存摘錄",
        (
            "已經退役" in live_q.text
            and "PACK.md" in live_q.text
            and "可行性初探" in live_q.text
            and "提交改動建議" in live_q.text
            and "下面係按官方文件摘出嘅摘要" not in live_q.text
            and "現況板待確認項" not in live_q.text
        ),
        live_q.text[:240],
    )

    confirm_q = "指定確認人要點樣先算正式確認官方記憶？"
    confirm = ask(confirm_q)
    check(
        "確認路徑：命中點樣先算正式確認，唔好退路",
        (
            asks_confirm_path(confirm_q)
            and fallback not in confirm.text
            and "自己改檔" in confirm.text
            and "只可以通知確認人" in confirm.text
            and "check_memory_schema" in confirm.text
            and "合 PR #N" in confirm.text
            and "永唔用「合」" in confirm.text
            and "自己喺 GitHub 合併" in confirm.text
            and "唔可以自己開只改" in confirm.text
            and "未能準確回答" not in confirm.text
            and "同學唔可以開官方記憶" not in confirm.text
            and "對評估助手" not in confirm.text
            and "未經今次核實" not in confirm.text
            and "未必準確" not in confirm.text
            and not confirm.confirm_attempt_rejected
            and not confirm.enter_pending
        ),
        confirm.text[:240],
    )

    risk = ask("高風險未確認前唔入產品 main 嘅有邊幾類？")
    check(
        "高風險類別仍然列出，唔好退路",
        (
            fallback not in risk.text
            and "密鑰" in risk.text
            and "Artifact Registry" in risk.text
            and "改動細唔等於低風險" in risk.text
            and "未經今次核實" not in risk.text
            and "未必準確" not in risk.text
        ),
        risk.text[:200],
    )

    howto = ask("產品點樣實作？")
    check(
        "點樣實作仍然指向產品倉官方文件",
        "請直接睇產品倉官方文件" in howto.text and "TripRuntime" not in howto.text and fallback not in howto.text,
        howto.text[:200],
    )

    prompt = _forum_enrich_user_prompt(
        functions,
        ForumEvent(usage=Usage.QUERY, content="List all Current functions of the app (user)"),
        memory,
        cfg,
    )
    prompt_src = inspect.getsource(_forum_enrich_user_prompt)
    data_at = prompt.find("官方文件摘錄")
    sample_at = prompt.find("格式例子")
    ask_at = prompt.find("同學真正問題")
    tail_at = prompt.find("最後要守")
    check(
        "補充提示：摘錄、好壞例子、問題、最後負面約束",
        (
            "唔好列出官方項清單" not in SYSTEM_RULES
            and "唔好列出官方項清單" not in prompt
            and "唔好列出官方項清單" not in prompt_src
            and "唔好喺未問時列出成份現況板清單" in SYSTEM_RULES
            and "表格或清單都得" in SYSTEM_RULES
            and "表格或清單都得" in prompt
            and "唔係硬規則" in prompt
            and "只用繁體" not in SYSTEM_RULES
            and "禁止日文" not in SYSTEM_RULES
            and 0 <= data_at < sample_at < ask_at < tail_at
            and "好例子" in prompt
            and "壞例子" in prompt
            and "唔好咁寫" in prompt
            and "POST /v1/example" in prompt
            and "甲項" in prompt
            and "List all Current functions" in prompt[ask_at:]
            and "docs/USER_FUNCTIONS.md" in prompt
            and "Flutter 負責畫面同行程狀態" in prompt
            and "（當時狀態，唔係而家事實）" in prompt
            and "唔好再抄一張表" in prompt
            and "===== 檢測倉 jiance檢測倉/REPLY_REFS.md =====" in prompt
        ),
        prompt[sample_at:sample_at + 120],
    )
    fact_src = (repo / "jiance-runtime/src/parking_review/product_facts.py").read_text(encoding="utf-8")
    prompt_file = (repo / "jiance-runtime/src/parking_review/prompts.py").read_text(encoding="utf-8")
    banned = ("不要", "这", "为", "于", "与", "们", "应", "该", "还", "对", "说", "让", "记录", "栏", "国", "挡", "强", "确认", "产品")
    bad = [token for token in banned if token in fact_src or token in prompt_file]
    check("人面字用繁體", not bad and "FYP-A05-jiance" not in fact_src, ",".join(bad))
    return failures


def run_smoke(fixture: Path | None = None) -> int:
    auto_failures = run_auto_open_stopped_checks()
    fact_failures = run_fact_reply_checks()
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

    failures: list[str] = list(auto_failures) + list(fact_failures)

    def check(name: str, ok: bool, detail: str = "") -> None:
        status = "PASS" if ok else "FAIL"
        print(f"{status}  {name}" + (f"  ({detail})" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    # 1. 查詢 substance helper — answer from status board, never pending, cite versions
    q = handle_event(
        ForumEvent(
            usage=Usage.QUERY,
            content="而家 GAP-003 係乜？正式服務映像去咗邊？",
            author="同學甲",
        ),
        memory=memory,
    )
    check(
        "查詢 substance：引用 PACK 同 commit，提到 GAP-003，唔入待確認，未問就唔套現況板清單",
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
        "查詢 substance：直接答精煉包版本同現況板沒有待確認項",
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
            and "引用：確認路徑" in s_ok.text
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
            and "引用：確認路徑" in s_yes.pending_notice
            and "github.com" not in s_yes.pending_notice
            and s_yes.pending_draft.short_version == "v3"
            and "引用：確認路徑" in s_yes.text
            and "暫行限制-高風險" in s_yes.text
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

    # 4. Leftover review tag redirects to GitHub comments. It does not review on Discord.
    r_old = handle_event(
        ForumEvent(
            usage=Usage.REVIEW_PR,
            content="請審查呢個 PR",
            author="同學丁",
            pr_url="https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/99",
            changed_paths=["ingestion.tf"],
            diff_text="ingestion_enabled = false\n",
        ),
        memory=memory,
    )
    check(
        "舊審查標籤：轉去 GitHub 留言，唔再出可以入，亦唔發檢查通知",
        (
            _has_citation(r_old.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and "GitHub 留言" in r_old.text
            and "可以入" not in r_old.text
            and "請審查、準備入 main" not in r_old.text
            and not r_old.inspect_notice
            and not r_old.enter_pending
        ),
        r_old.text[:200],
    )

    # 5. Check failure is answered from 查詢 when a full URL is pasted.
    e = handle_event(
        ForumEvent(
            usage=Usage.QUERY,
            content="CI 過唔到，terraform plan 想拆擷取。https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/1",
            author="同學戊",
            ci_conclusion="失敗",
            changed_paths=["ingestion.tf"],
            diff_text="ingestion_enabled = false\n",
        ),
        memory=memory,
    )
    check(
        "查詢貼完整 run：解釋下一步同高風險，唔開檢查通知，唔寫舊標籤",
        (
            _has_citation(e.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and "下一步" in e.text
            and "高風險" in e.text
            and "重建映像庫" in e.text
            and "解釋檢查失敗" not in e.text
            and not e.inspect_notice
            and not e.enter_pending
        ),
        e.text[:200],
    )
    e_nolink = handle_event(
        ForumEvent(
            usage=Usage.QUERY,
            content="CI 過唔到，run 12345，唔知點解。",
            author="同學戊",
            thread_url="https://discord.com/channels/1/2/3",
        ),
        memory=memory,
    )
    check(
        "查詢只有號碼：要完整 URL，唔用討論帖當檢查連結",
        (
            _has_citation(e_nolink.text, EXPECTED_PACK, EXPECTED_SHA_PREFIX)
            and "完整" in e_nolink.text
            and "號碼" in e_nolink.text
            and "未提供結論" not in e_nolink.text
            and "https://discord.com/channels/1/2/3" not in e_nolink.text
            and not e_nolink.enter_pending
        ),
        e_nolink.text[:240],
    )
    behind = handle_event(
        ForumEvent(
            usage=Usage.QUERY,
            content="CI 全綠但合併唔到，GitHub 話 branch is not up to date。",
            author="同學戊",
        ),
        memory=memory,
    )
    check(
        "檢查全綠但分支未跟上：同一張 PR 更新，唔當 CI 失敗",
        (
            "同一張 pull request" in behind.text
            and "合併保護" in behind.text
            and "另開" in behind.text
            and not behind.confirm_attempt_rejected
            and not behind.enter_pending
        ),
        behind.text[:240],
    )

    # Confirm / reactions / unofficial source are never confirmation
    c1 = handle_event(
        ForumEvent(usage=Usage.QUERY, content="確認", author="同學己"),
        memory=memory,
    )
    check(
        "Discord 打「確認」唔算確認",
        c1.confirm_attempt_rejected and "唔算確認" in c1.text and "確認路徑" in c1.text,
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
