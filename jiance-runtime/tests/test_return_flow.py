"""完整回流測試。唔會推送或合併產品倉 main，亦唔改官方記憶宣佈已建成。"""

from __future__ import annotations

import asyncio
import base64
import inspect
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from parking_review.config import Config
from parking_review.models import ForumEvent
from parking_review import discord_adapter
from parking_review import llm
from parking_review import pack_stamp as ps
from parking_review import prompts
from parking_review import return_flow as rf
from parking_review import reviewer
from parking_review import status_align as sa
from parking_review import status_pending as sp


TOKEN = "ghp_SUPERSECRETVALUE"
CONFIRMER_ID = "424242"
TODAY = "2026-12-06"
NOW = datetime(2026, 12, 6, 2, 30, tzinfo=timezone.utc)
FP_A = "a" * 64
FP_B = "b" * 64
PREFIX = "jiance檢測倉"

PACK = """# 精煉包

```pack-meta
pack_version: PACK-v1.5
issued_on: "2026-11-30"
required_files:
  - README.md
  - PACK.md
  - CODEOWNERS
```

**現行版本：PACK-v1.5**（2026-11-30）  

歷史日期 2026-11-30 要留低。完整回流（收集／確認掣、出新一版精煉包、原帖通知）仍然尚未建成。

## 硬規則（必須寫喺精煉包入面，唔好只靠另開長文）

1. 硬規則正文保持不變，2026-11-30 唔好改。
"""

DECISIONS = """# 決策紀錄

## 已拍板

### DEC-001 例子

```decision-item
id: DEC-001
status: 已拍板
title: 例子
date: "2026-11-28"
revision: v1
supersedes: []
superseded_by: null
summary: 例子保持不變
links:
  - HARNESS.md
```

## 已駁回

### DEC-012 舊駁回

```decision-item
id: DEC-012
status: 已駁回
title: 舊駁回
date: "2026-11-28"
revision: v1
supersedes: []
superseded_by: null
summary: 舊駁回保持不變
links:
  - HARNESS.md
```

## 已取代
"""

STATUS = """# 現況板

前文保持不變。完整回流（收集／確認掣、出新一版精煉包、原帖通知）仍然尚未建成。

## 編號同欄位

欄位說明保持不變。

## 待確認

目前空白。尚未有已提交、等指定確認人處理嘅建議。

## 代碼已入、記憶未確認

### ALIGN-001 已有

<!-- align-pr:51 -->
```memory-item
id: ALIGN-001
category: 代碼已入、記憶未確認
who: 第一線
what: 只入咗 main、未上雲
area: 審查流程
until_when: null
links:
  - HARNESS.md
revision: v1
```

## Demo 暫用

Demo 說明保持不變。

### DEMO-001 已過期

```memory-item
id: DEMO-001
category: Demo 暫用
who: 第一線
what: 過期示範
area: App
until_when: "2026-12-01"
links:
  - HARNESS.md
revision: v1
```

### DEMO-002 未過期

```memory-item
id: DEMO-002
category: Demo 暫用
who: 第一線
what: 未過期示範
area: App
until_when: "2026-12-31"
links:
  - HARNESS.md
revision: v1
```

### DEMO-003 唔係日期

```memory-item
id: DEMO-003
category: Demo 暫用
who: 第一線
what: 用詞示範
area: App
until_when: 用完先算
links:
  - HARNESS.md
revision: v1
```

## 試行中

試行正文保持不變。

## 已知差距

GAP 正文保持不變。

## 開放問題

開放問題保持不變。

## 理想／未做

IDEA 正文保持不變。
"""


def _record(fingerprint: str = FP_A, want: str = "改一句說明", version: str = "v3") -> sp.PendingRecord:
    return sp.PendingRecord(
        fingerprint=fingerprint,
        short_version=version,
        want=want,
        impact="審查流程",
        usage="提交改動建議",
        links=("https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/1",),
        thread_url="https://discord.com/channels/11/22/33",
    )


def _board(*records: sp.PendingRecord) -> str:
    text = STATUS
    for record in records:
        text = sp.apply_pending_patch(text, record)
    return text


def _press(card: rf.CollectionCard, code: str) -> rf.ButtonPress:
    for button in card.buttons:
        if button.custom_id.startswith(f"rf:{code}:"):
            press = rf.parse_button(button.custom_id)
            assert press is not None
            return press
    raise AssertionError(code)


