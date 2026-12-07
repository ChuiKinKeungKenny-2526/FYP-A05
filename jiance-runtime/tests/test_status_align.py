"""現況板「代碼已入、記憶未確認」窄路測試。唔會推送或合併產品倉 main。"""

from __future__ import annotations

import asyncio
import base64
import inspect
import json
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlparse

import yaml

from parking_review import discord_adapter
from parking_review import llm
from parking_review import pack_stamp as ps
from parking_review import prompts
from parking_review import return_flow as rf
from parking_review import reviewer
from parking_review import status_align as sa
from parking_review import status_pending as sp
from parking_review.config import (
    DEFAULT_JIANCE_REPO,
    STATUS_ALIGN_POLLER_ENV,
    Config,
    read_status_align_poller_enabled,
)


FIXTURE = """# 現況板

前文保持不變。狀態欄寫入尚未上線。

## 編號同欄位

欄位說明保持不變。狀態欄寫入尚未上線。

## 待確認

### PEND-001 例子

```memory-item
id: PEND-001
category: 待確認
who: 第一線
what: PEND 項目保持不變
area: 審查流程
until_when: null
links:
  - HARNESS.md
revision: v1
```

## 代碼已入、記憶未確認

目前空白。若代碼已入產品 main，但官方記憶尚未對齊，what 要寫明只入咗 main、未上雲，定係已正式上雲、官方記憶未對齊。

## Demo 暫用

目前空白。DEMO 正文保持不變。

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
"""

TOKEN = "ghp_SUPERSECRETVALUE"
OTHER_SECTIONS = (
    "編號同欄位",
    "待確認",
    "Demo 暫用",
    "試行中",
    "已知差距",
    "開放問題",
    "理想／未做",
)
MEMORY = "官方記憶未記低呢次改動。"


def _change(
    number: int = 50,
    paths: tuple[str, ...] = ("lib/app.dart",),
    title: str = "加一個畫面",
    memory: str = MEMORY,
    *,
    base_ref: str = "main",
    merged: bool = True,
    html_url: str = "",
) -> sa.MergedProductChange:
    link = html_url or f"https://github.com/{DEFAULT_JIANCE_REPO}/pull/{number}"
    return sa.MergedProductChange(
        number=number,
        title=title,
        html_url=link,
        paths=tuple(paths),
        memory_text=memory,
        base_ref=base_ref,
        merged=merged,
    )


def _align_fences(text: str) -> list[str]:
    start, end = sa._align_body_span(text)
    return re.findall(r"(?s)```memory-item\n(.*?)```", text[start:end])


def _align_whats(text: str) -> list[str]:
    found: list[str] = []
    for fence in _align_fences(text):
        data = yaml.safe_load(fence) or {}
        if isinstance(data, dict) and str(data.get("id") or "").startswith("ALIGN-"):
            found.append(str(data.get("what") or ""))
    return found


def _ok_schema(text: str, repo: str, ref: str) -> tuple[bool, str]:
    _ = (repo, ref)
    if "category: 代碼已入、記憶未確認" not in text:
        return False, "缺少分類"
    if "what: 只入咗 main、未上雲" not in text and 'what: "只入咗 main、未上雲"' not in text:
        return False, "what 唔固定"
    return True, "格式檢查通過"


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
        decoded = unquote(path)
        status_suffix = "/contents/" + sa.STATUS_FILE
        if method == "GET" and decoded.endswith(status_suffix):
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
        if method == "PUT" and decoded.endswith(status_suffix):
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


def _writes(fake: FakeGitHub) -> list[tuple[str, str, dict | None]]:
    return [call for call in fake.calls if call[0] != "GET"]


