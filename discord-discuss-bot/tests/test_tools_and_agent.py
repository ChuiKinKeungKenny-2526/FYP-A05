"""Tests for Line B read-only GitHub tools, prompt hierarchy, and Python auto-references."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from bot.github_docs import GitHubDocStore, is_readable_doc_path  # noqa: E402
from bot.vertex_agent import SYSTEM_PROMPT, DiscussAgent, format_with_references  # noqa: E402


def _install_fake_genai() -> None:
    if "google.genai" in sys.modules:
        return
    import types as py_types

    class _Obj:
        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

    fake_types = SimpleNamespace(
        Tool=lambda **kw: _Obj(**kw),
        FunctionDeclaration=lambda **kw: _Obj(**kw),
        GenerateContentConfig=lambda **kw: _Obj(**kw),
        AutomaticFunctionCallingConfig=lambda **kw: _Obj(**kw),
        Content=lambda **kw: _Obj(**kw),
        Part=SimpleNamespace(
            from_text=lambda **kw: _Obj(**kw),
            from_function_call=lambda **kw: _Obj(**kw),
            from_function_response=lambda **kw: _Obj(**kw),
        ),
    )
    fake_genai = py_types.ModuleType("google.genai")
    fake_genai.types = fake_types  # type: ignore[attr-defined]
    google_pkg = sys.modules.get("google") or py_types.ModuleType("google")
    google_pkg.genai = fake_genai  # type: ignore[attr-defined]
    sys.modules["google"] = google_pkg
    sys.modules["google.genai"] = fake_genai
    sys.modules["google.genai.types"] = fake_types  # type: ignore[assignment]


class DocToolsAndAgentTests(unittest.TestCase):
    def _store(self) -> GitHubDocStore:
        files = {
            "README.md": "# FYP-A05\n現行已部署產品倉。",
            "docs/OFFICIAL_STATUS.md": "官方現況：擷取排程已套用。",
            "docs/TARGET_ARCHITECTURE.md": "目標設計藍圖（尚未實作）：兜路扣分。",
            "jiance檢測倉/PACK.md": "現行版本：PACK-v1.5。",
        }
        tree = {"tree": [{"path": k, "type": "blob"} for k in files] + [{"path": ".env", "type": "blob"}]}

        def getter(url: str) -> bytes:
            if "git/trees" in url:
                return json.dumps(tree).encode("utf-8")
            for path, content in files.items():
                if url.endswith(path) or "%E6%AA%A2%E6%B8%AC%E5%80%89" in url and "PACK.md" in url:
                    return content.encode("utf-8")
            raise FileNotFoundError(url)

        return GitHubDocStore(getter=getter)

    def test_safe_paths_and_three_read_tools(self) -> None:
        self.assertTrue(is_readable_doc_path("README.md"))
        self.assertTrue(is_readable_doc_path("docs/TARGET_VS_CURRENT.md"))
        self.assertTrue(is_readable_doc_path("jiance檢測倉/PACK.md"))
        self.assertFalse(is_readable_doc_path("../secret.txt"))
        self.assertFalse(is_readable_doc_path(".env"))
        self.assertFalse(is_readable_doc_path("docs/img.png"))

        store = self._store()
        listed = store.list_docs()
        self.assertEqual(
            listed,
            [
                "README.md",
                "docs/OFFICIAL_STATUS.md",
                "docs/TARGET_ARCHITECTURE.md",
                "jiance檢測倉/PACK.md",
            ],
        )
        hits = store.search_docs("兜路扣分")
        self.assertTrue(any(item["path"] == "docs/TARGET_ARCHITECTURE.md" for item in hits))

        tracker: list[str] = []
        txt = store.read_doc("docs/OFFICIAL_STATUS.md", tracker=tracker)
        store.read_doc("docs/OFFICIAL_STATUS.md", tracker=tracker)
        self.assertIn("官方現況", txt)
        self.assertEqual(tracker, ["docs/OFFICIAL_STATUS.md"])

    def test_system_prompt_has_hierarchy_and_four_tier_standards(self) -> None:
        for required in (
            "README.md",
            "docs/USER_FUNCTIONS.md",
            "docs/OFFICIAL_STATUS.md",
            "docs/TARGET_ARCHITECTURE.md",
            "docs/TARGET_VS_CURRENT.md",
            "docs/TARGET_ARCHITECTURE_COMPONENTS.md",
            "jiance檢測倉/PACK.md",
            "第 1 級",
            "第 2 級",
            "第 3 級",
            "第 4 級",
        ):
            self.assertIn(required, SYSTEM_PROMPT)

    def test_tool_calling_loop_tracks_read_doc_and_appends_footnote_in_python(self) -> None:
        _install_fake_genai()
        store = self._store()
        turn = {"n": 0}

        class FakeModels:
            def generate_content(self, **_kwargs):
                turn["n"] += 1
                if turn["n"] == 1:
                    return SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(name="search_docs", args={"query": "兜路扣分"}),
                            SimpleNamespace(name="read_doc", args={"path": "docs/OFFICIAL_STATUS.md"}),
                            SimpleNamespace(name="read_doc", args={"path": "docs/TARGET_ARCHITECTURE.md"}),
                            SimpleNamespace(name="read_doc", args={"path": "docs/OFFICIAL_STATUS.md"}),
                        ],
                        candidates=[],
                    )
                # Model attempts its own reference line; Python replaces it with actual read_doc tracker.
                return SimpleNamespace(
                    function_calls=[],
                    text="現況未上兜路扣分，目標設計先有。\n\n📎 參考：fake.md",
                )

        agent = DiscussAgent(
            store,
            client_factory=lambda _p, _l: SimpleNamespace(models=FakeModels()),
        )
        res = agent.answer("兜路扣分喺現況定目標？")
        self.assertEqual(res.docs_read, ["docs/OFFICIAL_STATUS.md", "docs/TARGET_ARCHITECTURE.md"])
        self.assertEqual(
            res.answer,
            "現況未上兜路扣分，目標設計先有。\n\n📎 參考：docs/OFFICIAL_STATUS.md、docs/TARGET_ARCHITECTURE.md",
        )

    def test_no_read_doc_omits_reference_footnote(self) -> None:
        self.assertEqual(format_with_references("直接回答重點。", []), "直接回答重點。")


if __name__ == "__main__":
    unittest.main()