def _actor(surface: str = rf.SURFACE_ADVISOR) -> rf.Actor:
    return rf.Actor(discord_user_id=CONFIRMER_ID, surface=surface)


class FakeGitHub:
    def __init__(self, files: dict[str, str]) -> None:
        self.files = {"main": dict(files)}
        self.shas = {"main": "sha-main"}
        self.by_sha = {"sha-main": "main"}
        self.prs: list[dict] = []
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, method: str, url: str, payload: dict | None, token: str):
        self.calls.append((method, url, None if payload is None else dict(payload)))
        parsed = urlparse(url)
        path = parsed.path
        query = parse_qs(parsed.query)
        if method == "GET" and path.rstrip("/").endswith("/pulls"):
            return 200, json.dumps(self.prs).encode()
        if method == "GET" and "/commits/" in path:
            ref = unquote(path.rsplit("/commits/", 1)[1])
            sha = ref if ref in self.by_sha else self.shas[ref]
            return 200, json.dumps({"sha": sha}).encode()
        decoded = unquote(path)
        if "/contents/" in decoded:
            name = decoded.rsplit("/", 1)[-1]
            if method == "GET":
                ref = unquote(query["ref"][0])
                key = self.by_sha.get(ref, ref)
                text = self.files[key][name]
                return 200, json.dumps(
                    {
                        "sha": f"blob-{key}-{name}",
                        "encoding": "base64",
                        "content": base64.b64encode(text.encode()).decode(),
                    }
                ).encode()
            if method == "PUT":
                branch = payload["branch"]
                if branch in {"main", "master"}:
                    raise AssertionError("fake 拒絕寫 main")
                text = base64.b64decode(payload["content"]).decode()
                self.files[branch][name] = text
                return 200, json.dumps({"content": {"sha": "new"}}).encode()
        if method == "POST" and path.endswith("/git/refs"):
            branch = payload["ref"].split("refs/heads/", 1)[1]
            if branch in {"main", "master"}:
                raise AssertionError("fake 拒絕寫 main")
            self.files[branch] = dict(self.files["main"])
            sha = "sha-" + branch
            self.shas[branch] = sha
            self.by_sha[sha] = branch
            return 201, b"{}"
        if method == "POST" and path.rstrip("/").endswith("/pulls"):
            if payload["head"] in {"main", "master"} or payload["base"] != "main":
                raise AssertionError("fake 拒絕由 main 開 PR")
            number = 80 + len(self.prs)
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
        raise AssertionError(f"未預期 {method} {path}")


def _ok_schema(changed: dict[str, str], repo: str, ref: str) -> tuple[bool, str]:
    if "PACK.md" not in changed or "PACK-v1.6" not in changed["PACK.md"]:
        return False, "未升 pack_version"
    if "硬規則正文保持不變" not in changed["PACK.md"]:
        return False, "硬規則被改"
    return True, "格式檢查通過"


def _sync(fake: FakeGitHub, press: rf.ButtonPress, *, surface: str = rf.SURFACE_ADVISOR, token: str | None = TOKEN):
    return rf.sync_return_flow(
        press,
        actor=_actor(surface),
        caller=rf.BUTTON_CALLER,
        confirmer_user_id=CONFIRMER_ID,
        token=token,
        transport=fake,
        schema_check=_ok_schema,
        now=NOW,
    )


