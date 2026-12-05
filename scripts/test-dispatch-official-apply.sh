#!/usr/bin/env bash
# Local harness for scripts/dispatch-official-apply.sh.
# Uses a fake gh and never calls GitHub. It does not dispatch apply.yml
# and does not approve a real gcp-apply deployment.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
script="${root}/scripts/dispatch-official-apply.sh"
name="setup"
stdout_file=""
stderr_file=""
code=0
MOCK_DIR=""
EXTRA_ENV_ARR=()

fail() {
  printf 'FAIL: %s: %s\n' "${name}" "$*" >&2
  if [[ -n "${stdout_file}" && -f "${stdout_file}" ]]; then
    printf '---- stdout ----\n' >&2
    cat "${stdout_file}" >&2
  fi
  if [[ -n "${stderr_file}" && -f "${stderr_file}" ]]; then
    printf '---- stderr ----\n' >&2
    cat "${stderr_file}" >&2
  fi
  if [[ -n "${MOCK_DIR}" && -f "${MOCK_DIR}/gh.log" ]]; then
    printf '---- gh.log ----\n' >&2
    cat "${MOCK_DIR}/gh.log" >&2
  fi
  if [[ -n "${MOCK_DIR}" && -f "${MOCK_DIR}/posts.jsonl" ]]; then
    printf '---- posts ----\n' >&2
    cat "${MOCK_DIR}/posts.jsonl" >&2
  fi
  if [[ -n "${MOCK_DIR}" && -f "${MOCK_DIR}/fake_error" ]]; then
    printf '---- fake_error ----\n' >&2
    cat "${MOCK_DIR}/fake_error" >&2
  fi
  exit 1
}

tmp_root="$(mktemp -d)"
cleanup() {
  rm -rf "${tmp_root}"
}
trap cleanup EXIT

BIN="${tmp_root}/bin"
mkdir -p "${BIN}"

cat > "${BIN}/gh" <<'PY'
#!/usr/bin/env python3
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

mock = Path(os.environ["MOCK_DIR"])
OFFICIAL = "ChuiKinKeungKenny-2526/FYP-A05"
NEW_URL_PREFIX = f"https://github.com/{OFFICIAL}/actions/runs/"

def note(msg, code):
    sys.stderr.write(msg + "\n")
    if code >= 90:
        (mock / "fake_error").write_text(msg + "\n", encoding="utf-8")
    raise SystemExit(code)

for key in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN"):
    token = os.environ.get(key) or ""
    if token.startswith(("ghs_", "ghp_", "gho_", "ghu_", "github_pat_")):
        note("fake gh refused a real-looking token", 91)

args = sys.argv[1:]
with (mock / "gh.log").open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\n")

def parse(argv):
    jq_expr = None
    method = "GET"
    raw_fields = []
    positionals = []
    input_mode = None
    opts = {}
    i = 0
    valued = {
        "--jq", "--method", "-X", "--hostname", "--repo", "-H", "--input",
        "--json", "--limit", "--workflow", "--branch", "--event", "--user",
        "--ref", "-f", "--raw-field", "-F", "--field",
    }
    while i < len(argv):
        item = argv[i]
        if item in valued:
            if i + 1 >= len(argv):
                note(f"missing value for {item}", 99)
            value = argv[i + 1]
            if item == "--jq":
                jq_expr = value
            elif item in {"--method", "-X"}:
                method = value.upper()
            elif item in {"-f", "--raw-field", "-F", "--field"}:
                raw_fields.append(value)
            elif item == "--input":
                input_mode = value
            else:
                opts[item] = value
            i += 2
            continue
        positionals.append(item)
        i += 1
    return jq_expr, method, raw_fields, positionals, input_mode, opts

