"""現況板待確認窄路測試。唔會推送或合併檢測倉 main。"""

from __future__ import annotations

import base64
import inspect
import json
import os
import re
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlparse

from parking_review.config import Config
from parking_review.models import PendingDraft
from parking_review import status_pending as sp


FIXTURE = """# 現況板

前文保持不變。

## 編號同欄位

欄位說明保持不變。

## 待確認

目前空白。尚未有已提交、等指定確認人處理嘅建議。

## 代碼已入、記憶未確認

ALIGN 正文保持不變。

## Demo 暫用

DEMO 正文保持不變。

## 試行中

試行正文保持不變。

## 已知差距

GAP 正文保持不變。

### GAP-004 例子

```memory-item
id: GAP-004
category: 已知差距
who: 審查設計紀錄
what: GAP 項目保持不變
area: Cloud Run
until_when: null
links:
  - EDGE_CASES.md
revision: v1
```

## 開放問題

開放問題保持不變。

## 理想／未做

IDEA 正文保持不變。

### IDEA-004 例子

```memory-item
id: IDEA-004
category: 理想／未做
who: 設計確認
what: 窄路尚未上線
area: 審查流程
until_when: null
links:
  - HARNESS.md
revision: v1
```
"""

FP_A = "a" * 64
FP_B = "b" * 64
TOKEN = "ghp_SUPERSECRETVALUE"
OTHER_SECTIONS = (
    "編號同欄位",
    "代碼已入、記憶未確認",
    "Demo 暫用",
    "試行中",
    "已知差距",
    "開放問題",
    "理想／未做",
)


def _record(fingerprint: str = FP_A, want: str = "改一句說明", impact: str = "只係說明", version: str = "v3") -> sp.PendingRecord:
    return sp.PendingRecord(
        fingerprint=fingerprint,
        short_version=version,
        want=want,
        impact=impact,
        usage="提交改動建議",
        links=("https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/1",),
        thread_url="https://discord.com/channels/1/2",
    )


def _reply(record: sp.PendingRecord | None = None, *, enter: bool = True, notice: str = "待確認通知：例子") -> SimpleNamespace:
    item = record or _record()
    draft = PendingDraft(
        title=item.want,
        body=(
            f"想改：{item.want}\n"
            f"影響：{item.impact}\n"
            f"用法：{item.usage}\n"
            f"連到：{item.links[0]}\n"
            f"版本：{item.short_version}\n"
        ),
        fingerprint=item.fingerprint,
        short_version=item.short_version,
        status_board_note="",
    )
    return SimpleNamespace(
        enter_pending=enter,
        pending_draft=draft,
        pending_notice=notice,
        text="程式回覆保持不變",
        confirm_ready=False,
    )


