#!/usr/bin/env python3
"""Compare resource changes in two Terraform plan JSON files.

Used by .github/workflows/apply.yml to confirm the locked apply-job plan
matches the reviewed plan-job plan. Compares resource changes only, and
strips common computed/noisy metadata. This script never applies a plan.
"""

from __future__ import annotations

import json
import sys
from typing import Any

NOISY_KEYS = {
    "etag",
    "create_time",
    "update_time",
    "generation",
    "observed_generation",
    "uid",
    "unique_id",
    "reconciling",
    "terraform_labels",
    "effective_labels",
    "conditions",
    "terminal_condition",
    "last_modified_time",
    "createTime",
    "updateTime",
    "lastModifiedTime",
    "execution_count",
    "latest_created_execution",
    "num_rows",
    "num_bytes",
    "num_long_term_bytes",
    "latest_created_revision",
    "latest_ready_revision",
    "traffic_statuses",
    # Firestore output-only: now - version_retention_period, continuously updated.
    "earliest_version_time",
    "earliestVersionTime",
}


def _actions(change: dict[str, Any]) -> list[str]:
    raw = change.get("change", {}).get("actions") or []
    return [str(item) for item in raw]


def _is_noop(actions: list[str]) -> bool:
    return actions == [] or actions == ["no-op"] or actions == ["read"]


def _sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _sanitize(item)
            for key, item in value.items()
            if key not in NOISY_KEYS
        }
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    return value


def resource_change_signature(change: dict[str, Any]) -> dict[str, Any]:
    payload = change.get("change") or {}
    return {
        "address": str(change.get("address") or ""),
        "mode": change.get("mode"),
        "type": change.get("type"),
        "name": change.get("name"),
        "index": change.get("index"),
        "actions": _actions(change),
        "after": _sanitize(payload.get("after")),
    }


def significant_changes(plan: dict[str, Any]) -> list[dict[str, Any]]:
    if plan.get("errored"):
        raise ValueError("plan has errored=true")
    changes = [
        resource_change_signature(change)
        for change in plan.get("resource_changes") or []
        if isinstance(change, dict) and not _is_noop(_actions(change))
    ]
    return sorted(changes, key=lambda item: json.dumps(item, sort_keys=True))


