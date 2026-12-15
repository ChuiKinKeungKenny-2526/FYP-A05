"""Vertex AI Gemini agent with native Function Calling and 3-tier 429 fallback."""

from __future__ import annotations

import logging
import re
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, Callable

from bot.config import DEFAULT_PROJECT_B, DEFAULT_STANDBY_PROJECT, DEFAULT_VERTEX_MODEL, assert_not_product_cloud
from bot.github_docs import GitHubDocStore

log = logging.getLogger(__name__)

VERTEX_EU_BASE = "https://aiplatform.eu.rep.googleapis.com/"
VERTEX_EU_HOST = "aiplatform.eu.rep.googleapis.com"
MAX_TOOL_ROUNDS = 6

SYSTEM_PROMPT = """你係「泊車副駕」項目（ChuiKinKeungKenny-2526/FYP-A05）嘅純唯讀技術討論助手，負責喺 Discord 用自然、準確嘅香港廣東話幫團隊查文件同討論架構。

【文件權威次序與現況／目標區分】
1. 現行已部署現況（以呢批為準）：`README.md`、`docs/USER_FUNCTIONS.md`、`docs/OFFICIAL_STATUS.md`
2. 目標設計藍圖（尚未實作／未上雲）：`docs/TARGET_ARCHITECTURE.md`、`docs/TARGET_VS_CURRENT.md`、`docs/TARGET_ARCHITECTURE_COMPONENTS.md`
3. 官方記憶與確認規則：`jiance檢測倉/PACK.md` 及 `jiance檢測倉/` 底下各檔案（例如 `CURRENT_STATUS.md`、`MASTER_DESIGN.md`、`DECISIONS.md`、`HARNESS.md`、`EDGE_CASES.md`）
- 回答時**必須清楚分開「現況（已部署／已入 main）」同「目標設計（計劃中／未實作）」**，絕對唔可以將目標設計講成已經部署。
- 先善用 `list_docs`、`search_docs`、`read_doc` 工具實地查閱文件先回答，唔好靠估。
- Discord 傾偈、Emoji、讚好或「OK」永遠唔算官方確認；你冇任何 GitHub 寫入／合併／確認權限。
- 唔好喺回覆最尾自己手寫「📎 參考：」一行（程式會自動按實際讀過嘅檔案附上）。

【四級回答標準（全部用自然香港廣東話繁體字）】
- 第 1 級（查事實／現況／設定）：直接答重點，唔兜圈。
- 第 2 級（機制／架構解釋，例如參考剩餘、兜路扣分、端雲分工）：少術語、約 350–450 字，按「一句白話結論 → 點解要咁設計 → 3 步實際場景例子 → 現況同目標嘅分別」流暢敘述。
- 第 3 級（方案比較／取捨）：列出各方案優缺點同對現況／目標嘅影響。
- 第 4 級（開放討論／腦暴）：先對齊已知硬邊界，再俾具體可行建議。
"""


@dataclass(frozen=True)
class AgentResult:
    answer: str
    docs_read: list[str]
    model_rung: str
    latency_ms: int


def is_quota_error(exc: BaseException) -> bool:
    for attr in ("status_code", "code"):
        val = getattr(exc, attr, None)
        if val is not None and not isinstance(val, bool) and str(val) == "429":
            return True
    status = str(getattr(exc, "status", "") or "").upper()
    if "429" in status or "RESOURCE_EXHAUSTED" in status:
        return True
    text = f"{type(exc).__name__}: {exc}".lower()
    return "429" in text or "resource_exhausted" in text or "resource exhausted" in text


def quota_rungs(
    primary_project: str = DEFAULT_PROJECT_B,
    standby_project: str = DEFAULT_STANDBY_PROJECT,
) -> tuple[tuple[str, str, str], ...]:
    """Return 3-tier ladder: primary global -> standby global -> primary eu (never us)."""
    primary = assert_not_product_cloud(primary_project, "primary_project")
    if not primary:
        raise ValueError("vertex primary project is required")
    rungs: list[tuple[str, str, str]] = [("primary_global", primary, "global")]
    standby = (standby_project or "").strip()
    if standby:
        assert_not_product_cloud(standby, "standby_project")
        if standby != primary:
            rungs.append(("standby_global", standby, "global"))
    rungs.append(("primary_eu", primary, "eu"))
    return tuple(rungs)


def _pin_eu_client(client: Any) -> Any:
    api = getattr(client, "_api_client", None)
    opts = getattr(api, "_http_options", None) if api is not None else None
    if opts is None or not hasattr(opts, "base_url"):
        raise RuntimeError("cannot pin EU Vertex host")
    opts.base_url = VERTEX_EU_BASE
    if hasattr(opts, "api_version"):
        opts.api_version = "v1"
    host = (urllib.parse.urlparse(str(getattr(opts, "base_url", "") or "")).hostname or "").lower()
    if host != VERTEX_EU_HOST:
        raise RuntimeError("EU host pin verification failed")
    return client


def _default_client_factory(project: str, location: str) -> Any:
    loc = (location or "").strip().lower()
    if loc == "us" or loc.startswith("us-"):
        raise RuntimeError("refusing us location")
    assert_not_product_cloud(project, "vertex_client")
    from google import genai
    from google.genai import types

    if loc == "eu":
        http_opts = types.HttpOptions(base_url=VERTEX_EU_BASE, api_version="v1")
        client = genai.Client(vertexai=True, project=project, location="eu", http_options=http_opts)
        return _pin_eu_client(client)
    if loc != "global":
        raise RuntimeError(f"unsupported vertex location: {location}")
    return genai.Client(vertexai=True, project=project, location="global")