class QueueTests(unittest.TestCase):
    def test_one_item_binds_seen_text_and_hides_full_hash(self) -> None:
        board = _board(_record(), _record(FP_B, "第二項", "v4"))
        card = rf.collection_card(board, today=TODAY)
        self.assertEqual(card.total, 3)
        self.assertIn("PEND-001", card.item_id)
        self.assertIn("短版本：v3", card.text)
        self.assertIn("改一句說明", card.text)
        self.assertNotIn(FP_A, card.text)
        self.assertNotIn("PEND-002", "".join(button.custom_id for button in card.buttons))
        queued = [item.item_id for item in rf.parse_queue(board, today=TODAY)]
        self.assertEqual(queued, ["PEND-001", "PEND-002", "DEMO-001"])
        self.assertIn("已過期 Demo", card.text)
        self.assertNotIn("DEMO-002", card.text)
        self.assertNotIn("DEMO-003", card.text)
        self.assertEqual(len(card.buttons), 3)
        self.assertTrue(all(len(button.custom_id) <= 100 for button in card.buttons))
        self.assertIn("確認\u63a3", card.buttons[0].label)

    def test_expired_demo_reappears_and_confirm_does_not_extend_it(self) -> None:
        card = rf.collection_card(STATUS, today=TODAY)
        self.assertEqual(card.item_id, "DEMO-001")
        self.assertIn("Demo 暫用已過期", card.text)
        self.assertNotIn("收集時再出現", card.text)
        self.assertNotIn("確認\u63a3唔會延長", card.text)
        press = _press(card, "c")
        patch = rf.apply_decision(STATUS, DECISIONS, PACK, press, today=TODAY)
        self.assertEqual(patch.status_md, STATUS)
        self.assertEqual(patch.decisions_md, DECISIONS)
        self.assertIn("PACK-v1.6", patch.pack_md)
        self.assertIn('until_when: "2026-12-01"', patch.status_md)
        removed = rf.apply_decision(STATUS, DECISIONS, PACK, _press(card, "k"), today=TODAY)
        self.assertNotIn("id: DEMO-001", removed.status_md)
        self.assertIn("id: DEMO-002", removed.status_md)
        self.assertIn("id: DEC-013", removed.decisions_md)
        self.assertNotIn(
            "revert_remaining: true",
            sp._h2_chunks(removed.status_md)["代碼已入、記憶未確認"],
        )

    def test_stale_body_and_fingerprint_void_the_old_button(self) -> None:
        board = _board(_record())
        press = _press(rf.collection_card(board, today=TODAY), "c")
        changed = board.replace("改一句說明", "改咗另一句")
        with self.assertRaises(rf.ReturnFlowRefused) as caught:
            rf.apply_decision(changed, DECISIONS, PACK, press, today=TODAY)
        self.assertIn("舊確認作廢", str(caught.exception))
        swapped = board.replace(FP_A, FP_B)
        with self.assertRaises(rf.ReturnFlowRefused):
            rf.apply_decision(swapped, DECISIONS, PACK, press, today=TODAY)

    def test_unofficial_acks_and_batch_never_decide(self) -> None:
        self.assertIsNone(rf.parse_button("OK"))
        self.assertIsNone(rf.parse_button("確認"))
        self.assertIsNone(rf.parse_button("👍"))
        self.assertTrue(rf.is_unofficial_ack("OK"))
        self.assertTrue(rf.is_unofficial_ack("確認"))
        self.assertTrue(rf.is_unofficial_ack("讚好"))
        self.assertTrue(rf.is_unofficial_ack("", is_reaction=True))
        self.assertTrue(rf.is_collect_command("收集"))
        self.assertTrue(rf.is_collect_command("收集。"))
        self.assertFalse(rf.is_collect_command("請收集晒全部"))
        with self.assertRaises(rf.ReturnFlowRefused):
            rf.require_single(["PEND-001", "PEND-002"])
        self.assertIsNone(inspect.signature(rf.authorize).parameters.get("advisor_present"))
        self.assertNotIn("advisor_present", inspect.signature(rf.sync_return_flow).parameters)


