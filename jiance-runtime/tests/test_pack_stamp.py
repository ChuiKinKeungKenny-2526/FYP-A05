"""精煉包日期戳窄路測試。唔會推送或合併產品倉 main。"""

from __future__ import annotations

import base64
import inspect
import json
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from parking_review import discord_adapter
from parking_review import llm
from parking_review import prompts
from parking_review import reviewer
from parking_review import pack_stamp as ps
from parking_review import status_pending as sp
from parking_review.config import DEFAULT_JIANCE_REPO


PREFIX = "jiance檢測倉"
CONFIRMER = "ChuiKinKeungKenny-2526"
TOKEN = "ghp_SUPERSECRETVALUE"
OWNERS = frozenset({CONFIRMER})

FIXTURE = """# 精煉包

```pack-meta
pack_version: PACK-v1.5
issued_on: "2026-11-30"
required_files:
  - README.md
  - PACK.md
  - CODEOWNERS
```

**現行版本：PACK-v1.5**（2026-11-30）  

歷史日期 2026-11-30 要留低。精煉包版本戳寫入仍然尚未上線。

## 硬規則（必須寫喺精煉包入面，唔好只靠另開長文）

1. 硬規則正文保持不變，2026-11-30 唔好改。
"""


def _change(
    number: int = 70,
    paths: tuple[str, ...] = (f"{PREFIX}/MASTER_DESIGN.md",),
    when: datetime | None = None,
    login: str = CONFIRMER,
    patch: str | None = None,
    missing: bool = False,
    base: str = "main",
    merged: bool = True,
) -> ps.OfficialMemoryChange:
    moment = when or datetime(2026, 12, 5, 2, 0, tzinfo=timezone.utc)
    return ps.OfficialMemoryChange(
        number=number,
        title=f"官方記憶 #{number}",
        html_url=f"https://github.com/{DEFAULT_JIANCE_REPO}/pull/{number}",
        paths=tuple(paths),
        merged_at=moment,
        merged_by=login,
        base_ref=base,
        merged=merged,
        pack_patch=patch,
        pack_patch_missing=missing,
    )


def _hard_patch(old: str = "舊硬規則。", new: str = "新硬規則。") -> str:
    return f"@@ -1 +1 @@\n-{old}\n+{new}\n"


def _stamp_patch(old: str = "2026-11-30", new: str = "2026-12-06") -> str:
    return (
        "@@ -1,2 +1,2 @@\n"
        f'-issued_on: "{old}"\n'
        f'+issued_on: "{new}"\n'
        f"-**現行版本：PACK-v1.5**（{old}）\n"
        f"+**現行版本：PACK-v1.5**（{new}）\n"
    )


def _versions(text: str) -> tuple[str, str]:
    return ps._pack_versions(text)


def _ok_schema(text: str, repo: str, ref: str) -> tuple[bool, str]:
    _ = (repo, ref)
    if "pack_version: PACK-v1.5" not in text:
        return False, "pack_version 被改"
    if "PACK-v1.6" in text:
        return False, "升咗版本"
    if "硬規則正文保持不變" not in text and "硬規則正文保持不變" not in FIXTURE:
        return False, "硬規則唔見"
    if "required_files:" not in text:
        return False, "required_files 唔見"
    if 'issued_on: "' not in text:
        return False, "issued_on 唔見"
    return True, "格式檢查通過"


class FakeGitHub:
    def __init__(self, pack: str) -> None:
        self.files = {"main": pack}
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
        pack_suffix = "/contents/" + ps.PACK_PATH
        if method == "GET" and decoded.endswith(pack_suffix):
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
        if method == "PUT" and decoded.endswith(pack_suffix):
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


