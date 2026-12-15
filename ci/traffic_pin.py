#!/usr/bin/env python3
"""Read and rewrite the git pin for backend_traffic_revision.

Official apply uses ci/terraform-ci.tfvars when that file assigns
backend_traffic_revision, and otherwise the variables.tf default.
The recording pull request writes the revision the apply already cut
traffic onto. It does not change any other line.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

# Same shape as ci/check-terraform-plan.py. Not an allow-list of one revision.
REVISION_NAME = re.compile(r"^[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_VARIABLE_BLOCK = re.compile(
    r'variable\s+"backend_traffic_revision"\s*\{(.*?)\n\}',
    re.DOTALL,
)
_DEFAULT_LINE = re.compile(r'^([ \t]*)default([ \t]*)=([ \t]*)"([^"]*)"([ \t]*)$', re.MULTILINE)
_TFVARS_LINE = re.compile(
    r'^([ \t]*)backend_traffic_revision([ \t]*)=([ \t]*)"([^"]*)"([ \t]*)$',
    re.MULTILINE,
)

VARIABLES_PATH = Path("variables.tf")
TFVARS_PATH = Path("ci/terraform-ci.tfvars")


class TrafficPinError(Exception):
    """The git pin could not be read or rewritten. Callers fail closed."""


def _one_group(pattern: re.Pattern[str], text: str, label: str) -> re.Match[str]:
    found = list(pattern.finditer(text))
    if len(found) != 1:
        raise TrafficPinError(
            f"{label} must appear exactly once; found {len(found)}. Failing closed."
        )
    return found[0]


def default_revision(variables_text: str) -> str:
    """Return the variables.tf default for backend_traffic_revision."""
    block = _one_group(_VARIABLE_BLOCK, variables_text, 'variable "backend_traffic_revision"')
    match = _one_group(_DEFAULT_LINE, block.group(1), "backend_traffic_revision default")
    revision = match.group(4)
    if REVISION_NAME.fullmatch(revision) is None:
        raise TrafficPinError(
            f"backend_traffic_revision default {revision!r} is not a Cloud Run revision name."
        )
    return revision


def tfvars_override(tfvars_text: str | None) -> str | None:
    """Return the tfvars assignment, or None when the file does not set it."""
    if tfvars_text is None:
        return None
    found = list(_TFVARS_LINE.finditer(tfvars_text))
    if not found:
        return None
    if len(found) != 1:
        raise TrafficPinError(
            f"backend_traffic_revision is assigned {len(found)} times in tfvars. Failing closed."
        )
    revision = found[0].group(4)
    if REVISION_NAME.fullmatch(revision) is None:
        raise TrafficPinError(
            f"tfvars backend_traffic_revision {revision!r} is not a Cloud Run revision name."
        )
    return revision


def effective_revision(variables_text: str, tfvars_text: str | None) -> str:
    """Terraform value: tfvars overrides the variables.tf default when present."""
    override = tfvars_override(tfvars_text)
    if override is not None:
        return override
    return default_revision(variables_text)


def _replace_default(variables_text: str, revision: str) -> str:
    block = _one_group(_VARIABLE_BLOCK, variables_text, 'variable "backend_traffic_revision"')
    match = _one_group(_DEFAULT_LINE, block.group(1), "backend_traffic_revision default")
    old = match.group(4)
    if old == revision:
        raise TrafficPinError(
            f"backend_traffic_revision is already {revision}. Refusing to rewrite."
        )
    new_inner = (
        block.group(1)[: match.start(4)] + revision + block.group(1)[match.end(4) :]
    )
    return variables_text[: block.start(1)] + new_inner + variables_text[block.end(1) :]


def _replace_tfvars(tfvars_text: str, revision: str) -> str:
    match = _one_group(_TFVARS_LINE, tfvars_text, "tfvars backend_traffic_revision")
    return tfvars_text[: match.start(4)] + revision + tfvars_text[match.end(4) :]


def rewrite_pin(
    variables_text: str, tfvars_text: str | None, revision: str
) -> tuple[str, str | None]:
    """Return updated file texts. Only the pin value changes.

    tfvars_text is rewritten only when it already assigns backend_traffic_revision.
    """
    if REVISION_NAME.fullmatch(revision) is None:
        raise TrafficPinError(f"{revision!r} is not a Cloud Run revision name.")
    current = effective_revision(variables_text, tfvars_text)
    if current == revision:
        raise TrafficPinError(f"git pin is already {revision}. Refusing to rewrite.")
    variables_out = _replace_default(variables_text, revision)
    if default_revision(variables_out) != revision:
        raise TrafficPinError("rewrite did not set the variables.tf default.")
    tfvars_out = tfvars_text
    if tfvars_override(tfvars_text) is not None:
        if tfvars_text is None:
            raise TrafficPinError("tfvars override vanished. Failing closed.")
        tfvars_out = _replace_tfvars(tfvars_text, revision)
        if tfvars_override(tfvars_out) != revision:
            raise TrafficPinError("rewrite did not set the tfvars pin.")
    if effective_revision(variables_out, tfvars_out) != revision:
        raise TrafficPinError("rewrite did not change the effective git pin.")
    return variables_out, tfvars_out


def _git_show(sha: str, path: str) -> str | None:
    result = subprocess.run(
        ["git", "show", f"{sha}:{path}"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return None
    return result.stdout


def revision_at(sha: str) -> str:
    """Effective backend_traffic_revision at a git commit."""
    variables = _git_show(sha, str(VARIABLES_PATH))
    if variables is None:
        raise TrafficPinError(f"Could not read {VARIABLES_PATH} at {sha}. Failing closed.")
    tfvars = _git_show(sha, str(TFVARS_PATH))
    try:
        return effective_revision(variables, tfvars)
    except TrafficPinError as exc:
        raise TrafficPinError(f"{sha}: {exc}") from exc


def head_pair() -> tuple[str, str]:
    """Return (parent pin, HEAD pin). Parent is the first parent of HEAD."""
    parent = subprocess.run(
        ["git", "rev-parse", "HEAD^1"],
        check=False,
        capture_output=True,
        text=True,
    )
    if parent.returncode != 0:
        raise TrafficPinError("HEAD has no first parent. Failing closed.")
    before = revision_at(parent.stdout.strip())
    after = revision_at("HEAD")
    return before, after


def recording_body(revision: str) -> str:
    """Pull request body for the post-cutover recording commit."""
    if REVISION_NAME.fullmatch(revision) is None:
        raise TrafficPinError(f"{revision!r} is not a Cloud Run revision name.")
    return "\n".join(
        [
            "<!-- traffic-revision-recording -->",
            "",
            "呢張 pull request 只係記錄官方 apply 已經切咗嘅 Cloud Run traffic revision。",
            "Live 流量喺開呢張 pull request 之前已經指去下面呢個 revision。",
            "合併呢張 pull request **唔使**再跑官方 apply，亦唔使再開第二張 traffic pull request。",
            "",
            f"`backend_traffic_revision` = `{revision}`",
            "",
            "寫入 `variables.tf` 嘅 default。如果 `ci/terraform-ci.tfvars` 而家有覆蓋，同一值會寫入嗰一行。",
            "百分比、tag `cand`、同分配類型都冇改。冇改做 `LATEST`。",
            "",
            "審查時，呢張 pull request 嘅 terraform 計劃應該係冇資源改動。",
            "如果計劃仲要改 traffic、映像、或者其他資源，唔好合併，亦唔好再跑官方 apply。",
            "再跑 apply 可能會試圖把流量拉返去舊 git pin；官方 apply 會拒絕呢種意外回滾。",
            "",
            "呢張 pull request 唔可以直接推上 `main`。",
        ]
    )


def _diff_lines(before: str, after: str) -> list[str]:
    import difflib

    return [
        line
        for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="")
        if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
    ]


def _self_test() -> int:
    failed = 0
    variables = """