class PatchTests(unittest.TestCase):
    def test_confirm_removes_pending_and_bumps_pack_only(self) -> None:
        board = _board(_record(), _record(FP_B, "第二項", "v4"))
        press = _press(rf.collection_card(board, today=TODAY), "c")
        before_align = sp._h2_chunks(board)["代碼已入、記憶未確認"]
        patch = rf.apply_decision(board, DECISIONS, PACK, press, today=TODAY)
        self.assertNotIn("id: PEND-001", patch.status_md)
        self.assertIn("id: PEND-002", patch.status_md)
        self.assertEqual(before_align, sp._h2_chunks(patch.status_md)["代碼已入、記憶未確認"])
        self.assertEqual(patch.decisions_md, DECISIONS)
        self.assertIn("PACK-v1.6", patch.pack_md)
        self.assertIn('issued_on: "2026-11-30"', patch.pack_md)
        self.assertIn("（2026-11-30）", patch.pack_md)
        self.assertIn("硬規則正文保持不變", patch.pack_md)
        self.assertIn(rf.NOT_LIVE_SENTENCE, patch.status_md)
        self.assertIn(rf.NOT_LIVE_SENTENCE, patch.pack_md)
        notice = rf.origin_notice(item=patch.item, action="confirm", disposition="", pr_number=8)
        self.assertIn("確認\u63a3", notice)
        self.assertIn("產品 PR #8", notice)
        self.assertNotIn("要改返", notice)

    def test_reject_keep_moves_to_decisions_and_leaves_align(self) -> None:
        board = _board(_record())
        press = _press(rf.collection_card(board, today=TODAY), "k")
        patch = rf.apply_decision(board, DECISIONS, PACK, press, today=TODAY)
        self.assertNotIn("id: PEND-001", sp._h2_chunks(patch.status_md)["待確認"])
        self.assertEqual(
            sp._h2_chunks(board)["代碼已入、記憶未確認"],
            sp._h2_chunks(patch.status_md)["代碼已入、記憶未確認"],
        )
        self.assertIn("id: DEC-013", patch.decisions_md)
        self.assertIn("status: 已駁回", patch.decisions_md)
        self.assertIn("舊駁回保持不變", patch.decisions_md)
        self.assertIn("例子保持不變", patch.decisions_md)
        self.assertIn(rf.disposition_sentence("keep"), patch.decisions_md)
        self.assertNotIn("revert_remaining: true", sp._h2_chunks(patch.status_md)["代碼已入、記憶未確認"])
        notice = rf.origin_notice(
            item=patch.item,
            action="reject",
            disposition="keep",
            pr_number=9,
            decision_id="DEC-013",
        )
        self.assertIn("保留。", notice)
        self.assertIn("做咗", notice)
        self.assertIn("產品 main", notice)

    def test_reject_revert_keeps_align_with_flag_and_old_align(self) -> None:
        board = _board(_record())
        old_align = sp._h2_chunks(board)["代碼已入、記憶未確認"]
        press = _press(rf.collection_card(board, today=TODAY), "v")
        patch = rf.apply_decision(board, DECISIONS, PACK, press, today=TODAY)
        align = sp._h2_chunks(patch.status_md)["代碼已入、記憶未確認"]
        self.assertIn("id: ALIGN-001", align)
        self.assertIn("id: ALIGN-002", align)
        self.assertIn("revert_remaining: true", align)
        self.assertIn("related_decision: DEC-013", align)
        self.assertIn("<!-- align-pr:51 -->", align)
        self.assertNotIn("align-pr:", align.split("ALIGN-002", 1)[-1])
        self.assertIn(old_align.strip().split("ALIGN-001", 1)[1][:20], align)
        self.assertIn(rf.disposition_sentence("revert"), rf.origin_notice(
            item=patch.item,
            action="reject",
            disposition="revert",
            pr_number=10,
            decision_id="DEC-013",
        ))
        self.assertNotIn("id: PEND-001", patch.status_md)

    def test_pack_bump_still_lets_date_stamp_change_only_the_date(self) -> None:
        bumped = rf.bump_pack_version(PACK)
        stamped = ps.apply_pack_stamp(bumped, "2026-12-08")
        self.assertIn("PACK-v1.6", stamped)
        self.assertNotIn("PACK-v1.5", stamped)
        self.assertIn('issued_on: "2026-12-08"', stamped)
        self.assertIn("（2026-12-08）", stamped)
        self.assertEqual(ps._hard_rules(PACK), ps._hard_rules(stamped))
        self.assertEqual(ps._required_files(PACK), ps._required_files(stamped))
        self.assertEqual(ps._pack_versions(stamped), ("PACK-v1.6", "PACK-v1.6"))

    def test_pending_and_align_writers_still_accept_the_board(self) -> None:
        board = _board(_record())
        press = _press(rf.collection_card(board, today=TODAY), "v")
        patch = rf.apply_decision(board, DECISIONS, PACK, press, today=TODAY)
        added = sp.apply_pending_patch(patch.status_md, _record(FP_B, "下一項", "v9"))
        self.assertIn("id: PEND-001", added)
        self.assertTrue(sp.sections_outside_pending_equal(patch.status_md, added))
        change = sa.MergedProductChange(
            number=70,
            title="產品",
            html_url="https://github.com/ChuiKinKeungKenny-2526/FYP-A05/pull/70",
            paths=("lib/app.dart",),
            memory_text=patch.status_md,
        )
        aligned = sa.apply_align_patch(patch.status_md, change)
        self.assertIn("revert_remaining: true", aligned)
        self.assertIn("<!-- align-pr:70 -->", aligned)
        self.assertIn("id: ALIGN-001", aligned)


