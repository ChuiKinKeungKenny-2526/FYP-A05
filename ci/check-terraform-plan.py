#!/usr/bin/env python3
"""Fail a Terraform plan that is unsafe to merge, per docs/CICD_DESIGN.md.

This script never applies a plan. It only inspects `terraform show -json` output.
The pull-request terraform job runs it after a read-only plan; it does not apply.
"""

from __future__ import annotations

import json
import sys
from typing import Any

# Destroy or replace of these addresses must fail the check.
FORBIDDEN_DESTROY = (
    "google_secret_manager_secret.internal_api_key",
    "google_secret_manager_secret.crowd_ip_hash_secret",
    "google_artifact_registry_repository.api",
    "google_cloud_run_v2_job.ingestion",
    "google_cloud_scheduler_job.ingestion",
    "google_service_account.ingestion",
    "google_service_account.ingestion_scheduler",
    "google_storage_bucket_iam_member.ingestion_writer",
    "google_cloud_run_v2_job_iam_member.ingestion_scheduler",
)

CLOUD_RUN_BACKEND = "google_cloud_run_v2_service.backend"


def _address_matches(address: str, base: str) -> bool:
    return address == base or address.startswith(base + "[") or address.startswith(base + ".")


def _is_forbidden_destroy(address: str) -> bool:
    return any(_address_matches(address, base) for base in FORBIDDEN_DESTROY)


def _is_backend_service(address: str) -> bool:
    return _address_matches(address, CLOUD_RUN_BACKEND)


def _actions(change: dict[str, Any]) -> list[str]:
    raw = change.get("change", {}).get("actions") or []
    return [str(item) for item in raw]


def _is_noop(actions: list[str]) -> bool:
    return actions == [] or actions == ["no-op"] or actions == ["read"]


def _includes_delete(actions: list[str]) -> bool:
    return "delete" in actions


def _before(change: dict[str, Any]) -> Any:
    return change.get("change", {}).get("before")


def _after(change: dict[str, Any]) -> Any:
    return change.get("change", {}).get("after")


def _container_images(resource: Any) -> list[str]:
    images: list[str] = []
    if not isinstance(resource, dict):
        return images
    template = resource.get("template") or {}
    containers = []
    if isinstance(template, dict):
        # Cloud Run v2: template.containers or template.template.containers
        if "containers" in template:
            containers = template.get("containers") or []
        inner = template.get("template") or {}
        if isinstance(inner, dict) and "containers" in inner:
            containers = inner.get("containers") or []
    if isinstance(containers, list):
        for container in containers:
            if isinstance(container, dict) and container.get("image"):
                images.append(str(container["image"]))
    return images


def _traffic_revisions(resource: Any) -> list[str]:
    revisions: list[str] = []
    if not isinstance(resource, dict):
        return revisions
    traffic = resource.get("traffic") or []
    if isinstance(traffic, list):
        for item in traffic:
            if isinstance(item, dict) and item.get("revision"):
                revisions.append(str(item["revision"]))
    return revisions


