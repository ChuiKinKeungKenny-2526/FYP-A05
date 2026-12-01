#!/usr/bin/env bash
# After a successful official apply, cut traffic only when that apply was
# pin-only. Waits until the new revision is Ready, then runs a second locked
# plan/apply that retargets both traffic blocks onto that revision. Opens a
# recording pull request afterwards. Does not build or push an image, does not
# switch allocation to LATEST, and does not push to main.
set -euo pipefail

plan_json="${1:?locked plan JSON is required}"
repo_root="$(cd "$(dirname "$0")/.." && pwd)"
cd "${repo_root}"

kind="$(python3 ci/check-terraform-plan.py --classify "${plan_json}")"
if [[ "${kind}" != "pin-only" ]]; then
  echo "Official apply kind is ${kind}. This run does not cut Cloud Run traffic."
  exit 0
fi

bash ci/require-main-tip.sh

image="$(python3 ci/official_apply_guard.py pinned-image "${plan_json}")"
read -r service region project < <(python3 ci/official_apply_guard.py service-location "${plan_json}")
previous="$(python3 ci/traffic_pin.py --head-pair | awk '{print $2}')"
if [[ -z "${previous}" ]]; then
  echo "::error::Could not read the git traffic pin. Not cutting traffic."
  exit 1
fi
if [[ -z "${PIN_APPLY_STARTED_AT:-}" ]]; then
  echo "::error::PIN_APPLY_STARTED_AT is empty. Not cutting traffic."
  exit 1
fi

if ! new_rev="$(
  python3 ci/official_apply_guard.py wait-ready \
    --service "${service}" \
    --region "${region}" \
    --project "${project}" \
    --image "${image}" \
    --previous "${previous}" \
    --started-at "${PIN_APPLY_STARTED_AT}"
)"; then
  echo "::error::The new revision did not become Ready. Traffic stays on ${previous}. No recording pull request."
  exit 1
fi

# wait-ready prints errors on stderr and the revision on stdout. A failed
# command substitution above already exited. Reject anything that is not a
# single revision token before it is interpolated into terraform -var.
if [[ ! "${new_rev}" =~ ^[a-z]([a-z0-9-]{0,61}[a-z0-9])?$ ]]; then
  echo "::error::Refusing traffic cut onto unexpected revision name."
  exit 1
fi
if [[ "${new_rev}" == "${previous}" ]]; then
  echo "::error::Refusing to cut traffic back onto the git pin ${previous}."
  exit 1
fi

bash ci/require-main-tip.sh

set +e
terraform plan -input=false -lock=true -no-color \
  -var-file=ci/terraform-ci.tfvars \
  -var "backend_traffic_revision=${new_rev}" \
  -out=tfplan-cutover \
  -detailed-exitcode
code=$?
set -e
if [[ "${code}" -eq 1 ]]; then
  echo "::error::Locked traffic-cut plan failed to run. Traffic stays on ${previous}. No recording pull request."
  exit 1
fi
terraform show -no-color tfplan-cutover | tee tfplan-cutover.txt
terraform show -json tfplan-cutover > tfplan-cutover.json
python3 ci/check-terraform-plan.py --from-git --cutover-revision "${new_rev}" tfplan-cutover.json
terraform apply -input=false -lock=true -no-color -auto-approve tfplan-cutover

python3 ci/official_apply_guard.py verify-traffic \
  --service "${service}" \
  --region "${region}" \
  --project "${project}" \
  --revision "${new_rev}"

if ! bash ci/require-main-tip.sh; then
  echo "::error::Live traffic was cut to ${new_rev}, but origin/main is no longer the approved commit. Not opening a recording pull request. Do not run official apply again until a human records ${new_rev} in backend_traffic_revision."
  exit 1
fi

if [[ "${APPLY_CUTOVER_SKIP_GITHUB:-}" == "1" ]]; then
  if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
    echo "::error::APPLY_CUTOVER_SKIP_GITHUB is not allowed on GitHub Actions."
    exit 1
  fi
  echo "Traffic cut to ${new_rev} verified. GitHub recording step skipped by the local test hook."
  exit 0
fi

branch="traffic-record/${new_rev}"
case "${branch}" in
  main|refs/heads/main|*/main)
    echo "::error::Refusing to push the recording commit onto main."
    exit 1
    ;;
esac

python3 ci/traffic_pin.py --rewrite "${new_rev}"
git add -- variables.tf ci/terraform-ci.tfvars
mapfile -t staged < <(git diff --cached --name-only)
if [[ "${#staged[@]}" -lt 1 || "${#staged[@]}" -gt 2 ]]; then
  echo "::error::Recording commit would change unexpected files. Not pushing."
  exit 1
fi
for path in "${staged[@]}"; do
  case "${path}" in
    variables.tf|ci/terraform-ci.tfvars) ;;
    *)
      echo "::error::Recording commit would change ${path}. Not pushing."
      exit 1
      ;;
  esac
done

git -c user.name="github-actions[bot]" \
  -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -m "Record Cloud Run traffic revision ${new_rev}"

if [[ -z "${GH_TOKEN:-}" || -z "${GH_REPO:-}" ]]; then
  echo "::error::Live traffic was cut to ${new_rev}, but GH_TOKEN or GH_REPO is missing. Not opening a recording pull request. Record backend_traffic_revision=${new_rev} in variables.tf and ci/terraform-ci.tfvars."
  exit 1
fi

echo "Live traffic is on ${new_rev}. Opening recording branch ${branch}. If the pull request cannot be opened, record that revision by hand and do not run official apply again."
git push origin "HEAD:refs/heads/${branch}"
body_file="$(mktemp)"
python3 ci/traffic_pin.py --body "${new_rev}" > "${body_file}"
gh pr create \
  --repo "${GH_REPO}" \
  --base main \
  --head "${branch}" \
  --title "Record Cloud Run traffic revision ${new_rev}" \
  --body-file "${body_file}"
rm -f "${body_file}"

# GITHUB_TOKEN does not start pull_request workflows. workflow_dispatch does
# run, and the required check is the ci job in ci.yml. This does not apply.
gh workflow run ci.yml --repo "${GH_REPO}" --ref "${branch}"
echo "Opened recording pull request for ${new_rev} and dispatched CI on ${branch}."
