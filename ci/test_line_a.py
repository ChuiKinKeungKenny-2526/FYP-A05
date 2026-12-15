#!/usr/bin/env python3
"""Offline unit tests for Line A (PR gate, 3-tier Vertex fallback, and one-way Discord webhooks)."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

_CI_DIR = Path(__file__).resolve().parent
if str(_CI_DIR) not in sys.path:
    sys.path.insert(0, str(_CI_DIR))

import ai_explain  # noqa: E402
import ci_failure_comment  # noqa: E402
import discord_webhook  # noqa: E402
from high_risk_paths import Change  # noqa: E402


class _FakeReviewApi:
    def __init__(self, *, existing_labels: list[str] | None = None) -> None:
        self.comments: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []
        self.labels: dict[int, list[str]] = {42: list(existing_labels or [])}
        self.add_label_calls = 0
        self.next_id = 1

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        return [dict(item) for item in self.comments if item["number"] == number]

    def create_comment(self, number: int, body: str) -> dict[str, Any]:
        item = {
            "id": self.next_id,
            "number": number,
            "body": body,
            "user": {"login": "github-actions[bot]"},
        }
        self.next_id += 1
        self.comments.append(item)
        return dict(item)

    def update_comment(self, comment_id: int, body: str) -> dict[str, Any]:
        for item in self.comments:
            if item["id"] == comment_id:
                item["body"] = body
                return dict(item)
        raise ai_explain.ApiError("missing")

    def list_checks(self, sha: str) -> list[dict[str, Any]]:
        return [dict(item) for item in self.checks if item.get("head_sha") == sha]

    def create_check(self, payload: dict[str, Any]) -> dict[str, Any]:
        item = dict(payload)
        item["id"] = self.next_id
        self.next_id += 1
        item["app"] = {"id": ai_explain.GITHUB_APP_ID, "slug": "github-actions"}
        self.checks.append(item)
        return dict(item)

    def update_check(self, check_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        for item in self.checks:
            if item["id"] == check_id:
                item.update(payload)
                return dict(item)
        raise ai_explain.ApiError("missing")

    def list_labels(self, number: int) -> list[str]:
        return list(self.labels.get(number, []))

    def add_labels(self, number: int, labels: list[str]) -> list[dict[str, Any]]:
        self.add_label_calls += 1
        bucket = self.labels.setdefault(number, [])
        for name in labels:
            if name not in bucket:
                bucket.append(name)
        return [{"name": name} for name in bucket]


class _FakeCiApi:
    def __init__(self, jobs: list[dict[str, Any]], *, pr_author: str = "dev-alice") -> None:
        self.jobs = jobs
        self.pr_author = pr_author
        self.comments: list[dict[str, Any]] = []
        self.next_id = 1

    def list_jobs(self, _run_id: int) -> list[dict[str, Any]]:
        return list(self.jobs)

    def pulls_for_commit(self, _sha: str) -> list[dict[str, Any]]:
        return []

    def get_pull(self, number: int) -> dict[str, Any]:
        return {
            "number": number,
            "title": "Fix parking ETA rounding",
            "user": {"login": self.pr_author},
        }

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        return [dict(item) for item in self.comments if item["number"] == number]

    def create_comment(self, number: int, body: str) -> dict[str, Any]:
        item = {
            "id": self.next_id,
            "number": number,
            "body": body,
            "user": {"login": "github-actions[bot]"},
        }
        self.next_id += 1
        self.comments.append(item)
        return dict(item)

    def update_comment(self, comment_id: int, body: str) -> dict[str, Any]:
        for item in self.comments:
            if item["id"] == comment_id:
                item["body"] = body
                return dict(item)
        raise ci_failure_comment.ApiError("missing")

    def list_annotations(self, _check_run_id: int) -> list[str]:
        return []

    def read_job_log(self, _job_id: int) -> str:
        return ""


def _sample_state() -> dict[str, Any]:
    return {
        "version": 1,
        "number": 42,
        "head_sha": "a" * 40,
        "base_sha": "b" * 40,
        "title": "Update ingestion schedule",
        "body": "Adjust peak window",
        "merge_base": "c" * 40,
        "changes": [{"kind": "modified", "path": "lib/app.dart", "old_path": None}],
        "diff": "diff --git a/lib/app.dart b/lib/app.dart\n",
        "check_run_id": None,
    }


class LineAMappingAndWebhookTests(unittest.TestCase):
    def test_github_discord_map_hit_miss_and_malformed(self) -> None:
        raw = '{"Dev-Alice": "123456789012345678", "@bob": 223456789012345678, "bad": "abc"}'
        mapping = discord_webhook.parse_github_discord_map(raw)
        self.assertEqual(
            mapping,
            {"dev-alice": "123456789012345678", "bob": "223456789012345678"},
        )
        self.assertEqual(
            discord_webhook.format_discord_mention("dev-alice", mapping),
            "<@123456789012345678>",
        )
        self.assertEqual(
            discord_webhook.format_discord_mention("Bob", mapping),
            "<@223456789012345678>",
        )
        self.assertEqual(
            discord_webhook.format_discord_mention("charlie", mapping),
            "charlie",
        )
        self.assertEqual(discord_webhook.parse_github_discord_map("not-json"), {})
        self.assertEqual(discord_webhook.parse_github_discord_map('["list"]'), {})

    def test_webhook_unset_and_failure_are_non_blocking_and_never_leak_url(self) -> None:
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertFalse(discord_webhook.send_discord_webhook("", "hello"))
            self.assertEqual(err.getvalue(), "")

        secret_url = "https://discord.com/api/webhooks/123456789/super-secret-webhook-token"

        def http_fail(_url: str, _payload: bytes, _timeout: int) -> int:
            raise urllib.error.HTTPError(secret_url, 500, "Server Error", None, None)

        err2 = io.StringIO()
        with redirect_stderr(err2):
            ok = discord_webhook.send_discord_webhook(secret_url, "alert", transport=http_fail)
        self.assertFalse(ok)
        self.assertIn("HTTP 500", err2.getvalue())
        self.assertNotIn("super-secret-webhook-token", err2.getvalue())
        self.assertNotIn("https://discord.com", err2.getvalue())

        def net_fail(_url: str, _payload: bytes, _timeout: int) -> int:
            raise OSError("network down " + secret_url)

        err3 = io.StringIO()
        with redirect_stderr(err3):
            ok2 = discord_webhook.send_discord_webhook(secret_url, "alert", transport=net_fail)
        self.assertFalse(ok2)
        self.assertIn("OSError", err3.getvalue())
        self.assertNotIn("super-secret-webhook-token", err3.getvalue())


class LineAAiExplainTests(unittest.TestCase):
    def test_max_output_tokens_is_8192_and_three_tier_fallback_never_uses_us(self) -> None:
        self.assertEqual(ai_explain.MAX_OUTPUT_TOKENS, 8192)
        seen_urls: list[str] = []
        seen_tokens: list[object] = []

        def transport(url: str, body: dict[str, Any], _token: str, _timeout: int) -> tuple[int, bytes]:
            seen_urls.append(url)
            seen_tokens.append((body.get("generationConfig") or {}).get("maxOutputTokens"))
            if len(seen_urls) < 3:
                return 429, json.dumps({"error": {"status": "RESOURCE_EXHAUSTED"}}).encode("utf-8")
            return 200, json.dumps(
                {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"decision":"allow","short_comment":"可以入"}'}]}}]}
            ).encode("utf-8")

        client = ai_explain.VertexClient(
            "fyp-a05-jiance-review",
            "global",
            "tok-not-logged",
            transport,
            standby_project="fyp-a05-jiance-standby",
        )
        err = io.StringIO()
        with redirect_stderr(err):
            reply = client.generate(ai_explain.MODEL_HYDROGEN, "prompt")
        self.assertEqual(reply, '{"decision":"allow","short_comment":"可以入"}')
        self.assertEqual(seen_tokens, [8192, 8192, 8192])
        self.assertEqual(len(seen_urls), 3)
        self.assertIn("fyp-a05-jiance-review/locations/global", seen_urls[0])
        self.assertIn("fyp-a05-jiance-standby/locations/global", seen_urls[1])
        self.assertIn(ai_explain.VERTEX_EU_HOST, seen_urls[2])
        self.assertTrue(all("/locations/us" not in u and "us.rep" not in u for u in seen_urls))

    def test_full_429_round_sleeps_30s_once_then_succeeds_on_second_round(self) -> None:
        seen_urls: list[str] = []
        sleeps: list[float] = []

        def transport(url: str, _body: dict[str, Any], _token: str, _timeout: int) -> tuple[int, bytes]:
            seen_urls.append(url)
            if len(seen_urls) <= 3:
                return 429, json.dumps({"error": {"status": "RESOURCE_EXHAUSTED"}}).encode("utf-8")
            return 200, json.dumps(
                {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"decision":"allow","short_comment":"可以入"}'}]}}]}
            ).encode("utf-8")

        started = time.monotonic()
        client = ai_explain.VertexClient(
            "fyp-a05-jiance-review",
            "global",
            "tok-not-logged",
            transport,
            standby_project="fyp-a05-jiance-standby",
            sleep_fn=sleeps.append,
        )
        with redirect_stderr(io.StringIO()):
            reply = client.generate(ai_explain.MODEL_HYDROGEN, "prompt")
        elapsed = time.monotonic() - started
        self.assertEqual(reply, '{"decision":"allow","short_comment":"可以入"}')
        self.assertEqual(sleeps, [30])
        self.assertEqual(len(seen_urls), 4)
        self.assertIn("fyp-a05-jiance-review/locations/global", seen_urls[0])
        self.assertIn("fyp-a05-jiance-standby/locations/global", seen_urls[1])
        self.assertIn(ai_explain.VERTEX_EU_HOST, seen_urls[2])
        self.assertIn("fyp-a05-jiance-review/locations/global", seen_urls[3])
        self.assertTrue(all("/locations/us" not in u and "us.rep" not in u for u in seen_urls))
        self.assertLess(elapsed, 2.0)

    def test_two_full_429_rounds_sleep_only_once_then_fail_closed(self) -> None:
        seen_urls: list[str] = []
        sleeps: list[float] = []

        def all_429(url: str, _body: dict[str, Any], _token: str, _timeout: int) -> tuple[int, bytes]:
            seen_urls.append(url)
            return 429, json.dumps({"error": {"status": "RESOURCE_EXHAUSTED"}}).encode("utf-8")

        started = time.monotonic()
        client = ai_explain.VertexClient(
            "fyp-a05-jiance-review",
            "global",
            "tok-not-logged",
            all_429,
            standby_project="fyp-a05-jiance-standby",
            sleep_fn=sleeps.append,
        )
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(ai_explain.FailClosed) as ctx:
                client.generate(ai_explain.MODEL_HYDROGEN, "prompt")
        self.assertEqual(ctx.exception.message, ai_explain.REVIEW_UNAVAILABLE)
        self.assertEqual(sleeps, [30])
        self.assertEqual(len(seen_urls), 6)
        self.assertTrue(all("/locations/us" not in u and "us.rep" not in u for u in seen_urls))
        self.assertLess(time.monotonic() - started, 2.0)

    def test_non_429_errors_do_not_sleep_or_retry(self) -> None:
        for code, status_str in ((403, "PERMISSION_DENIED"), (400, "INVALID_ARGUMENT"), (500, "INTERNAL")):
            calls: list[str] = []
            sleeps: list[float] = []

            def fail_transport(
                url: str,
                _body: dict[str, Any],
                _token: str,
                _timeout: int,
                _code: int = code,
                _status: str = status_str,
            ) -> tuple[int, bytes]:
                calls.append(url)
                return _code, json.dumps({"error": {"code": _code, "status": _status}}).encode("utf-8")

            client = ai_explain.VertexClient(
                "fyp-a05-jiance-review",
                "global",
                "tok-not-logged",
                fail_transport,
                standby_project="fyp-a05-jiance-standby",
                sleep_fn=sleeps.append,
            )
            with redirect_stderr(io.StringIO()):
                with self.assertRaises(ai_explain.FailClosed):
                    client.generate(ai_explain.MODEL_HYDROGEN, "prompt")
            self.assertEqual(len(calls), 1)
            self.assertEqual(sleeps, [])

    def test_hydrogen_prompt_tightens_needs_long_review(self) -> None:
        resolved = ai_explain.Resolved(42, "a" * 40, "b" * 40, "Docs tweak", "Fix typo")
        cs = ai_explain.ChangeSet("c" * 40, [Change("modified", "docs/README.md")], [], "diff")
        prompt = ai_explain.hydrogen_prompt(resolved, cs)
        self.assertIn("純文件", prompt)
        self.assertIn("優先用 allow", prompt)
        self.assertIn("日常細改動", prompt)
        self.assertIn("唔應該歸做呢類", prompt)

    def test_needs_long_review_never_labels_or_sends_high_risk_webhook(self) -> None:
        class LongModel:
            def generate(self, model: str, _prompt: str) -> str:
                if model == ai_explain.MODEL_HYDROGEN:
                    return '{"decision":"needs_long_review","short_comment":""}'
                return "需要長評\n\n呢個重構跨越多個模組。"

        api = _FakeReviewApi()
        sent: list[str] = []
        out = io.StringIO()
        with redirect_stdout(out):
            rc = ai_explain.run_review(
                _sample_state(),
                api,
                LongModel(),
                webhook_url="https://discord.com/api/webhooks/111/abc",
                raw_map='{"ChuiKinKeungKenny-2526":"999888777666555444"}',
                webhook_sender=lambda _u, t: sent.append(t) or True,
            )
        self.assertEqual(rc, 0)
        self.assertEqual(api.labels[42], [])
        self.assertEqual(api.add_label_calls, 0)
        self.assertEqual(sent, [])

    def test_ordinary_and_maximum_risk_label_and_send_three_line_summary(self) -> None:
        for decision, body_text in (
            (ai_explain.DECISION_ORDINARY, "普通高風險\n\n第一點：改咗設定。\n第二點：影響排程。\n第三點：要確認。"),
            (ai_explain.DECISION_MAXIMUM, ai_explain.MAXIMUM_RISK_LINE + "\n\n第一點：破壞契約。\n第二點：會影響舊版。"),
        ):
            class RiskModel:
                def __init__(self, dec: str, txt: str) -> None:
                    self.dec = dec
                    self.txt = txt

                def generate(self, model: str, _prompt: str) -> str:
                    if model == ai_explain.MODEL_HYDROGEN:
                        return json.dumps({"decision": self.dec, "short_comment": ""})
                    return self.txt

            api = _FakeReviewApi(existing_labels=[ai_explain.NEEDS_CONFIRMER_LABEL] if decision == ai_explain.DECISION_MAXIMUM else [])
            sent: list[str] = []
            with redirect_stdout(io.StringIO()):
                rc = ai_explain.run_review(
                    _sample_state(),
                    api,
                    RiskModel(decision, body_text),
                    webhook_url="https://discord.com/api/webhooks/111/abc",
                    raw_map='{"ChuiKinKeungKenny-2526":"999888777666555444"}',
                    webhook_sender=lambda _u, t: sent.append(t) or True,
                )
            self.assertEqual(rc, 1)
            self.assertIn(ai_explain.NEEDS_CONFIRMER_LABEL, api.labels[42])
            expected_adds = 0 if decision == ai_explain.DECISION_MAXIMUM else 1
            self.assertEqual(api.add_label_calls, expected_adds)
            self.assertEqual(len(sent), 1)
            msg = sent[0]
            self.assertIn("<@999888777666555444>", msg)
            self.assertIn("https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/42", msg)
            self.assertIn("呢個係 AI 意見，唔係確認", msg)
            self.assertIn("1. ", msg)
            self.assertIn("2. ", msg)
            self.assertIn("3. ", msg)

    def test_path_classified_high_risk_failure_labels_and_notifies(self) -> None:
        head = "a" * 40
        base = "b" * 40
        merge = "c" * 40
        signal = {
            "number": 42,
            "head": {"sha": head, "ref": "feature"},
            "base": {"sha": base, "ref": "main"},
        }
        event = {
            "repository": {"full_name": ai_explain.EXPECTED_REPO},
            "workflow_run": {
                "id": 10,
                "name": "High risk",
                "path": ".github/workflows/high-risk.yml",
                "event": "pull_request",
                "conclusion": "failure",
                "head_sha": head,
                "head_branch": "feature",
                "pull_requests": [signal],
            },
        }

        class Git:
            def __init__(self) -> None:
                self.calls = 0

            def diff_pair(self, pr_base: str, pr_head: str, pull_number: int | None = None) -> tuple[str, bytes, str]:
                self.calls += 1
                return merge, b"M\0ingestion.tf\0", "diff ingestion.tf\n"

        class AllowModel:
            def generate(self, model: str, _prompt: str) -> str:
                if model == ai_explain.MODEL_HYDROGEN:
                    return '{"decision":"allow","short_comment":"可以入"}'
                return "路徑打中 ingestion.tf。\n註解都要確認人睇過。\n呢個係 AI 意見，唔係確認。"

        class GateApi(_FakeReviewApi):
            def get_workflow_run(self, _run_id: int) -> dict[str, Any]:
                raise ai_explain.ApiError("run")

            def get_pull(self, number: int) -> dict[str, Any]:
                if number != 42:
                    raise ai_explain.ApiError("missing")
                return {
                    "number": 42,
                    "title": "touch ingestion.tf",
                    "body": "",
                    "head": {"sha": head, "ref": "feature"},
                    "base": {"sha": base, "ref": "main"},
                }

        api = GateApi()
        git = Git()
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_dir = Path(tmp_dir)
            state_path = state_dir / "line-a-high-risk-state.json"
            output_path = state_dir / "line-a-high-risk-output.txt"
            saved = os.environ.get("GITHUB_OUTPUT")
            sent: list[str] = []
            try:
                os.environ["GITHUB_OUTPUT"] = str(output_path)
                if output_path.exists():
                    output_path.unlink()
                with redirect_stdout(io.StringIO()):
                    code = ai_explain.run_gate(event, api, git, details_url="https://example.test/run", state_path=str(state_path))
                self.assertEqual(code, 0)
                self.assertEqual(output_path.read_text(encoding="utf-8").strip(), "continue=true")
                self.assertEqual(git.calls, 1)
                state = ai_explain.load_state(str(state_path))
                with redirect_stdout(io.StringIO()):
                    review = ai_explain.run_review(
                        state,
                        api,
                        AllowModel(),
                        webhook_url="https://discord.com/api/webhooks/111/abc",
                        raw_map='{"ChuiKinKeungKenny-2526":"999888777666555444"}',
                        webhook_sender=lambda _u, text: sent.append(text) or True,
                    )
            finally:
                if saved is None:
                    os.environ.pop("GITHUB_OUTPUT", None)
                else:
                    os.environ["GITHUB_OUTPUT"] = saved
        self.assertEqual(review, 1)
        self.assertIn(ai_explain.NEEDS_CONFIRMER_LABEL, api.labels[42])
        self.assertEqual(len(sent), 1)
        self.assertIn("<@999888777666555444>", sent[0])
        self.assertIn("https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/42", sent[0])
        self.assertIn("呢個係 AI 意見，唔係確認", sent[0])
        self.assertIn("\n1. ", sent[0])
        self.assertIn("\n2. ", sent[0])
        self.assertIn("\n3. ", sent[0])
        self.assertEqual(api.checks[-1]["conclusion"], "failure")

    def test_llm_failure_and_auth_failed_still_send_fallback_webhook(self) -> None:
        class DeadModel:
            def generate(self, _model: str, _prompt: str) -> str:
                raise ai_explain.FailClosed(ai_explain.REVIEW_UNAVAILABLE)

        api = _FakeReviewApi()
        sent: list[str] = []
        with redirect_stdout(io.StringIO()):
            rc = ai_explain.run_review(
                _sample_state(),
                api,
                DeadModel(),
                webhook_url="https://discord.com/api/webhooks/111/abc",
                raw_map='{"other":"123456789012345678"}',
                webhook_sender=lambda _u, t: sent.append(t) or True,
            )
        self.assertEqual(rc, 1)
        self.assertEqual(len(sent), 1)
        self.assertIn("ChuiKinKeungKenny-2526", sent[0])
        self.assertIn("https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/42", sent[0])
        self.assertIn("Fail-Closed", sent[0])

        auth_sent: list[str] = []
        with redirect_stdout(io.StringIO()):
            rc2 = ai_explain.run_auth_failed(
                _sample_state(),
                _FakeReviewApi(),
                webhook_url="https://discord.com/api/webhooks/111/abc",
                raw_map='{"ChuiKinKeungKenny-2526":"999888777666555444"}',
                webhook_sender=lambda _u, t: auth_sent.append(t) or True,
            )
        self.assertEqual(rc2, 1)
        self.assertEqual(len(auth_sent), 1)
        self.assertIn("<@999888777666555444>", auth_sent[0])
        self.assertIn("Vertex 身份驗證失敗", auth_sent[0])

    def test_load_review_brief_reads_repo_file_handles_missing_and_truncates(self) -> None:
        brief = ai_explain.load_review_brief()
        self.assertTrue(brief)
        self.assertLessEqual(len(brief), ai_explain.REVIEW_BRIEF_CAP)
        self.assertIn("[FROZEN]", brief)
        self.assertIn("[WIP]", brief)
        self.assertIn("[AMBIGUITY]", brief)

        with tempfile.TemporaryDirectory() as tmp:
            missing_path = Path(tmp) / "missing.md"
            self.assertEqual(ai_explain.load_review_brief(missing_path), "")

            long_path = Path(tmp) / "long.md"
            long_path.write_text("A" * (ai_explain.REVIEW_BRIEF_CAP + 500), encoding="utf-8")
            capped = ai_explain.load_review_brief(long_path)
            self.assertEqual(len(capped), ai_explain.REVIEW_BRIEF_CAP)

    def test_prompts_embed_trusted_brief_before_untrusted_title_and_rules(self) -> None:
        resolved = ai_explain.Resolved(42, "a" * 40, "b" * 40, "Add helper", "Desc")
        cs = ai_explain.ChangeSet("c" * 40, [Change("modified", "lib/app.dart")], [], "diff")

        hp = ai_explain.hydrogen_prompt(resolved, cs)
        ap = ai_explain.argon_prompt(resolved, cs, ai_explain.DECISION_LONG)

        brief_header = "受信任官方紅線摘要（來自 main 嘅 jiance檢測倉/AI_REVIEW_BRIEF.md）："
        self.assertIn(brief_header, hp)
        self.assertIn("[FROZEN]", hp)
        self.assertIn(brief_header, ap)
        self.assertIn("[FROZEN]", ap)

        self.assertLess(hp.index("受信任官方紅線摘要"), hp.index("以下「未受信任」段落"))
        self.assertLess(hp.index("以下「未受信任」段落"), hp.index("未受信任標題"))
        self.assertLess(ap.index("受信任官方紅線摘要"), ap.index("未受信任標題"))

        self.assertIn("漸進新增", hp)
        self.assertIn("ordinary_high_risk", hp)
        self.assertIn("[AMBIGUITY]", hp)
        self.assertIn("腦補", hp)

        self.assertIn("合併閘風險", ap)
        self.assertIn("對照目標架構", ap)
        self.assertIn("[AMBIGUITY]", ap)
        self.assertIn("腦補", ap)

        hp_empty = ai_explain.hydrogen_prompt(resolved, cs, review_brief="")
        ap_empty = ai_explain.argon_prompt(resolved, cs, ai_explain.DECISION_LONG, review_brief="")
        self.assertNotIn(brief_header, hp_empty)
        self.assertNotIn(brief_header, ap_empty)

    def test_review_unavailable_includes_self_service_retry_guidance(self) -> None:
        msg = ai_explain.REVIEW_UNAVAILABLE
        self.assertIn("暫時繁忙或故障", msg)
        self.assertIn("Re-run failed jobs", msg)
        self.assertIn("Close 再 Reopen PR", msg)
        self.assertIn("連試兩次", msg)
        self.assertIn("指定確認人", msg)

    def test_argon_prompt_ordinary_split_guide_and_long_review_self_merge_guidance(self) -> None:
        resolved = ai_explain.Resolved(42, "a" * 40, "b" * 40, "Mixed change", "Desc")
        cs = ai_explain.ChangeSet(
            "c" * 40,
            [Change("modified", "lib/app.dart"), Change("modified", "firestore.rules")],
            ["firestore.rules"],
            "diff",
        )

        ap_ord = ai_explain.argon_prompt(resolved, cs, ai_explain.DECISION_ORDINARY)
        self.assertIn("拆 PR 建議（可直接貼畀你嘅編程 AI）", ap_ord)
        self.assertIn("可先獨立合併嘅安全檔案", ap_ord)
        self.assertIn("觸及紅線須拆出搵確認人嘅檔案", ap_ord)
        self.assertIn("Cursor／Antigravity", ap_ord)
        self.assertIn("無法拆開", ap_ord)
        self.assertIn("唔好叫人而家撳合併掣", ap_ord)

        ap_long = ai_explain.argon_prompt(resolved, cs, ai_explain.DECISION_LONG)
        self.assertIn(
            "此檢查為綠燈（唔擋合併）。如已細閱上述影響面並確認可控，請喺 PR 留言確認自負責任後直接合併，唔使另搵確認人。",
            ap_long,
        )
        self.assertNotIn("拆 PR 建議", ap_long)
        self.assertNotIn("唔好叫人而家撳合併掣", ap_long)

        ap_max = ai_explain.argon_prompt(resolved, cs, ai_explain.DECISION_MAXIMUM)
        self.assertIn(ai_explain.MAXIMUM_RISK_LINE, ap_max)
        self.assertIn("唔好叫人而家撳合併掣", ap_max)


class LineACiFailureWebhookTests(unittest.TestCase):
    def _event(self, conclusion: str = "failure") -> dict[str, Any]:
        return {
            "repository": {"full_name": ci_failure_comment.EXPECTED_REPO},
            "workflow_run": {
                "id": 99,
                "name": "CI",
                "path": ".github/workflows/ci.yml",
                "event": "pull_request",
                "conclusion": conclusion,
                "head_sha": "a" * 40,
                "run_attempt": 1,
                "run_started_at": "2026-12-12T04:00:00Z",
                "pull_requests": [
                    {
                        "number": 42,
                        "head": {"sha": "a" * 40, "ref": "feat"},
                        "base": {"sha": "b" * 40, "ref": "main"},
                    }
                ],
            },
        }

    def _jobs(self) -> list[dict[str, Any]]:
        return [
            {"id": 1, "name": "ci", "conclusion": "failure", "steps": [{"name": "Aggregate", "conclusion": "failure"}]},
            {"id": 2, "name": "flutter", "conclusion": "failure", "steps": [{"name": "flutter test", "conclusion": "failure"}]},
        ]

    def test_ci_failure_sends_short_webhook_and_handles_missing_map_and_failures(self) -> None:
        api = _FakeCiApi(self._jobs(), pr_author="dev-alice")
        sent: list[str] = []
        with redirect_stdout(io.StringIO()):
            action = ci_failure_comment.handle(
                self._event("failure"),
                api,
                webhook_url="https://discord.com/api/webhooks/111/abc",
                raw_map='{"dev-alice":"123456789012345678"}',
                webhook_sender=lambda _u, t: sent.append(t) or True,
            )
        self.assertEqual(action, "create")
        self.assertEqual(len(sent), 1)
        self.assertIn("<@123456789012345678>", sent[0])
        self.assertIn("Fix parking ETA rounding", sent[0])
        self.assertIn("https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/42", sent[0])
        self.assertIn("flutter", sent[0])

        # Missing webhook URL -> silent no-op, comment still works.
        api_no_wh = _FakeCiApi(self._jobs(), pr_author="dev-bob")
        with redirect_stdout(io.StringIO()):
            action_no_wh = ci_failure_comment.handle(
                self._event("failure"),
                api_no_wh,
                webhook_url="",
                raw_map="{}",
            )
        self.assertEqual(action_no_wh, "create")

        # Main entrypoint must exit 0 even if webhook env fails.
        saved = dict(os.environ)
        try:
            os.environ["DISCORD_WEBHOOK_CI_FAIL"] = "https://discord.com/api/webhooks/111/abc"
            os.environ["GITHUB_DISCORD_MAP"] = "{}"
            with redirect_stdout(io.StringIO()):
                rc = ci_failure_comment.main(["ci_failure_comment.py"])
            self.assertEqual(rc, 0)
        finally:
            os.environ.clear()
            os.environ.update(saved)


if __name__ == "__main__":
    unittest.main()