def evaluate(plan: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    if plan.get("errored"):
        failures.append("The plan completed with errored=true, so the check fails closed.")
        return failures

    changes = [
        change
        for change in plan.get("resource_changes") or []
        if isinstance(change, dict) and not _is_noop(_actions(change))
    ]

    for change in changes:
        address = str(change.get("address") or "")
        actions = _actions(change)
        action_text = ",".join(actions) or "unknown"

        if _includes_delete(actions) and _is_forbidden_destroy(address):
            failures.append(
                f"{address}: plan would destroy or replace a protected ingest, secret, or registry resource ({action_text})."
            )
            continue

        if _includes_delete(actions):
            failures.append(
                f"{address}: plan includes a delete or replace ({action_text}). "
                "First-cut CI fails on any destroy that is not already called out above, even if the pull request describes it."
            )
            continue

        if _is_backend_service(address):
            reasons = [
                f"plan would change the official Cloud Run service ({action_text})",
            ]
            before_images = _container_images(_before(change))
            after_images = _container_images(_after(change))
            if before_images != after_images:
                reasons.append(f"image {before_images} -> {after_images}")
            before_traffic = _traffic_revisions(_before(change))
            after_traffic = _traffic_revisions(_after(change))
            if before_traffic != after_traffic:
                reasons.append(f"traffic revision {before_traffic} -> {after_traffic}")
            if "update" in actions or "create" in actions:
                reasons.append("this would force or retarget a service revision")
            failures.append(f"{address}: " + "; ".join(reasons) + ".")

    return failures


def _self_test() -> int:
    cases: list[tuple[str, dict[str, Any], bool]] = [
        ("empty plan", {"resource_changes": []}, False),
        (
            "no-op",
            {
                "resource_changes": [
                    {
                        "address": "google_cloud_run_v2_service.backend",
                        "change": {"actions": ["no-op"]},
                    }
                ]
            },
            False,
        ),
        (
            "secret destroy",
            {
                "resource_changes": [
                    {
                        "address": "google_secret_manager_secret.internal_api_key",
                        "change": {"actions": ["delete"]},
                    }
                ]
            },
            True,
        ),
        (
            "ingest scheduler replace",
            {
                "resource_changes": [
                    {
                        "address": 'google_cloud_scheduler_job.ingestion["daytime"]',
                        "change": {"actions": ["delete", "create"]},
                    }
                ]
            },
            True,
        ),
        (
            "unexpected delete",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket.state_snapshots",
                        "change": {"actions": ["delete"]},
                    }
                ]
            },
            True,
        ),
        (
            "cloud run image change",
            {
                "resource_changes": [
                    {
                        "address": "google_cloud_run_v2_service.backend",
                        "change": {
                            "actions": ["update"],
                            "before": {"template": {"containers": [{"image": "old"}]}},
                            "after": {"template": {"containers": [{"image": "new"}]}},
                        },
                    }
                ]
            },
            True,
        ),
        (
            "allowed update",
            {
                "resource_changes": [
                    {
                        "address": "google_project_service.required_apis[\"run.googleapis.com\"]",
                        "change": {"actions": ["update"], "before": {"disable_on_destroy": True}, "after": {"disable_on_destroy": False}},
                    }
                ]
            },
            False,
        ),
        ("errored plan", {"errored": True, "resource_changes": []}, True),
    ]
    failed = 0
    for name, plan, expect_fail in cases:
        failures = evaluate(plan)
        got_fail = bool(failures)
        if got_fail != expect_fail:
            print(f"SELF-TEST FAIL: {name}: expected fail={expect_fail}, got {failures}", file=sys.stderr)
            failed += 1
        else:
            print(f"SELF-TEST OK: {name}")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    if argv[1:] == ["--self-test"]:
        return _self_test()
    if len(argv) != 2:
        print("Usage: check-terraform-plan.py PLAN.json", file=sys.stderr)
        print("       check-terraform-plan.py --self-test", file=sys.stderr)
        return 2

    path = argv[1]
    try:
        with open(path, encoding="utf-8") as handle:
            plan = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Could not read Terraform plan JSON from {path}: {exc}", file=sys.stderr)
        print("The plan could not be inspected, so this check fails closed.", file=sys.stderr)
        return 2

    if not isinstance(plan, dict):
        print("Terraform plan JSON is not an object; failing closed.", file=sys.stderr)
        return 2

    changes = [
        change
        for change in plan.get("resource_changes") or []
        if isinstance(change, dict) and not _is_noop(_actions(change))
    ]
    if not changes:
        print("Terraform plan has no resource changes.")
    else:
        print(f"Terraform plan has {len(changes)} resource change(s):")
        for change in changes:
            print(f"  - {change.get('address')}: {','.join(_actions(change))}")

    failures = evaluate(plan)
    if failures:
        print("Terraform plan failed the merge checks in docs/CICD_DESIGN.md:", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print("Terraform plan passed the automated merge checks. Review the plan log before merging.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