class FakeGitHub:
    def __init__(self, status: str) -> None:
        self.files = {"main": status}
        self.shas = {"main": "sha-main"}
        self.by_sha = {"sha-main": "main"}
        self.prs: list[dict] = []
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, method: str, url: str, payload: dict | None, token: str):
        self.calls.append((method, url, None if payload is None else dict(payload)))
        parsed = urlparse(url)
        path = parsed.path
        query = parse_qs(parsed.query)
        if method == "GET" and path.endswith("/pulls"):
            return 200, json.dumps(self.prs).encode()
        if method == "GET" and "/commits/" in path:
            ref = unquote(path.rsplit("/commits/", 1)[1])
            sha = ref if ref in self.by_sha else self.shas[ref]
            return 200, json.dumps({"sha": sha}).encode()
        if method == "GET" and path.endswith("/contents/CURRENT_STATUS.md"):
            ref = unquote(query["ref"][0])
            key = self.by_sha.get(ref, ref)
            text = self.files[key]
            return 200, json.dumps(
                {
                    "sha": "blob-" + key,
                    "encoding": "base64",
                    "content": base64.b64encode(text.encode()).decode(),
                }
            ).encode()
        if method == "POST" and path.endswith("/git/refs"):
            branch = payload["ref"].split("refs/heads/", 1)[1]
            if branch in {"main", "master"}:
                raise AssertionError("fake 拒絕寫 main")
            self.files[branch] = self.files["main"]
            sha = "sha-" + branch
            self.shas[branch] = sha
            self.by_sha[sha] = branch
            return 201, b"{}"
        if method == "PUT" and path.endswith("/contents/CURRENT_STATUS.md"):
            branch = payload["branch"]
            if branch in {"main", "master"}:
                raise AssertionError("fake 拒絕寫 main")
            text = base64.b64decode(payload["content"]).decode()
            self.files[branch] = text
            return 200, json.dumps({"content": {"sha": "new"}}).encode()
        if method == "POST" and path.endswith("/pulls"):
            if payload["head"] in {"main", "master"}:
                raise AssertionError("fake 拒絕由 main 開 PR")
            number = 8 if not self.prs else 8 + len(self.prs)
            pr = {
                "number": number,
                "state": "open",
                "title": payload["title"],
                "body": payload["body"],
                "head": {"ref": payload["head"]},
                "base": {"ref": payload["base"]},
            }
            self.prs.append(pr)
            return 201, json.dumps({"number": number}).encode()
        if method == "PATCH" and re.search(r"/pulls/\d+$", path):
            number = int(path.rstrip("/").split("/")[-1])
            for pr in self.prs:
                if pr["number"] == number:
                    pr["body"] = payload["body"]
                    pr["title"] = payload.get("title", pr["title"])
            return 200, json.dumps({"number": number}).encode()
        raise AssertionError(f"未預期 {method} {path}")


def _ok_schema(text: str, repo: str, ref: str) -> tuple[bool, str]:
    if "category: 待確認" not in text and "category: \"待確認\"" not in text:
        return False, "缺少待確認"
    return True, "格式檢查通過"


