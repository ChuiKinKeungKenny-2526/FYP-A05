#!/usr/bin/env bash
# Local tests for ci/apply-pin-cutover.sh. Uses stub terraform and gcloud.
# Does not call Google Cloud and does not push.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "${root}"

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

vars_snapshot="$(mktemp)"
tfvars_snapshot="$(mktemp)"
cp variables.tf "${vars_snapshot}"
cp ci/terraform-ci.tfvars "${tfvars_snapshot}"
cleanup() {
  if ! cmp -s variables.tf "${vars_snapshot}" || ! cmp -s ci/terraform-ci.tfvars "${tfvars_snapshot}"; then
    cp "${vars_snapshot}" variables.tf
    cp "${tfvars_snapshot}" ci/terraform-ci.tfvars
    echo "Restored traffic pin files after the cutover test." >&2
  fi
  rm -f "${vars_snapshot}" "${tfvars_snapshot}"
  rm -f tfplan-cutover.json tfplan-cutover.txt tfplan-cutover
  rm -rf "${tmp:-}"
}
trap cleanup EXIT

pin="$(python3 - <<'PY'
import importlib.util
from pathlib import Path
path = Path("ci/traffic_pin.py")
spec = importlib.util.spec_from_file_location("traffic_pin", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
text = Path("variables.tf").read_text(encoding="utf-8")
tfvars = Path("ci/terraform-ci.tfvars").read_text(encoding="utf-8")
print(module.effective_revision(text, tfvars))
PY
)"
project="total-velocity-507606-q2"
old_image="asia-east2-docker.pkg.dev/${project}/hkparking/server@sha256:$(printf 'a%.0s' {1..64})"
new_image="asia-east2-docker.pkg.dev/${project}/hkparking/server@sha256:$(printf 'b%.0s' {1..64})"
new_rev="backend-ai-service-00010-abc"
sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

tmp="$(mktemp -d)"

python3 - <<PY
import json
from pathlib import Path
pin = "${pin}"
old = "${old_image}"
new = "${new_image}"
created = "${new_rev}"

def resource(image, revision):
    return {
        "name": "backend-ai-service",
        "location": "asia-east2",
        "project": "${project}",
        "template": [{"containers": [{"image": image}]}],
        "traffic": [
            {"percent": 100, "revision": revision, "tag": "", "type": "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION"},
            {"percent": 0, "revision": revision, "tag": "cand", "type": "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION"},
        ],
    }

pin_plan = {
    "resource_changes": [{
        "address": "google_cloud_run_v2_service.backend",
        "change": {"actions": ["update"], "before": resource(old, pin), "after": resource(new, pin)},
    }]
}
knob_plan = {
    "resource_changes": [{
        "address": "google_cloud_run_v2_service.backend",
        "change": {
            "actions": ["update"],
            "before": resource(old, pin) | {"template": [{"containers": [{"image": old}], "max_instance_request_concurrency": 160}]},
            "after": resource(old, pin) | {"template": [{"containers": [{"image": old}], "max_instance_request_concurrency": 80}]},
        },
    }]
}
cutover = {
    "resource_changes": [{
        "address": "google_cloud_run_v2_service.backend",
        "change": {"actions": ["update"], "before": resource(new, pin), "after": resource(new, created)},
    }]
}
Path("${tmp}/pin.json").write_text(json.dumps(pin_plan), encoding="utf-8")
Path("${tmp}/knob.json").write_text(json.dumps(knob_plan), encoding="utf-8")
Path("${tmp}/cutover.json").write_text(json.dumps(cutover), encoding="utf-8")
Path("${tmp}/service-not-ready.json").write_text(json.dumps({
    "status": {"latestCreatedRevisionName": created}
}), encoding="utf-8")
Path("${tmp}/revision-not-ready.json").write_text(json.dumps({
    "metadata": {"name": created, "creationTimestamp": "2026-12-01T00:00:30Z"},
    "spec": {"containers": [{"image": new}]},
    "status": {"conditions": [{"type": "Ready", "status": "False"}]},
}), encoding="utf-8")
Path("${tmp}/revision-ready.json").write_text(json.dumps({
    "metadata": {"name": created, "creationTimestamp": "2026-12-01T00:00:30Z"},
    "spec": {"containers": [{"image": new}]},
    "status": {"conditions": [{"type": "Ready", "status": "True"}]},
}), encoding="utf-8")
Path("${tmp}/service-live.json").write_text(json.dumps({
    "status": {"traffic": [
        {"percent": 100, "revisionName": created, "tag": ""},
        {"percent": 0, "revisionName": created, "tag": "cand"},
    ]}
}), encoding="utf-8")
PY

mkdir -p "${tmp}/bin"
cat > "${tmp}/bin/terraform" <<EOF
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "\$*" >> "${tmp}/terraform.log"
if [[ "\$1" == "show" ]]; then
  cat "${tmp}/cutover.json"
  exit 0
fi
exit 0
EOF
cat > "${tmp}/bin/gcloud" <<EOF
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "\$*" >> "${tmp}/gcloud.log"
joined="\$*"
if [[ "\${joined}" == *"services describe"* ]]; then
  if [[ "\${CUTOVER_GCLOUD_MODE}" == "live" ]]; then
    cat "${tmp}/service-live.json"
  else
    cat "${tmp}/service-not-ready.json"
  fi
  exit 0