class WriteTests(unittest.TestCase):
    def _fake(self, board: str | None = None) -> FakeGitHub:
        text = board if board is not None else _board(_record())
        return FakeGitHub(
            {
                "CURRENT_STATUS.md": text,
                "DECISIONS.md": DECISIONS,
                "PACK.md": PACK,
            }
        )

    def test_confirm_opens_pr_and_does_not_touch_main(self) -> None:
        board = _board(_record())
        fake = self._fake(board)
        press = _press(rf.collection_card(board, today=TODAY), "c")
        outcome = _sync(fake, press)
        self.assertTrue(outcome.wrote)
        self.assertFalse(outcome.confirmed)
        self.assertEqual(outcome.pr_number, 80)
        self.assertEqual(fake.files["main"]["CURRENT_STATUS.md"], board)
        self.assertEqual(fake.files["main"]["PACK.md"], PACK)
        pr = fake.prs[0]
        self.assertEqual(pr["base"]["ref"], "main")
        self.assertNotIn("main", pr["head"]["ref"])
        self.assertIn(rf.MARKER, pr["body"])
        self.assertNotIn("<!-- status-pending-board -->", pr["body"])
        self.assertNotIn("<!-- status-align-board -->", pr["body"])
        self.assertNotIn("<!-- pack-stamp-date -->", pr["body"])
        self.assertIn(FP_A, pr["body"])
        self.assertNotIn(TOKEN, pr["body"])
        self.assertIn("確認\u63a3", outcome.notice)
        self.assertIn("https://discord.com/channels/11/22/33", outcome.thread_url)
        branch = pr["head"]["ref"]
        self.assertNotIn("id: PEND-001", fake.files[branch]["CURRENT_STATUS.md"])
        self.assertIn("PACK-v1.6", fake.files[branch]["PACK.md"])
        self.assertNotIn("DECISIONS.md", [name for name in fake.files[branch] if fake.files[branch][name] != DECISIONS])
        self.assertEqual(fake.files[branch]["DECISIONS.md"], DECISIONS)
        methods = [call[0] + " " + urlparse(call[1]).path for call in fake.calls]
        self.assertFalse(any(item.endswith("/merge") for item in methods))

    def test_reject_revert_writes_three_files_without_merge(self) -> None:
        board = _board(_record())
        fake = self._fake(board)
        press = _press(rf.collection_card(board, today=TODAY), "v")
        outcome = _sync(fake, press, surface=rf.SURFACE_BACKUP)
        self.assertTrue(outcome.wrote)
        self.assertFalse(outcome.confirmed)
        branch = fake.prs[0]["head"]["ref"]
        self.assertIn("revert_remaining: true", fake.files[branch]["CURRENT_STATUS.md"])
        self.assertIn("id: DEC-013", fake.files[branch]["DECISIONS.md"])
        self.assertIn("要改返", outcome.notice)
        self.assertIn("擁有者後備", fake.prs[0]["body"])
        item = rf.parse_queue(board, today=TODAY)[0]
        advisor = rf.audit_fields(
            actor=_actor(),
            item=item,
            action="reject",
            disposition="revert",
            now=NOW,
        )
        backup = rf.audit_fields(
            actor=_actor(rf.SURFACE_BACKUP),
            item=item,
            action="reject",
            disposition="revert",
            now=NOW,
        )
        self.assertEqual(set(advisor), set(backup))
        self.assertNotEqual(advisor["入口"], backup["入口"])

    def test_second_item_is_refused_while_one_pr_is_open(self) -> None:
        board = _board(_record())
        fake = self._fake(board)
        press = _press(rf.collection_card(board, today=TODAY), "c")
        first = _sync(fake, press)
        self.assertTrue(first.wrote)
        again = _sync(fake, press)
        self.assertFalse(again.wrote)
        self.assertIn("一次只處理一項", again.reason)
        self.assertEqual(len(fake.prs), 1)

    def test_pending_writer_pr_does_not_block_return_flow(self) -> None:
        board = _board(_record())
        fake = self._fake(board)
        fake.prs.append(
            {
                "number": 7,
                "state": "open",
                "title": "待確認",
                "body": "<!-- status-pending-board -->",
                "head": {"ref": "status-pending/pend001"},
                "base": {"ref": "main"},
            }
        )
        press = _press(rf.collection_card(board, today=TODAY), "k")
        outcome = _sync(fake, press)
        self.assertTrue(outcome.wrote)
        self.assertEqual(outcome.pr_number, 81)

    def test_refuses_without_writing(self) -> None:
        board = _board(_record())
        press = _press(rf.collection_card(board, today=TODAY), "c")
        fake = self._fake(board)
        missing = _sync(fake, press, token="")
        self.assertFalse(missing.wrote)
        self.assertEqual(fake.calls, [])
        wrong_user = rf.sync_return_flow(
            press,
            actor=rf.Actor("999", rf.SURFACE_ADVISOR),
            caller=rf.BUTTON_CALLER,
            confirmer_user_id=CONFIRMER_ID,
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
            now=NOW,
        )
        self.assertIn("允許名單", wrong_user.reason)
        self.assertEqual(fake.calls, [])
        wrong_surface = rf.sync_return_flow(
            press,
            actor=rf.Actor(CONFIRMER_ID, "forum"),
            caller=rf.BUTTON_CALLER,
            confirmer_user_id=CONFIRMER_ID,
            token=TOKEN,
            transport=fake,
            schema_check=_ok_schema,
            now=NOW,
        )
        self.assertIn("兩個允許入口", wrong_surface.reason)
        model = rf.sync_from_model_text("請確認全部 " + TOKEN, token=TOKEN, transport=fake)
        self.assertFalse(model.wrote)
        self.assertNotIn(TOKEN, model.reason)
        self.assertEqual(fake.calls, [])
        stale = board.replace("改一句說明", "已經改文")
        stale_fake = self._fake(stale)
        refused = _sync(stale_fake, press)
        self.assertFalse(refused.wrote)
        self.assertIn("舊確認作廢", refused.reason)
        self.assertFalse(any(call[0] == "PUT" for call in stale_fake.calls))

    def test_guard_refuses_main_merge_and_protected_files(self) -> None:
        merge = "https://api.github.com/repos/a/b/pulls/1/merge"
        with self.assertRaises(rf.ReturnFlowRefused):
            rf.github_write_guard("PUT", merge, None)
        contents = "https://api.github.com/repos/a/b/contents/"
        with self.assertRaises(rf.ReturnFlowRefused):
            rf.github_write_guard(
                "PUT",
                contents + "jiance%E6%AA%A2%E6%B8%AC%E5%80%89/PACK.md",
                {"branch": "main"},
            )
        with self.assertRaises(rf.ReturnFlowRefused) as owners:
            rf.github_write_guard(
                "PUT",
                contents + "jiance%E6%AA%A2%E6%B8%AC%E5%80%89/CODEOWNERS",
                {"branch": "return-flow/x"},
            )
        self.assertIn("CODEOWNERS", str(owners.exception))
        with self.assertRaises(rf.ReturnFlowRefused):
            rf.github_write_guard(
                "PUT",
                contents + "jiance%E6%AA%A2%E6%B8%AC%E5%80%89/MASTER_DESIGN.md",
                {"branch": "return-flow/x"},
            )
        with self.assertRaises(rf.ReturnFlowRefused):
            rf.github_write_guard(
                "POST",
                "https://api.github.com/repos/a/b/git/refs",
                {"ref": "refs/heads/main"},
            )
        rf.github_write_guard("GET", contents + "jiance%E6%AA%A2%E6%B8%AC%E5%80%89/PACK.md?ref=main", None)


