#!/usr/bin/env python3
"""Fail a Terraform plan that is unsafe to merge, per docs/CICD_DESIGN.md.

This script never applies a plan. It only inspects `terraform show -json` output.
The pull-request terraform job runs it after a read-only plan; it does not apply.

An in-place update of google_cloud_run_v2_service.backend is allowed only when
the sole configured change is the container image, that image is a known
digest-pinned hkparking/server reference, traffic is unchanged, and no other
Cloud Run setting changes. Computed outputs such as latest_ready_revision may
be unknown or refreshed. The plan identity already has project roles/viewer, which
includes artifactregistry.dockerimages.get, so the real plan check also
requires a read-only confirm that the digest exists in hkparking and fails
closed when it does not. This script does not grant IAM.

It also rejects plans that let the official apply or plan identity read secret
versions, or that open the secret-backup bucket beyond the backup job's
objectCreator and the two standing user: objectViewer members.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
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
# Official server image pin. A mutable tag, a tag-only reference, or any other
# repository path (including an ingest image name) does not match.
HKPARKING_SERVER_DIGEST = re.compile(
    r"^asia-east2-docker\.pkg\.dev/"
    r"(?P<project>[a-z][a-z0-9-]{4,28}[a-z0-9])/"
    r"hkparking/server@sha256:(?P<digest>[0-9a-f]{64})$"
)
# Terraform JSON stores blocks as lists (template[0].containers[0].image).
# The self-test fixtures also use the dict form template.containers[0].image.
_IMAGE_PATH = re.compile(
    r"^template(?:\[\d+\])?(?:\.template(?:\[\d+\])?)?\.containers\[\d+\]\.image$"
)
# A wholly unknown template or container hides the image, so it is not a proven pin.
_IMAGE_UNKNOWN_PREFIX = re.compile(
    r"^template(?:\[\d+\])?(?:\.template(?:\[\d+\])?)?(?:\.containers(?:\[\d+\])?)?$"
)
# Output-only Cloud Run status. These are not service settings. The provider
# marks them computed and a new revision often leaves them unknown or refreshed.
# Optional+Computed config (traffic, ingress, scaling, probes, resources, env)
# is intentionally absent: unknown or changed values there still fail.
_COMPUTED_OUTPUT_ROOTS = frozenset(
    {
        "id",
        "uid",
        "etag",
        "generation",
        "observed_generation",
        "reconciling",
        "create_time",
        "update_time",
        "delete_time",
        "expire_time",
        "creator",
        "last_modifier",
        "latest_created_revision",
        "latest_ready_revision",
        "conditions",
        "terminal_condition",
        "traffic_statuses",
        "effective_annotations",
        "effective_labels",
        "terraform_labels",
        "uri",
        "urls",
    }
)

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


def _containers_of(block: dict[str, Any]) -> list[Any]:
    """Prefer nested template.containers when present, otherwise this block's containers."""
    inner = block.get("template")
    if isinstance(inner, dict) and "containers" in inner:
        containers = inner.get("containers") or []
        return containers if isinstance(containers, list) else []
    if isinstance(inner, list):
        nested: list[Any] = []
        for item in inner:
            if isinstance(item, dict) and "containers" in item:
                containers = item.get("containers") or []
                if isinstance(containers, list):
                    nested.extend(containers)
        if nested:
            return nested
    containers = block.get("containers") or []
    return containers if isinstance(containers, list) else []


def _container_images(resource: Any) -> list[str]:
    images: list[str] = []
    if not isinstance(resource, dict):
        return images
    template = resource.get("template")
    blocks: list[dict[str, Any]] = []
    if isinstance(template, dict):
        blocks.append(template)
    elif isinstance(template, list):
        blocks.extend(item for item in template if isinstance(item, dict))
    for block in blocks:
        for container in _containers_of(block):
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


def _path_attrs(path: str) -> list[str]:
    return re.findall(r"[A-Za-z_][A-Za-z0-9_]*", path)


def _is_computed_output_path(path: str) -> bool:
    """True for status Terraform refreshes when a revision is created, not for config."""
    attrs = _path_attrs(path)
    if not attrs:
        return False
    if attrs[0] in _COMPUTED_OUTPUT_ROOTS:
        return True
    # template.revision is the generated revision name. traffic.revision is targeting.
    return attrs == ["template", "revision"]


def _unknown_paths(value: Any, path: str = "") -> list[str]:
    if value is True:
        return [path or "/"]
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            child = f"{path}.{key}" if path else str(key)
            found.extend(_unknown_paths(item, child))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(_unknown_paths(item, f"{path}[{index}]"))
    return found


