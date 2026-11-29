#!/usr/bin/env bash
# Dispatch the official Apply workflow on main, then print the new run URL.
#
# This does not run terraform plan or terraform apply. It does not approve
# the gcp-apply Environment. The operator must type APPLY first.
# Target repository is fixed. A checkout or GH_REPO pointing at any other
# fork is ignored.

set -euo pipefail

OFFICIAL_REPO="ChuiKinKeungKenny-2526/FYP-A05"
WORKFLOW_FILE="apply.yml"
REF="main"
CLOCK_SKEW_S=60

export GH_HOST="github.com"
export GH_REPO="${OFFICIAL_REPO}"
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

die() {
  printf 'error: %s\n' "$1" >&2
  exit 1
}

iso_to_epoch() {
  local ts="$1"
  local core epoch
  ts="${ts%$'\r'}"
  core="${ts%%.*}"
  core="${core%Z}"
  if epoch="$(date -u -d "${core}Z" +%s 2>/dev/null)"; then
    printf '%s\n' "${epoch}"
    return 0
  fi
  if epoch="$(date -u -j -f "%Y-%m-%dT%H:%M:%SZ" "${core}Z" +%s 2>/dev/null)"; then
    printf '%s\n' "${epoch}"
    return 0
  fi
  return 1
}

run_id_from_url() {
  local url="$1"
  if [[ "${url}" =~ ^https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/([0-9]+)$ ]]; then
    printf '%s\n' "${BASH_REMATCH[1]}"
    return 0
  fi
  return 1
}