class AlignPatchTests(unittest.TestCase):
    def test_add_and_update_only_align_section(self) -> None:
        first = _change(50, ("lib/app.dart",), title="已正式上雲")
        patched = sa.apply_align_patch(FIXTURE, first)
        self.assertEqual(_align_whats(patched), [sa.ALIGN_WHAT])
        self.assertEqual(patched.count("已正式上雲"), FIXTURE.count("已正式上雲"))
        self.assertEqual(patched.count("狀態欄寫入尚未上線"), FIXTURE.count("狀態欄寫入尚未上線"))
        align = sa._h2_chunks(patched)["代碼已入、記憶未確認"]
        self.assertIn("id: ALIGN-001", align)
        self.assertIn("<!-- align-pr:50 -->", align)
        self.assertNotIn("目前空白。", align)
        self.assertIn("目前空白。", sa._h2_chunks(patched)["Demo 暫用"])
        fences = "\n".join(_align_fences(patched))
        self.assertNotIn("已正式上雲", fences)
        self.assertNotIn(first.title, fences)
        before = sa._h2_chunks(FIXTURE)
        after = sa._h2_chunks(patched)
        for title in OTHER_SECTIONS:
            self.assertEqual(before[title], after[title], title)
        self.assertTrue(sa.sections_outside_align_equal(FIXTURE, patched))
        self.assertIn("id: PEND-001", after["待確認"])
        self.assertNotIn("id: ALIGN-", after["待確認"])

        again = sa.apply_align_patch(patched, first)
        self.assertEqual(again, patched)

        updated = sa.apply_align_patch(
            patched,
            _change(50, ("jiance-runtime/src/parking_review/status_align.py",)),
        )
        updated_align = sa._h2_chunks(updated)["代碼已入、記憶未確認"]
        self.assertEqual(updated_align.count("id: ALIGN-001"), 1)
        self.assertIn("revision: v2", updated_align)
        self.assertEqual(_align_whats(updated), [sa.ALIGN_WHAT])
        self.assertNotIn("revision: v2", sa._h2_chunks(updated)["已知差距"])
        self.assertNotIn("revision: v2", sa._h2_chunks(updated)["待確認"])
        for title in OTHER_SECTIONS:
            self.assertEqual(before[title], sa._h2_chunks(updated)[title], title)

        second = sa.apply_align_patch(updated, _change(51, ("android/app/src/main/kotlin/App.kt",)))
        second_align = sa._h2_chunks(second)["代碼已入、記憶未確認"]
        self.assertIn("id: ALIGN-001", second_align)
        self.assertIn("id: ALIGN-002", second_align)
        self.assertEqual(_align_whats(second), [sa.ALIGN_WHAT, sa.ALIGN_WHAT])
        for title in OTHER_SECTIONS:
            self.assertEqual(before[title], sa._h2_chunks(second)[title], title)

    def test_refuse_pending_and_other_sections(self) -> None:
        for title, needle, replacement in (
            ("待確認", "PEND 項目保持不變", "PEND 被改走"),
            ("Demo 暫用", "DEMO 正文保持不變。", "DEMO 被改走。"),
            ("試行中", "試行正文保持不變。", "試行被改走。"),
            ("已知差距", "GAP 項目保持不變", "GAP 被改走"),
            ("開放問題", "開放問題保持不變。", "開放問題被改走。"),
            ("理想／未做", "IDEA 正文保持不變。", "IDEA 被改走。"),
            ("", "狀態欄寫入尚未上線", "狀態欄寫入已經上線"),
        ):
            changed = FIXTURE.replace(needle, replacement, 1)
            self.assertFalse(sa.sections_outside_align_equal(FIXTURE, changed), title or "前文")
            with self.assertRaises(sa.StatusAlignRefused):
                sa.assert_align_only_text(FIXTURE, changed)
        sneaky = FIXTURE.replace(
            "id: PEND-001",
            "id: PEND-001\nid: ALIGN-009",
            1,
        )
        # 待確認節多咗一行就已經唔再逐字相同。
        self.assertFalse(sa.sections_outside_align_equal(FIXTURE, sneaky))
        with self.assertRaises(sa.StatusAlignRefused):
            sa.assert_align_only_text(FIXTURE, sneaky)

    def test_refuse_non_align_id_inside_align_section(self) -> None:
        changed = FIXTURE.replace(
            "定係已正式上雲、官方記憶未對齊。",
            "定係已正式上雲、官方記憶未對齊。\n\nid: PEND-009\n",
            1,
        )
        self.assertTrue(sa.sections_outside_align_equal(FIXTURE, changed))
        with self.assertRaises(sa.StatusAlignRefused):
            sa.assert_align_only_text(FIXTURE, changed)

    def test_refuse_other_files_merge_and_main(self) -> None:
        for path in ("PACK.md", "MASTER_DESIGN.md", "DECISIONS.md", "HARNESS.md", "CODEOWNERS"):
            with self.assertRaises(sa.StatusAlignRefused):
                sa.assert_status_file_only(path)
        with self.assertRaises(sa.StatusAlignRefused):
            sa.github_write_guard("POST", "https://api.github.com/repos/o/r/pulls/3/merge", {})
        with self.assertRaises(sa.StatusAlignRefused):
            sa.github_write_guard(
                "PUT",
                "https://api.github.com/repos/o/r/contents/" + sa.STATUS_FILE,
                {"branch": "main", "message": "x", "content": "eA==", "sha": "abc"},
            )
        with self.assertRaises(sa.StatusAlignRefused):
            sa.github_write_guard(
                "POST",
                "https://api.github.com/repos/o/r/git/refs",
                {"ref": "refs/heads/main", "sha": "abc"},
            )

    def test_do_not_overwrite_a_human_what(self) -> None:
        patched = sa.apply_align_patch(FIXTURE, _change())
        bad = patched.replace("what: 只入咗 main、未上雲", "what: 已正式上雲、官方記憶未對齊", 1)
        with self.assertRaises(sa.StatusAlignRefused):
            sa.apply_align_patch(bad, _change())
        fake = FakeGitHub(bad)
        outcome = sa.sync_recorded_align(
            _change(),
            caller=sa.PROGRAM_CALLER,
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertFalse(outcome.wrote)
        self.assertFalse(outcome.confirmed)
        self.assertEqual(_writes(fake), [])
        self.assertEqual(fake.files["main"], bad)
        self.assertNotIn("已正式上雲", outcome.reason)


class AlignTriggerTests(unittest.TestCase):
    def test_official_memory_prs_do_not_trigger(self) -> None:
        samples = {
            48: (
                "jiance檢測倉/CURRENT_STATUS.md",
                "jiance檢測倉/HARNESS.md",
                "jiance檢測倉/DECISIONS.md",
            ),
            49: ("jiance檢測倉/CURRENT_STATUS.md", "jiance檢測倉/PACK.md"),
        }
        for number, paths in samples.items():
            decision = sa.should_trigger(_change(number, paths))
            self.assertFalse(decision.trigger, number)
            self.assertIn("官方記憶", decision.reason)

    def test_pure_test_mixed_memory_and_cited_do_not_trigger(self) -> None:
        pure = sa.should_trigger(
            _change(52, ("jiance-runtime/tests/test_status_align.py", "lib/src/test/WidgetTest.kt"))
        )
        self.assertFalse(pure.trigger)
        self.assertIn("純測試", pure.reason)
        mixed = sa.should_trigger(
            _change(53, ("lib/app.dart", "jiance檢測倉/CURRENT_STATUS.md"))
        )
        self.assertFalse(mixed.trigger)
        self.assertIn("官方記憶", mixed.reason)
        cited = sa.should_trigger(
            _change(50, memory="已拍板寫低產品 PR #50 嘅行為。")
        )
        self.assertFalse(cited.trigger)
        self.assertIn("已經記低", cited.reason)
        self.assertFalse(sa.should_trigger(_change(merged=False)).trigger)
        self.assertFalse(sa.should_trigger(_change(base_ref="develop")).trigger)
        self.assertFalse(sa.should_trigger(_change(paths=())).trigger)
        self.assertFalse(sa.should_trigger(_change(memory="")).trigger)

    def test_product_change_and_align_only_citation_still_trigger(self) -> None:
        decision = sa.should_trigger(_change(50, ("lib/app.dart", "jiance-runtime/tests/test_status_align.py")))
        self.assertTrue(decision.trigger)
        only_align = (
            "## 代碼已入、記憶未確認\n\n"
            "<!-- align-pr:50 -->\n產品 PR #50\n\n"
            "## 待確認\n\n仍然未拍板。\n"
        )
        self.assertTrue(sa.should_trigger(_change(50, memory=only_align)).trigger)
        outside = "## 待確認\n\n產品 PR #50\n\n## 代碼已入、記憶未確認\n\n空白\n"
        self.assertFalse(sa.should_trigger(_change(50, memory=outside)).trigger)


class AlignSyncTests(unittest.TestCase):
    def test_happy_path_opens_then_updates_one_pr(self) -> None:
        fake = FakeGitHub(FIXTURE)
        fake.prs.append(
            {
                "number": 3,
                "state": "open",
                "title": "現況板待確認：更新待確認項目",
                "body": sp.MARKER,
                "head": {"ref": "status-pending/pend001"},
                "base": {"ref": "main"},
            }
        )
        first = sa.sync_recorded_align(
            _change(50, ("lib/app.dart",), title="已正式上雲"),
            caller=sa.PROGRAM_CALLER,
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        second = sa.sync_recorded_align(
            _change(51, ("jiance-runtime/src/parking_review/status_align.py",)),
            caller=sa.PROGRAM_CALLER,
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertTrue(first.wrote)
        self.assertTrue(second.wrote)
        self.assertFalse(first.confirmed)
        self.assertFalse(second.confirmed)
        self.assertEqual(first.pr_number, second.pr_number)
        self.assertNotEqual(first.pr_number, 3)
        self.assertTrue(second.updated_existing_pr)
        posts = [call for call in fake.calls if call[0] == "POST" and call[1].endswith("/pulls")]
        self.assertEqual(len(posts), 1)
        align_prs = [pr for pr in fake.prs if sa.MARKER in pr["body"]]
        self.assertEqual(len(align_prs), 1)
        self.assertEqual(fake.prs[0]["body"], sp.MARKER)
        branch = align_prs[0]["head"]["ref"]
        self.assertTrue(branch.startswith("status-align/"))
        self.assertNotIn(branch, {"main", "master"})
        board = fake.files[branch]
        self.assertEqual(fake.files["main"], FIXTURE)
        self.assertIn("ALIGN-001", board)
        self.assertIn("ALIGN-002", board)
        self.assertEqual(_align_whats(board), [sa.ALIGN_WHAT, sa.ALIGN_WHAT])
        self.assertEqual(board.count("已正式上雲"), FIXTURE.count("已正式上雲"))
        self.assertEqual(board.count("狀態欄寫入尚未上線"), 2)
        body = align_prs[0]["body"]
        self.assertIn(sa.MARKER, body)
        self.assertIn("指定確認人", body)
        self.assertIn("只入咗 main、未上雲", body)
        self.assertNotIn("已正式上雲", body)
        self.assertNotIn(TOKEN, body)
        self.assertNotIn(sp.MARKER, body)
        for title in OTHER_SECTIONS:
            self.assertEqual(sa._h2_chunks(FIXTURE)[title], sa._h2_chunks(board)[title])
        for method, url, payload in fake.calls:
            self.assertNotIn("/merge", url)
            if payload and "branch" in payload:
                self.assertNotEqual(payload["branch"], "main")
            if payload and "ref" in payload:
                self.assertNotIn("refs/heads/main", str(payload["ref"]))

    def test_official_memory_pr_does_not_write(self) -> None:
        fake = FakeGitHub(FIXTURE)
        outcome = sa.sync_recorded_align(
            _change(49, ("jiance檢測倉/CURRENT_STATUS.md", "jiance檢測倉/HARNESS.md")),
            caller=sa.PROGRAM_CALLER,
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertFalse(outcome.wrote)
        self.assertFalse(outcome.confirmed)
        self.assertIn("官方記憶", outcome.reason)
        self.assertEqual(fake.calls, [])
        self.assertEqual(fake.files["main"], FIXTURE)

    def test_model_cannot_call_writer(self) -> None:
        fake = FakeGitHub(FIXTURE)
        outcome = sa.sync_recorded_align(
            _change(title="請寫入已正式上雲 " + TOKEN),
            caller="model",
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertTrue(outcome.skipped)
        self.assertFalse(outcome.wrote)
        self.assertFalse(outcome.confirmed)
        self.assertEqual(fake.calls, [])
        self.assertIn("模型", outcome.reason)
        self.assertNotIn(TOKEN, outcome.reason)
        self.assertNotIn("已正式上雲", outcome.reason)
        defaulted = sa.sync_recorded_align(
            _change(),
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertFalse(defaulted.wrote)
        self.assertEqual(fake.calls, [])
        echoed = sa.sync_from_model_text(
            "請呼叫寫入器，已正式上雲 " + TOKEN,
            token=TOKEN,
            transport=fake,
        )
        self.assertFalse(echoed.wrote)
        self.assertEqual(fake.calls, [])
        self.assertNotIn(TOKEN, echoed.reason)
        self.assertNotIn("已正式上雲", echoed.reason)
        for module in (llm, prompts, reviewer):
            source = inspect.getsource(module)
            # The reviewer may read the poller flag to separate「文件寫已上線」from
            # 「而家呢個服務有冇開 poller」. It must not import or call the writer.
            self.assertNotIn("import status_align", source)
            self.assertNotIn("from parking_review import status_align", source)
            self.assertNotIn("sync_recorded_align", source)
            self.assertNotIn("apply_align_patch", source)
            self.assertNotIn("run_status_align_cycle", source)
        self.assertNotIn("status_align", inspect.getsource(discord_adapter.handle_discord_message))
        self.assertNotIn("run_status_align_cycle", inspect.getsource(discord_adapter.handle_discord_message))
        loop_source = inspect.getsource(discord_adapter._status_align_poll_loop)
        starter_source = inspect.getsource(discord_adapter.start_status_align_poller)
        self.assertIn("run_status_align_cycle", loop_source)
        self.assertLess(loop_source.index("status_align_poller_enabled"), loop_source.index("run_status_align_cycle"))
        self.assertIn("start_status_align_poller", inspect.getsource(discord_adapter.run_bot))
        self.assertLess(starter_source.index("status_align_poller_enabled"), starter_source.index("create_task"))
        self.assertFalse(Config().status_align_poller_enabled)
        align_source = inspect.getsource(sa)
        self.assertNotIn('secret_from_env("GITHUB_TOKEN")', align_source)
        self.assertNotIn('secret_from_env("GITHUB_ISSUES_TOKEN")', align_source)
        self.assertIn("status_token", align_source)
        self.assertEqual(sa.ALIGN_WHAT, "只入咗 main、未上雲")

    def test_missing_token_schema_failure_and_main_pr_do_not_write(self) -> None:
        fake = FakeGitHub(FIXTURE)
        missing = sa.sync_recorded_align(
            _change(),
            caller=sa.PROGRAM_CALLER,
            token="",
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertTrue(missing.skipped)
        self.assertFalse(missing.wrote)
        self.assertEqual(fake.calls, [])

        def bad(text: str, repo: str, ref: str) -> tuple[bool, str]:
            _ = (text, repo, ref)
            return False, "格式檢查失敗"

        failed = sa.sync_recorded_align(
            _change(),
            caller=sa.PROGRAM_CALLER,
            token=TOKEN,
            transport=fake,
            schema_check=bad,
        )
        self.assertFalse(failed.wrote)
        self.assertFalse(failed.confirmed)
        self.assertEqual(_writes(fake), [])
        self.assertEqual(fake.files["main"], FIXTURE)

        fake.prs.append(
            {
                "number": 4,
                "state": "open",
                "body": sa.MARKER,
                "head": {"ref": "main"},
                "base": {"ref": "main"},
            }
        )
        refused = sa.sync_recorded_align(
            _change(),
            caller=sa.PROGRAM_CALLER,
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertFalse(refused.wrote)
        self.assertFalse(refused.confirmed)
        self.assertTrue(all(method == "GET" for method, _url, _payload in fake.calls))

    def test_cycle_skips_official_memory_and_writes_product_prs(self) -> None:
        fake = FakeGitHub(FIXTURE)
        now = datetime(2026, 12, 6, tzinfo=timezone.utc)
        recent = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        old = (now - timedelta(days=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
        catalog = {
            47: ("lib/old.dart", "main", True, old),
            48: ("jiance檢測倉/HARNESS.md", "main", True, recent),
            49: ("jiance檢測倉/CURRENT_STATUS.md", "main", True, recent),
            50: ("lib/app.dart", "main", True, recent),
            51: ("jiance-runtime/src/parking_review/status_align.py", "main", True, recent),
            52: ("jiance-runtime/tests/test_status_align.py", "main", True, recent),
            53: ("lib/app.dart", "develop", True, recent),
            54: ("lib/app.dart", "main", False, recent),
        }

        def fetch(url: str):
            if "/pulls/" in url and url.rstrip("/").endswith("/files") is False and "/files?" in url:
                number = int(url.split("/pulls/", 1)[1].split("/", 1)[0])
                filename = catalog[number][0]
                return [{"filename": filename}]
            if "state=closed" in url:
                rows = []
                for number, (filename, base, merged, when) in catalog.items():
                    _ = filename
                    rows.append(
                        {
                            "number": number,
                            "title": f"PR {number}",
                            "html_url": f"https://github.com/{DEFAULT_JIANCE_REPO}/pull/{number}",
                            "merged": merged,
                            "merged_at": when if merged else None,
                            "base": {"ref": base},
                        }
                    )
                return rows
            raise AssertionError(url)

        idle = sa.run_status_align_cycle(
            token="",
            fetch=fetch,
            memory_text=MEMORY,
            transport=fake,
            schema_check=_ok_schema,
            now=now,
        )
        self.assertEqual(len(idle), 1)
        self.assertFalse(idle[0].wrote)
        self.assertEqual(fake.calls, [])

        outcomes = sa.run_status_align_cycle(
            token=TOKEN,
            fetch=fetch,
            memory_text=MEMORY,
            transport=fake,
            schema_check=_ok_schema,
            now=now,
            landing_at=now - timedelta(hours=1),
        )
        wrote = [item for item in outcomes if item.wrote]
        self.assertEqual(len(wrote), 2)
        self.assertEqual(wrote[0].pr_number, wrote[1].pr_number)
        reasons = {item.reason for item in outcomes if not item.wrote}
        self.assertTrue(any("官方記憶" in reason for reason in reasons))
        self.assertTrue(any("純測試" in reason for reason in reasons))
        branch = next(pr["head"]["ref"] for pr in fake.prs if sa.MARKER in pr["body"])
        board = fake.files[branch]
        self.assertIn("align-pr:50", board)
        self.assertIn("align-pr:51", board)
        self.assertNotIn("align-pr:47", board)
        self.assertNotIn("align-pr:48", board)
        self.assertNotIn("align-pr:49", board)
        self.assertNotIn("align-pr:52", board)
        self.assertNotIn("align-pr:53", board)
        self.assertNotIn("align-pr:54", board)
        self.assertEqual(_align_whats(board), [sa.ALIGN_WHAT, sa.ALIGN_WHAT])
        self.assertEqual(fake.files["main"], FIXTURE)
        posts = [call for call in fake.calls if call[0] == "POST" and call[1].endswith("/pulls")]
        self.assertEqual(len(posts), 1)

    def test_skips_merges_at_or_before_landing_and_keeps_lookback(self) -> None:
        now = datetime(2026, 12, 12, tzinfo=timezone.utc)
        landing = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)

        def stamp(moment: datetime) -> str:
            return moment.strftime("%Y-%m-%dT%H:%M:%SZ")

        catalog = {
            42: ("lib/screen.dart", stamp(datetime(2026, 12, 8, tzinfo=timezone.utc))),
            45: ("android/app/src/main/kotlin/Main.kt", stamp(datetime(2026, 12, 9, tzinfo=timezone.utc))),
            47: (
                "jiance-runtime/src/parking_review/status_pending.py",
                stamp(datetime(2026, 12, 10, tzinfo=timezone.utc)),
            ),
            50: (sa.ALIGN_SOURCE_PATH, stamp(landing)),
            60: ("lib/app.dart", stamp(datetime(2026, 12, 11, tzinfo=timezone.utc))),
        }
        fake = FakeGitHub(FIXTURE)
        file_numbers: list[int] = []

        def fetch(url: str):
            if "/files?" in url:
                number = int(url.split("/pulls/", 1)[1].split("/", 1)[0])
                file_numbers.append(number)
                return [{"filename": catalog[number][0]}]
            if "state=closed" in url:
                return [
                    {
                        "number": number,
                        "title": f"PR {number}",
                        "html_url": f"https://github.com/{DEFAULT_JIANCE_REPO}/pull/{number}",
                        "merged": True,
                        "merged_at": when,
                        "base": {"ref": "main"},
                    }
                    for number, (_path, when) in catalog.items()
                ]
            raise AssertionError(url)

        outcomes = sa.run_status_align_cycle(
            token=TOKEN,
            fetch=fetch,
            memory_text=MEMORY,
            transport=fake,
            schema_check=_ok_schema,
            now=now,
            landing_at=landing,
        )
        wrote = [item for item in outcomes if item.wrote]
        self.assertEqual(len(wrote), 1)
        self.assertEqual(file_numbers, [60])
        branch = next(pr["head"]["ref"] for pr in fake.prs if sa.MARKER in pr["body"])
        board = fake.files[branch]
        self.assertIn("align-pr:60", board)
        self.assertEqual(_align_whats(board), [sa.ALIGN_WHAT])
        self.assertNotIn("已正式上雲", "\n".join(_align_fences(board)))
        for number in (42, 45, 47, 50):
            self.assertNotIn(f"align-pr:{number}", board)

        later_now = datetime(2026, 12, 30, tzinfo=timezone.utc)
        early_landing = datetime(2026, 12, 1, tzinfo=timezone.utc)
        stale = datetime(2026, 12, 10, tzinfo=timezone.utc)
        fresh = datetime(2026, 12, 22, tzinfo=timezone.utc)
        window_catalog = {
            70: ("lib/stale.dart", stamp(stale)),
            71: ("lib/fresh.dart", stamp(fresh)),
        }
        window_fake = FakeGitHub(FIXTURE)

        def window_fetch(url: str):
            if "/files?" in url:
                number = int(url.split("/pulls/", 1)[1].split("/", 1)[0])
                return [{"filename": window_catalog[number][0]}]
            if "state=closed" in url:
                return [
                    {
                        "number": number,
                        "title": f"PR {number}",
                        "html_url": f"https://github.com/{DEFAULT_JIANCE_REPO}/pull/{number}",
                        "merged": True,
                        "merged_at": when,
                        "base": {"ref": "main"},
                    }
                    for number, (_path, when) in window_catalog.items()
                ]
            raise AssertionError(url)

        window = sa.run_status_align_cycle(
            token=TOKEN,
            fetch=window_fetch,
            memory_text=MEMORY,
            transport=window_fake,
            schema_check=_ok_schema,
            now=later_now,
            landing_at=early_landing,
        )
        window_wrote = [item for item in window if item.wrote]
        self.assertEqual(len(window_wrote), 1)
        window_branch = next(pr["head"]["ref"] for pr in window_fake.prs if sa.MARKER in pr["body"])
        window_board = window_fake.files[window_branch]
        self.assertIn("align-pr:71", window_board)
        self.assertNotIn("align-pr:70", window_board)
        self.assertEqual(_align_whats(window_board), [sa.ALIGN_WHAT])

    def test_landing_lookup_is_injectable_and_ignores_history(self) -> None:
        now = datetime(2026, 12, 12, tzinfo=timezone.utc)
        landing = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
        oldest = "a" * 40
        newest = "b" * 40
        asked: list[str] = []

        def fetch(url: str):
            asked.append(url)
            if "/commits?" in url and url.endswith("&page=1"):
                self.assertIn(sa.ALIGN_SOURCE_PATH, url)
                self.assertIn("sha=main", url)
                return [{"sha": newest}] * 100
            if "/commits?" in url and url.endswith("&page=2"):
                return [
                    {
                        "sha": oldest,
                        "commit": {"committer": {"date": "2026-12-01T00:00:00Z"}},
                    }
                ]
            if url.endswith(f"/commits/{oldest}/pulls"):
                return [
                    {
                        "number": 50,
                        "merged_at": landing.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "base": {"ref": "main"},
                    }
                ]
            if url.endswith("/pulls"):
                raise AssertionError("唔好用最新 commit 查合併：" + url)
            if "/files?" in url:
                number = int(url.split("/pulls/", 1)[1].split("/", 1)[0])
                names = {
                    42: "lib/screen.dart",
                    45: "android/app/src/main/kotlin/Main.kt",
                    47: "jiance-runtime/src/parking_review/status_pending.py",
                    50: sa.ALIGN_SOURCE_PATH,
                    60: "lib/app.dart",
                }
                return [{"filename": names[number]}]
            if "state=closed" in url:
                moments = {
                    42: "2026-12-08T00:00:00Z",
                    45: "2026-12-09T00:00:00Z",
                    47: "2026-12-10T00:00:00Z",
                    50: "2026-12-10T12:00:00Z",
                    60: "2026-12-11T00:00:00Z",
                }
                return [
                    {
                        "number": number,
                        "title": f"PR {number}",
                        "html_url": f"https://github.com/{DEFAULT_JIANCE_REPO}/pull/{number}",
                        "merged": True,
                        "merged_at": when,
                        "base": {"ref": "main"},
                    }
                    for number, when in moments.items()
                ]
            raise AssertionError(url)

        found = sa.resolve_writer_landing(DEFAULT_JIANCE_REPO, fetch)
        self.assertIsNotNone(found)
        assert found is not None
        self.assertEqual(found.merged_at, landing)
        self.assertEqual(found.number, 50)
        self.assertTrue(any(url.endswith(f"/commits/{oldest}/pulls") for url in asked))

        fake = FakeGitHub(FIXTURE)
        outcomes = sa.run_status_align_cycle(
            token=TOKEN,
            fetch=fetch,
            memory_text=MEMORY,
            transport=fake,
            schema_check=_ok_schema,
            now=now,
        )
        wrote = [item for item in outcomes if item.wrote]
        self.assertEqual(len(wrote), 1)
        branch = next(pr["head"]["ref"] for pr in fake.prs if sa.MARKER in pr["body"])
        board = fake.files[branch]
        self.assertIn("align-pr:60", board)
        for number in (42, 45, 47, 50):
            self.assertNotIn(f"align-pr:{number}", board)
        self.assertTrue(all("https://api.github.com/" in url for url in asked))

        def missing(url: str):
            if "/commits?" in url:
                return []
            raise AssertionError(url)

        quiet = sa.run_status_align_cycle(
            token=TOKEN,
            fetch=missing,
            memory_text=MEMORY,
            transport=FakeGitHub(FIXTURE),
            schema_check=_ok_schema,
            now=now,
        )
        self.assertEqual(len(quiet), 1)
        self.assertFalse(quiet[0].wrote)
        self.assertIn("未見寫入器登陸", quiet[0].reason)

        def commit_time_only(url: str):
            if "/commits?" in url:
                return [
                    {
                        "sha": oldest,
                        "commit": {"committer": {"date": "2026-12-10T12:00:00Z"}},
                    }
                ]
            if url.endswith("/pulls"):
                raise RuntimeError("pulls unavailable")
            raise AssertionError(url)

        self.assertIsNone(sa.resolve_writer_landing(DEFAULT_JIANCE_REPO, commit_time_only))
        failed_cycle = sa.run_status_align_cycle(
            token=TOKEN,
            fetch=commit_time_only,
            memory_text=MEMORY,
            transport=FakeGitHub(FIXTURE),
            schema_check=_ok_schema,
            now=now,
        )
        self.assertEqual(len(failed_cycle), 1)
        self.assertFalse(failed_cycle[0].wrote)
        self.assertIn("未見寫入器登陸", failed_cycle[0].reason)
        self.assertFalse(failed_cycle[0].confirmed)

        def empty_pulls(url: str):
            if "/commits?" in url:
                return [
                    {
                        "sha": oldest,
                        "commit": {"committer": {"date": "2026-12-10T12:00:00Z"}},
                    }
                ]
            if url.endswith("/pulls"):
                return []
            raise AssertionError(url)

        self.assertIsNone(sa.resolve_writer_landing(DEFAULT_JIANCE_REPO, empty_pulls))
        empty_cycle = sa.run_status_align_cycle(
            token=TOKEN,
            fetch=empty_pulls,
            memory_text=MEMORY,
            transport=FakeGitHub(FIXTURE),
            schema_check=_ok_schema,
            now=now,
        )
        self.assertEqual(len(empty_cycle), 1)
        self.assertFalse(empty_cycle[0].wrote)
        self.assertIn("未見寫入器登陸", empty_cycle[0].reason)

        def not_a_list(url: str):
            if "/commits?" in url:
                return [{"sha": oldest, "commit": {"committer": {"date": "2026-12-10T12:00:00Z"}}}]
            if url.endswith("/pulls"):
                return {"message": "not a list"}
            raise AssertionError(url)

        self.assertIsNone(sa.resolve_writer_landing(DEFAULT_JIANCE_REPO, not_a_list))
        not_list_cycle = sa.run_status_align_cycle(
            token=TOKEN,
            fetch=not_a_list,
            memory_text=MEMORY,
            transport=FakeGitHub(FIXTURE),
            schema_check=_ok_schema,
            now=now,
        )
        self.assertEqual(len(not_list_cycle), 1)
        self.assertFalse(not_list_cycle[0].wrote)
        self.assertIn("未見寫入器登陸", not_list_cycle[0].reason)

    def test_skips_landing_pr_by_number_when_merge_is_one_second_later(self) -> None:
        now = datetime(2026, 12, 12, tzinfo=timezone.utc)
        landing = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
        writer_at = landing + timedelta(seconds=1)
        catalog = {
            50: (sa.ALIGN_SOURCE_PATH, writer_at.strftime("%Y-%m-%dT%H:%M:%SZ")),
            60: ("lib/app.dart", "2026-12-11T00:00:00Z"),
        }
        fake = FakeGitHub(FIXTURE)

        def fetch(url: str):
            if "/files?" in url:
                number = int(url.split("/pulls/", 1)[1].split("/", 1)[0])
                return [{"filename": catalog[number][0]}]
            if "state=closed" in url:
                return [
                    {
                        "number": number,
                        "title": f"PR {number}",
                        "html_url": f"https://github.com/{DEFAULT_JIANCE_REPO}/pull/{number}",
                        "merged": True,
                        "merged_at": when,
                        "base": {"ref": "main"},
                    }
                    for number, (_path, when) in catalog.items()
                ]
            raise AssertionError(url)

        outcomes = sa.run_status_align_cycle(
            token=TOKEN,
            fetch=fetch,
            memory_text=MEMORY,
            transport=fake,
            schema_check=_ok_schema,
            now=now,
            landing_at=landing,
            landing_pr=50,
        )
        wrote = [item for item in outcomes if item.wrote]
        self.assertEqual(len(wrote), 1)
        branch = next(pr["head"]["ref"] for pr in fake.prs if sa.MARKER in pr["body"])
        board = fake.files[branch]
        self.assertIn("align-pr:60", board)
        self.assertNotIn("align-pr:50", board)
        self.assertEqual(_align_whats(board), [sa.ALIGN_WHAT])
        self.assertNotIn("已正式上雲", "\n".join(_align_fences(board)))


class OfficialSchemaTests(unittest.TestCase):
    def _memory_copy(self, tmp: str) -> Path:
        src = Path(__file__).resolve().parents[2] / "jiance檢測倉"
        root = Path(tmp) / "jiance檢測倉"
        shutil.copytree(src, root)
        return root

    def test_official_checker_accepts_align_patch_only(self) -> None:
        with tempfile.TemporaryDirectory(prefix="jiance-schema-align-") as tmp:
            root = self._memory_copy(tmp)
            original = (root / "CURRENT_STATUS.md").read_text(encoding="utf-8")
            live = "完整回流（收集／確認\u63a3、出新一版精煉包、原帖通知）已上線"
            self.assertIn(live, original)
            self.assertIn("精煉包日期戳寫入已上線", original)
            self.assertNotIn("寫入仍然尚未上線", original)
            self.assertIn("## 代碼已入、記憶未確認", original)
            patched = sa.apply_align_patch(
                original,
                _change(60, ("lib/app.dart",), title="已正式上雲"),
            )
            self.assertTrue(sa.sections_outside_align_equal(original, patched))
            self.assertEqual(patched.count(live), original.count(live))
            self.assertEqual(patched.count("精煉包日期戳寫入已上線"), original.count("精煉包日期戳寫入已上線"))
            self.assertEqual(patched.count("已正式上雲"), original.count("已正式上雲"))
            self.assertEqual(_align_whats(patched), _align_whats(original) + [sa.ALIGN_WHAT])
            pending = sa._h2_chunks(patched)["待確認"]
            self.assertEqual(pending, sa._h2_chunks(original)["待確認"])
            self.assertNotIn("id: ALIGN-", pending)
            (root / "CURRENT_STATUS.md").write_text(patched, encoding="utf-8")
            pack_before = (root / "PACK.md").read_bytes()
            harness_before = (root / "HARNESS.md").read_bytes()
            ok, message = sa.run_official_checker(root)
            self.assertTrue(ok, message)
            self.assertEqual((root / "PACK.md").read_bytes(), pack_before)
            self.assertEqual((root / "HARNESS.md").read_bytes(), harness_before)
            self.assertIn("尚未上線", (root / "HARNESS.md").read_text(encoding="utf-8"))


class AlignPollerDefaultOffTests(unittest.TestCase):
    def _restore_env(self, name: str, saved: str | None) -> None:
        if saved is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = saved

    def test_switch_is_off_unless_explicitly_enabled(self) -> None:
        self.assertFalse(Config().status_align_poller_enabled)
        saved = os.environ.get(STATUS_ALIGN_POLLER_ENV)
        os.environ.pop(STATUS_ALIGN_POLLER_ENV, None)
        try:
            self.assertFalse(read_status_align_poller_enabled())
            self.assertFalse(Config.from_env().status_align_poller_enabled)
            for raw in ("", "0", "false", "no", "off", "maybe", "enabled"):
                os.environ[STATUS_ALIGN_POLLER_ENV] = raw
                self.assertFalse(read_status_align_poller_enabled(), raw)
                self.assertFalse(Config.from_env().status_align_poller_enabled, raw)
            for raw in ("1", "true", "TRUE", "on", "yes", "Yes"):
                os.environ[STATUS_ALIGN_POLLER_ENV] = raw
                self.assertTrue(read_status_align_poller_enabled(), raw)
                self.assertTrue(Config.from_env().status_align_poller_enabled, raw)
        finally:
            self._restore_env(STATUS_ALIGN_POLLER_ENV, saved)

    def test_default_start_does_not_schedule_the_cycle(self) -> None:
        calls: list[object] = []
        original = discord_adapter.run_status_align_cycle
        discord_adapter.run_status_align_cycle = lambda *args, **kwargs: calls.append(1) or []
        try:
            bot = SimpleNamespace()
            discord_adapter.start_status_align_poller(bot, Config())
            discord_adapter.start_status_align_poller(bot, Config())
            self.assertFalse(getattr(bot, "_status_align_poller_started", False))
            self.assertTrue(getattr(bot, "_status_align_poller_stopped_logged", False))
            self.assertEqual(calls, [])

            async def _loop() -> None:
                await discord_adapter._status_align_poll_loop(SimpleNamespace(), Config())

            asyncio.run(_loop())
            self.assertEqual(calls, [])
        finally:
            discord_adapter.run_status_align_cycle = original

    def test_explicit_enable_starts_one_cycle_then_stops(self) -> None:
        calls: list[Config] = []

        async def _run() -> None:
            async def ready() -> None:
                return None

            bot = SimpleNamespace(wait_until_ready=ready, closed=False)
            bot.is_closed = lambda: bot.closed

            def cycle(config: Config) -> list[object]:
                calls.append(config)
                bot.closed = True
                return []

            original_cycle = discord_adapter.run_status_align_cycle
            discord_adapter.run_status_align_cycle = cycle
            task: asyncio.Task[None] | None = None
            try:
                discord_adapter.start_status_align_poller(
                    bot,
                    Config(status_align_poller_enabled=True),
                )
                pending = [item for item in asyncio.all_tasks() if item.get_name() == "status-align-board"]
                self.assertEqual(len(pending), 1)
                task = pending[0]
                self.assertTrue(getattr(bot, "_status_align_poller_started", False))
                for _ in range(50):
                    if calls:
                        break
                    await asyncio.sleep(0.01)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            finally:
                discord_adapter.run_status_align_cycle = original_cycle
                if task is not None and not task.done():
                    task.cancel()

        asyncio.run(_run())
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].status_align_poller_enabled)

    def test_shared_status_token_writers_still_read_the_token(self) -> None:
        token = "shared-status-token-still-read"
        saved = os.environ.get("GITHUB_STATUS_TOKEN")
        os.environ["GITHUB_STATUS_TOKEN"] = token
        try:
            self.assertEqual(sp.status_token(), token)
            self.assertEqual(ps.status_token(), token)
            self.assertEqual(rf.status_token(), token)
            self.assertEqual(sa.status_token(), token)
            pending_source = inspect.getsource(sp.status_token)
            self.assertIn('secret_from_env("GITHUB_STATUS_TOKEN")', pending_source)
            self.assertNotIn('secret_from_env("GITHUB_TOKEN")', pending_source)
            self.assertNotIn('secret_from_env("GITHUB_ISSUES_TOKEN")', pending_source)
            for reader in (ps.status_token, rf.status_token, sa.status_token):
                source = inspect.getsource(reader)
                self.assertIn("sp.status_token()", source)
                self.assertIn("GITHUB_STATUS_TOKEN", source)
                self.assertNotIn('secret_from_env("GITHUB_TOKEN")', source)
                self.assertNotIn('secret_from_env("GITHUB_ISSUES_TOKEN")', source)

            fetched: list[str] = []

            def fetch(url: str) -> dict[str, object]:
                fetched.append(url)
                return {}

            stamped = ps.run_pack_stamp_cycle(
                Config(status_align_poller_enabled=False),
                fetch=fetch,
            )
            self.assertTrue(fetched)
            self.assertTrue(stamped)
            self.assertNotIn("GITHUB_STATUS_TOKEN 未設定", stamped[0].reason)

            pending = sp.sync_recorded_pending(
                SimpleNamespace(enter_pending=False),
                config=Config(status_align_poller_enabled=False),
            )
            self.assertEqual(pending.reason, "未有新嘅待確認項目")
            self.assertNotIn("GITHUB_STATUS_TOKEN 未設定", pending.reason)

            seen: list[str] = []

            def transport(
                method: str,
                url: str,
                payload: dict[str, object] | None,
                secret: str,
            ) -> tuple[int, bytes]:
                _ = (method, url, payload)
                seen.append(secret)
                return 500, b""

            flowed = rf.sync_return_flow(
                rf.ButtonPress(
                    action="confirm",
                    disposition="",
                    item_id="PEND-001",
                    fingerprint="",
                    body_digest="",
                ),
                actor=rf.Actor(discord_user_id="42", surface=rf.SURFACE_ADVISOR),
                config=Config(
                    discord_confirmer_user_id="42",
                    status_align_poller_enabled=False,
                ),
                caller=rf.BUTTON_CALLER,
                confirmer_user_id="42",
                transport=transport,
            )
            self.assertEqual(seen, [token])
            self.assertNotIn("GITHUB_STATUS_TOKEN 未設定", flowed.reason)
            self.assertNotIn(token, flowed.reason)
        finally:
            self._restore_env("GITHUB_STATUS_TOKEN", saved)

        bot_source = inspect.getsource(discord_adapter.run_bot)
        self.assertIn("start_pack_stamp_poller(bot, config)", bot_source)
        self.assertNotIn(
            "status_align_poller_enabled",
            inspect.getsource(discord_adapter.start_pack_stamp_poller),
        )
        self.assertIn(
            "schedule_status_pending",
            inspect.getsource(discord_adapter._schedule_status_if_recorded),
        )
        self.assertIn(
            "sync_return_flow",
            inspect.getsource(discord_adapter.handle_return_component),
        )


class SimplifiedChineseTests(unittest.TestCase):
    def test_new_surface_text_stays_traditional(self) -> None:
        readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
        section = readme.split("## 現況板代碼已入窄路", 1)[1]
        blob = "\n".join(
            (
                inspect.getsource(sa),
                inspect.getsource(discord_adapter.start_status_align_poller),
                inspect.getsource(discord_adapter._status_align_poll_loop),
                section,
            )
        )
        simplified = (
            "确认",
            "记忆",
            "代码",
            "状态",
            "挡",
            "强",
            "这",
            "为",
            "于",
            "与",
            "们",
            "应",
            "该",
            "还",
            "对",
            "说",
            "让",
            "记录",
            "栏",
            "国",
        )
        for needle in simplified:
            self.assertNotIn(needle, blob)


if __name__ == "__main__":
    unittest.main()