class OfficialSchemaTests(unittest.TestCase):
    def _copy(self, tmp: str) -> Path:
        src = Path(__file__).resolve().parents[2] / "jiance檢測倉"
        root = Path(tmp) / "jiance檢測倉"
        shutil.copytree(src, root)
        return root

    def test_confirm_and_reject_pass_the_official_checker(self) -> None:
        with tempfile.TemporaryDirectory(prefix="return-flow-schema-") as tmp:
            root = self._copy(tmp)
            status_path = root / "CURRENT_STATUS.md"
            pack_path = root / "PACK.md"
            decisions_path = root / "DECISIONS.md"
            owners_before = (root / "CODEOWNERS").read_bytes()
            harness_before = (root / "HARNESS.md").read_bytes()
            original_status = status_path.read_text(encoding="utf-8")
            original_pack = pack_path.read_text(encoding="utf-8")
            board = sp.apply_pending_patch(original_status, _record())
            press = _press(rf.collection_card(board, today=TODAY), "c")
            confirmed = rf.apply_decision(
                board,
                decisions_path.read_text(encoding="utf-8"),
                original_pack,
                press,
                today=TODAY,
            )
            ok, message = rf.check_patched_tree(
                root,
                {
                    "CURRENT_STATUS.md": confirmed.status_md,
                    "PACK.md": confirmed.pack_md,
                },
            )
            self.assertTrue(ok, message)
            self.assertEqual((root / "CODEOWNERS").read_bytes(), owners_before)
            self.assertEqual((root / "HARNESS.md").read_bytes(), harness_before)
            live = "官方記憶確認係指定確認人自己改檔"
            status_after = (root / "CURRENT_STATUS.md").read_text(encoding="utf-8")
            pack_after = (root / "PACK.md").read_text(encoding="utf-8")
            harness_after = (root / "HARNESS.md").read_text(encoding="utf-8")
            self.assertIn(live, status_after)
            self.assertIn(live, harness_after)
            self.assertNotIn(live, pack_after)
            self.assertIn('issued_on: "2026-12-07"', pack_after)
            self.assertNotIn(rf.NOT_LIVE_SENTENCE, status_after)
            self.assertNotIn(rf.NOT_LIVE_SENTENCE, pack_after)
            self.assertEqual(ps._hard_rules(original_pack), ps._hard_rules((root / "PACK.md").read_text(encoding="utf-8")))
            self.assertEqual(ps._stamp_dates(original_pack), ps._stamp_dates((root / "PACK.md").read_text(encoding="utf-8")))

        with tempfile.TemporaryDirectory(prefix="return-flow-reject-") as tmp:
            root = self._copy(tmp)
            status_path = root / "CURRENT_STATUS.md"
            pack_path = root / "PACK.md"
            decisions_path = root / "DECISIONS.md"
            board = sp.apply_pending_patch(status_path.read_text(encoding="utf-8"), _record())
            press = _press(rf.collection_card(board, today=TODAY), "v")
            rejected = rf.apply_decision(
                board,
                decisions_path.read_text(encoding="utf-8"),
                pack_path.read_text(encoding="utf-8"),
                press,
                today=TODAY,
            )
            ok, message = rf.check_patched_tree(
                root,
                {
                    "CURRENT_STATUS.md": rejected.status_md,
                    "DECISIONS.md": rejected.decisions_md,
                    "PACK.md": rejected.pack_md,
                },
            )
            self.assertTrue(ok, message)
            text = (root / "CURRENT_STATUS.md").read_text(encoding="utf-8")
            self.assertIn("revert_remaining: true", text)
            self.assertNotIn("id: PEND-001", sp._h2_chunks(text)["待確認"])


