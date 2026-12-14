#!/usr/bin/env python3
"""Classify a pull request's changed paths for the independent high-risk check.

The input is a file list (git name-status -z). This script does not call the
network, does not read a closed list, and does not judge API breaks, secret-wipe
cases, or Terraform plans. A path miss is only "paths were not hit".
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

# Exact repo-root files and critical deploy workflow.
# Other *.tf (including cloud_run.tf), server/, ci/, and other workflows
# (such as .github/workflows/ci.yml) are not hits.
HIT_FILES = frozenset(
    {
        "ingestion.tf",
        "secret_backup.tf",
        "artifact_registry.tf",
        "firestore.rules",
        ".github/workflows/apply.yml",
    }
)
HIT_DIR = "jobs/secret_backup"

_STATUS = {
    "A": "added",
    "M": "modified",
    "D": "deleted",
    "T": "typechange",
}

_MISS = (
    "路徑未打中。\n"
    "呢個結果只表示呢次納入嘅路徑冇打中。"
    "佢唔代表風險較低，唔代表批准合併，亦唔會在呢次檢查升級判斷。"
    "AI 升級唔喺呢次檢查。\n"
)


@dataclass(frozen=True)
class Change:
    kind: str
    path: str
    old_path: str | None = None


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


def normalize(path: str) -> str:
    text = path.replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text


def is_hit(path: str) -> bool:
    """True only for the confirmed path set. Excluded files are not hits."""
    text = normalize(path)
    if text in HIT_FILES:
        return True
    return text == HIT_DIR or text.startswith(HIT_DIR + "/")


def hit_paths(changes: list[Change]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for change in changes:
        candidates = [change.path]
        if change.old_path:
            candidates.append(change.old_path)
        for candidate in candidates:
            text = normalize(candidate)
            if text and is_hit(text) and text not in seen:
                seen.add(text)
                found.append(text)
    return found


def verdict(changes: list[Change]) -> tuple[int, str]:
    """Return (exit code, log). Path hits are ordinary high-risk and exit 1."""
    hits = hit_paths(changes)
    if not hits:
        return 0, _MISS
    lines = ["普通高風險", "打中路徑：", *hits]
    lines.append("改走上面嘅路徑之後，同一張 pull request 可以再跑呢個檢查。")
    return 1, "\n".join(lines) + "\n"


def parse_name_status_z(data: bytes) -> list[Change]:
    """Parse `git diff --name-status --find-renames -z` output.

    Renames and copies keep both the old and the new path. An empty payload is
    a real empty list. Truncated or unknown records raise ValueError.
    """
    if not data:
        return []
    parts = data.split(b"\0")
    if parts and parts[-1] == b"":
        parts.pop()
    changes: list[Change] = []
    index = 0
    while index < len(parts):
        try:
            status = parts[index].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("status is not utf-8") from exc
        index += 1
        if not status:
            raise ValueError("empty status")
        code = status[0]
        if code in ("R", "C"):
            if index + 1 >= len(parts):
                raise ValueError("truncated rename or copy")
            try:
                old = parts[index].decode("utf-8")
                new = parts[index + 1].decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError("path is not utf-8") from exc
            index += 2
            if not old or not new:
                raise ValueError("empty rename path")
            kind = "renamed" if code == "R" else "copied"
            changes.append(Change(kind, new, old))
            continue
        if code not in _STATUS:
            raise ValueError("unknown status " + status)
        if index >= len(parts):
            raise ValueError("truncated record")
        try:
            path = parts[index].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("path is not utf-8") from exc
        index += 1
        if not path:
            raise ValueError("empty path")
        changes.append(Change(_STATUS[code], path))
    return changes


def _valid_sha(value: str) -> bool:
    if len(value) != 40:
        return False
    return all(character in "0123456789abcdefABCDEF" for character in value)


def _fail_closed(message: str) -> int:
    sys.stdout.write(message.rstrip() + "\n")
    return 1


def _read_list(path: str) -> bytes:
    with open(path, "rb") as handle:
        return handle.read()


def classify_name_status(base_sha: str, head_sha: str, list_path: str) -> int:
    if not _valid_sha(base_sha) or not _valid_sha(head_sha):
        return _fail_closed("攞唔到 base SHA、head SHA，或者改動檔清單。檢查失敗關閉。")
    try:
        payload = _read_list(list_path)
    except OSError:
        return _fail_closed("攞唔到 base SHA、head SHA，或者改動檔清單。檢查失敗關閉。")
    try:
        changes = parse_name_status_z(payload)
    except ValueError:
        return _fail_closed("改動檔清單格式唔正確。檢查失敗關閉。")
    code, text = verdict(changes)
    sys.stdout.write(text)
    return code


def _parse_cli(argv: list[str]) -> tuple[str, str, str]:
    if len(argv) != 7:
        raise ValueError("usage")
    values: dict[str, str] = {}
    index = 1
    while index < len(argv):
        flag = argv[index]
        if flag not in ("--base-sha", "--head-sha", "--name-status"):
            raise ValueError("usage")
        if index + 1 >= len(argv):
            raise ValueError("usage")
        if flag in values:
            raise ValueError("usage")
        values[flag] = argv[index + 1]
        index += 2
    return values["--base-sha"], values["--head-sha"], values["--name-status"]


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    if argv is None:
        argv = sys.argv
    if argv[1:] == ["--self-test"]:
        return _self_test()
    try:
        base_sha, head_sha, list_path = _parse_cli(argv)
    except (ValueError, KeyError):
        print(
            "usage: high_risk_paths.py --self-test | "
            "--base-sha SHA --head-sha SHA --name-status FILE",
            file=sys.stderr,
        )
        return _fail_closed("攞唔到 base SHA、head SHA，或者改動檔清單。檢查失敗關閉。")
    return classify_name_status(base_sha, head_sha, list_path)


def _self_test() -> int:
    import builtins
    import os
    import tempfile
    from pathlib import Path

    failed = 0

    def check(name: str, ok: bool) -> None:
        nonlocal failed
        if ok:
            print("ok", name)
            return
        failed += 1
        print("FAIL", name)

    def expect_miss(name: str, changes: list[Change]) -> None:
        code, text = verdict(changes)
        check(
            name,
            code == 0
            and "路徑未打中" in text
            and "低風險" not in text
            and "最高風險" not in text,
        )

    def expect_hit(name: str, changes: list[Change], path: str) -> None:
        code, text = verdict(changes)
        check(
            name,
            code != 0
            and "普通高風險" in text
            and path in text
            and "最高風險" not in text
            and "指定確認人" not in text
            and "永遠" not in text,
        )

    expect_miss(
        "docs and lib miss",
        [Change("added", "docs/readme.md"), Change("modified", "lib/a.dart")],
    )
    expect_hit("added ingestion.tf", [Change("added", "ingestion.tf")], "ingestion.tf")
    expect_hit("deleted ingestion.tf", [Change("deleted", "ingestion.tf")], "ingestion.tf")
    expect_hit(
        "rename keeps the old ingestion.tf path",
        [Change("renamed", "docs/moved.md", "ingestion.tf")],
        "ingestion.tf",
    )
    expect_hit(
        "artifact_registry.tf",
        [Change("modified", "artifact_registry.tf")],
        "artifact_registry.tf",
    )
    expect_hit(
        "secret_backup.tf",
        [Change("modified", "secret_backup.tf")],
        "secret_backup.tf",
    )
    expect_hit(
        "file under jobs/secret_backup/",
        [Change("modified", "jobs/secret_backup/backup.py")],
        "jobs/secret_backup/backup.py",
    )
    expect_hit(
        "deleted file under jobs/secret_backup/",
        [Change("deleted", "jobs/secret_backup/backup.py")],
        "jobs/secret_backup/backup.py",
    )
    expect_hit(
        "firestore.rules",
        [Change("modified", "firestore.rules")],
        "firestore.rules",
    )
    expect_hit(
        "deleted firestore.rules",
        [Change("deleted", "firestore.rules")],
        "firestore.rules",
    )
    expect_hit(
        "rename keeps old firestore.rules",
        [Change("renamed", "docs/rules.md", "firestore.rules")],
        "firestore.rules",
    )
    expect_hit(
        ".github/workflows/apply.yml",
        [Change("modified", ".github/workflows/apply.yml")],
        ".github/workflows/apply.yml",
    )
    expect_hit(
        "deleted .github/workflows/apply.yml",
        [Change("deleted", ".github/workflows/apply.yml")],
        ".github/workflows/apply.yml",
    )
    expect_hit(
        "rename keeps old .github/workflows/apply.yml",
        [Change("renamed", ".github/workflows/old.yml", ".github/workflows/apply.yml")],
        ".github/workflows/apply.yml",
    )
    expect_miss("variables.tf is excluded", [Change("modified", "variables.tf")])
    expect_miss("cloud_run.tf is excluded", [Change("modified", "cloud_run.tf")])
    expect_miss(
        "other workflows miss",
        [
            Change("modified", ".github/workflows/ci.yml"),
            Change("modified", ".github/workflows/ai-explain.yml"),
        ],
    )
    expect_miss(
        "ci/terraform-ci.tfvars is excluded",
        [Change("modified", "ci/terraform-ci.tfvars")],
    )
    expect_miss(
        "the three excluded files together",
        [
            Change("modified", "variables.tf"),
            Change("modified", "cloud_run.tf"),
            Change("modified", "ci/terraform-ci.tfvars"),
        ],
    )
    expect_miss("server file misses", [Change("modified", "server/main.py")])
    expect_miss(
        "docs that only look like an API break miss",
        [Change("added", "docs/api-contract-break.md")],
    )
    expect_miss(
        "this check's own files miss",
        [
            Change("added", "ci/high_risk_paths.py"),
            Change("added", ".github/workflows/high-risk.yml"),
        ],
    )
    expect_miss(
        "other terraform and a near-miss directory miss",
        [
            Change("modified", "firestore.tf"),
            Change("added", "jobs/secret_backup_notes.txt"),
            Change("added", "foo/ingestion.tf"),
            Change("added", "foo/firestore.rules"),
        ],
    )
    expect_hit(
        "a hit still fails when an excluded file is in the same list",
        [Change("modified", "variables.tf"), Change("modified", "ingestion.tf")],
        "ingestion.tf",
    )

    rename = parse_name_status_z(b"R090\0ingestion.tf\0docs/moved.md\0")
    check(
        "z rename keeps old and new",
        len(rename) == 1 and rename[0].old_path == "ingestion.tf" and rename[0].path == "docs/moved.md",
    )
    expect_hit("parsed rename hits the old name", rename, "ingestion.tf")
    deleted = parse_name_status_z(b"D\0artifact_registry.tf\0")
    expect_hit("parsed delete", deleted, "artifact_registry.tf")
    empty = parse_name_status_z(b"")
    expect_miss("parsed empty list misses", empty)

    malformed = False
    try:
        parse_name_status_z(b"R100\0ingestion.tf\0")
    except ValueError:
        malformed = True
    check("truncated rename fails closed at parse", malformed)

    sha_a = "a" * 40
    sha_b = "b" * 40
    directory = tempfile.mkdtemp()
    missing = os.path.join(directory, "missing-list")
    code, text = _capture_main(
        ["high_risk_paths.py", "--base-sha", "", "--head-sha", sha_b, "--name-status", missing]
    )
    check("empty base SHA fails closed", code == 1 and "失敗關閉" in text and "路徑未打中" not in text)
    code, text = _capture_main(
        ["high_risk_paths.py", "--base-sha", sha_a, "--head-sha", "", "--name-status", missing]
    )
    check("empty head SHA fails closed", code == 1 and "失敗關閉" in text)
    code, text = _capture_main(
        ["high_risk_paths.py", "--base-sha", "abc", "--head-sha", sha_b, "--name-status", missing]
    )
    check("short SHA fails closed", code == 1 and "失敗關閉" in text)
    code, text = _capture_main(
        ["high_risk_paths.py", "--base-sha", sha_a, "--head-sha", sha_b, "--name-status", missing]
    )
    check("missing file list fails closed", code == 1 and "失敗關閉" in text and "路徑未打中" not in text)

    bad_path = os.path.join(directory, "bad-list")
    with open(bad_path, "wb") as handle:
        handle.write(b"R100\0secret_backup.tf\0")
    code, text = _capture_main(
        ["high_risk_paths.py", "--base-sha", sha_a, "--head-sha", sha_b, "--name-status", bad_path]
    )
    check("malformed file list fails closed", code == 1 and "失敗關閉" in text and "普通高風險" not in text)

    excluded_path = os.path.join(directory, "excluded-list")
    with open(excluded_path, "wb") as handle:
        handle.write(b"M\0variables.tf\0M\0cloud_run.tf\0M\0ci/terraform-ci.tfvars\0")
    code, text = _capture_main(
        [
            "high_risk_paths.py",
            "--base-sha",
            sha_a,
            "--head-sha",
            sha_b,
            "--name-status",
            excluded_path,
        ]
    )
    check(
        "cli excluded files miss",
        code == 0 and "路徑未打中" in text and "低風險" not in text and "最高風險" not in text,
    )

    hit_path = os.path.join(directory, "hit-list")
    with open(hit_path, "wb") as handle:
        handle.write(b"D\0ingestion.tf\0M\0secret_backup.tf\0")
    code, text = _capture_main(
        ["high_risk_paths.py", "--name-status", hit_path, "--head-sha", sha_b, "--base-sha", sha_a]
    )
    check(
        "cli delete and secret_backup.tf hit",
        code == 1
        and "普通高風險" in text
        and "ingestion.tf" in text
        and "secret_backup.tf" in text
        and "最高風險" not in text
        and "指定確認人" not in text,
    )

    real_open = builtins.open
    opened: list[str] = []

    def guarded_open(file, *args, **kwargs):
        label = os.fspath(file)
        opened.append(label)
        if "封閉名單" in label or "closed_list" in label or "closed-list" in label:
            raise AssertionError("read a closed list: " + label)
        return real_open(file, *args, **kwargs)

    decoy_dir = tempfile.mkdtemp()
    decoy = Path(decoy_dir) / "封閉名單"
    with real_open(decoy, "w", encoding="utf-8") as handle:
        handle.write("ingestion.tf\n")
    previous = os.getcwd()
    builtins.open = guarded_open
    try:
        os.chdir(decoy_dir)
        code, text = verdict([Change("added", "docs/readme.md")])
        listed = os.path.join(decoy_dir, "listed")
        with real_open(listed, "wb") as handle:
            handle.write(b"A\0lib/only.dart\0")
        cli_code, cli_text = _capture_main(
            [
                "high_risk_paths.py",
                "--base-sha",
                sha_a,
                "--head-sha",
                sha_b,
                "--name-status",
                listed,
            ]
        )
    finally:
        builtins.open = real_open
        os.chdir(previous)
    check(
        "a closed-list file on disk is not read and does not count as a hit",
        code == 0
        and cli_code == 0
        and "路徑未打中" in text
        and "路徑未打中" in cli_text
        and "ingestion.tf" not in text
        and all("封閉名單" not in item for item in opened),
    )

    source = Path(__file__).read_text(encoding="utf-8")
    banned = ("urllib", "requests", "subprocess", "socket", "http.client")
    network_import = False
    for name in banned:
        if ("import " + name) in source or ("from " + name) in source:
            network_import = True
    check("script does not import a network client", not network_import)

    if failed:
        print(f"high_risk_paths self-test: {failed} failed")
        return 1
    print("high_risk_paths self-test: ok")
    return 0


def _capture_main(argv: list[str]) -> tuple[int, str]:
    import io
    from contextlib import redirect_stdout

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = main(argv)
    return code, buffer.getvalue()


if __name__ == "__main__":
    sys.exit(main())
