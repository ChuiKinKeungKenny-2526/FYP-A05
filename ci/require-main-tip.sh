#!/usr/bin/env bash
# Fail closed unless HEAD is still the approved tip of origin/main.
# Does not checkout, reset, or rebase. Official apply calls this before the
# first apply, again before the traffic cut, and again before the recording
# pull request.
set -euo pipefail

if [[ "${REQUIRE_MAIN_TIP_SKIP_FETCH:-}" == "1" ]]; then
  if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
    echo "::error::REQUIRE_MAIN_TIP_SKIP_FETCH is not allowed on GitHub Actions."
    exit 1
  fi
  head="${REQUIRE_MAIN_TIP_HEAD:?REQUIRE_MAIN_TIP_HEAD is required when fetch is skipped}"
  origin="${REQUIRE_MAIN_TIP_ORIGIN:?REQUIRE_MAIN_TIP_ORIGIN is required when fetch is skipped}"
else
  if ! git fetch --no-tags origin main; then
    echo "::error::Could not fetch origin/main. Refusing to apply."
    exit 1
  fi
  head="$(git rev-parse HEAD)"
  origin="$(git rev-parse origin/main)"
fi

if [[ -z "${GITHUB_SHA:-}" ]]; then
  echo "::error::GITHUB_SHA is empty. Refusing to apply."
  exit 1
fi

python3 ci/official_apply_guard.py require-tip \
  --head "${head}" \
  --origin "${origin}" \
  --approved "${GITHUB_SHA}"