fi
if [[ "\${joined}" == *"revisions describe"* ]]; then
  if [[ "\${CUTOVER_GCLOUD_MODE}" == "ready" || "\${CUTOVER_GCLOUD_MODE}" == "live" ]]; then
    cat "${tmp}/revision-ready.json"
  else
    cat "${tmp}/revision-not-ready.json"
  fi
  exit 0
fi
echo "unexpected gcloud \$*" >&2
exit 1
EOF
chmod +x "${tmp}/bin/terraform" "${tmp}/bin/gcloud"

export PATH="${tmp}/bin:${PATH}"
export GITHUB_SHA="${sha}"
export REQUIRE_MAIN_TIP_SKIP_FETCH=1
export REQUIRE_MAIN_TIP_HEAD="${sha}"
export REQUIRE_MAIN_TIP_ORIGIN="${sha}"
export PIN_APPLY_STARTED_AT="2026-12-01T00:00:00Z"
export READY_WAIT_TEST=1
export READY_TIMEOUT_S=0
export READY_POLL_S=0
unset GITHUB_ACTIONS || true

: > "${tmp}/terraform.log"
: > "${tmp}/gcloud.log"
export CUTOVER_GCLOUD_MODE=not-ready
if bash ci/apply-pin-cutover.sh "${tmp}/knob.json" > "${tmp}/knob.out"; then
  grep -q "does not cut" "${tmp}/knob.out" || fail "knob output did not skip the cut"
else
  fail "knob-only apply should skip the cut and succeed"
fi
if [[ -s "${tmp}/terraform.log" ]]; then
  fail "knob-only apply invoked terraform"
fi

: > "${tmp}/terraform.log"
if bash ci/apply-pin-cutover.sh "${tmp}/pin.json" > "${tmp}/not-ready.out" 2> "${tmp}/not-ready.err"; then
  fail "a revision that stays not Ready must fail"
fi
if ! grep -q "did not become Ready" "${tmp}/not-ready.out" "${tmp}/not-ready.err"; then
  echo "---- not-ready output ----"
  cat "${tmp}/not-ready.out" "${tmp}/not-ready.err"
  fail "missing not-ready message"
fi
if ! grep -q "No recording pull request" "${tmp}/not-ready.out" "${tmp}/not-ready.err"; then
  fail "not-ready path did not refuse the recording pull request"
fi
# The guard prints the failure on stderr, which the script may not capture.
# Re-run is unnecessary: terraform.log must stay empty.
if [[ -s "${tmp}/terraform.log" ]]; then
  fail "not-ready path invoked terraform"
fi

export REQUIRE_MAIN_TIP_ORIGIN="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
: > "${tmp}/terraform.log"
if bash ci/apply-pin-cutover.sh "${tmp}/pin.json" > "${tmp}/moved.out" 2> "${tmp}/moved.err"; then
  fail "moved origin/main must fail before the traffic cut"
fi
grep -q "origin/main" "${tmp}/moved.err" || fail "moved main did not report the tip guard"
if [[ -s "${tmp}/terraform.log" ]]; then
  fail "moved main invoked the traffic-cut terraform"
fi
export REQUIRE_MAIN_TIP_ORIGIN="${sha}"

export CUTOVER_GCLOUD_MODE=ready
export APPLY_CUTOVER_SKIP_GITHUB=1
# verify-traffic describes the service after apply. The stub switches to the
# live payload once terraform apply has been recorded. The wait uses revisions
# describe, which stays Ready in this mode.
cat > "${tmp}/bin/gcloud" <<EOF
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "\$*" >> "${tmp}/gcloud.log"
joined="\$*"
if [[ "\${joined}" == *"services describe"* ]]; then
  if grep -q '^apply ' "${tmp}/terraform.log"; then
    cat "${tmp}/service-live.json"
  else
    cat "${tmp}/service-not-ready.json"
  fi
  exit 0
fi
if [[ "\${joined}" == *"revisions describe"* ]]; then
  cat "${tmp}/revision-ready.json"
  exit 0
fi
echo "unexpected gcloud \$*" >&2
exit 1
EOF
chmod +x "${tmp}/bin/gcloud"
: > "${tmp}/terraform.log"
: > "${tmp}/gcloud.log"
bash ci/apply-pin-cutover.sh "${tmp}/pin.json" > "${tmp}/ready.out"
grep -q "backend_traffic_revision=${new_rev}" "${tmp}/terraform.log" || fail "cutover plan did not pin the new revision"
grep -q '^apply ' "${tmp}/terraform.log" || fail "cutover did not apply"
grep -q "Traffic cut to ${new_rev}" "${tmp}/ready.out" || fail "ready path did not report the cut"
if ! cmp -s variables.tf "${vars_snapshot}" || ! cmp -s ci/terraform-ci.tfvars "${tfvars_snapshot}"; then
  fail "ready-path test rewrote the git pin"
fi

echo "apply-pin-cutover tests passed"