class PendingPatchTests(unittest.TestCase):
    def test_valid_pend_patch_only_changes_pending_section(self) -> None:
        patched = sp.apply_pending_patch(FIXTURE, _record())
        self.assertIn("id: PEND-001", patched)
        self.assertIn("category: 待確認", patched)
        self.assertIn("建議版本 v3", patched)
        self.assertIn("尚未由指定確認人合併，唔係官方確認", patched)
        self.assertNotIn("目前空白。尚未有已提交、等指定確認人處理嘅建議。", sp._h2_chunks(patched)["待確認"])
        self.assertNotIn("id: ALIGN-", patched)
        before = sp._h2_chunks(FIXTURE)
        after = sp._h2_chunks(patched)
        for title in OTHER_SECTIONS:
            self.assertEqual(before[title], after[title], title)
        self.assertTrue(sp.sections_outside_pending_equal(FIXTURE, patched))
        again = sp.apply_pending_patch(patched, _record())
        self.assertEqual(again, patched)
        updated = sp.apply_pending_patch(patched, _record(want="改第二句"))
        self.assertEqual(updated.count("id: PEND-001"), 1)
        self.assertIn("revision: v2", sp._h2_chunks(updated)["待確認"])
        self.assertNotIn("revision: v2", sp._h2_chunks(updated)["已知差距"])
        second = sp.apply_pending_patch(updated, _record(fingerprint=FP_B, want="另一項", version="v4"))
        pending = sp._h2_chunks(second)["待確認"]
        self.assertIn("id: PEND-001", pending)
        self.assertIn("id: PEND-002", pending)
        for title in OTHER_SECTIONS:
            self.assertEqual(before[title], sp._h2_chunks(second)[title], title)

    def test_refuse_decided_files_and_other_sections(self) -> None:
        for path in sp.DECIDED_PATHS:
            with self.assertRaises(sp.StatusPendingRefused):
                sp.assert_write_path(path)
        with self.assertRaises(sp.StatusPendingRefused):
            sp.guarded_github_request(
                "PUT",
                "https://api.github.com/repos/o/r/contents/MASTER_DESIGN.md",
                {"branch": "status-pending/x", "message": "x", "content": "eA=="},
            )
        with self.assertRaises(sp.StatusPendingRefused):
            sp.guarded_github_request(
                "PUT",
                "https://api.github.com/repos/o/r/contents/PACK.md",
                {"branch": "status-pending/x", "message": "x", "content": "eA=="},
            )
        with self.assertRaises(sp.StatusPendingRefused):
            sp.guarded_github_request(
                "PUT",
                "https://api.github.com/repos/o/r/contents/CODEOWNERS",
                {"branch": "status-pending/x", "message": "x", "content": "eA=="},
            )
        changed = FIXTURE.replace("GAP 項目保持不變", "GAP 被改走", 1)
        self.assertFalse(sp.sections_outside_pending_equal(FIXTURE, changed))
        with self.assertRaises(sp.StatusPendingRefused):
            sp.assert_pending_only_text(FIXTURE, changed)
        align = FIXTURE.replace("ALIGN 正文保持不變。", "ALIGN 被改走。", 1)
        with self.assertRaises(sp.StatusPendingRefused):
            sp.assert_pending_only_text(FIXTURE, align)

    def test_refuse_push_or_merge_main(self) -> None:
        for ref in ("main", "master", "refs/heads/main", "refs/heads/master"):
            with self.assertRaises(sp.StatusPendingRefused):
                sp.assert_writable_branch(ref)
        with self.assertRaises(sp.StatusPendingRefused):
            sp.guarded_github_request("POST", "https://api.github.com/repos/o/r/pulls/3/merge", {})
        with self.assertRaises(sp.StatusPendingRefused):
            sp.guarded_github_request("POST", "https://api.github.com/repos/o/r/merges", {"base": "main"})
        with self.assertRaises(sp.StatusPendingRefused):
            sp.guarded_github_request(
                "PUT",
                "https://api.github.com/repos/o/r/contents/CURRENT_STATUS.md",
                {"branch": "main", "message": "x", "content": "eA==", "sha": "abc"},
            )
        with self.assertRaises(sp.StatusPendingRefused):
            sp.guarded_github_request(
                "POST",
                "https://api.github.com/repos/o/r/git/refs",
                {"ref": "refs/heads/main", "sha": "abc"},
            )
        with self.assertRaises(sp.StatusPendingRefused):
            sp.guarded_github_request(
                "PATCH",
                "https://api.github.com/repos/o/r/pulls/3",
                {"state": "closed"},
            )
        fake = FakeGitHub(FIXTURE)
        fake.prs.append(
            {
                "number": 4,
                "state": "open",
                "body": sp.MARKER,
                "head": {"ref": "main"},
                "base": {"ref": "main"},
            }
        )
        outcome = sp.sync_recorded_pending(
            _reply(),
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertFalse(outcome.wrote)
        self.assertFalse(outcome.confirmed)
        self.assertNotIn("已確認", outcome.reason)
        self.assertTrue(all(method == "GET" for method, _url, _payload in fake.calls))

    def test_missing_token_and_api_failure_are_not_confirmation(self) -> None:
        saved = {
            "GITHUB_STATUS_TOKEN": os.environ.get("GITHUB_STATUS_TOKEN"),
            "GITHUB_TOKEN": os.environ.get("GITHUB_TOKEN"),
            "GITHUB_ISSUES_TOKEN": os.environ.get("GITHUB_ISSUES_TOKEN"),
        }
        try:
            os.environ.pop("GITHUB_STATUS_TOKEN", None)
            os.environ["GITHUB_TOKEN"] = "ghp_READONLYTOKEN"
            os.environ["GITHUB_ISSUES_TOKEN"] = "ghp_ISSUESTOKEN"
            fake = FakeGitHub(FIXTURE)
            reply = _reply()
            before = reply.text
            outcome = sp.sync_recorded_pending(reply, token=None, transport=fake, schema_check=_ok_schema)
            self.assertTrue(outcome.skipped)
            self.assertFalse(outcome.wrote)
            self.assertFalse(outcome.confirmed)
            self.assertEqual(fake.calls, [])
            self.assertNotIn("ghp_READONLYTOKEN", outcome.reason)
            self.assertNotIn("ghp_ISSUESTOKEN", outcome.reason)
            self.assertEqual(reply.text, before)
            self.assertFalse(reply.confirm_ready)

            def boom(method: str, url: str, payload: dict | None, token: str):
                raise RuntimeError("auth failed for " + token)

            with self.assertLogs("parking_review.status_pending", level="WARNING") as captured:
                failed = sp.sync_recorded_pending(
                    reply,
                    token=TOKEN,
                    transport=boom,
                    schema_check=_ok_schema,
                )
            blob = "\n".join(captured.output) + "\n" + failed.reason
            self.assertNotIn(TOKEN, blob)
            self.assertNotIn("Bearer", blob)
            self.assertFalse(failed.confirmed)
            self.assertFalse(failed.wrote)
            self.assertNotIn("已確認", failed.reason)
            self.assertEqual(reply.text, before)
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_http_failure_does_not_raise(self) -> None:
        def fail(method: str, url: str, payload: dict | None, token: str):
            return 500, b'{"message":"nope","token":"%s"}' % TOKEN.encode()

        outcome = sp.sync_recorded_pending(
            _reply(),
            token=TOKEN,
            transport=fail,
            schema_check=_ok_schema,
        )
        self.assertFalse(outcome.confirmed)
        self.assertFalse(outcome.wrote)
        self.assertNotIn(TOKEN, outcome.reason)
        self.assertIn("HTTP 500", outcome.reason)

    def test_schema_failure_does_not_write(self) -> None:
        fake = FakeGitHub(FIXTURE)

        def bad(text: str, repo: str, ref: str) -> tuple[bool, str]:
            return False, "格式檢查失敗"

        outcome = sp.sync_recorded_pending(
            _reply(),
            token=TOKEN,
            transport=fake,
            schema_check=bad,
        )
        self.assertFalse(outcome.wrote)
        self.assertFalse(outcome.confirmed)
        self.assertNotIn("已確認", outcome.reason)
        writes = [call for call in fake.calls if call[0] != "GET"]
        self.assertEqual(writes, [])
        self.assertEqual(fake.files["main"], FIXTURE)

    def test_dedup_updates_same_pull_request(self) -> None:
        fake = FakeGitHub(FIXTURE)
        first = sp.sync_recorded_pending(
            _reply(_record(FP_A, want="第一項")),
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        second = sp.sync_recorded_pending(
            _reply(_record(FP_B, want="第二項", version="v4")),
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertTrue(first.wrote)
        self.assertTrue(second.wrote)
        self.assertFalse(first.confirmed)
        self.assertFalse(second.confirmed)
        self.assertEqual(first.pr_number, second.pr_number)
        self.assertTrue(second.updated_existing_pr)
        posts = [call for call in fake.calls if call[0] == "POST" and call[1].endswith("/pulls")]
        self.assertEqual(len(posts), 1)
        self.assertEqual(len(fake.prs), 1)
        branch = fake.prs[0]["head"]["ref"]
        self.assertNotIn(branch, {"main", "master"})
        board = fake.files[branch]
        self.assertIn("PEND-001", board)
        self.assertIn("PEND-002", board)
        self.assertEqual(fake.files["main"], FIXTURE)
        body = fake.prs[0]["body"]
        self.assertIn("指定確認人", body)
        self.assertIn(sp.MARKER, body)
        self.assertNotIn(FP_A, body)
        self.assertNotIn(FP_B, body)
        self.assertNotIn(TOKEN, body)
        self.assertNotIn("discord.com", body)
        for method, url, payload in fake.calls:
            self.assertNotIn("/merge", url)
            if payload and "branch" in payload:
                self.assertNotEqual(payload["branch"], "main")
            if payload and "ref" in payload:
                self.assertNotIn("refs/heads/main", payload["ref"])
        for title in OTHER_SECTIONS:
            self.assertEqual(sp._h2_chunks(FIXTURE)[title], sp._h2_chunks(board)[title])

    def test_already_queued_does_not_write(self) -> None:
        fake = FakeGitHub(FIXTURE)
        queued = SimpleNamespace(
            enter_pending=True,
            pending_draft=None,
            pending_notice="",
            text="已經入咗待確認",
            confirm_ready=False,
        )
        outcome = sp.sync_recorded_pending(queued, token=TOKEN, transport=fake, schema_check=_ok_schema)
        self.assertTrue(outcome.skipped)
        self.assertFalse(outcome.wrote)
        self.assertFalse(outcome.confirmed)
        self.assertEqual(fake.calls, [])
        self.assertIsNone(sp.record_from_reply(queued))

    def test_token_names_stay_separate(self) -> None:
        source = inspect.getsource(sp)
        self.assertIn('secret_from_env("GITHUB_STATUS_TOKEN")', source)
        self.assertNotIn('secret_from_env("GITHUB_TOKEN")', source)
        self.assertNotIn('secret_from_env("GITHUB_ISSUES_TOKEN")', source)

    def test_schedule_without_token_does_not_change_reply(self) -> None:
        saved = os.environ.get("GITHUB_STATUS_TOKEN")
        os.environ.pop("GITHUB_STATUS_TOKEN", None)
        try:
            reply = _reply()
            before = reply.text
            with self.assertLogs("parking_review.status_pending", level="INFO") as captured:
                sp.schedule_status_pending(reply, SimpleNamespace(thread_url=""), Config())
            self.assertEqual(reply.text, before)
            self.assertFalse(reply.confirm_ready)
            self.assertNotIn(TOKEN, "\n".join(captured.output))
            self.assertTrue(any("唔係確認" in line for line in captured.output))
        finally:
            if saved is None:
                os.environ.pop("GITHUB_STATUS_TOKEN", None)
            else:
                os.environ["GITHUB_STATUS_TOKEN"] = saved


class OfficialSchemaTests(unittest.TestCase):
    def test_official_checker_accepts_pend_patch(self) -> None:
        ref = "dffbb8d22255c41f496a76ea2786f64dec8e9e60"
        url = f"https://codeload.github.com/ChuiKinKeungKenny-2526/FYP-A05-jiance/tar.gz/{ref}"
        req = urllib.request.Request(url, headers={"User-Agent": sp._USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as resp:
            blob = resp.read()
        import tempfile

        with tempfile.TemporaryDirectory(prefix="jiance-schema-test-") as tmp:
            root = sp._extract_tarball(blob, Path(tmp))
            original = (root / "CURRENT_STATUS.md").read_text(encoding="utf-8")
            patched = sp.apply_pending_patch(original, _record(want="補一句待確認說明", impact="審查流程"))
            self.assertTrue(sp.sections_outside_pending_equal(original, patched))
            pending = sp._h2_chunks(patched)["待確認"]
            self.assertIn("id: PEND-001", pending)
            self.assertNotIn("id: ALIGN-", pending)
            (root / "CURRENT_STATUS.md").write_text(patched, encoding="utf-8")
            pack_before = (root / "PACK.md").read_bytes()
            ok, message = sp.run_official_checker(root)
            self.assertTrue(ok, message)
            self.assertEqual((root / "PACK.md").read_bytes(), pack_before)

    def test_checker_script_is_the_official_file(self) -> None:
        ref = "dffbb8d22255c41f496a76ea2786f64dec8e9e60"
        url = f"https://codeload.github.com/ChuiKinKeungKenny-2526/FYP-A05-jiance/tar.gz/{ref}"
        req = urllib.request.Request(url, headers={"User-Agent": sp._USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as resp:
            blob = resp.read()
        import tempfile

        with tempfile.TemporaryDirectory(prefix="jiance-schema-script-") as tmp:
            root = sp._extract_tarball(blob, Path(tmp))
            script = (root / "scripts" / "check_memory_schema.py").read_text(encoding="utf-8")
            self.assertIn("def main(", script)
            self.assertIn("CURRENT_STATUS.md", script)
            stale = Path(__file__).resolve().parents[2] / "jiance檢測倉" / "scripts" / "check_memory_schema.py"
            if stale.is_file():
                self.assertNotEqual(script, "")
            # 測試只跑官方樹入面嗰份腳本，唔把官方記憶抄入產品倉副本。
            self.assertTrue((root / "scripts" / "check_memory_schema.py").is_file())


if __name__ == "__main__":
    unittest.main()
