"""Tests for Line B 3-tier Vertex AI 429 fallback and EU host pinning."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from bot.config import PRODUCT_CLOUD_PROJECT  # noqa: E402
from bot.github_docs import GitHubDocStore  # noqa: E402
from bot.vertex_agent import (  # noqa: E402
    VERTEX_EU_BASE,
    VERTEX_EU_HOST,
    DiscussAgent,
    _default_client_factory,
    _pin_eu_client,
    is_quota_error,
    quota_rungs,
)


class _Quota429Error(Exception):
    def __init__(self) -> None:
        super().__init__("429 RESOURCE_EXHAUSTED")
        self.status_code = 429


class _Permission403Error(Exception):
    def __init__(self) -> None:
        super().__init__("PERMISSION_DENIED")
        self.status_code = 403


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


class VertexFallbackTests(unittest.TestCase):
    def test_quota_rungs_order_and_never_us(self) -> None:
        rungs = quota_rungs("fyp-a05-jiance-review", "fyp-a05-jiance-standby")
        self.assertEqual(
            rungs,
            (
                ("primary_global", "fyp-a05-jiance-review", "global"),
                ("standby_global", "fyp-a05-jiance-standby", "global"),
                ("primary_eu", "fyp-a05-jiance-review", "eu"),
            ),
        )
        self.assertTrue(all(not loc.startswith("us") for _n, _p, loc in rungs))

    def test_product_cloud_and_us_location_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            quota_rungs(PRODUCT_CLOUD_PROJECT, "fyp-a05-jiance-standby")
        with self.assertRaises(ValueError):
            quota_rungs("fyp-a05-jiance-review", PRODUCT_CLOUD_PROJECT)
        with self.assertRaises(RuntimeError):
            _default_client_factory("fyp-a05-jiance-review", "us-central1")
        with self.assertRaises(RuntimeError):
            _default_client_factory("fyp-a05-jiance-review", "us")

    def test_eu_host_pinning(self) -> None:
        opts = SimpleNamespace(base_url="https://eu-aiplatform.googleapis.com/", api_version="v1beta1")
        fake_client = SimpleNamespace(_api_client=SimpleNamespace(_http_options=opts))
        _pin_eu_client(fake_client)
        self.assertEqual(opts.base_url, VERTEX_EU_BASE)
        self.assertIn(VERTEX_EU_HOST, opts.base_url)
        self.assertEqual(opts.api_version, "v1")
        with self.assertRaises(RuntimeError):
            _pin_eu_client(object())

    def test_three_tier_429_walk_primary_global_to_standby_global_to_primary_eu(self) -> None:
        _install_fake_genai()
        calls: list[tuple[str, str]] = []

        class FakeModels:
            def __init__(self, project: str, location: str) -> None:
                self.project = project
                self.location = location

            def generate_content(self, **_kwargs):
                calls.append((self.project, self.location))
                if self.location != "eu":
                    raise _Quota429Error()
                return SimpleNamespace(text="EU 回覆成功。", function_calls=[])

        agent = DiscussAgent(
            GitHubDocStore(getter=lambda _u: b"{}"),
            primary_project="fyp-a05-jiance-review",
            standby_project="fyp-a05-jiance-standby",
            client_factory=lambda project, location: SimpleNamespace(models=FakeModels(project, location)),
        )
        res = agent.answer("現況係點？")
        self.assertEqual(res.answer, "EU 回覆成功。")
        self.assertEqual(res.model_rung, "primary_eu")
        self.assertEqual(
            calls,
            [
                ("fyp-a05-jiance-review", "global"),
                ("fyp-a05-jiance-standby", "global"),
                ("fyp-a05-jiance-review", "eu"),
            ],
        )
        self.assertNotIn("us", [loc for _p, loc in calls])

    def test_non_429_error_stops_without_walking(self) -> None:
        _install_fake_genai()
        calls: list[tuple[str, str]] = []

        class FakeModels:
            def __init__(self, project: str, location: str) -> None:
                self.project = project
                self.location = location

            def generate_content(self, **_kwargs):
                calls.append((self.project, self.location))
                raise _Permission403Error()

        agent = DiscussAgent(
            GitHubDocStore(getter=lambda _u: b"{}"),
            primary_project="fyp-a05-jiance-review",
            standby_project="fyp-a05-jiance-standby",
            client_factory=lambda project, location: SimpleNamespace(models=FakeModels(project, location)),
        )
        self.assertFalse(is_quota_error(_Permission403Error()))
        with self.assertRaises(_Permission403Error):
            agent.answer("問問題")
        self.assertEqual(calls, [("fyp-a05-jiance-review", "global")])


if __name__ == "__main__":
    unittest.main()