def _unknown_covers_image(path: str) -> bool:
    if path in {"", "/"}:
        return True
    if _IMAGE_PATH.fullmatch(path):
        return True
    return _IMAGE_UNKNOWN_PREFIX.fullmatch(path) is not None


def _configured_unknown_failure(address: str, unknown: Any) -> str | None:
    for path in _unknown_paths(unknown):
        if _unknown_covers_image(path):
            return (
                f"{address}: container image is unknown after apply, "
                "so this is not a proven digest pin."
            )
        if _is_computed_output_path(path):
            continue
        return (
            f"{address}: configured Cloud Run field {path} is unknown after apply; "
            "only computed outputs may be unknown on an image pin."
        )
    return None


def _configured_sensitive_failure(address: str, before: Any, after: Any) -> str | None:
    if before == after:
        return None
    configured = [
        path
        for path, _old, _new in _diff_entries(before, after)
        if not _is_computed_output_path(path)
    ]
    if not configured:
        return None
    shown = ", ".join(configured[:8])
    return (
        f"{address}: plan changes sensitive Cloud Run values ({shown}); "
        "an image pin must not change secrets or other settings."
    )


def _diff_entries(before: Any, after: Any, path: str = "") -> list[tuple[str, Any, Any]]:
    """Paths whose before and after values differ. List length changes are one entry."""
    if before == after:
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        entries: list[tuple[str, Any, Any]] = []
        for key in sorted(set(before) | set(after)):
            child = f"{path}.{key}" if path else str(key)
            if key not in before or key not in after:
                entries.append((child, before.get(key), after.get(key)))
            else:
                entries.extend(_diff_entries(before[key], after[key], child))
        return entries
    if isinstance(before, list) and isinstance(after, list):
        if len(before) != len(after):
            return [(path or "/", before, after)]
        entries = []
        for index, (left, right) in enumerate(zip(before, after)):
            entries.extend(_diff_entries(left, right, f"{path}[{index}]"))
        return entries
    return [(path or "/", before, after)]


def _digest_failure_from_gcloud(digest: str, returncode: int, stdout: str, stderr: str) -> str | None:
    """Return None when describe confirmed this digest, otherwise a fail-closed reason."""
    if returncode == 0 and digest in (stdout or ""):
        return None
    blob = f"{stdout or ''}\n{stderr or ''}"
    compact = " ".join(blob.split())
    if len(compact) > 400:
        compact = compact[:400] + "..."
    if re.search(r"PERMISSION_DENIED|permission denied|forbidden", blob, re.IGNORECASE):
        return (
            "Artifact Registry denied the plan identity's read of this digest; "
            "failing closed. This check does not grant new IAM"
            + (f" ({compact})" if compact else "")
        )
    if re.search(r"NOT_FOUND|does not exist|not found", blob, re.IGNORECASE):
        return f"digest {digest} is not in Artifact Registry hkparking; failing closed"
    if returncode == 0:
        return (
            f"Artifact Registry describe succeeded but did not return digest {digest}; failing closed"
        )
    return (
        "could not confirm the digest exists in Artifact Registry hkparking; failing closed"
        + (f" ({compact})" if compact else f" (gcloud exit {returncode})")
    )