class SurfaceTests(unittest.TestCase):
    def test_collect_and_button_share_the_two_entrances(self) -> None:
        board = _board(_record())

        class Chan:
            def __init__(self) -> None:
                self.sent: list[tuple[str, object]] = []

            async def send(self, text: str, view: object = None) -> None:
                self.sent.append((text, view))

        chan = Chan()
        event = ForumEvent(
            usage=None,
            content="收集",
            author_id=CONFIRMER_ID,
            channel_kind="confirmer_thread",
        )
        config = Config(discord_confirmer_user_id=CONFIRMER_ID)
        handled = asyncio.run(
            discord_adapter.maybe_handle_collect(
                config,
                event,
                chan,
                loader=lambda _config: board,
                now=NOW,
                view_builder=lambda buttons: buttons,
            )
        )
        self.assertTrue(handled)
        self.assertIn("自己改檔", chan.sent[-1][0])
        self.assertIsNone(chan.sent[-1][1])
        self.assertNotIn("確認\u63a3", chan.sent[-1][0])

        forum = Chan()
        forum_event = ForumEvent(usage=None, content="收集", author_id=CONFIRMER_ID, channel_kind="forum")
        self.assertFalse(
            asyncio.run(
                discord_adapter.maybe_handle_collect(
                    config,
                    forum_event,
                    forum,
                    loader=lambda _config: board,
                    now=NOW,
                )
            )
        )
        self.assertEqual(forum.sent, [])

        stranger = Chan()
        stranger_event = ForumEvent(
            usage=None,
            content="收集",
            author_id="7",
            channel_kind="pending_notice",
        )
        self.assertTrue(
            asyncio.run(
                discord_adapter.maybe_handle_collect(
                    config,
                    stranger_event,
                    stranger,
                    loader=lambda _config: (_ for _ in ()).throw(AssertionError("唔應該讀板")),
                    now=NOW,
                )
            )
        )
        self.assertIn("自己改檔", stranger.sent[0][0])

        origin = Chan()

        class Bot:
            def get_channel(self, cid: int):
                if cid == 22:
                    return origin
                return None

        seen: dict[str, object] = {}

        def runner(press, **kwargs):
            seen["surface"] = kwargs["actor"].surface
            seen["caller"] = kwargs["caller"]
            return rf.ReturnFlowOutcome(
                skipped=False,
                wrote=True,
                reason="已開啟",
                pr_number=90,
                notice="回流通知：要改返。",
                thread_url="https://discord.com/channels/11/22/33",
                item_id=press.item_id,
                action=press.action,
            )

        click = Chan()
        custom_id = rf.collection_card(board, today=TODAY).buttons[0].custom_id
        asyncio.run(
            discord_adapter.handle_return_component(
                Bot(),
                config,
                user_id=CONFIRMER_ID,
                custom_id=custom_id,
                channel=click,
                kind="pending_notice",
                runner=runner,
            )
        )
        self.assertEqual(seen["surface"], rf.SURFACE_BACKUP)
        self.assertEqual(seen["caller"], rf.BUTTON_CALLER)
        self.assertIn("pull request #90", click.sent[0][0])
        self.assertIn("要改返", origin.sent[0][0])
        text_confirm = ForumEvent(usage=None, content="確認", author_id=CONFIRMER_ID, channel_kind="confirmer_thread")
        self.assertFalse(rf.is_collect_command(text_confirm.content))
        self.assertTrue(rf.is_unofficial_ack(text_confirm.content))

    def test_wording_and_callers_stay_inside_the_program(self) -> None:
        source = inspect.getsource(rf)
        readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
        section = readme.split("## 官方記憶確認", 1)[1]
        adapter = "\n".join(
            (
                inspect.getsource(discord_adapter.maybe_handle_collect),
                inspect.getsource(discord_adapter.handle_return_component),
                inspect.getsource(discord_adapter.deliver_origin_notice),
            )
        )
        blob = "\n".join((source, section, adapter))
        self.assertEqual(rf.CONFIRM_CONTROL, "確認\u63a3")
        self.assertEqual(ord(rf.CONFIRM_CONTROL[-1]), 0x63A3)
        self.assertIn("\\u63a3", source)
        self.assertIn("自己改檔", section)
        self.assertIn("\u5497", source)
        self.assertNotIn("確認\u6309", blob)
        self.assertNotIn("確認\u63b1", blob)
        self.assertNotIn("\u5487", blob)
        self.assertNotIn("不要", blob)
        self.assertNotIn("产品", blob)
        self.assertNotIn("确认", blob)
        self.assertNotIn("嘅確", blob)
        self.assertNotIn("啲份", blob)
        self.assertNotIn("捆死", blob)
        self.assertNotIn("做了", blob)
        self.assertNotIn("FYP-A05-jiance", blob)
        for needle in ("这", "为", "于", "与", "们", "应", "该", "还", "对", "说", "让", "记录", "栏", "国"):
            self.assertNotIn(needle, blob, needle)
        self.assertIn("嗰份", source)
        self.assertIn("綁死", source)
        self.assertIn("做咗", source)
        self.assertIn("產品", source)
        for module in (llm, prompts, reviewer):
            text = inspect.getsource(module)
            self.assertNotIn("return_flow", text)
            self.assertNotIn("sync_return_flow", text)
        self.assertNotIn("sync_return_flow", inspect.getsource(discord_adapter.handle_discord_reaction))
        self.assertNotIn("pack_stamp", inspect.getsource(discord_adapter.handle_discord_message))
        self.assertNotIn("status_align", inspect.getsource(discord_adapter.handle_discord_message))
        self.assertIn("maybe_handle_collect", inspect.getsource(discord_adapter.handle_discord_message))
        self.assertIn("on_interaction", inspect.getsource(discord_adapter.run_bot))
        self.assertNotIn("start_return_flow_poller", inspect.getsource(discord_adapter.run_bot))
        official = Path(__file__).resolve().parents[2] / "jiance檢測倉"
        pack = (official / "PACK.md").read_text(encoding="utf-8")
        status = (official / "CURRENT_STATUS.md").read_text(encoding="utf-8")
        harness = (official / "HARNESS.md").read_text(encoding="utf-8")
        live = "官方記憶確認係指定確認人自己改檔"
        self.assertIn(live, harness)
        self.assertIn(live, status)
        self.assertNotIn(live, pack)
        self.assertIn('issued_on: "2026-12-07"', pack)
        self.assertIn("**現行版本：PACK-v1.5**（2026-12-07）", pack)
        self.assertNotIn(rf.NOT_LIVE_SENTENCE, pack)
        self.assertNotIn(rf.NOT_LIVE_SENTENCE, status)


if __name__ == "__main__":
    unittest.main()