variable "backend_image_digest" {
  default = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
}

variable "backend_traffic_revision" {
  description = "Git pin. Not a live probe."
  default     = "backend-ai-service-00009-tfb"
}

variable "backend_traffic_tag" {
  default = "cand"
}
"""
    tfvars = """
# Historical note mentioning backend-ai-service-00008-vef stays put.
backend_traffic_revision = "backend-ai-service-00009-tfb"
backend_secret_reload_ts = "1795798559"
"""
    new = "backend-ai-service-00010-abc"

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failed
        if ok:
            print(f"SELF-TEST OK: {name}")
            return
        failed += 1
        print(f"SELF-TEST FAIL: {name} {detail}", file=sys.stderr)

    try:
        got = effective_revision(variables, tfvars)
        check("tfvars overrides default", got == "backend-ai-service-00009-tfb", got)
        variables_out, tfvars_out = rewrite_pin(variables, tfvars, new)
        check("effective becomes new", effective_revision(variables_out, tfvars_out) == new)
        changed = _diff_lines(variables, variables_out)
        check(
            "variables.tf changes only the default value",
            changed == [
                '-  default     = "backend-ai-service-00009-tfb"',
                '+  default     = "backend-ai-service-00010-abc"',
            ],
            str(changed),
        )
        changed = _diff_lines(tfvars, tfvars_out or "")
        check(
            "tfvars changes only the assignment",
            changed == [
                '-backend_traffic_revision = "backend-ai-service-00009-tfb"',
                '+backend_traffic_revision = "backend-ai-service-00010-abc"',
            ]
            and "00008-vef" in (tfvars_out or ""),
            str(changed),
        )
        bare_out, bare_tf = rewrite_pin(variables, None, new)
        check("no tfvars stays none", bare_tf is None and default_revision(bare_out) == new)
        no_override = "project_id = \"total-velocity-507606-q2\"\n"
        text_out, override_out = rewrite_pin(variables, no_override, new)
        check(
            "tfvars without the pin is unchanged",
            override_out == no_override and default_revision(text_out) == new,
        )
        rejected = False
        try:
            rewrite_pin(variables, tfvars, "LATEST")
        except TrafficPinError:
            rejected = True
        check("LATEST is rejected", rejected)
        rejected = False
        try:
            rewrite_pin(variables, tfvars, "backend-ai-service-00009-tfb")
        except TrafficPinError:
            rejected = True
        check("same pin is rejected", rejected)
        body = recording_body(new)
        check("recording body has the marker", body.startswith("<!-- traffic-revision-recording -->"))
        check("recording body names the revision", f"`{new}`" in body)
    except TrafficPinError as exc:
        check("fixture rewrite", False, str(exc))

    root = Path(__file__).resolve().parents[1]
    live_variables = (root / VARIABLES_PATH).read_text(encoding="utf-8")
    live_tfvars = (root / TFVARS_PATH).read_text(encoding="utf-8")
    try:
        live_pin = effective_revision(live_variables, live_tfvars)
        check("repo pin parses", REVISION_NAME.fullmatch(live_pin) is not None, live_pin)
        check(
            "repo tfvars currently overrides",
            tfvars_override(live_tfvars) == default_revision(live_variables) == live_pin,
            live_pin,
        )
        rewritten_vars, rewritten_tf = rewrite_pin(live_variables, live_tfvars, new)
        check("repo rewrite round-trips the effective pin", effective_revision(rewritten_vars, rewritten_tf) == new)
        back_vars, back_tf = rewrite_pin(rewritten_vars, rewritten_tf, live_pin)
        check("repo rewrite is reversible", back_vars == live_variables and back_tf == live_tfvars)
    except TrafficPinError as exc:
        check("repo pin", False, str(exc))

    return 1 if failed else 0


def main(argv: list[str]) -> int:
    if argv[1:] == ["--self-test"]:
        return _self_test()
    if argv[1:] == ["--head-pair"]:
        try:
            before, after = head_pair()
        except TrafficPinError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(f"{before} {after}")
        return 0
    if len(argv) == 3 and argv[1] == "--effective-file":
        # Test helper: not used by apply. Kept off the apply path.
        print("usage: traffic_pin.py --self-test | --head-pair | --rewrite REVISION", file=sys.stderr)
        return 2
    if len(argv) == 3 and argv[1] == "--rewrite":
        revision = argv[2]
        root = Path(".").resolve()
        variables_path = root / VARIABLES_PATH
        tfvars_path = root / TFVARS_PATH
        try:
            variables_out, tfvars_out = rewrite_pin(
                variables_path.read_text(encoding="utf-8"),
                tfvars_path.read_text(encoding="utf-8") if tfvars_path.exists() else None,
                revision,
            )
        except (OSError, TrafficPinError) as exc:
            print(f"Could not rewrite the traffic pin: {exc}", file=sys.stderr)
            return 1
        variables_path.write_text(variables_out, encoding="utf-8")
        if tfvars_out is not None and tfvars_path.exists():
            tfvars_path.write_text(tfvars_out, encoding="utf-8")
        print(f"Rewrote backend_traffic_revision to {revision}.")
        return 0
    if len(argv) == 3 and argv[1] == "--body":
        try:
            sys.stdout.write(recording_body(argv[2]))
            if not recording_body(argv[2]).endswith("\n"):
                sys.stdout.write("\n")
        except TrafficPinError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0
    print(
        "usage: traffic_pin.py --self-test | --head-pair | --rewrite REVISION | --body REVISION",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