def _registry_digest_failure(image: str) -> str | None:
    """Read-only check that a digest-pinned server image already exists. None means it does."""
    match = HKPARKING_SERVER_DIGEST.fullmatch(image)
    if match is None:
        return "image is not a digest-pinned hkparking/server reference; failing closed"
    digest = "sha256:" + match.group("digest")
    env = os.environ.copy()
    env["CLOUDSDK_CORE_DISABLE_PROMPTS"] = "1"
    try:
        result = subprocess.run(
            [
                "gcloud",
                "artifacts",
                "docker",
                "images",
                "describe",
                image,
                "--format=value(image_summary.digest)",
                "--quiet",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
            stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        return (
            "gcloud is not available, so the digest could not be confirmed in "
            "Artifact Registry hkparking; failing closed"
        )
    except subprocess.TimeoutExpired:
        return "Artifact Registry digest lookup timed out; failing closed"
    return _digest_failure_from_gcloud(digest, result.returncode, result.stdout, result.stderr)


def _backend_rejection(
    address: str,
    actions: list[str],
    before: Any,
    after: Any,
    diffs: list[tuple[str, Any, Any]] | None = None,
) -> str:
    action_text = ",".join(actions) or "unknown"
    reasons = [f"plan would change the official Cloud Run service ({action_text})"]
    before_images = _container_images(before)
    after_images = _container_images(after)
    if before_images != after_images:
        reasons.append(f"image {before_images} -> {after_images}")
    before_traffic = _traffic_revisions(before)
    after_traffic = _traffic_revisions(after)
    if before_traffic != after_traffic:
        reasons.append(f"traffic revision {before_traffic} -> {after_traffic}")
    if diffs:
        shown = ", ".join(path for path, _old, _new in diffs[:8])
        reasons.append(f"changed fields: {shown}")
    if "update" in actions or "create" in actions:
        reasons.append("only an in-place hkparking/server sha256 digest pin is allowed")
    return f"{address}: " + "; ".join(reasons) + "."


def _backend_service_failure(
    change: dict[str, Any],
    digest_lookup: Callable[[str], str | None] | None,
) -> str | None:
    """Return a failure for a backend service change, or None when it is an allowed pin.

    Allowed only for actions == ["update"] where the only configured difference is
    one container image, that image is a known digest-pinned hkparking/server
    reference, traffic and every other setting are unchanged, and the digest
    lookup confirms the image is already in the registry. Computed outputs such
    as latest_ready_revision may be unknown or refreshed.
    """
    address = str(change.get("address") or CLOUD_RUN_BACKEND)
    actions = _actions(change)
    before = _before(change)
    after = _after(change)
    body = change.get("change") or {}
    if actions != ["update"]:
        return _backend_rejection(address, actions, before, after)
    if not isinstance(before, dict) or not isinstance(after, dict):
        return f"{address}: Cloud Run before/after could not be inspected, so the check fails closed."
    unknown_failure = _configured_unknown_failure(address, body.get("after_unknown"))
    if unknown_failure:
        return unknown_failure
    sensitive_failure = _configured_sensitive_failure(
        address, body.get("before_sensitive"), body.get("after_sensitive")
    )
    if sensitive_failure:
        return sensitive_failure
    diffs = _diff_entries(before, after)
    image_diffs = []
    other = []
    for entry in diffs:
        path = entry[0]
        if _is_computed_output_path(path):
            continue
        if _IMAGE_PATH.fullmatch(path):
            image_diffs.append(entry)
        else:
            other.append(entry)
    if other or len(image_diffs) != 1:
        return _backend_rejection(address, actions, before, after, other or diffs)
    _path, _old, new_image = image_diffs[0]
    if not isinstance(new_image, str) or HKPARKING_SERVER_DIGEST.fullmatch(new_image) is None:
        shown = new_image if isinstance(new_image, str) else repr(new_image)
        return (
            f"{address}: after image {shown} is not a digest-pinned hkparking/server image "
            "of the form asia-east2-docker.pkg.dev/<project>/hkparking/server@sha256:<hex>. "
            "Mutable tags, tag-only references, and ingest images are rejected."
        )
    if _container_images(after) != [new_image]:
        return (
            f"{address}: image pin must be the only container image on the official service "
            f"(after images {_container_images(after)})."
        )
    lookup = digest_lookup if digest_lookup is not None else _registry_digest_failure
    try:
        registry_failure = lookup(new_image)
    except Exception as exc:
        return f"{address}: Artifact Registry digest lookup failed ({exc}); failing closed."
    if registry_failure:
        return f"{address}: {registry_failure}."
    return None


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


def evaluate(
    plan: dict[str, Any],
    *,
    digest_lookup: Callable[[str], str | None] | None = None,
) -> list[str]:
    """Return merge-check failures. digest_lookup=None uses the read-only registry check.

    Self-tests pass a stub so they do not call Artifact Registry. A real plan
    leaves it unset: the plan identity's roles/viewer can read hkparking, and a
    digest that is missing or unconfirmed fails closed.
    """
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
            failure = _backend_service_failure(change, digest_lookup)
            if failure:
                failures.append(failure)

    return failures


def _self_test() -> int:
    project = "total-velocity-507606-q2"
    old_digest = "a" * 64
    new_digest = "b" * 64
    old_image = f"asia-east2-docker.pkg.dev/{project}/hkparking/server@sha256:{old_digest}"
    new_image = f"asia-east2-docker.pkg.dev/{project}/hkparking/server@sha256:{new_digest}"

    def backend_resource(image: str) -> dict[str, Any]:
        return {
            "ingress": "INGRESS_TRAFFIC_ALL",
            "template": [
                {
                    "max_instance_request_concurrency": 160,
                    "scaling": [{"max_instance_count": 10, "min_instance_count": 0}],
                    "containers": [
                        {
                            "image": image,
                            "env": [
                                {"name": "PROJECT_ID", "value": project},
                                {"name": "SECRET_RELOAD_TS", "value": "1795798559"},
                            ],
                            "resources": [
                                {"cpu_idle": False, "limits": {"cpu": "2", "memory": "2Gi"}}
                            ],
                        }
                    ],
                }
            ],
            "traffic": [
                {
                    "percent": 100,
                    "revision": "backend-ai-service-00008-vef",
                    "tag": "",
                    "type": "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION",
                },
                {
                    "percent": 0,
                    "revision": "backend-ai-service-00008-vef",
                    "tag": "cand",
                    "type": "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION",
                },
            ],
        }

    def backend_plan(
        before_image: str,
        after_image: str,
        *,
        actions: list[str] | None = None,
        mutate_before: Callable[[dict[str, Any]], None] | None = None,
        mutate_after: Callable[[dict[str, Any]], None] | None = None,
        after_unknown: Any = None,
        before_sensitive: Any = None,
        after_sensitive: Any = None,
    ) -> dict[str, Any]:
        before = backend_resource(before_image)
        after = backend_resource(after_image)
        if mutate_before is not None:
            mutate_before(before)
        if mutate_after is not None:
            mutate_after(after)
        change: dict[str, Any] = {
            "actions": actions or ["update"],
            "before": before,
            "after": after,
        }
        if after_unknown is not None:
            change["after_unknown"] = after_unknown
        if before_sensitive is not None or after_sensitive is not None:
            change["before_sensitive"] = before_sensitive
            change["after_sensitive"] = after_sensitive
        return {
            "resource_changes": [
                {
                    "address": "google_cloud_run_v2_service.backend",
                    "change": change,
                }
            ]
        }

    def _stamp_computed_outputs(resource: dict[str, Any], revision: str | None) -> None:
        """Set output-only fields to a known revision, or clear them as a refreshed plan would."""
        resource["latest_ready_revision"] = revision
        resource["latest_created_revision"] = revision
        resource["etag"] = None if revision is None else f"etag-{revision}"
        resource["generation"] = None if revision is None else 8
        resource["observed_generation"] = None if revision is None else 8
        resource["reconciling"] = None if revision is None else False
        resource["create_time"] = None if revision is None else "2026-01-01T00:00:00Z"
        resource["update_time"] = None if revision is None else "2026-01-02T00:00:00Z"
        resource["uri"] = None if revision is None else "https://backend.example.run.app"
        resource["urls"] = None if revision is None else ["https://backend.example.run.app"]
        resource["conditions"] = (
            None if revision is None else [{"state": "CONDITION_SUCCEEDED", "type": "Ready"}]
        )
        resource["terminal_condition"] = (
            None if revision is None else {"state": "CONDITION_SUCCEEDED", "type": "Ready"}
        )
        resource["traffic_statuses"] = (
            None
            if revision is None
            else [
                {
                    "percent": 100,
                    "revision": revision,
                    "tag": "",
                    "type": "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION",
                    "uri": "https://backend.example.run.app",
                }
            ]
        )
        resource["template"][0]["revision"] = revision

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
        (
            "cloud run pin-only digest",
            backend_plan(old_image, new_image),
            False,
        ),
        (
            "cloud run image plus env",
            backend_plan(
                old_image,
                new_image,
                mutate_after=lambda resource: resource["template"][0]["containers"][0]["env"][1].update(
                    {"value": "1800000000"}
                ),
            ),
            True,
        ),
        (
            "cloud run image plus cpu",
            backend_plan(
                old_image,
                new_image,
                mutate_after=lambda resource: resource["template"][0]["containers"][0]["resources"][0][
                    "limits"
                ].update({"cpu": "4"}),
            ),
            True,
        ),
        (
            "cloud run image plus ingress",
            backend_plan(
                old_image,
                new_image,
                mutate_after=lambda resource: resource.update({"ingress": "INGRESS_TRAFFIC_INTERNAL_ONLY"}),
            ),
            True,
        ),
        (
            "cloud run traffic revision change",
            backend_plan(
                old_image,
                old_image,
                mutate_after=lambda resource: resource["traffic"][0].update(
                    {"revision": "backend-ai-service-00009-abc"}
                ),
            ),
            True,
        ),
        (
            "cloud run image plus traffic",
            backend_plan(
                old_image,
                new_image,
                mutate_after=lambda resource: resource["traffic"][0].update(
                    {"revision": "backend-ai-service-00009-abc"}
                ),
            ),
            True,
        ),
        (
            "cloud run traffic percent change",
            backend_plan(
                old_image,
                old_image,
                mutate_after=lambda resource: (
                    resource["traffic"][0].update({"percent": 90}),
                    resource["traffic"][1].update({"percent": 10}),
                ),
            ),
            True,
        ),
        (
            "cloud run backend replace",
            backend_plan(old_image, new_image, actions=["delete", "create"]),
            True,
        ),
        (
            "cloud run backend delete",
            backend_plan(old_image, new_image, actions=["delete"]),
            True,
        ),
        (
            "cloud run backend create",
            backend_plan(old_image, new_image, actions=["create"]),
            True,
        ),
        (
            "cloud run mutable tag",
            backend_plan(old_image, f"asia-east2-docker.pkg.dev/{project}/hkparking/server:dest-ea9a7d6"),
            True,
        ),
        (
            "cloud run tag-only digest",
            backend_plan(
                old_image,
                f"asia-east2-docker.pkg.dev/{project}/hkparking/server:sha256:{new_digest}",
            ),
            True,
        ),
        (
            "cloud run ingest image",
            backend_plan(
                old_image,
                f"asia-east2-docker.pkg.dev/{project}/hkparking/ingest@sha256:{new_digest}",
            ),
            True,
        ),
        (
            "cloud run pin with unknown computed outputs",
            backend_plan(
                old_image,
                new_image,
                mutate_before=lambda resource: _stamp_computed_outputs(
                    resource, "backend-ai-service-00008-vef"
                ),
                mutate_after=lambda resource: _stamp_computed_outputs(resource, None),
                after_unknown={
                    "latest_ready_revision": True,
                    "latest_created_revision": True,
                    "etag": True,
                    "generation": True,
                    "conditions": True,
                    "create_time": True,
                    "update_time": True,
                    "observed_generation": True,
                    "reconciling": True,
                    "terminal_condition": True,
                    "uri": True,
                    "urls": True,
                    "traffic_statuses": True,
                    "template": [{"revision": True}],
                },
            ),
            False,
        ),
        (
            "cloud run unknown image",
            backend_plan(
                old_image,
                new_image,
                after_unknown={"template": [{"containers": [{"image": True}]}]},
            ),
            True,
        ),
        (
            "cloud run unknown ingress",
            backend_plan(old_image, new_image, after_unknown={"ingress": True}),
            True,
        ),
        (
            "cloud run unknown traffic",
            backend_plan(
                old_image,
                new_image,
                after_unknown={"traffic": [{"revision": True, "percent": True}]},
            ),
            True,
        ),
        (
            "cloud run pin with sensitive change",
            backend_plan(
                old_image,
                new_image,
                before_sensitive={"template": [{"containers": [{"env": [{"value": False}]}]}]},
                after_sensitive={"template": [{"containers": [{"env": [{"value": True}]}]}]},
            ),
            True,
        ),
        (
            "cloud run digest missing from registry",
            backend_plan(old_image, new_image),
            True,
        ),
    ]
    # Self-test runs before WIF auth, so it must not call Artifact Registry.
    # The real plan path leaves digest_lookup unset and fail-closes on gcloud.
    digest_present: Callable[[str], str | None] = lambda _image: None

    def digest_missing(_image: str) -> str | None:
        return f"digest sha256:{new_digest} is not in Artifact Registry hkparking; failing closed"

    failed = 0
    parser_cases = [
        ("gcloud digest present", _digest_failure_from_gcloud(f"sha256:{new_digest}", 0, f"sha256:{new_digest}\n", ""), None),
        (
            "gcloud digest absent",
            _digest_failure_from_gcloud(f"sha256:{new_digest}", 1, "", "ERROR: NOT_FOUND: Requested entity was not found."),
            "not in Artifact Registry",
        ),
        (
            "gcloud digest denied",
            _digest_failure_from_gcloud(f"sha256:{new_digest}", 1, "", "ERROR: PERMISSION_DENIED: caller does not have permission"),
            "does not grant new IAM",
        ),
        (
            "gcloud digest unconfirmed",
            _digest_failure_from_gcloud(f"sha256:{new_digest}", 1, "", "ERROR: transport closed"),
            "could not confirm",
        ),
    ]
    for name, got, expect_snippet in parser_cases:
        if expect_snippet is None:
            ok = got is None
        else:
            ok = isinstance(got, str) and expect_snippet in got
        if not ok:
            print(f"SELF-TEST FAIL: {name}: got {got!r}", file=sys.stderr)
            failed += 1
        else:
            print(f"SELF-TEST OK: {name}")

    for name, plan, expect_fail in cases:
        lookup = digest_missing if name == "cloud run digest missing from registry" else digest_present
        failures = evaluate(plan, digest_lookup=lookup)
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
