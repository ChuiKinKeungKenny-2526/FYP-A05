#!/usr/bin/env bash
# Dispatch the official Apply workflow on main, then print the new run URL.
#
# The operator must type APPLY first. This does not run terraform plan or
# terraform apply. Dispatch itself does not approve the gcp-apply Environment.
# After the new run is identified, if the logged-in gh account is a listed
# reviewer on that Environment, this script approves only that run.
# It never approves any other run. The GitHub page path stays available.
# Target repository is fixed. A checkout or GH_REPO pointing at any other
# fork is ignored.

set -euo pipefail

OFFICIAL_REPO="ChuiKinKeungKenny-2526/FYP-A05"
WORKFLOW_FILE="apply.yml"
REF="main"
ENVIRONMENT_NAME="gcp-apply"
CLOCK_SKEW_S=60
# The plan job finishes before gcp-apply is pending. Recent plan jobs took
# about a minute. 60 checks, 5 seconds apart, is the longest this script waits
# for that one run. It then stops without approving.
PENDING_POLL_ATTEMPTS=60
PENDING_POLL_SLEEP_S=5

export GH_HOST="github.com"
export GH_REPO="${OFFICIAL_REPO}"
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

url_to_print=""
url_printed=0

# Invoked by the EXIT trap, including after an unexpected failure once a run URL exists.
# shellcheck disable=SC2317
on_exit() {
  if [[ -n "${url_to_print}" && "${url_printed}" != "1" ]]; then
    printf '%s\n' "${url_to_print}"
    url_printed=1
  fi
}
trap on_exit EXIT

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

print_watch_gui() {
  local url="$1"
  local reason="$2"
  cat >&2 <<EOF
${reason}
Open this run and approve gcp-apply (Review deployments):
${url}
Do not run this script again unless you mean to start another run.
EOF
}

print_dispatched_without_url() {
  cat >&2 <<EOF
The official Apply workflow dispatch was submitted on main of https://github.com/${OFFICIAL_REPO}, but the new run URL was not visible yet.
This script did not approve any deployment, because it could not identify the new run.
Open https://github.com/${OFFICIAL_REPO}/actions/workflows/apply.yml and approve gcp-apply on the run this dispatch started (Review deployments).
Do not run this script again unless you mean to start another run.
EOF
}

load_gcp_apply_gate() {
  local raw kind value
  gcp_apply_env_id=""
  gcp_apply_reviewers=()
  if ! raw="$(gh api --hostname github.com \
    -H "Accept: application/vnd.github+json" \
    -H "X-GitHub-Api-Version: 2022-11-28" \
    "repos/${OFFICIAL_REPO}/environments/${ENVIRONMENT_NAME}" \
    --jq 'select(.name == "gcp-apply") | ((["id", (.id | tostring)] | @tsv), (.protection_rules[]? | select(.type == "required_reviewers") | .reviewers[]? | select(.type == "User" and (.reviewer.login | type == "string") and (.reviewer.login | test("^[A-Za-z0-9-]+$"))) | ["reviewer", .reviewer.login] | @tsv))' \
    </dev/null)"; then
    return 1
  fi
  while IFS="$(printf '\t')" read -r kind value; do
    kind="${kind%$'\r'}"
    value="${value%$'\r'}"
    if [[ "${kind}" == "id" && "${value}" =~ ^[0-9]+$ ]]; then
      gcp_apply_env_id="${value}"
    elif [[ "${kind}" == "reviewer" && "${value}" =~ ^[A-Za-z0-9-]+$ ]]; then
      gcp_apply_reviewers+=("${value}")
    fi
  done <<< "${raw}"
  [[ -n "${gcp_apply_env_id}" ]]
}

actor_is_listed_reviewer() {
  local login
  [[ "${#gcp_apply_reviewers[@]}" -gt 0 ]] || return 1
  for login in "${gcp_apply_reviewers[@]}"; do
    if [[ "${login}" == "${actor}" ]]; then
      return 0
    fi
  done
  return 1
}

read_pending_gcp_apply() {
  local run_id="$1"
  local raw id can saw=0 deny=0
  [[ "${run_id}" =~ ^[0-9]+$ ]] || return 2
  [[ "${gcp_apply_env_id}" =~ ^[0-9]+$ ]] || return 2
  if ! raw="$(gh api --hostname github.com \
    -H "Accept: application/vnd.github+json" \
    -H "X-GitHub-Api-Version: 2022-11-28" \
    "repos/${OFFICIAL_REPO}/actions/runs/${run_id}/pending_deployments" \
    --jq '[.[]? | select(.environment.name == "gcp-apply") | [(.environment.id | tostring), (if .current_user_can_approve == false then "false" else "true" end)] | @tsv] | .[]' \
    </dev/null)"; then
    return 1
  fi
  while IFS="$(printf '\t')" read -r id can; do
    id="${id%$'\r'}"
    can="${can%$'\r'}"
    [[ -n "${id}" ]] || continue
    if [[ "${id}" != "${gcp_apply_env_id}" ]]; then
      return 2
    fi
    saw=1
    if [[ "${can}" == "false" ]]; then
      deny=1
    elif [[ "${can}" != "true" ]]; then
      return 2
    fi
  done <<< "${raw}"
  if [[ "${saw}" -eq 0 ]]; then
    return 1
  fi
  if [[ "${deny}" -eq 1 ]]; then
    printf 'false\n'
  else
    printf 'true\n'
  fi
  return 0
}

