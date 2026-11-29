#!/usr/bin/env python3
"""Fail a Terraform plan that is unsafe to merge, per docs/CICD_DESIGN.md.

This script never applies a plan. It only inspects `terraform show -json` output.
The pull-request terraform job runs it after a read-only plan; it does not apply.

It also rejects plans that let the official apply or plan identity read secret
versions, or that open the secret-backup bucket beyond the backup job's
objectCreator and the two standing user: objectViewer members.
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
    "google_storage_bucket.secret_backups",
    "google_storage_bucket_iam_policy.secret_backups",
    "google_storage_bucket_iam_member.secret_backup_creator",
    "google_storage_bucket_iam_binding.secret_backup_object_viewer",
    "google_service_account.secret_backup",
    "google_service_account.secret_backup_scheduler",
    "google_service_account_iam_member.secret_backup_apply_act_as",
    "google_service_account_iam_member.secret_backup_scheduler_apply_act_as",
    "google_cloud_run_v2_job.secret_backup",
    "google_cloud_scheduler_job.secret_backup",
    "google_cloud_run_v2_job_iam_member.secret_backup_scheduler",
    "google_secret_manager_secret_iam_member.secret_backup_api_key_accessor",
    "google_secret_manager_secret_iam_member.secret_backup_api_key_viewer",
    "google_secret_manager_secret_iam_member.secret_backup_crowd_hash_accessor",
    "google_secret_manager_secret_iam_member.secret_backup_crowd_hash_viewer",
)

CLOUD_RUN_BACKEND = "google_cloud_run_v2_service.backend"

BACKUP_BUCKET_NAME = "total-velocity-507606-q2-secret-backups"
APPLY_SA_TOKEN = "fyp-terraform-apply@"
PLAN_SA_TOKEN = "fyp-terraform-plan@"
APP_SA_TOKEN = "serverless-app-sa@"
BACKUP_RUNTIME_TOKEN = "fyp-secret-backup@"
BACKUP_SCHEDULER_TOKEN = "fyp-secret-backup-scheduler@"
# Already-live human restore access. Bucket-scoped objectViewer only.
BACKUP_BUCKET_OBJECT_VIEWERS = frozenset(
    {
        "user:chowenochcyn@gmail.com",
        "user:goo123123jimmy@gmail.com",
    }
)
# State-only forget. Destroying this resource would empty the live bucket policy.
FORGOTTEN_BACKUP_BUCKET_POLICY = "google_storage_bucket_iam_policy.secret_backups"
SECRET_PAYLOAD_ROLES = {
    "roles/secretmanager.secretAccessor",
    "roles/secretmanager.admin",
    "roles/secretmanager.secretVersionManager",
}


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


def _is_apply_or_plan(member: str) -> bool:
    return APPLY_SA_TOKEN in member or PLAN_SA_TOKEN in member


def _is_backup_runtime(member: str) -> bool:
    return BACKUP_RUNTIME_TOKEN in member and BACKUP_SCHEDULER_TOKEN not in member


def _is_forget(actions: list[str]) -> bool:
    return "forget" in actions


def _is_allowed_backup_bucket_grant(role: str, member: str) -> bool:
    if role == "roles/storage.objectCreator" and _is_backup_runtime(member):
        return True
    return role == "roles/storage.objectViewer" and member in BACKUP_BUCKET_OBJECT_VIEWERS


def _is_project_principal_on_bucket(role: str, member: str) -> bool:
    if role in {"roles/owner", "roles/editor", "roles/viewer"}:
        return True
    return member.startswith(("projectOwner:", "projectEditor:", "projectViewer:"))


def _backup_bucket_grant_failure(address: str, role: str, member: str) -> str:
    if _is_project_principal_on_bucket(role, member):
        return (
            f"{address}: project Owner/Editor/Viewer must not be granted on the backup bucket ({role} {member})."
        )
    if _is_apply_or_plan(member) or APP_SA_TOKEN in member:
        return (
            f"{address}: plan, apply, and app runtime must not get object access on the backup bucket ({role} {member})."
        )
    return (
        f"{address}: backup bucket IAM allows only objectCreator for the secret-backup runtime, "
        f"or objectViewer for the two standing user: members ({role} {member})."
    )


def _object_viewer_binding_failure(address: str, after: dict[str, Any]) -> str | None:
    """An objectViewer binding is authoritative for that role, so the member set must be exact."""
    if after.get("role") != "roles/storage.objectViewer":
        return None
    members = after.get("members")
    if not isinstance(members, list):
        return None
    cleaned = [item for item in members if isinstance(item, str)]
    if set(cleaned) != set(BACKUP_BUCKET_OBJECT_VIEWERS) or len(cleaned) != len(BACKUP_BUCKET_OBJECT_VIEWERS):
        return f"{address}: objectViewer binding must be exactly the two standing user: members."
    return None


def _grants_from_change(change: dict[str, Any]) -> list[tuple[str, str]]:
    after = _after(change)
    if not isinstance(after, dict):
        return []
    grants: list[tuple[str, str]] = []
    role = after.get("role")
    member = after.get("member")
    if isinstance(role, str) and isinstance(member, str):
        grants.append((role, member))
    members = after.get("members")
    if isinstance(role, str) and isinstance(members, list):
        for item in members:
            if isinstance(item, str):
                grants.append((role, item))
    policy_raw = after.get("policy_data")
    if isinstance(policy_raw, str) and policy_raw:
        try:
            policy = json.loads(policy_raw)
        except json.JSONDecodeError:
            return grants
        if isinstance(policy, dict):
            for binding in policy.get("bindings") or []:
                if not isinstance(binding, dict):
                    continue
                binding_role = binding.get("role")
                for item in binding.get("members") or []:
                    if isinstance(binding_role, str) and isinstance(item, str):
                        grants.append((binding_role, item))
    return grants


def _is_backup_bucket_iam(change: dict[str, Any]) -> bool:
    typ = str(change.get("type") or "")
    address = str(change.get("address") or "")
    if "google_storage_bucket_iam_" not in typ and "google_storage_bucket_iam_" not in address:
        return False
    after = _after(change)
    bucket = ""
    if isinstance(after, dict) and after.get("bucket") is not None:
        bucket = str(after.get("bucket"))
    if bucket == BACKUP_BUCKET_NAME or "secret-backups" in bucket:
        return True
    return "secret_backup" in address or "secret-backup" in address


def _access_failures(plan: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    for change in plan.get("resource_changes") or []:
        if not isinstance(change, dict):
            continue
        address = str(change.get("address") or "")
        typ = str(change.get("type") or "")
        actions = _actions(change)
        after = _after(change)

        if "google_project_iam_custom_role" in address or typ == "google_project_iam_custom_role":
            if _includes_delete(actions):
                continue
            permissions = after.get("permissions") if isinstance(after, dict) else None
            if not isinstance(permissions, list):
                failures.append(
                    f"{address}: custom role permissions could not be inspected, so the check fails closed."
                )
                continue
            if "secretmanager.versions.access" in permissions:
                failures.append(
                    f"{address}: custom role would include secretmanager.versions.access."
                )
            continue

        if (
            address.startswith("google_project_iam_member")
            or address.startswith("google_project_iam_binding")
            or address.startswith("google_project_iam_policy")
            or typ in {
                "google_project_iam_member",
                "google_project_iam_binding",
                "google_project_iam_policy",
            }
        ):
            for role, member in _grants_from_change(change):
                if role in SECRET_PAYLOAD_ROLES or role == "roles/secretmanager.viewer":
                    failures.append(
                        f"{address}: project-level {role} for {member} is too broad for secret backup."
                    )
            continue

        if address.startswith("google_secret_manager_secret_iam_") or typ.startswith(
            "google_secret_manager_secret_iam_"
        ):
            if _includes_delete(actions):
                continue
            grants = _grants_from_change(change)
            if not grants:
                failures.append(
                    f"{address}: secret IAM could not be inspected, so the check fails closed."
                )
                continue
            for role, member in grants:
                if role in SECRET_PAYLOAD_ROLES or role == "roles/secretmanager.viewer":
                    if _is_apply_or_plan(member):
                        failures.append(
                            f"{address}: plan would grant {role} to the official apply or plan identity."
                        )
                if role in SECRET_PAYLOAD_ROLES and not (
                    _is_backup_runtime(member) or APP_SA_TOKEN in member
                ):
                    failures.append(
                        f"{address}: {role} is only allowed for the app runtime and the secret-backup runtime."
                    )
                if role == "roles/secretmanager.viewer" and not _is_backup_runtime(member):
                    failures.append(
                        f"{address}: secret viewer is only allowed for the secret-backup runtime."
                    )
            continue

        if _is_backup_bucket_iam(change):
            if _includes_delete(actions) or _is_forget(actions):
                continue
            if typ == "google_storage_bucket_iam_policy" or address.startswith(
                "google_storage_bucket_iam_policy"
            ):
                failures.append(
                    f"{address}: google_storage_bucket_iam_policy replaces the whole backup bucket policy."
                )
                continue
            if not isinstance(after, dict):
                failures.append(
                    f"{address}: backup bucket IAM could not be inspected, so the check fails closed."
                )
                continue
            binding_failure = _object_viewer_binding_failure(address, after)
            if binding_failure:
                failures.append(binding_failure)
            grants = _grants_from_change(change)
            if not grants:
                failures.append(
                    f"{address}: backup bucket IAM could not be inspected, so the check fails closed."
                )
                continue
            for role, member in grants:
                if _is_allowed_backup_bucket_grant(role, member):
                    continue
                failures.append(_backup_bucket_grant_failure(address, role, member))
            continue

        if address.startswith("google_service_account_iam_member.secret_backup") or (
            typ == "google_service_account_iam_member" and "secret_backup" in address
        ):
            if _includes_delete(actions):
                continue
            grants = _grants_from_change(change)
            if not grants:
                failures.append(
                    f"{address}: secret-backup service account IAM could not be inspected, so the check fails closed."
                )
                continue
            for role, member in grants:
                if role == "roles/iam.serviceAccountTokenCreator":
                    failures.append(
                        f"{address}: token creator on a secret-backup account would allow reading secret versions."
                    )
                elif role == "roles/iam.serviceAccountUser" and APPLY_SA_TOKEN in member and PLAN_SA_TOKEN not in member:
                    continue
                else:
                    failures.append(
                        f"{address}: only the official apply identity may have serviceAccountUser on secret-backup accounts."
                    )
    return failures


def evaluate(plan: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    if plan.get("errored"):
        failures.append("The plan completed with errored=true, so the check fails closed.")
        return failures

    failures.extend(_access_failures(plan))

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
                f"{address}: plan would destroy or replace a protected ingest, secret, registry, or secret-backup resource ({action_text})."
            )
            continue

        if _includes_delete(actions):
            failures.append(
                f"{address}: plan includes a delete or replace ({action_text}). "
                "First-cut CI fails on any destroy that is not already called out above, even if the pull request describes it."
            )
            continue

        if _is_forget(actions):
            if _address_matches(address, FORGOTTEN_BACKUP_BUCKET_POLICY):
                continue
            failures.append(
                f"{address}: plan would forget a managed resource ({action_text})."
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
        (
            "registry destroy",
            {
                "resource_changes": [
                    {
                        "address": "google_artifact_registry_repository.api",
                        "change": {"actions": ["delete"]},
                    }
                ]
            },
            True,
        ),
        (
            "secret-backup bucket delete",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket.secret_backups",
                        "change": {"actions": ["delete"]},
                    }
                ]
            },
            True,
        ),
        (
            "secret-backup job create",
            {
                "resource_changes": [
                    {
                        "address": "google_cloud_run_v2_job.secret_backup",
                        "type": "google_cloud_run_v2_job",
                        "change": {"actions": ["create"], "after": {"name": "hkparking-secret-backup"}},
                    }
                ]
            },
            False,
        ),
        (
            "existing firestore binding",
            {
                "resource_changes": [
                    {
                        "address": "google_project_iam_member.firestore_user",
                        "type": "google_project_iam_member",
                        "change": {
                            "actions": ["no-op"],
                            "after": {
                                "role": "roles/datastore.user",
                                "member": "serviceAccount:serverless-app-sa@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            False,
        ),
        (
            "app secret accessor no-op",
            {
                "resource_changes": [
                    {
                        "address": "google_secret_manager_secret_iam_member.api_key_accessor",
                        "type": "google_secret_manager_secret_iam_member",
                        "change": {
                            "actions": ["no-op"],
                            "after": {
                                "role": "roles/secretmanager.secretAccessor",
                                "member": "serviceAccount:serverless-app-sa@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            False,
        ),
        (
            "backup runtime secret accessor",
            {
                "resource_changes": [
                    {
                        "address": "google_secret_manager_secret_iam_member.secret_backup_api_key_accessor",
                        "type": "google_secret_manager_secret_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "role": "roles/secretmanager.secretAccessor",
                                "member": "serviceAccount:fyp-secret-backup@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            False,
        ),
        (
            "apply identity secret accessor",
            {
                "resource_changes": [
                    {
                        "address": "google_secret_manager_secret_iam_member.secret_backup_api_key_accessor",
                        "type": "google_secret_manager_secret_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "role": "roles/secretmanager.secretAccessor",
                                "member": "serviceAccount:fyp-terraform-apply@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "plan identity secret accessor",
            {
                "resource_changes": [
                    {
                        "address": "google_secret_manager_secret_iam_member.crowd_hash_key_accessor",
                        "type": "google_secret_manager_secret_iam_member",
                        "change": {
                            "actions": ["update"],
                            "after": {
                                "role": "roles/secretmanager.secretAccessor",
                                "member": "serviceAccount:fyp-terraform-plan@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "project-level secret accessor",
            {
                "resource_changes": [
                    {
                        "address": "google_project_iam_member.secret_accessor",
                        "type": "google_project_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "role": "roles/secretmanager.secretAccessor",
                                "member": "serviceAccount:fyp-secret-backup@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "custom role versions.access",
            {
                "resource_changes": [
                    {
                        "address": "google_project_iam_custom_role.apply_secrets",
                        "type": "google_project_iam_custom_role",
                        "change": {
                            "actions": ["update"],
                            "after": {"permissions": ["secretmanager.versions.access"]},
                        },
                    }
                ]
            },
            True,
        ),
        (
            "authoritative backup bucket policy",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_policy.secret_backups",
                        "type": "google_storage_bucket_iam_policy",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "policy_data": json.dumps(
                                    {
                                        "bindings": [
                                            {
                                                "role": "roles/storage.objectCreator",
                                                "members": [
                                                    "serviceAccount:fyp-secret-backup@total-velocity-507606-q2.iam.gserviceaccount.com"
                                                ],
                                            },
                                            {
                                                "role": "roles/storage.objectViewer",
                                                "members": [
                                                    "user:chowenochcyn@gmail.com",
                                                    "user:goo123123jimmy@gmail.com",
                                                ],
                                            },
                                        ]
                                    }
                                ),
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "forget old backup bucket policy",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_policy.secret_backups",
                        "type": "google_storage_bucket_iam_policy",
                        "change": {"actions": ["forget"], "after": None},
                    }
                ]
            },
            False,
        ),
        (
            "backup runtime objectCreator member",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_member.secret_backup_creator",
                        "type": "google_storage_bucket_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/storage.objectCreator",
                                "member": "serviceAccount:fyp-secret-backup@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            False,
        ),
        (
            "standing user objectViewer binding",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_binding.secret_backup_object_viewer",
                        "type": "google_storage_bucket_iam_binding",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/storage.objectViewer",
                                "members": [
                                    "user:goo123123jimmy@gmail.com",
                                    "user:chowenochcyn@gmail.com",
                                ],
                            },
                        },
                    }
                ]
            },
            False,
        ),
        (
            "partial objectViewer binding",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_binding.secret_backup_object_viewer",
                        "type": "google_storage_bucket_iam_binding",
                        "change": {
                            "actions": ["update"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/storage.objectViewer",
                                "members": ["user:chowenochcyn@gmail.com"],
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "third user objectViewer",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_member.secret_backup_extra_reader",
                        "type": "google_storage_bucket_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/storage.objectViewer",
                                "member": "user:someone-else@example.com",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "project owner on backup bucket",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_member.secret_backup_owner",
                        "type": "google_storage_bucket_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/owner",
                                "member": "user:chowenochcyn@gmail.com",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "project editor on backup bucket",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_member.secret_backup_editor",
                        "type": "google_storage_bucket_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/editor",
                                "member": "projectEditor:total-velocity-507606-q2",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "project viewer role on backup bucket",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_member.secret_backup_project_viewer",
                        "type": "google_storage_bucket_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/viewer",
                                "member": "projectViewer:total-velocity-507606-q2",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "storage admin on backup bucket",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_member.secret_backup_admin",
                        "type": "google_storage_bucket_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/storage.admin",
                                "member": "user:chowenochcyn@gmail.com",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "plan identity backup bucket read",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_member.secret_backup_plan_reader",
                        "type": "google_storage_bucket_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/storage.objectViewer",
                                "member": "serviceAccount:fyp-terraform-plan@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "backup runtime objectViewer",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_member.secret_backup_runtime_reader",
                        "type": "google_storage_bucket_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/storage.objectViewer",
                                "member": "serviceAccount:fyp-secret-backup@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "forget backup bucket",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket.secret_backups",
                        "type": "google_storage_bucket",
                        "change": {"actions": ["forget"], "after": None},
                    }
                ]
            },
            True,
        ),
        (
            "project viewer on backup bucket",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_policy.secret_backups",
                        "type": "google_storage_bucket_iam_policy",
                        "change": {
                            "actions": ["update"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "policy_data": json.dumps(
                                    {
                                        "bindings": [
                                            {
                                                "role": "roles/storage.legacyObjectReader",
                                                "members": ["projectViewer:total-velocity-507606-q2"],
                                            }
                                        ]
                                    }
                                ),
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "apply identity backup bucket access",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_member.secret_backup_creator",
                        "type": "google_storage_bucket_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/storage.objectCreator",
                                "member": "serviceAccount:fyp-terraform-apply@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "app runtime backup bucket access",
            {
                "resource_changes": [
                    {
                        "address": "google_storage_bucket_iam_member.secret_backup_reader",
                        "type": "google_storage_bucket_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "bucket": "total-velocity-507606-q2-secret-backups",
                                "role": "roles/storage.objectViewer",
                                "member": "serviceAccount:serverless-app-sa@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            True,
        ),
        (
            "apply act-as on backup runtime",
            {
                "resource_changes": [
                    {
                        "address": "google_service_account_iam_member.secret_backup_apply_act_as",
                        "type": "google_service_account_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "role": "roles/iam.serviceAccountUser",
                                "member": "serviceAccount:fyp-terraform-apply@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            False,
        ),
        (
            "token creator on backup runtime",
            {
                "resource_changes": [
                    {
                        "address": "google_service_account_iam_member.secret_backup_token",
                        "type": "google_service_account_iam_member",
                        "change": {
                            "actions": ["create"],
                            "after": {
                                "role": "roles/iam.serviceAccountTokenCreator",
                                "member": "serviceAccount:fyp-terraform-apply@total-velocity-507606-q2.iam.gserviceaccount.com",
                            },
                        },
                    }
                ]
            },
            True,
        ),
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