class ApplyTests(unittest.TestCase):
    def test_only_dates_change_and_version_stays(self) -> None:
        patched = ps.apply_pack_stamp(FIXTURE, "2026-12-07")
        self.assertEqual(_versions(patched), ("PACK-v1.5", "PACK-v1.5"))
        self.assertEqual(ps._version_tokens(patched), ps._version_tokens(FIXTURE))
        self.assertNotIn("PACK-v1.6", patched)
        self.assertIn('issued_on: "2026-12-07"', patched)
        self.assertIn("**現行版本：PACK-v1.5**（2026-12-07）", patched)
        self.assertNotIn('issued_on: "2026-11-30"', patched)
        self.assertIn("歷史日期 2026-11-30 要留低。", patched)
        self.assertEqual(patched.count("精煉包版本戳寫入仍然尚未上線"), 1)
        self.assertNotIn("精煉包版本戳寫入已經上線", patched)
        self.assertNotIn("精煉包版本戳寫入已上線", patched)
        self.assertEqual(ps._hard_rules(patched), ps._hard_rules(FIXTURE))
        self.assertIn("2026-11-30 唔好改", ps._hard_rules(patched))
        self.assertEqual(ps._required_files(patched), ps._required_files(FIXTURE))
        self.assertEqual(ps._mask_stamp_dates(patched), ps._mask_stamp_dates(FIXTURE))
        again = ps.apply_pack_stamp(patched, "2026-12-07")
        self.assertEqual(again, patched)

    def test_refuse_other_edits(self) -> None:
        patched = ps.apply_pack_stamp(FIXTURE, "2026-12-07")
        hard = patched.replace("硬規則正文保持不變", "硬規則被改走", 1)
        with self.assertRaises(ps.PackStampRefused):
            ps.assert_pack_stamp_only(FIXTURE, hard)
        required = patched.replace("  - CODEOWNERS\n", "  - CODEOWNERS\n  - EXTRA.md\n", 1)
        with self.assertRaises(ps.PackStampRefused):
            ps.assert_pack_stamp_only(FIXTURE, required)
        bumped = patched.replace("PACK-v1.5", "PACK-v1.6")
        with self.assertRaises(ps.PackStampRefused):
            ps.assert_pack_stamp_only(FIXTURE, bumped)
        self.assertIn("拒絕改 pack_version", str(ps.PackStampRefused("拒絕改 pack_version")))
        doubled = FIXTURE.replace(
            'issued_on: "2026-11-30"',
            'issued_on: "2026-11-30"\nissued_on: "2026-11-30"',
            1,
        )
        with self.assertRaises(ps.PackStampRefused):
            ps.apply_pack_stamp(doubled, "2026-12-07")

    def test_real_pack_keeps_version_and_hard_rules(self) -> None:
        original = Path(__file__).resolve().parents[2].joinpath("jiance檢測倉", "PACK.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("pack_version: PACK-v1.5", original)
        self.assertIn("**現行版本：PACK-v1.5**（2026-12-07）", original)
        self.assertIn('issued_on: "2026-12-07"', original)
        patched = ps.apply_pack_stamp(original, "2026-12-07")
        self.assertEqual(ps._pack_versions(patched), ps._pack_versions(original))
        self.assertEqual(ps._version_tokens(patched), ps._version_tokens(original))
        self.assertEqual(ps._hard_rules(patched), ps._hard_rules(original))
        self.assertEqual(ps._required_files(patched), ps._required_files(original))
        self.assertIn('issued_on: "2026-12-07"', patched)
        self.assertIn("**現行版本：PACK-v1.5**（2026-12-07）", patched)
        self.assertIn("2026-11-30 歷史 apply", patched)
        self.assertIn("2026-11-30 嗰次滾動只係歷史", patched)
        self.assertEqual(patched.count("PACK-v1.5"), original.count("PACK-v1.5"))
        self.assertNotIn("PACK-v1.6", patched)


class ClassifyTests(unittest.TestCase):
    def _kind(self, change: ps.OfficialMemoryChange) -> str:
        return ps.classify_change(change, confirmers=OWNERS).kind

    def test_triggers(self) -> None:
        for paths in (
            (f"{PREFIX}/MASTER_DESIGN.md",),
            (f"{PREFIX}/EDGE_CASES.md",),
            (f"{PREFIX}/DECISIONS.md",),
            (f"{PREFIX}/HARNESS.md",),
            (f"{PREFIX}/DISCORD_USAGE.md",),
            (f"{PREFIX}/REPLY_REFS.md",),
            (f"{PREFIX}/README.md",),
            (f"{PREFIX}/CODEOWNERS",),
            (f"{PREFIX}/scripts/check_memory_schema.py",),
            (f"{PREFIX}/CURRENT_STATUS.md", f"{PREFIX}/DECISIONS.md"),
        ):
            self.assertEqual(self._kind(_change(paths=paths)), "substantive", paths)
        pack_cases = (
            _hard_patch(),
            "@@\n-  - CODEOWNERS\n+  - CODEOWNERS\n+  - EXTRA.md\n",
            "@@\n-呢份係短地圖。\n+呢份係短地圖，加咗一句。\n",
            "@@\n-pack_version: PACK-v1.5\n+pack_version: PACK-v1.6\n",
        )
        for patch in pack_cases:
            change = _change(paths=(f"{PREFIX}/PACK.md",), patch=patch)
            self.assertEqual(self._kind(change), "substantive", patch)

    def test_skips(self) -> None:
        status = _change(paths=(f"{PREFIX}/CURRENT_STATUS.md",))
        self.assertEqual(self._kind(status), "ignore")
        self.assertIn("現況板", ps.classify_change(status, confirmers=OWNERS).reason)
        runtime_readme = _change(paths=("jiance-runtime/README.md",))
        self.assertEqual(self._kind(runtime_readme), "ignore")
        root_readme = _change(paths=("README.md",))
        self.assertEqual(self._kind(root_readme), "ignore")
        root_owners = _change(paths=(".github/CODEOWNERS",))
        self.assertEqual(self._kind(root_owners), "ignore")
        stamp_only = _change(paths=(f"{PREFIX}/PACK.md",), patch=_stamp_patch())
        self.assertEqual(self._kind(stamp_only), "stamp_only")
        owned = _change(
            paths=(f"{PREFIX}/PACK.md", f"{PREFIX}/MASTER_DESIGN.md"),
            patch=_stamp_patch() + _hard_patch(),
        )
        decision = ps.classify_change(owned, confirmers=OWNERS)
        self.assertEqual(decision.kind, "stamp_owned")
        self.assertIn("自己改咗", decision.reason)
        self.assertEqual(
            self._kind(_change(paths=("lib/app.dart", f"{PREFIX}/MASTER_DESIGN.md"))),
            "ignore",
        )
        self.assertEqual(self._kind(_change(login="someone-else")), "ignore")
        self.assertEqual(self._kind(_change(login="")), "ignore")
        self.assertEqual(self._kind(_change(merged=False)), "ignore")
        self.assertEqual(self._kind(_change(base="develop")), "ignore")
        self.assertEqual(self._kind(_change(paths=())), "ignore")
        missing = _change(paths=(f"{PREFIX}/PACK.md",), patch=None, missing=True)
        self.assertEqual(self._kind(missing), "ignore")
        self.assertIn("睇唔到精煉包", ps.classify_change(missing, confirmers=OWNERS).reason)
        self.assertEqual(
            ps.classify_change(_change(login=CONFIRMER.lower()), confirmers=OWNERS).kind,
            "substantive",
        )


class HongKongDateTests(unittest.TestCase):
    def test_uses_hong_kong_calendar_not_utc_date(self) -> None:
        late = datetime(2026, 12, 6, 16, 30, tzinfo=timezone.utc)
        early = datetime(2026, 12, 6, 15, 59, tzinfo=timezone.utc)
        self.assertEqual(ps.hong_kong_date(late), "2026-12-07")
        self.assertEqual(ps.hong_kong_date(early), "2026-12-06")
        chosen, _notes = ps.choose_stamp_update([_change(when=late)], confirmers=OWNERS)
        self.assertIsNotNone(chosen)
        assert chosen is not None
        self.assertEqual(chosen.issued_on, "2026-12-07")
        self.assertNotEqual(chosen.issued_on, late.date().isoformat())

    def test_latest_substantive_wins_and_owned_stamp_blocks(self) -> None:
        older = _change(number=70, when=datetime(2026, 12, 3, 1, 0, tzinfo=timezone.utc))
        newer = _change(
            number=71,
            paths=(f"{PREFIX}/EDGE_CASES.md",),
            when=datetime(2026, 12, 6, 16, 30, tzinfo=timezone.utc),
        )
        chosen, _notes = ps.choose_stamp_update([newer, older], confirmers=OWNERS)
        assert chosen is not None
        self.assertEqual(chosen.pr_number, 71)
        self.assertEqual(chosen.issued_on, "2026-12-07")
        owned = _change(
            number=72,
            paths=(f"{PREFIX}/PACK.md",),
            when=datetime(2026, 12, 6, 18, 0, tzinfo=timezone.utc),
            patch=_stamp_patch() + _hard_patch(),
        )
        blocked, notes = ps.choose_stamp_update([older, newer, owned], confirmers=OWNERS)
        self.assertIsNone(blocked)
        self.assertTrue(any(item.kind == "stamp_owned" for item in notes))
        stamp_only = _change(
            number=73,
            paths=(f"{PREFIX}/PACK.md",),
            when=datetime(2026, 12, 8, 1, 0, tzinfo=timezone.utc),
            patch=_stamp_patch(),
        )
        still, _notes = ps.choose_stamp_update([older, stamp_only], confirmers=OWNERS)
        assert still is not None
        self.assertEqual(still.pr_number, 70)
        self.assertEqual(still.issued_on, "2026-12-03")


class GuardTests(unittest.TestCase):
    def test_refuse_main_merge_and_other_files(self) -> None:
        for ref in ("main", "master", "refs/heads/main"):
            with self.assertRaises(ps.PackStampRefused):
                ps.github_write_guard(
                    "PUT",
                    "https://api.github.com/repos/o/r/contents/" + ps.PACK_PATH,
                    {"branch": ref, "message": "x", "content": "eA==", "sha": "abc"},
                )
        with self.assertRaises(ps.PackStampRefused):
            ps.github_write_guard("POST", "https://api.github.com/repos/o/r/pulls/3/merge", {})
        with self.assertRaises(ps.PackStampRefused):
            ps.github_write_guard(
                "POST",
                "https://api.github.com/repos/o/r/git/refs",
                {"ref": "refs/heads/main", "sha": "abc"},
            )
        for path in (
            f"{PREFIX}/CODEOWNERS",
            f"{PREFIX}/CURRENT_STATUS.md",
            f"{PREFIX}/MASTER_DESIGN.md",
            f"{PREFIX}/HARNESS.md",
            "CODEOWNERS",
        ):
            with self.assertRaises(ps.PackStampRefused) as caught:
                ps.assert_pack_only(path)
            if path.endswith("CODEOWNERS"):
                self.assertIn("保護", str(caught.exception))
        ps.github_write_guard(
            "PUT",
            "https://api.github.com/repos/o/r/contents/" + ps.PACK_PATH,
            {
                "branch": "pack-stamp/date-20261206120000",
                "message": ps.COMMIT_MESSAGE,
                "content": "eA==",
                "sha": "abc",
            },
        )
        branch = ps._new_branch_name()
        self.assertTrue(branch.startswith("pack-stamp/"))
        self.assertNotIn(branch, {"main", "master"})


class SyncTests(unittest.TestCase):
    def test_opens_then_updates_one_pr_without_touching_main(self) -> None:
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
        first = ps.sync_pack_stamp(
            "2026-12-07",
            source_pr=71,
            caller=ps.PROGRAM_CALLER,
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        second = ps.sync_pack_stamp(
            "2026-12-08",
            source_pr=72,
            caller=ps.PROGRAM_CALLER,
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
        stamp_prs = [pr for pr in fake.prs if ps.MARKER in pr["body"]]
        self.assertEqual(len(stamp_prs), 1)
        self.assertEqual(fake.prs[0]["body"], sp.MARKER)
        branch = stamp_prs[0]["head"]["ref"]
        self.assertTrue(branch.startswith("pack-stamp/"))
        self.assertNotIn(branch, {"main", "master"})
        board = fake.files[branch]
        self.assertEqual(fake.files["main"], FIXTURE)
        self.assertIn('issued_on: "2026-12-08"', board)
        self.assertIn("**現行版本：PACK-v1.5**（2026-12-08）", board)
        self.assertEqual(_versions(board), ("PACK-v1.5", "PACK-v1.5"))
        self.assertNotIn("PACK-v1.6", board)
        self.assertEqual(ps._hard_rules(board), ps._hard_rules(FIXTURE))
        self.assertEqual(ps._required_files(board), ps._required_files(FIXTURE))
        self.assertIn("歷史日期 2026-11-30 要留低。", board)
        self.assertIn("精煉包版本戳寫入仍然尚未上線", board)
        body = stamp_prs[0]["body"]
        self.assertIn(ps.MARKER, body)
        self.assertIn("指定確認人", body)
        self.assertIn("合 PR #N", body)
        self.assertIn("唔會合併產品倉 main", body)
        self.assertIn("尚未上線", body)
        self.assertIn("2026-12-08", body)
        self.assertNotIn(TOKEN, body)
        self.assertNotIn("PACK-v1.6", body)
        puts = [url for method, url, _payload in fake.calls if method == "PUT"]
        self.assertTrue(puts)
        self.assertIn("jiance%E6%AA%A2%E6%B8%AC%E5%80%89/PACK.md", puts[0])
        self.assertNotIn("CURRENT_STATUS.md", puts[0])
        for method, url, payload in fake.calls:
            self.assertNotIn("/merge", url)
            if payload and "branch" in payload:
                self.assertNotEqual(payload["branch"], "main")
            if payload and "ref" in payload:
                self.assertNotIn("refs/heads/main", str(payload["ref"]))

    def test_missing_token_schema_failure_main_and_model_do_not_write(self) -> None:
        fake = FakeGitHub(FIXTURE)
        missing = ps.sync_pack_stamp(
            "2026-12-07",
            source_pr=71,
            caller=ps.PROGRAM_CALLER,
            token="",
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertTrue(missing.skipped)
        self.assertFalse(missing.wrote)
        self.assertFalse(missing.confirmed)
        self.assertEqual(fake.calls, [])

        def bad(text: str, repo: str, ref: str) -> tuple[bool, str]:
            _ = (text, repo, ref)
            return False, "格式檢查失敗"

        failed = ps.sync_pack_stamp(
            "2026-12-07",
            source_pr=71,
            caller=ps.PROGRAM_CALLER,
            token=TOKEN,
            transport=fake,
            schema_check=bad,
        )
        self.assertFalse(failed.wrote)
        self.assertFalse(failed.confirmed)
        self.assertEqual(_writes(fake), [])
        self.assertEqual(fake.files["main"], FIXTURE)

        same = ps.sync_pack_stamp(
            "2026-11-30",
            source_pr=71,
            caller=ps.PROGRAM_CALLER,
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertFalse(same.wrote)
        self.assertIn("已經係", same.reason)
        self.assertEqual(_writes(fake), [])

        fake.calls.clear()
        fake.prs.append(
            {
                "number": 4,
                "state": "open",
                "body": ps.MARKER,
                "head": {"ref": "main"},
                "base": {"ref": "main"},
            }
        )
        refused = ps.sync_pack_stamp(
            "2026-12-07",
            source_pr=71,
            caller=ps.PROGRAM_CALLER,
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertFalse(refused.wrote)
        self.assertFalse(refused.confirmed)
        self.assertIn("main", refused.reason)
        self.assertTrue(all(method == "GET" for method, _url, _payload in fake.calls))

        fake.calls.clear()
        model = ps.sync_pack_stamp(
            "2026-12-07",
            source_pr=71,
            caller="model",
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertFalse(model.wrote)
        self.assertIn("模型", model.reason)
        self.assertNotIn(TOKEN, model.reason)
        defaulted = ps.sync_pack_stamp(
            "2026-12-07",
            source_pr=71,
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
        )
        self.assertFalse(defaulted.wrote)
        echoed = ps.sync_from_model_text("請寫入 PACK-v1.6 " + TOKEN, token=TOKEN, transport=fake)
        self.assertFalse(echoed.wrote)
        self.assertEqual(fake.calls, [])
        self.assertNotIn(TOKEN, echoed.reason)
        self.assertNotIn("PACK-v1.6", echoed.reason)


class CycleTests(unittest.TestCase):
    def _run(self, catalog: dict, **kwargs):
        fake = kwargs.pop("transport", None) or FakeGitHub(FIXTURE)
        asked: list[str] = []

        def fetch(url: str):
            asked.append(url)
            if "/files?" in url:
                number = int(url.split("/pulls/", 1)[1].split("/", 1)[0])
                return catalog[number]["files"]
            if "state=closed" in url:
                rows = []
                for number, item in catalog.items():
                    rows.append(
                        {
                            "number": number,
                            "title": f"PR {number}",
                            "html_url": f"https://github.com/{DEFAULT_JIANCE_REPO}/pull/{number}",
                            "merged": item.get("merged", True),
                            "merged_at": item["merged_at"],
                            "merged_by": {"login": item.get("login", CONFIRMER)},
                            "base": {"ref": item.get("base", "main")},
                        }
                    )
                return rows
            raise AssertionError(url)

        outcomes = ps.run_pack_stamp_cycle(
            token=kwargs.get("token", TOKEN),
            fetch=fetch,
            transport=fake,
            schema_check=kwargs.get("schema_check", _ok_schema),
            now=kwargs.get("now"),
            landing_at=kwargs.get("landing_at"),
            landing_pr=kwargs.get("landing_pr"),
            confirmer_logins=kwargs.get("confirmers", OWNERS),
        )
        return outcomes, fake, asked

    def test_writes_hong_kong_date_for_latest_substantive_merge(self) -> None:
        now = datetime(2026, 12, 8, tzinfo=timezone.utc)
        landing = datetime(2026, 12, 1, tzinfo=timezone.utc)
        catalog = {
            40: {
                "merged_at": "2026-11-20T00:00:00Z",
                "files": [{"filename": f"{PREFIX}/MASTER_DESIGN.md", "changes": 2}],
            },
            41: {
                "merged_at": "2026-12-02T00:00:00Z",
                "files": [{"filename": f"{PREFIX}/CURRENT_STATUS.md", "changes": 3, "patch": "@@\n-舊\n+新\n"}],
            },
            42: {
                "merged_at": "2026-12-02T01:00:00Z",
                "files": [
                    {"filename": "lib/app.dart", "changes": 1},
                    {"filename": f"{PREFIX}/MASTER_DESIGN.md", "changes": 1},
                ],
            },
            43: {
                "merged_at": "2026-12-03T00:00:00Z",
                "files": [{"filename": f"{PREFIX}/HARNESS.md", "changes": 2, "patch": "@@\n-舊\n+新\n"}],
            },
            44: {
                "merged_at": "2026-12-03T02:00:00Z",
                "login": "someone-else",
                "files": [{"filename": f"{PREFIX}/DECISIONS.md", "changes": 2}],
            },
            45: {
                "merged_at": "2026-12-04T00:00:00Z",
                "files": [
                    {
                        "filename": f"{PREFIX}/PACK.md",
                        "changes": 4,
                        "patch": _stamp_patch() + _hard_patch(),
                    }
                ],
            },
            46: {
                "merged_at": "2026-12-06T16:30:00Z",
                "files": [{"filename": f"{PREFIX}/EDGE_CASES.md", "changes": 4, "patch": "@@\n-舊\n+新\n"}],
            },
        }
        outcomes, fake, _asked = self._run(catalog, now=now, landing_at=landing)
        wrote = [item for item in outcomes if item.wrote]
        self.assertEqual(len(wrote), 1)
        self.assertFalse(wrote[0].confirmed)
        branch = next(pr["head"]["ref"] for pr in fake.prs if ps.MARKER in pr["body"])
        board = fake.files[branch]
        self.assertIn('issued_on: "2026-12-07"', board)
        self.assertNotIn('issued_on: "2026-12-06"', board)
        self.assertIn("**現行版本：PACK-v1.5**（2026-12-07）", board)
        self.assertEqual(_versions(board), ("PACK-v1.5", "PACK-v1.5"))
        self.assertEqual(ps._hard_rules(board), ps._hard_rules(FIXTURE))
        self.assertEqual(fake.files["main"], FIXTURE)
        self.assertIn("產品 PR #46", fake.prs[-1]["body"])
        posts = [call for call in fake.calls if call[0] == "POST" and call[1].endswith("/pulls")]
        self.assertEqual(len(posts), 1)

    def test_skips_when_confirmer_already_changed_stamp_or_dates_match(self) -> None:
        now = datetime(2026, 12, 8, tzinfo=timezone.utc)
        landing = datetime(2026, 12, 1, tzinfo=timezone.utc)
        owned = {
            70: {
                "merged_at": "2026-12-03T00:00:00Z",
                "files": [{"filename": f"{PREFIX}/MASTER_DESIGN.md", "changes": 2}],
            },
            71: {
                "merged_at": "2026-12-06T03:00:00Z",
                "files": [
                    {
                        "filename": f"{PREFIX}/PACK.md",
                        "changes": 4,
                        "patch": _stamp_patch("2026-11-30", "2026-12-06") + _hard_patch(),
                    },
                    {"filename": f"{PREFIX}/DECISIONS.md", "changes": 1},
                ],
            },
        }
        outcomes, fake, _asked = self._run(owned, now=now, landing_at=landing)
        self.assertFalse(any(item.wrote for item in outcomes))
        self.assertTrue(any("自己改咗" in item.reason for item in outcomes))
        self.assertEqual(fake.calls, [])
        self.assertEqual(fake.files["main"], FIXTURE)

        same_day = {
            80: {
                "merged_at": "2026-11-30T02:00:00Z",
                "files": [{"filename": f"{PREFIX}/MASTER_DESIGN.md", "changes": 1}],
            }
        }
        quiet, quiet_fake, _asked = self._run(
            same_day,
            now=datetime(2026, 12, 6, tzinfo=timezone.utc),
            landing_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
        )
        self.assertFalse(any(item.wrote for item in quiet))
        self.assertTrue(any("已經係" in item.reason for item in quiet))
        self.assertEqual(_writes(quiet_fake), [])
        self.assertEqual(quiet_fake.prs, [])

    def test_missing_token_landing_and_lookback(self) -> None:
        catalog = {
            90: {
                "merged_at": "2026-12-06T16:30:00Z",
                "files": [{"filename": f"{PREFIX}/MASTER_DESIGN.md", "changes": 1}],
            }
        }

        def fetch(url: str):
            raise AssertionError("權杖缺失唔應該讀 GitHub：" + url)

        idle = ps.run_pack_stamp_cycle(
            token="",
            fetch=fetch,
            transport=FakeGitHub(FIXTURE),
            schema_check=_ok_schema,
            confirmer_logins=OWNERS,
        )
        self.assertEqual(len(idle), 1)
        self.assertFalse(idle[0].wrote)
        self.assertFalse(idle[0].confirmed)
        self.assertIn("GITHUB_STATUS_TOKEN", idle[0].reason)

        def empty_landing(url: str):
            if "/commits?" in url:
                self.assertIn(ps.SOURCE_PATH, url)
                return []
            raise AssertionError(url)

        quiet = ps.run_pack_stamp_cycle(
            token=TOKEN,
            fetch=empty_landing,
            transport=FakeGitHub(FIXTURE),
            schema_check=_ok_schema,
            confirmer_logins=OWNERS,
        )
        self.assertFalse(quiet[0].wrote)
        self.assertIn("未見寫入器登陸", quiet[0].reason)

        landing_only, landing_fake, _asked = self._run(
            {
                80: {
                    "merged_at": "2026-12-02T00:00:01Z",
                    "files": [{"filename": f"{PREFIX}/MASTER_DESIGN.md", "changes": 2}],
                }
            },
            now=datetime(2026, 12, 8, tzinfo=timezone.utc),
            landing_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
            landing_pr=80,
        )
        self.assertFalse(any(item.wrote for item in landing_only))
        self.assertEqual(landing_fake.calls, [])

        stale = {
            91: {
                "merged_at": "2026-11-01T00:00:00Z",
                "files": [{"filename": f"{PREFIX}/MASTER_DESIGN.md", "changes": 1}],
            }
        }
        old, old_fake, _asked = self._run(
            stale,
            now=datetime(2026, 12, 20, tzinfo=timezone.utc),
            landing_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
        )
        self.assertFalse(any(item.wrote for item in old))
        self.assertEqual(old_fake.calls, [])

        fresh, fresh_fake, _asked = self._run(
            catalog,
            now=datetime(2026, 12, 8, tzinfo=timezone.utc),
            landing_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        self.assertTrue(any(item.wrote for item in fresh))
        branch = next(pr["head"]["ref"] for pr in fresh_fake.prs if ps.MARKER in pr["body"])
        self.assertIn('issued_on: "2026-12-07"', fresh_fake.files[branch])
        self.assertEqual(_versions(fresh_fake.files[branch]), ("PACK-v1.5", "PACK-v1.5"))


class OfficialSchemaTests(unittest.TestCase):
    def test_official_checker_accepts_date_only_patch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pack-stamp-schema-") as tmp:
            src = Path(__file__).resolve().parents[2] / "jiance檢測倉"
            root = Path(tmp) / "jiance檢測倉"
            shutil.copytree(src, root)
            original = (root / "PACK.md").read_text(encoding="utf-8")
            harness_before = (root / "HARNESS.md").read_bytes()
            owners_before = (root / "CODEOWNERS").read_bytes()
            status_before = (root / "CURRENT_STATUS.md").read_bytes()
            patched = ps.apply_pack_stamp(original, "2026-12-07")
            self.assertEqual(ps._hard_rules(patched), ps._hard_rules(original))
            self.assertEqual(ps._required_files(patched), ps._required_files(original))
            self.assertEqual(ps._pack_versions(patched), ("PACK-v1.5", "PACK-v1.5"))
            ok, message = ps.check_patched_pack(root, patched)
            self.assertTrue(ok, message)
            written = (root / "PACK.md").read_text(encoding="utf-8")
            self.assertIn('issued_on: "2026-12-07"', written)
            self.assertIn("**現行版本：PACK-v1.5**（2026-12-07）", written)
            self.assertNotIn("PACK-v1.6", written)
            self.assertEqual((root / "HARNESS.md").read_bytes(), harness_before)
            self.assertEqual((root / "CODEOWNERS").read_bytes(), owners_before)
            self.assertEqual((root / "CURRENT_STATUS.md").read_bytes(), status_before)
            harness = (root / "HARNESS.md").read_text(encoding="utf-8")
            self.assertIn("精煉包日期戳寫入已上線", harness)
            self.assertIn("完整回流（收集／確認\u63a3、出新一版精煉包、原帖通知）已上線", harness)
            self.assertNotIn("精煉包版本戳寫入仍然尚未上線", harness)
            self.assertNotIn("精煉包版本戳寫入已經上線", harness)
            checker = inspect.getsource(ps.official_pack_schema_check)
            self.assertIn("PACK.md", inspect.getsource(ps.check_patched_pack))
            self.assertIn("run_official_checker", inspect.getsource(ps.check_patched_pack))
            self.assertNotIn("CURRENT_STATUS", checker)


class SurfaceTests(unittest.TestCase):
    def test_program_path_only_and_traditional_copy(self) -> None:
        source = inspect.getsource(ps)
        readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
        section = readme.split("## 精煉包日期戳窄路", 1)[1]
        blob = "\n".join(
            (
                source,
                inspect.getsource(discord_adapter.start_pack_stamp_poller),
                inspect.getsource(discord_adapter._pack_stamp_poll_loop),
                section,
            )
        )
        self.assertNotIn("\u5487", blob)
        self.assertIn("\u5497", source)
        official = Path(__file__).resolve().parents[2] / "jiance檢測倉"
        pack = (official / "PACK.md").read_text(encoding="utf-8")
        harness = (official / "HARNESS.md").read_text(encoding="utf-8")
        self.assertIn('issued_on: "2026-12-07"', pack)
        self.assertIn("**現行版本：PACK-v1.5**（2026-12-07）", pack)
        self.assertIn("精煉包日期戳寫入已上線", harness)
        self.assertIn("完整回流（收集／確認\u63a3、出新一版精煉包、原帖通知）已上線", harness)
        self.assertNotIn("精煉包版本戳寫入仍然尚未上線", harness)
        self.assertNotIn("精煉包版本戳寫入已經上線", blob)
        self.assertNotIn("FYP-A05-jiance", blob)
        self.assertNotIn(CONFIRMER, source)
        self.assertNotIn(CONFIRMER.lower(), source)
        codeowners = Path(__file__).resolve().parents[2].joinpath("jiance檢測倉", "CODEOWNERS").read_text(
            encoding="utf-8"
        )
        self.assertEqual(
            ps.confirmer_logins_from_codeowners(codeowners),
            frozenset({CONFIRMER.lower()}),
        )
        self.assertIn('secret_from_env("GITHUB_STATUS_TOKEN")', inspect.getsource(sp.status_token))
        self.assertNotIn('secret_from_env("GITHUB_TOKEN")', source)
        self.assertNotIn('secret_from_env("GITHUB_ISSUES_TOKEN")', source)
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
            self.assertNotIn(needle, blob, needle)
        for module in (llm, prompts, reviewer):
            text = inspect.getsource(module)
            self.assertNotIn("pack_stamp", text)
            self.assertNotIn("run_pack_stamp_cycle", text)
            self.assertNotIn("apply_pack_stamp", text)
        message = inspect.getsource(discord_adapter.handle_discord_message)
        self.assertNotIn("pack_stamp", message)
        self.assertNotIn("run_pack_stamp_cycle", message)
        loop = inspect.getsource(discord_adapter._pack_stamp_poll_loop)
        self.assertIn("run_pack_stamp_cycle", loop)
        self.assertNotIn("notifications", loop)
        self.assertIn("start_pack_stamp_poller", inspect.getsource(discord_adapter.run_bot))


if __name__ == "__main__":
    unittest.main()