approve_this_run_only() {
  local run_id="$1"
  local env_id path body
  [[ "${run_id}" =~ ^[0-9]+$ ]] || return 1
  env_id="${gcp_apply_env_id}"
  [[ "${env_id}" =~ ^[0-9]+$ ]] || return 1
  [[ "${OFFICIAL_REPO}" == "ChuiKinKeungKenny-2526/FYP-A05" ]] || return 1
  path="repos/${OFFICIAL_REPO}/actions/runs/${run_id}/pending_deployments"
  body="$(printf '{"environment_ids":[%s],"state":"approved","comment":"Approved from scripts/dispatch-official-apply.sh for run %s only."}' "${env_id}" "${run_id}")"
  printf '%s' "${body}" | gh api --method POST \
    --hostname github.com \
    -H "Accept: application/vnd.github+json" \
    -H "X-GitHub-Api-Version: 2022-11-28" \
    "${path}" \
    --input -
}

run_has_finished() {
  local run_id="$1"
  local tsv status
  [[ "${run_id}" =~ ^[0-9]+$ ]] || return 1
  if ! tsv="$(gh run view "${run_id}" --repo "${OFFICIAL_REPO}" \
    --json status,conclusion \
    --jq '[.status, (.conclusion // "")] | @tsv' \
    </dev/null)"; then
    return 1
  fi
  IFS="$(printf '\t')" read -r status _ <<< "${tsv}"
  status="${status%$'\r'}"
  [[ "${status}" == "completed" ]]
}

consider_pending() {
  local run_id="$1"
  local url="$2"
  local decision pending_rc=0
  decision="$(read_pending_gcp_apply "${run_id}")" || pending_rc=$?
  if [[ "${pending_rc}" -eq 0 && "${decision}" == "true" ]]; then
    if approve_this_run_only "${run_id}"; then
      cat >&2 <<EOF
Approved the pending gcp-apply deployment for run ${run_id} only.
Open this run to watch the result:
${url}
Do not run this script again unless you mean to start another run.
EOF
      return 0
    fi
    print_watch_gui "${url}" "Approving the pending gcp-apply deployment for this run failed, so this script did not approve any deployment."
    return 0
  fi
  if [[ "${pending_rc}" -eq 0 && "${decision}" == "false" ]]; then
    print_watch_gui "${url}" "The logged-in gh account cannot approve this run's pending gcp-apply deployment, so this script did not approve any deployment."
    return 0
  fi
  if [[ "${pending_rc}" -eq 0 || "${pending_rc}" -eq 2 ]]; then
    print_watch_gui "${url}" "The pending deployment for this run did not match gcp-apply, so this script did not approve any deployment."
    return 0
  fi
  return 1
}

maybe_approve_this_run() {
  local run_id="$1"
  local url="$2"
  local attempt
  if ! load_gcp_apply_gate; then
    print_watch_gui "${url}" "Could not read the live gcp-apply reviewer list, so this script did not approve any deployment."
    return 0
  fi
  if ! actor_is_listed_reviewer; then
    print_watch_gui "${url}" "The logged-in gh account (${actor}) is not a listed gcp-apply reviewer, so this script did not approve any deployment."
    return 0
  fi
  printf 'The logged-in gh account is a listed gcp-apply reviewer.\n' >&2
  printf 'Checking run %s for a pending gcp-apply deployment. Only this run can be approved.\n' "${run_id}" >&2
  printf 'The plan job has to finish before that deployment is waiting. If it is not waiting yet, this script keeps checking for a few minutes, then stops without approving.\n' >&2
  attempt=0
  while [[ "${attempt}" -lt "${PENDING_POLL_ATTEMPTS}" ]]; do
    attempt=$((attempt + 1))
    if consider_pending "${run_id}" "${url}"; then
      return 0
    fi
    if run_has_finished "${run_id}"; then
      print_watch_gui "${url}" "This run has no pending gcp-apply deployment waiting, so this script did not approve any deployment."
      return 0
    fi
    if [[ $((attempt % 6)) -eq 0 && "${attempt}" -lt "${PENDING_POLL_ATTEMPTS}" ]]; then
      printf 'Still checking run %s for gcp-apply (%s/%s).\n' "${run_id}" "${attempt}" "${PENDING_POLL_ATTEMPTS}" >&2
    fi
    sleep "${PENDING_POLL_SLEEP_S}"
  done
  print_watch_gui "${url}" "The pending gcp-apply deployment for this run was not visible in time, so this script did not approve any deployment."
  return 0
}

finish_found_run() {
  local url="$1"
  local id=""
  url_to_print="${url}"
  id="$(run_id_from_url "${url}")" || id=""
  {
    printf 'Dispatched the official Apply workflow on main of https://github.com/%s.\n' "${OFFICIAL_REPO}"
    printf 'This did not run terraform plan or terraform apply on this machine.\n'
    printf 'Dispatch itself does not approve the gcp-apply Environment.\n'
    printf 'Run: %s\n' "${url}"
    if [[ -z "${id}" ]]; then
      print_watch_gui "${url}" "The run id could not be read, so this script did not approve any deployment."
    else
      maybe_approve_this_run "${id}" "${url}"
    fi
  } >&2
  if [[ "${url_printed}" != "1" ]]; then
    printf '%s\n' "${url_to_print}"
    url_printed=1
  fi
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
Typing APPLY only dispatches that workflow. Dispatch itself does not approve the gcp-apply Environment.
After the new run is found, if this gh login is a listed gcp-apply reviewer, the script approves only that run.
If this login is not a listed reviewer, or that approval does not succeed, open the run and approve gcp-apply (Review deployments).
The GitHub page path stays available.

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
      finish_found_run "${direct_url}"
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
        finish_found_run "${candidate}"
        exit 0
      fi
    fi
  fi
  sleep 3
done

print_dispatched_without_url
exit 0