def emit(obj, jq_expr):
    raw = json.dumps(obj)
    if not jq_expr:
        sys.stdout.write(raw + "\n")
        return
    proc = subprocess.run(
        ["jq", "-r", jq_expr],
        input=raw,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        note(proc.stderr.strip() or "jq failed", 99)
    sys.stdout.write(proc.stdout)

def require_official_repo(opts):
    repo = opts.get("--repo")
    if repo is not None and repo != OFFICIAL:
        note(f"unexpected repo {repo}", 99)

def run_obj(run_id):
    if run_id == "50":
        created = "2020-01-01T00:00:00Z"
        status = "completed"
        conclusion = "success"
    else:
        created = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        status = (mock / "run_status").read_text(encoding="utf-8").strip() or "in_progress"
        conclusion_text = (mock / "run_conclusion").read_text(encoding="utf-8").strip()
        conclusion = conclusion_text or None
    return {
        "databaseId": int(run_id),
        "event": "workflow_dispatch",
        "headBranch": "main",
        "createdAt": created,
        "url": f"{NEW_URL_PREFIX}{run_id}",
        "name": "Apply",
        "status": status,
        "conclusion": conclusion,
    }

if not args:
    note("gh missing args", 99)
cmd = args[0]
jq_expr, method, raw_fields, positionals, input_mode, opts = parse(args[1:])
require_official_repo(opts)

if cmd == "auth":
    if (mock / "unauth").exists():
        raise SystemExit(1)
    text_path = mock / "auth_status_text"
    if text_path.exists():
        sys.stdout.write(text_path.read_text(encoding="utf-8"))
    else:
        sys.stdout.write("github.com\n  Logged in to github.com (keyring)\n")
    raise SystemExit(0)

if cmd == "workflow":
    if positionals[:2] != ["run", "apply.yml"]:
        note(f"unexpected workflow args {positionals}", 99)
    if opts.get("--ref") != "main":
        note("workflow ref was not main", 99)
    if opts.get("--repo") != OFFICIAL:
        note("workflow repo was not official", 99)
    if raw_fields != ["confirm=APPLY"]:
        note(f"workflow fields were not confirm=APPLY: {raw_fields}", 99)
    if (mock / "dispatch_fail").exists():
        raise SystemExit(1)
    (mock / "dispatched").write_text("1", encoding="utf-8")
    stdout_path = mock / "dispatch_stdout"
    if stdout_path.exists():
        sys.stdout.write(stdout_path.read_text(encoding="utf-8"))
    raise SystemExit(0)

if cmd == "run" and "list" in positionals:
    if opts.get("--repo") != OFFICIAL:
        note("run list repo was not official", 99)
    if (mock / "fail_initial_list").exists() and not (mock / "dispatched").exists():
        raise SystemExit(1)
    rows = [run_obj("50")]
    if (mock / "dispatched").exists() and not (mock / "hide_new_run").exists():
        rows.append(run_obj("90"))
    emit(rows, jq_expr)
    raise SystemExit(0)

if cmd == "run" and "view" in positionals:
    if opts.get("--repo") != OFFICIAL:
        note("run view repo was not official", 99)
    run_id = next((item for item in positionals if re.fullmatch(r"[0-9]+", item)), "")
    if run_id not in {"50", "90"}:
        note(f"unexpected run view {run_id}", 99)
    emit(run_obj(run_id), jq_expr)
    raise SystemExit(0)

if cmd == "api":
    path = next((item for item in positionals if not item.startswith("-")), "")
    if path == "user":
        if (mock / "user_api_fail").exists():
            raise SystemExit(1)
        login = (mock / "actor").read_text(encoding="utf-8").strip()
        emit({"login": login}, jq_expr)
        raise SystemExit(0)
    official_env = f"repos/{OFFICIAL}/environments/gcp-apply"
    pending_re = re.compile(rf"repos/{re.escape(OFFICIAL)}/actions/runs/([0-9]+)/pending_deployments")
    if path == official_env:
        if method != "GET":
            note("environment endpoint was not GET", 99)
        if (mock / "env_fail").exists():
            raise SystemExit(1)
        emit(json.loads((mock / "env.json").read_text(encoding="utf-8")), jq_expr)
        raise SystemExit(0)
    match = pending_re.fullmatch(path)
    if match:
        run_id = match.group(1)
        if run_id != "90":
            note(f"pending deployment call for run {run_id}", 99)
        if method == "POST":
            raw = sys.stdin.read() if input_mode == "-" else ""
            entry = {"path": path, "raw": raw}
            try:
                entry["payload"] = json.loads(raw)
            except json.JSONDecodeError:
                note("approve body was not JSON", 99)
            with (mock / "posts.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
            if (mock / "approve_fail").exists():
                raise SystemExit(1)
            sys.stdout.write("[]\n")
            raise SystemExit(0)
        if method != "GET":
            note(f"unexpected pending method {method}", 99)
        hits_path = mock / "pending_hits"
        hits = int(hits_path.read_text(encoding="utf-8") or "0") if hits_path.exists() else 0
        hits += 1
        hits_path.write_text(str(hits), encoding="utf-8")
        delay = int((mock / "pending_delay").read_text(encoding="utf-8").strip() or "0")
        if hits <= delay:
            emit([], jq_expr)
            raise SystemExit(0)
        emit(json.loads((mock / "pending.json").read_text(encoding="utf-8")), jq_expr)
        raise SystemExit(0)
    note(f"unexpected api path {path}", 99)

note(f"unexpected gh command {cmd}", 99)
PY
chmod +x "${BIN}/gh"

cat > "${BIN}/sleep" <<'SH'
#!/bin/sh
printf '%s\n' "$1" >> "$MOCK_DIR/sleep.log"
SH
chmod +x "${BIN}/sleep"

cat > "${BIN}/terraform" <<'SH'
#!/bin/sh
printf '%s\n' "terraform invoked" >> "$MOCK_DIR/fake_error"
exit 97
SH
chmod +x "${BIN}/terraform"
cp "${BIN}/terraform" "${BIN}/tofu"

if [[ "$(PATH="${BIN}:/usr/bin:/bin" command -v gh)" != "${BIN}/gh" ]]; then
  fail "fake gh is not first on PATH"
fi

bash -n "${script}"
bash -n "$0"

if grep -nE 'ChancheukMan-2526|CobusChan|YeeHimChow-2526|28895476687' "${script}"; then
  fail "script hardcodes a reviewer login or the live environment id"
fi
forbidden="$(printf '%s%s%s APPLY' '唔' '使' '打')"
if grep -nF "${forbidden}" "${script}"; then
  fail "script contains a phrase that must not be suggested"
fi
if grep -nE '^[[:space:]]*(sudo[[:space:]]+)?(terraform|tofu)([[:space:]]|$)' "${script}"; then
  fail "script invokes terraform"
fi

default_env='{
  "id": 424242,
  "name": "gcp-apply",
  "can_admins_bypass": false,
  "protection_rules": [
    {
      "type": "required_reviewers",
      "prevent_self_review": false,
      "reviewers": [
        {"type": "User", "reviewer": {"login": "listed-reviewer"}},
        {"type": "User", "reviewer": {"login": "second-reviewer"}},
        {"type": "Team", "reviewer": {"slug": "some-team", "name": "Some Team"}},
        {"type": "User", "reviewer": {"login": "bad login"}}
      ]
    }
  ]
}'

default_pending='[
  {
    "environment": {"id": 7, "name": "production"},
    "current_user_can_approve": true
  },
  {
    "environment": {"id": 424242, "name": "gcp-apply"},
    "current_user_can_approve": true
  }
]'