def _tool_declarations() -> list[dict[str, Any]]:
    return [
        {
            "name": "list_docs",
            "description": "List readable documentation paths in the public FYP-A05 repository.",
            "parameters": {"type": "OBJECT", "properties": {}},
        },
        {
            "name": "read_doc",
            "description": "Read a specific UTF-8 documentation file by relative repository path.",
            "parameters": {
                "type": "OBJECT",
                "properties": {"path": {"type": "STRING", "description": "Relative repo path, e.g. docs/USER_FUNCTIONS.md"}},
                "required": ["path"],
            },
        },
        {
            "name": "search_docs",
            "description": "Search filenames and authoritative docs for keywords.",
            "parameters": {
                "type": "OBJECT",
                "properties": {"query": {"type": "STRING", "description": "Search keywords"}},
                "required": ["query"],
            },
        },
    ]


def _strip_model_footnote(text: str) -> str:
    return re.sub(r"\n*📎\s*參考[:：][^\n]*\s*$", "", (text or "").strip()).strip()


def format_with_references(answer: str, docs_read: list[str]) -> str:
    cleaned = _strip_model_footnote(answer)
    if not docs_read:
        return cleaned
    deduped = list(dict.fromkeys(docs_read))
    return f"{cleaned}\n\n📎 參考：{'、'.join(deduped)}"


class DiscussAgent:
    """Stateless per-turn tool-using Gemini agent on Project B Vertex AI."""

    def __init__(
        self,
        doc_store: GitHubDocStore,
        *,
        primary_project: str = DEFAULT_PROJECT_B,
        standby_project: str = DEFAULT_STANDBY_PROJECT,
        model: str = DEFAULT_VERTEX_MODEL,
        client_factory: Callable[[str, str], Any] | None = None,
    ) -> None:
        self.doc_store = doc_store
        self.primary_project = assert_not_product_cloud(primary_project, "primary_project")
        self.standby_project = assert_not_product_cloud(standby_project, "standby_project") if standby_project else ""
        self.model = (model or DEFAULT_VERTEX_MODEL).strip() or DEFAULT_VERTEX_MODEL
        self._client_factory = client_factory or _default_client_factory

    def _generate_with_fallback(self, contents: list[Any], config: Any) -> tuple[Any, str]:
        rungs = quota_rungs(self.primary_project, self.standby_project)
        last_exc: BaseException | None = None
        for index, (rung_name, project, location) in enumerate(rungs):
            try:
                client = self._client_factory(project, location)
                response = client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                )
                return response, rung_name
            except Exception as exc:
                last_exc = exc
                if is_quota_error(exc) and index < len(rungs) - 1:
                    log.warning("Vertex 429 on %s (%s/%s); falling back", rung_name, project, location)
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def answer(self, question: str, *, reply_context: str = "") -> AgentResult:
        from google.genai import types

        started = time.monotonic()
        docs_read: list[str] = []
        prompt_text = question.strip()
        if reply_context.strip():
            prompt_text = f"（回覆前文：{reply_context.strip()[:500]}）\n\n{prompt_text}"

        tool = types.Tool(
            function_declarations=[types.FunctionDeclaration(**decl) for decl in _tool_declarations()]
        )
        gen_config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=[tool],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.2,
        )
        contents: list[Any] = [types.Content(role="user", parts=[types.Part.from_text(text=prompt_text)])]
        last_rung = "primary_global"

        for _ in range(MAX_TOOL_ROUNDS):
            response, last_rung = self._generate_with_fallback(contents, gen_config)
            calls = getattr(response, "function_calls", None) or []
            if not calls:
                text = (getattr(response, "text", None) or "").strip()
                if not text:
                    raise RuntimeError("Vertex returned empty response")
                latency_ms = int((time.monotonic() - started) * 1000)
                return AgentResult(
                    answer=format_with_references(text, docs_read),
                    docs_read=docs_read,
                    model_rung=last_rung,
                    latency_ms=latency_ms,
                )

            candidates = getattr(response, "candidates", None) or []
            if candidates and getattr(candidates[0], "content", None) is not None:
                contents.append(candidates[0].content)
            else:
                contents.append(
                    types.Content(
                        role="model",
                        parts=[types.Part.from_function_call(name=c.name, args=c.args or {}) for c in calls],
                    )
                )

            response_parts: list[Any] = []
            for call in calls:
                args = dict(getattr(call, "args", None) or {})
                name = getattr(call, "name", "")
                if name == "list_docs":
                    result: Any = {"paths": self.doc_store.list_docs()}
                elif name == "read_doc":
                    result = {"content": self.doc_store.read_doc(str(args.get("path") or ""), tracker=docs_read)}
                elif name == "search_docs":
                    result = {"matches": self.doc_store.search_docs(str(args.get("query") or ""))}
                else:
                    result = {"error": f"unknown tool: {name}"}
                response_parts.append(types.Part.from_function_response(name=name, response=result))
            contents.append(types.Content(role="user", parts=response_parts))

        raise RuntimeError("Exceeded max tool rounds without final answer")