def compare(reviewed: dict[str, Any], locked: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    try:
        left = significant_changes(reviewed)
    except ValueError as exc:
        return [f"Reviewed plan cannot be compared: {exc}"]
    try:
        right = significant_changes(locked)
    except ValueError as exc:
        return [f"Locked plan cannot be compared: {exc}"]

    if left != right:
        failures.append(
            "Resource changes in the locked plan do not match the reviewed plan."
        )
        failures.append("Reviewed resource changes:")
        failures.extend(f"  - {json.dumps(item, sort_keys=True)}" for item in left or [{"none": True}])
        failures.append("Locked plan resource changes:")
        failures.extend(f"  - {json.dumps(item, sort_keys=True)}" for item in right or [{"none": True}])
    return failures


def _self_test() -> int:
    no_change = {"resource_changes": []}
    update = {
        "resource_changes": [
            {
                "address": "google_project_service.required_apis[\"run.googleapis.com\"]",
                "mode": "managed",
                "type": "google_project_service",
                "name": "required_apis",
                "index": "run.googleapis.com",
                "change": {
                    "actions": ["update"],
                    "after": {"disable_on_destroy": False, "etag": "old"},
                },
            }
        ]
    }
    update_noisy = {
        "resource_changes": [
            {
                "address": "google_project_service.required_apis[\"run.googleapis.com\"]",
                "mode": "managed",
                "type": "google_project_service",
                "name": "required_apis",
                "index": "run.googleapis.com",
                "change": {
                    "actions": ["update"],
                    "after": {"disable_on_destroy": False, "etag": "new"},
                    "after_unknown": {"id": True},
                },
            }
        ]
    }
    other_action = {
        "resource_changes": [
            {
                "address": "google_project_service.required_apis[\"run.googleapis.com\"]",
                "change": {"actions": ["delete"], "after": None},
            }
        ]
    }
    job_update_a = {
        "resource_changes": [
            {
                "address": "google_cloud_run_v2_job.context_worker_poll",
                "mode": "managed",
                "type": "google_cloud_run_v2_job",
                "name": "context_worker_poll",
                "change": {
                    "actions": ["update"],
                    "after": {
                        "name": "context-worker-poll",
                        "execution_count": 42,
                        "latest_created_execution": [
                            {
                                "name": "context-worker-poll-abcde",
                                "create_time": "2026-12-15T09:00:00Z",
                            }
                        ],
                        "template": {
                            "template": {
                                "containers": [
                                    {"image": "asia-east2-docker.pkg.dev/proj/repo/worker:v1"}
                                ]
                            }
                        },
                    },
                },
            }
        ]
    }
    job_update_noisy = {
        "resource_changes": [
            {
                "address": "google_cloud_run_v2_job.context_worker_poll",
                "mode": "managed",
                "type": "google_cloud_run_v2_job",
                "name": "context_worker_poll",
                "change": {
                    "actions": ["update"],
                    "after": {
                        "name": "context-worker-poll",
                        "execution_count": 43,
                        "latest_created_execution": [
                            {
                                "name": "context-worker-poll-fghij",
                                "create_time": "2026-12-15T09:03:00Z",
                            }
                        ],
                        "template": {
                            "template": {
                                "containers": [
                                    {"image": "asia-east2-docker.pkg.dev/proj/repo/worker:v1"}
                                ]
                            }
                        },
                    },
                },
            }
        ]
    }
    job_update_image_changed = {
        "resource_changes": [
            {
                "address": "google_cloud_run_v2_job.context_worker_poll",
                "mode": "managed",
                "type": "google_cloud_run_v2_job",
                "name": "context_worker_poll",
                "change": {
                    "actions": ["update"],
                    "after": {
                        "name": "context-worker-poll",
                        "execution_count": 43,
                        "latest_created_execution": [
                            {
                                "name": "context-worker-poll-fghij",
                                "create_time": "2026-12-15T09:03:00Z",
                            }
                        ],
                        "template": {
                            "template": {
                                "containers": [
                                    {"image": "asia-east2-docker.pkg.dev/proj/repo/worker:v2"}
                                ]
                            }
                        },
                    },
                },
            }
        ]
    }

    def firestore_update(
        *,
        earliest_version_time: str,
        delete_protection_state: str = "DELETE_PROTECTION_ENABLED",
        point_in_time_recovery_enablement: str = "POINT_IN_TIME_RECOVERY_ENABLED",
        version_retention_period: str = "3600s",
        earliest_version_time_key: str = "earliest_version_time",
    ) -> dict[str, Any]:
        after = {
            "app_engine_integration_mode": "DISABLED",
            "cmek_config": [],
            "concurrency_mode": "PESSIMISTIC",
            "delete_protection_state": delete_protection_state,
            "deletion_policy": "ABANDON",
            earliest_version_time_key: earliest_version_time,
            "id": "projects/total-velocity-507606-q2/databases/(default)",
            "key_prefix": "",
            "location_id": "asia-east2",
            "name": "(default)",
            "point_in_time_recovery_enablement": point_in_time_recovery_enablement,
            "project": "total-velocity-507606-q2",
            "timeouts": None,
            "type": "FIRESTORE_NATIVE",
            "version_retention_period": version_retention_period,
        }
        return {
            "resource_changes": [
                {
                    "address": "google_firestore_database.database",
                    "mode": "managed",
                    "type": "google_firestore_database",
                    "name": "database",
                    "index": None,
                    "change": {"actions": ["update"], "after": after},
                }
            ]
        }

    firestore_reviewed = firestore_update(
        earliest_version_time="2026-12-27T07:20:43.500648Z"
    )
    firestore_locked_timestamp_moved = firestore_update(
        earliest_version_time="2026-12-27T07:21:27.507074Z"
    )
    firestore_locked_camel_timestamp_moved = firestore_update(
        earliest_version_time="2026-12-27T07:21:27.507074Z",
        earliest_version_time_key="earliestVersionTime",
    )
    firestore_reviewed_camel = firestore_update(
        earliest_version_time="2026-12-27T07:20:43.500648Z",
        earliest_version_time_key="earliestVersionTime",
    )
    firestore_delete_protection_changed = firestore_update(
        earliest_version_time="2026-12-27T07:21:27.507074Z",
        delete_protection_state="DELETE_PROTECTION_DISABLED",
    )
    firestore_pitr_changed = firestore_update(
        earliest_version_time="2026-12-27T07:21:27.507074Z",
        point_in_time_recovery_enablement="POINT_IN_TIME_RECOVERY_DISABLED",
    )
    firestore_retention_changed = firestore_update(
        earliest_version_time="2026-12-27T07:21:27.507074Z",
        version_retention_period="604800s",
    )
    cases = [
        ("two empty plans", no_change, no_change, False),
        ("same update ignores etag", update, update_noisy, False),
        ("different action fails", update, other_action, True),
        ("errored locked plan fails", no_change, {"errored": True}, True),
        (
            "cloud run v2 job ignores execution_count and latest_created_execution",
            job_update_a,
            job_update_noisy,
            False,
        ),
        ("cloud run v2 job image change fails", job_update_a, job_update_image_changed, True),
        (
            "firestore ignores moving earliest_version_time",
            firestore_reviewed,
            firestore_locked_timestamp_moved,
            False,
        ),
        (
            "firestore ignores moving earliestVersionTime",
            firestore_reviewed_camel,
            firestore_locked_camel_timestamp_moved,
            False,
        ),
        (
            "firestore delete_protection_state change fails",
            firestore_reviewed,
            firestore_delete_protection_changed,
            True,
        ),
        (
            "firestore point_in_time_recovery_enablement change fails",
            firestore_reviewed,
            firestore_pitr_changed,
            True,
        ),
        (
            "firestore version_retention_period change fails",
            firestore_reviewed,
            firestore_retention_changed,
            True,
        ),
    ]
    failed = 0
    for name, reviewed, locked, expect_fail in cases:
        failures = compare(reviewed, locked)
        got_fail = bool(failures)
        if got_fail != expect_fail:
            print(f"SELF-TEST FAIL: {name}: expected fail={expect_fail}, got {failures}", file=sys.stderr)
            failed += 1
        else:
            print(f"SELF-TEST OK: {name}")
    return 1 if failed else 0


def _load(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as handle:
        plan = json.load(handle)
    if not isinstance(plan, dict):
        raise ValueError(f"{path} is not a JSON object")
    return plan


def main(argv: list[str]) -> int:
    if argv[1:] == ["--self-test"]:
        return _self_test()
    if len(argv) != 3:
        print("Usage: compare-terraform-plans.py REVIEWED.json LOCKED.json", file=sys.stderr)
        print("       compare-terraform-plans.py --self-test", file=sys.stderr)
        return 2
    try:
        reviewed = _load(argv[1])
        locked = _load(argv[2])
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"Could not read Terraform plan JSON: {exc}", file=sys.stderr)
        print("The plans could not be compared, so this check fails closed.", file=sys.stderr)
        return 2

    failures = compare(reviewed, locked)
    if failures:
        print("Locked plan does not match the reviewed plan:", file=sys.stderr)
        for item in failures:
            print(item, file=sys.stderr)
        return 1
    print("Locked plan resource changes match the reviewed plan.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