new_case() {
  name="$1"
  MOCK_DIR="$(mktemp -d "${tmp_root}/case.XXXXXX")"
  EXTRA_ENV_ARR=()
  printf '%s\n' 'second-reviewer' > "${MOCK_DIR}/actor"
  printf '%s\n' "${default_env}" > "${MOCK_DIR}/env.json"
  printf '%s\n' "${default_pending}" > "${MOCK_DIR}/pending.json"
  printf '%s\n' 'in_progress' > "${MOCK_DIR}/run_status"
  printf '%s\n' '' > "${MOCK_DIR}/run_conclusion"
  printf '%s\n' '0' > "${MOCK_DIR}/pending_delay"
  stdout_file="${MOCK_DIR}/stdout.txt"
  stderr_file="${MOCK_DIR}/stderr.txt"
}

invoke() {
  local input="$1"
  shift
  stdout_file="${MOCK_DIR}/stdout.txt"
  stderr_file="${MOCK_DIR}/stderr.txt"
  local -a cmd=(
    env -i
    "PATH=${BIN}:/usr/bin:/bin"
    "MOCK_DIR=${MOCK_DIR}"
    "LANG=C.UTF-8"
    "LC_ALL=C.UTF-8"
    "HOME=${HOME}"
  )
  if [[ "${#EXTRA_ENV_ARR[@]}" -gt 0 ]]; then
    cmd+=("${EXTRA_ENV_ARR[@]}")
  fi
  cmd+=(bash "${script}" "$@")
  set +e
  "${cmd[@]}" >"${stdout_file}" 2>"${stderr_file}" <<<"${input}"
  code=$?
  set -e
}