extract_official_run_url() {
  local text="$1"
  local line url=""
  while IFS= read -r line || [[ -n "${line}" ]]; do
    line="${line%$'\r'}"
    line="${line#"${line%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    if [[ "${line}" =~ ^https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/[0-9]+$ ]]; then
      if [[ -n "${url}" && "${url}" != "${line}" ]]; then
        return 1
      fi
      url="${line}"
    fi
  done <<< "${text}"
  [[ -n "${url}" ]] || return 1
  printf '%s\n' "${url}"
}

run_is_new_official_apply() {
  local id="$1"
  local tsv id2 event branch created url name epoch
  if ! tsv="$(gh run view "${id}" --repo "${OFFICIAL_REPO}" \
    --json databaseId,event,headBranch,createdAt,url,name \
    --jq '[.databaseId, .event, .headBranch, .createdAt, .url, .name] | @tsv' \
    </dev/null)"; then
    return 1
  fi
  IFS="$(printf '\t')" read -r id2 event branch created url name <<< "${tsv}"
  # 1 = the run could not be read yet. 2 = a run was read and it is not the new official apply.
  [[ "${id2}" == "${id}" ]] || return 2
  [[ "${event}" == "workflow_dispatch" ]] || return 2
  [[ "${branch}" == "${REF}" ]] || return 2
  [[ "${name}" == "Apply" ]] || return 2
  [[ "${url}" == "https://github.com/${OFFICIAL_REPO}/actions/runs/${id}" ]] || return 2
  epoch="$(iso_to_epoch "${created}")" || return 2
  [[ "${epoch}" -ge "$((start_epoch - CLOCK_SKEW_S))" ]] || return 2
  return 0
}

pick_new_run_url() {
  local id created url epoch best_id="" best_url=""
  while IFS="$(printf '\t')" read -r id created url; do
    [[ "${id}" =~ ^[0-9]+$ ]] || continue
    [[ "${id}" -gt "${before_max}" ]] || continue
    url="${url%$'\r'}"
    [[ "${url}" =~ ^https://github.com/ChuiKinKeungKenny-2526/FYP-A05/actions/runs/[0-9]+$ ]] || continue
    epoch="$(iso_to_epoch "${created}")" || continue
    [[ "${epoch}" -ge "$((start_epoch - CLOCK_SKEW_S))" ]] || continue
    if [[ -z "${best_id}" || "${id}" -lt "${best_id}" ]]; then
      best_id="${id}"
      best_url="${url}"
    fi
  done < <(gh run list --repo "${OFFICIAL_REPO}" \
    --workflow "${WORKFLOW_FILE}" \
    --branch "${REF}" \
    --event workflow_dispatch \
    --user "${actor}" \
    --limit 20 \
    --json databaseId,createdAt,url,event,headBranch,name \
    --jq '.[] | select(.event == "workflow_dispatch" and .headBranch == "main" and .name == "Apply") | [.databaseId, .createdAt, .url] | @tsv' \
    </dev/null)
  [[ -n "${best_url}" ]] || return 1
  printf '%s\n' "${best_url}"
}

print_success() {
  local url="$1"
  cat >&2 <<EOF
Dispatched the official Apply workflow on main of https://github.com/${OFFICIAL_REPO}.
This did not run terraform plan or terraform apply, and it did not approve the gcp-apply Environment.

Open the run below and approve gcp-apply. Listed reviewers may approve their own run.
Apply starts only after that approval.
EOF
  printf '%s\n' "${url}"
}

print_dispatched_without_url() {
  cat >&2 <<EOF
The official Apply workflow dispatch was submitted on main of https://github.com/${OFFICIAL_REPO}, but the new run URL was not visible yet.
Open https://github.com/${OFFICIAL_REPO}/actions/workflows/apply.yml and approve gcp-apply on the newest run for branch main.
Listed reviewers may approve their own run.
Do not run this script again unless you mean to start another run.
EOF
}

if [[ -n "${GITHUB_ACTIONS:-}" ]]; then
  die "refusing to dispatch from GitHub Actions. Push and merge must not start official apply."
fi

if [[ "$#" -ne 0 ]]; then
  die "this script does not take arguments. It only dispatches ${WORKFLOW_FILE} on main of https://github.com/${OFFICIAL_REPO}."
fi

if ! command -v gh >/dev/null 2>&1; then
  die "gh (GitHub CLI) was not found on PATH. Install it from https://cli.github.com/, run 'gh auth login', then try again."
fi

if ! gh auth status --hostname github.com >/dev/null 2>&1; then
  die "gh is not authenticated for github.com. Run 'gh auth login', then try again."
fi

actor=""
if actor="$(gh api user --jq .login 2>/dev/null)"; then
  actor="${actor%$'\r'}"
  actor="${actor//$'\n'/}"
fi
if [[ ! "${actor}" =~ ^[A-Za-z0-9-]+$ ]]; then
  # Some tokens cannot call /user. auth status still names the logged-in account.
  # Do not print that output: it can include a token line.
  actor=""
  auth_text="$(gh auth status --hostname github.com 2>&1 || true)"
  if [[ "${auth_text}" =~ account[[:space:]]([A-Za-z0-9-]+) ]]; then
    actor="${BASH_REMATCH[1]}"
  fi
  unset auth_text
fi
if [[ ! "${actor}" =~ ^[A-Za-z0-9-]+$ ]]; then
  die "gh is authenticated, but the current login could not be read. Run 'gh auth login', then try again."
fi

cat >&2 <<EOF
This dispatches the official Apply workflow (.github/workflows/${WORKFLOW_FILE}) on branch main of
https://github.com/${OFFICIAL_REPO}
with confirm set to APPLY.

It does not run terraform plan or terraform apply on this machine.
It does not approve the gcp-apply Environment. A listed reviewer still has to approve that run.
Listed reviewers may approve their own run.

Type APPLY to dispatch. Any other input does nothing.
EOF
printf 'Confirmation: ' >&2
confirm=""
IFS= read -r confirm || true
confirm="${confirm%$'\r'}"
if [[ "${confirm}" != "APPLY" ]]; then
  die "confirmation was not exactly APPLY. Nothing was dispatched."
fi

start_epoch="$(date -u +%s)"
if ! before_max="$(gh run list --repo "${OFFICIAL_REPO}" \
  --workflow "${WORKFLOW_FILE}" \
  --branch "${REF}" \
  --event workflow_dispatch \
  --user "${actor}" \
  --limit 20 \
  --json databaseId \
  --jq '[.[].databaseId] | max // 0' \
  </dev/null)"; then
  die "could not read existing Apply runs, so nothing was dispatched."
fi
before_max="${before_max%$'\r'}"
if [[ ! "${before_max}" =~ ^[0-9]+$ ]]; then
  die "could not read existing Apply runs, so nothing was dispatched."
fi

dispatch_out=""
if ! dispatch_out="$(gh workflow run "${WORKFLOW_FILE}" \
  --repo "${OFFICIAL_REPO}" \
  --ref "${REF}" \
  --raw-field "confirm=APPLY" \
  </dev/null)"; then
  die "could not dispatch the official Apply workflow. Nothing else was started."
fi

direct_url=""
if direct_url="$(extract_official_run_url "${dispatch_out}")" \
  && direct_id="$(run_id_from_url "${direct_url}")"; then
  attempt=0
  while [[ "${attempt}" -lt 5 ]]; do
    attempt=$((attempt + 1))
    view_rc=0
    run_is_new_official_apply "${direct_id}" || view_rc=$?
    if [[ "${view_rc}" -eq 0 ]]; then
      print_success "${direct_url}"
      exit 0
    fi
    if [[ "${view_rc}" -eq 2 ]]; then
      break
    fi
    sleep 2
  done
fi

attempt=0
while [[ "${attempt}" -lt 20 ]]; do
  attempt=$((attempt + 1))
  candidate=""
  if candidate="$(pick_new_run_url)"; then
    candidate_id="$(run_id_from_url "${candidate}")" || candidate_id=""
    if [[ -n "${candidate_id}" ]]; then
      view_rc=0
      run_is_new_official_apply "${candidate_id}" || view_rc=$?
      if [[ "${view_rc}" -eq 0 ]]; then
        print_success "${candidate}"
        exit 0
      fi
    fi
  fi
  sleep 3
done

print_dispatched_without_url
exit 0
