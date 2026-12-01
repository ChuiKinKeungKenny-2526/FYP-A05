#!/usr/bin/env python3
"""Choose the post-merge comment for an official Terraform pull request.

A recording pull request only writes backend_traffic_revision after live
traffic was already cut. That merge must not be told to run apply again.
Any wider diff keeps the normal apply reminder. The marker alone is not
enough.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

RECORDING_MARKER = "<!-- traffic-revision-recording -->"
ALLOWED_FILES = {"variables.tf", "ci/terraform-ci.tfvars"}
_REVISION = re.compile(r"^[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_DEFAULT = re.compile(r'^[ \t]*default[ \t]*=[ \t]*"([^"]*)"[ \t]*$')
_TFVARS = re.compile(r'^[ \t]*backend_traffic_revision[ \t]*=[ \t]*"([^"]*)"[ \t]*$')


def _code_change(filename: str, line: str) -> str | None:
    """Return the new or old revision, or None when the line is not a pin assignment.

    A non-empty string means the line is an allowed pin edit. Raise via the
    caller by returning a sentinel when the line is some other code change.
    """
    if filename == "variables.tf":
        match = _DEFAULT.fullmatch(line)
    elif filename == "ci/terraform-ci.tfvars":
        match = _TFVARS.fullmatch(line)
    else:
        return None
    if match is None:
        return None
    revision = match.group(1)
    if _REVISION.fullmatch(revision) is None:
        return None
    return revision


def patch_is_recording(filename: str, patch: str) -> bool:
    """True when the GitHub file patch only changes the traffic pin value."""
    if filename not in ALLOWED_FILES:
        return False
    if not patch.strip():
        return False
    revisions_removed: list[str] = []
    revisions_added: list[str] = []
    for raw in patch.splitlines():
        if raw.startswith(("diff ", "index ", "---", "+++", "@@")):
            continue
        if raw.startswith("\\"):
            continue
        if not raw or raw[0] not in "+-":
            continue
        text = raw[1:]
        if text.strip() == "" or text.lstrip().startswith("#"):
            continue
        revision = _code_change(filename, text)
        if revision is None:
            return False
        if raw[0] == "-":
            revisions_removed.append(revision)
        else:
            revisions_added.append(revision)
    if len(revisions_removed) != 1 or len(revisions_added) != 1:
        return False
    return revisions_removed[0] != revisions_added[0]


def comment_kind(body: str, files: list[dict[str, Any]]) -> str:
    """Return 'record' or 'apply'."""
    if RECORDING_MARKER not in (body or ""):
        return "apply"
    if not files:
        return "apply"
    for item in files:
        filename = str(item.get("filename") or "")
        previous = str(item.get("previous_filename") or "")
        if filename not in ALLOWED_FILES or (previous and previous not in ALLOWED_FILES):
            return "apply"
        patch = item.get("patch")
        if not isinstance(patch, str) or not patch_is_recording(filename, patch):
            return "apply"
    return "record"


def _self_test() -> int:
    failed = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failed
        if ok:
            print(f"SELF-TEST OK: {name}")
            return
        failed += 1
        print(f"SELF-TEST FAIL: {name} {detail}", file=sys.stderr)

    variables_patch = """@@ -126,7 +126,7 @@
   description = "Git pin. Not a live probe."
-  default     = "backend-ai-service-00009-tfb"
+  default     = "backend-ai-service-00010-abc"
 }
"""
    tfvars_patch = """@@ -12,4 +12,4 @@
 # comment mentions backend-ai-service-00008-vef
-backend_traffic_revision = "backend-ai-service-00009-tfb"
+backend_traffic_revision = "backend-ai-service-00010-abc"
"""
    check("variables patch", patch_is_recording("variables.tf", variables_patch))
    check("tfvars patch", patch_is_recording("ci/terraform-ci.tfvars", tfvars_patch))
    wider = variables_patch + '+  default     = "true"\n'
    # The helper looks at every +/- line. Adding another default fails.
    check("extra default is not recording", not patch_is_recording("variables.tf", wider))
    image_patch = """@@ -18,3 +18,3 @@
-  default     = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
+  default     = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
"""
    check("image default is not a traffic recording", not patch_is_recording("variables.tf", image_patch))
    files = [
        {"filename": "variables.tf", "patch": variables_patch},
        {"filename": "ci/terraform-ci.tfvars", "patch": tfvars_patch},
    ]
    check(
        "marker plus pin diffs",
        comment_kind("<!-- traffic-revision-recording -->\nhello", files) == "record",
    )
    check("missing marker still asks for apply", comment_kind("hello", files) == "apply")
    mixed = files + [{"filename": "cloud_run.tf", "patch": variables_patch}]
    check(
        "extra terraform file still asks for apply",
        comment_kind("<!-- traffic-revision-recording -->", mixed) == "apply",
    )
    knob = [
        {
            "filename": "variables.tf",
            "patch": """@@
-  default     = "1795798559"
+  default     = "1795798560"
""",
        }
    ]
    check(
        "knob default with the marker still asks for apply",
        comment_kind("<!-- traffic-revision-recording -->", knob) == "apply",
    )
    latest = [
        {
            "filename": "variables.tf",
            "patch": """@@
-  default     = "backend-ai-service-00009-tfb"
+  default     = "LATEST"
""",
        }
    ]
    check("LATEST is not a recording", comment_kind("<!-- traffic-revision-recording -->", latest) == "apply")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    if argv[1:] == ["--self-test"]:
        return _self_test()
    if len(argv) != 3:
        print("usage: nudge_decision.py --self-test | BODY_FILE FILES_JSON", file=sys.stderr)
        return 2
    try:
        body = open(argv[1], encoding="utf-8").read()
        files = json.loads(open(argv[2], encoding="utf-8").read())
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Could not read the nudge inputs: {exc}", file=sys.stderr)
        return 1
    if not isinstance(files, list):
        print("Pull request files JSON is not a list. Treating the merge as needing apply.", file=sys.stderr)
        print("apply")
        return 0
    print(comment_kind(body, files))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