assert_eq() {
  [[ "$1" == "$2" ]] || fail "expected [$2] got [$1]"
}

assert_contains() {
  local file="$1"
  local needle="$2"
  grep -F -q -e "${needle}" "${file}" || fail "missing [${needle}]"
}

assert_not_contains() {
  local file="$1"
  local needle="$2"
  if grep -F -q -e "${needle}" "${file}"; then
    fail "unexpected [${needle}]"
  fi
}

assert_clean_fake() {
  if [[ -f "${MOCK_DIR}/fake_error" ]]; then
    fail "fake gh rejected a call: $(cat "${MOCK_DIR}/fake_error")"
  fi
}

assert_no_posts() {
  if [[ -f "${MOCK_DIR}/posts.jsonl" ]]; then
    fail "approved a deployment: $(cat "${MOCK_DIR}/posts.jsonl")"
  fi
}

assert_no_gh() {
  if [[ -f "${MOCK_DIR}/gh.log" ]]; then
    fail "gh was called"
  fi
}

assert_no_workflow() {
  python3 - "${MOCK_DIR}/gh.log" <<'PY'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
if not path.exists():
    raise SystemExit
for line in path.read_text(encoding="utf-8").splitlines():
    args = json.loads(line)
    if args[:2] == ["workflow", "run"]:
        raise SystemExit("workflow was dispatched")
    if any("pending_deployments" in arg for arg in args):
        raise SystemExit("pending deployment endpoint was called")
PY
}

assert_one_approval() {
  python3 - "${MOCK_DIR}" <<'PY'
import json, sys
from pathlib import Path
mock = Path(sys.argv[1])
log = (mock / "gh.log").read_text(encoding="utf-8")
if "actions/runs/50/pending_deployments" in log:
    raise SystemExit("touched run 50")
posts = [json.loads(line) for line in (mock / "posts.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
if len(posts) != 1:
    raise SystemExit(f"expected 1 post, got {len(posts)}")
post = posts[0]
if post["path"] != "repos/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/90/pending_deployments":
    raise SystemExit(post["path"])
payload = post["payload"]
if payload != {
    "environment_ids": [424242],
    "state": "approved",
    "comment": "Approved from scripts/dispatch-official-apply.sh for run 90 only.",
}:
    raise SystemExit(json.dumps(payload))
workflows = [json.loads(line) for line in log.splitlines() if json.loads(line)[:2] == ["workflow", "run"]]
if len(workflows) != 1:
    raise SystemExit(f"expected 1 workflow run, got {len(workflows)}")
PY
}

RUN_URL="https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/90"
OLD_URL="https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/50"

assert_found_run_stdout() {
  assert_eq "$(cat "${stdout_file}")" "${RUN_URL}"
  assert_contains "${stderr_file}" "This did not run terraform plan or terraform apply on this machine."
  assert_contains "${stderr_file}" "Dispatch itself does not approve the gcp-apply Environment."
  assert_contains "${stderr_file}" "${RUN_URL}"
}

assert_approved() {
  assert_eq "${code}" "0"
  assert_clean_fake
  assert_found_run_stdout
  assert_contains "${stderr_file}" "Approved the pending gcp-apply deployment for run 90 only."
  assert_not_contains "${stderr_file}" "so this script did not approve any deployment."
  assert_one_approval
}

assert_gui() {
  local reason="$1"
  assert_eq "${code}" "0"
  assert_clean_fake
  assert_found_run_stdout
  assert_contains "${stderr_file}" "${reason}"
  assert_contains "${stderr_file}" "Open this run and approve gcp-apply (Review deployments):"
  assert_contains "${stderr_file}" "Do not run this script again unless you mean to start another run."
  assert_not_contains "${stderr_file}" "Approved the pending gcp-apply deployment for run 90 only."
}

# --- cases ---

name="arguments"
new_case "arguments"
invoke 'APPLY' APPLY
assert_eq "${code}" "1"
assert_clean_fake
assert_no_gh
assert_contains "${stderr_file}" "this script does not take arguments"
assert_eq "$(cat "${stdout_file}")" ""

name="github actions"
new_case "github actions"
EXTRA_ENV_ARR=("GITHUB_ACTIONS=true")
invoke 'APPLY'
assert_eq "${code}" "1"
assert_clean_fake
assert_no_gh
assert_contains "${stderr_file}" "refusing to dispatch from GitHub Actions"

name="unauthenticated"
new_case "unauthenticated"
touch "${MOCK_DIR}/unauth"
invoke 'APPLY'
assert_eq "${code}" "1"
assert_clean_fake
assert_no_workflow
assert_contains "${stderr_file}" "gh is not authenticated for github.com"

name="actor unreadable"
new_case "actor unreadable"
touch "${MOCK_DIR}/user_api_fail"
printf '%s\n' 'github.com' '  Logged in to github.com (keyring)' > "${MOCK_DIR}/auth_status_text"
invoke 'APPLY'
assert_eq "${code}" "1"
assert_clean_fake
assert_no_workflow
assert_contains "${stderr_file}" "the current login could not be read"

name="confirm rejected"
for bad in 'apply' 'APPLY ' '' ' APPLY'; do
  new_case "confirm rejected [${bad}]"
  invoke "${bad}"
  assert_eq "${code}" "1"
  assert_clean_fake
  assert_no_workflow
  assert_contains "${stderr_file}" "confirmation was not exactly APPLY. Nothing was dispatched."
  assert_contains "${stderr_file}" "Type APPLY to dispatch. Any other input does nothing."
done

name="initial list failure"
new_case "initial list failure"
touch "${MOCK_DIR}/fail_initial_list"
invoke 'APPLY'
assert_eq "${code}" "1"
assert_clean_fake
assert_no_workflow
assert_contains "${stderr_file}" "could not read existing Apply runs, so nothing was dispatched."

name="dispatch failure"
new_case "dispatch failure"
touch "${MOCK_DIR}/dispatch_fail"
invoke 'APPLY'
assert_eq "${code}" "1"
assert_clean_fake
assert_no_posts
assert_contains "${stderr_file}" "could not dispatch the official Apply workflow. Nothing else was started."
if [[ -f "${MOCK_DIR}/dispatched" ]]; then
  fail "dispatch was recorded after failure"
fi

name="happy list"
new_case "happy list"
invoke 'APPLY'
assert_approved

name="happy direct url"
new_case "happy direct url"
printf '%s\n' "${RUN_URL}" > "${MOCK_DIR}/dispatch_stdout"
invoke 'APPLY'
assert_approved

name="crlf confirm"
new_case "crlf confirm"
invoke $'APPLY\r'
assert_approved

name="stale direct url"
new_case "stale direct url"
printf '%s\n' "${OLD_URL}" > "${MOCK_DIR}/dispatch_stdout"
invoke 'APPLY'
assert_approved

name="auth status actor"
new_case "auth status actor"
touch "${MOCK_DIR}/user_api_fail"
printf '%s\n' '  Logged in to github.com account second-reviewer (keyring)' > "${MOCK_DIR}/auth_status_text"
invoke 'APPLY'
assert_approved

name="non reviewer"
new_case "non reviewer"
printf '%s\n' 'not-listed' > "${MOCK_DIR}/actor"
invoke 'APPLY'
assert_gui "The logged-in gh account (not-listed) is not a listed gcp-apply reviewer, so this script did not approve any deployment."
assert_no_posts
assert_not_contains "${MOCK_DIR}/gh.log" "pending_deployments"
if [[ -f "${MOCK_DIR}/sleep.log" ]] && grep -q -e '^5$' "${MOCK_DIR}/sleep.log"; then
  fail "non-reviewer waited for a pending deployment"
fi

name="lookalike login"
new_case "lookalike login"
printf '%s\n' 'second-reviewer-extra' > "${MOCK_DIR}/actor"
invoke 'APPLY'
assert_gui "The logged-in gh account (second-reviewer-extra) is not a listed gcp-apply reviewer, so this script did not approve any deployment."
assert_no_posts

name="team slug"
new_case "team slug"
printf '%s\n' 'some-team' > "${MOCK_DIR}/actor"
invoke 'APPLY'
assert_gui "The logged-in gh account (some-team) is not a listed gcp-apply reviewer, so this script did not approve any deployment."
assert_no_posts

name="environment api failure"
new_case "environment api failure"
touch "${MOCK_DIR}/env_fail"
invoke 'APPLY'
assert_gui "Could not read the live gcp-apply reviewer list, so this script did not approve any deployment."
assert_no_posts
assert_not_contains "${MOCK_DIR}/gh.log" "pending_deployments"

name="empty reviewer list"
new_case "empty reviewer list"
python3 - "${MOCK_DIR}/env.json" <<'PY'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
env = json.loads(path.read_text(encoding="utf-8"))
env["protection_rules"] = [{
    "type": "required_reviewers",
    "prevent_self_review": False,
    "reviewers": [{"type": "Team", "reviewer": {"slug": "some-team", "name": "Some Team"}}],
}]
path.write_text(json.dumps(env), encoding="utf-8")
PY
invoke 'APPLY'
assert_gui "The logged-in gh account (second-reviewer) is not a listed gcp-apply reviewer, so this script did not approve any deployment."
assert_no_posts

name="wrong environment id"
new_case "wrong environment id"
printf '%s\n' '[{"environment":{"id":999,"name":"gcp-apply"},"current_user_can_approve":true}]' > "${MOCK_DIR}/pending.json"
invoke 'APPLY'
assert_gui "The pending deployment for this run did not match gcp-apply, so this script did not approve any deployment."
assert_no_posts

name="wrong environment name"
new_case "wrong environment name"
printf '%s\n' 'completed' > "${MOCK_DIR}/run_status"
printf '%s\n' 'success' > "${MOCK_DIR}/run_conclusion"
printf '%s\n' '[{"environment":{"id":424242,"name":"production"},"current_user_can_approve":true}]' > "${MOCK_DIR}/pending.json"
invoke 'APPLY'
assert_gui "This run has no pending gcp-apply deployment waiting, so this script did not approve any deployment."
assert_no_posts

name="cannot approve"
new_case "cannot approve"
python3 - "${MOCK_DIR}/pending.json" <<'PY'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
rows = json.loads(path.read_text(encoding="utf-8"))
for row in rows:
    if row["environment"]["name"] == "gcp-apply":
        row["current_user_can_approve"] = False
path.write_text(json.dumps(rows), encoding="utf-8")
PY
invoke 'APPLY'
assert_gui "The logged-in gh account cannot approve this run's pending gcp-apply deployment, so this script did not approve any deployment."
assert_no_posts

name="approve api failure"
new_case "approve api failure"
touch "${MOCK_DIR}/approve_fail"
invoke 'APPLY'
assert_gui "Approving the pending gcp-apply deployment for this run failed, so this script did not approve any deployment."
assert_one_approval

name="pending delayed"
new_case "pending delayed"
printf '%s\n' '2' > "${MOCK_DIR}/pending_delay"
invoke 'APPLY'
assert_approved
assert_eq "$(grep -c -e '^5$' "${MOCK_DIR}/sleep.log")" "2"

name="run already finished"
new_case "run already finished"
printf '%s\n' 'completed' > "${MOCK_DIR}/run_status"
printf '%s\n' 'success' > "${MOCK_DIR}/run_conclusion"
printf '%s\n' '[]' > "${MOCK_DIR}/pending.json"
invoke 'APPLY'
assert_gui "This run has no pending gcp-apply deployment waiting, so this script did not approve any deployment."
assert_no_posts
if [[ -f "${MOCK_DIR}/sleep.log" ]] && grep -q -e '^5$' "${MOCK_DIR}/sleep.log"; then
  fail "finished run kept polling"
fi

name="pending timeout"
new_case "pending timeout"
printf '%s\n' '[]' > "${MOCK_DIR}/pending.json"
invoke 'APPLY'
assert_gui "The pending gcp-apply deployment for this run was not visible in time, so this script did not approve any deployment."
assert_no_posts
attempts="$(sed -n 's/^PENDING_POLL_ATTEMPTS=\([0-9][0-9]*\)$/\1/p' "${script}")"
assert_eq "${attempts}" "60"
assert_eq "$(grep -c -e '^5$' "${MOCK_DIR}/sleep.log")" "${attempts}"

name="run not found"
new_case "run not found"
touch "${MOCK_DIR}/hide_new_run"
invoke 'APPLY'
assert_eq "${code}" "0"
assert_clean_fake
assert_no_posts
assert_not_contains "${MOCK_DIR}/gh.log" "pending_deployments"
assert_contains "${stderr_file}" "This script did not approve any deployment, because it could not identify the new run."
assert_contains "${stderr_file}" "Review deployments"
assert_eq "$(cat "${stdout_file}")" ""
assert_eq "$(grep -c -e '^3$' "${MOCK_DIR}/sleep.log")" "20"

printf 'ok\n'
