#!/usr/bin/env python3
"""Fail a Terraform plan that is unsafe to merge, per docs/CICD_DESIGN.md.

This script never applies a plan. It only inspects `terraform show -json` output.
The pull-request terraform job runs it after a read-only plan; it does not apply.

An in-place update of google_cloud_run_v2_service.backend is allowed in three
isolated cases. A plan that mixes two of them still fails.

Pin-only: the sole configured change is the container image, that image is a known
digest-pinned hkparking/server reference, traffic is unchanged, and no other
Cloud Run setting changes. The real plan check confirms the digest exists in
hkparking and fails closed when it does not.

Traffic-revision-only: the sole configured change is retargeting every traffic
block onto one different named revision. Percents, tags, and allocation type stay
unchanged, and the type stays TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION. A switch
to LATEST is rejected. The container image and every other Cloud Run setting stay
unchanged. The real plan check describes every target revision and fails closed
unless that revision already exists and is Ready. No revision name is hard-coded.

Knobs: the sole configured changes are one or more official Cloud Run knobs, and
nothing else. The knobs are the SECRET_RELOAD_TS env value
(backend_secret_reload_ts), the SNAPSHOT_ON_DEMAND_REFRESH_ENABLED env value
(backend_snapshot_on_demand_refresh_enabled), the CAPACITY_BOOTSTRAP_ENABLED env
value (backend_capacity_bootstrap_enabled), template
max_instance_request_concurrency (backend_max_concurrency), and container
resources (cpu_idle boolean, limits.cpu in 1..4, limits.memory in
512Mi/1Gi/2Gi/4Gi). The container image, traffic, and every other setting stay
unchanged. This path does not call gcloud.

Computed outputs such as latest_ready_revision may be unknown or refreshed on
any of the three paths. The plan identity already has project roles/viewer, which
includes artifactregistry.dockerimages.get and run.revisions.get. This script does
not grant IAM.

When a traffic intent is supplied, a traffic-revision-only plan is allowed only
when this commit itself changed backend_traffic_revision to the plan target.
That is the explicit rollback or leftover path. A plan that moves traffic while
the git pin is unchanged is an unexpected rollback (the recording pull request
is not merged yet) and fails closed. The in-run cutover is the exception: it
passes --cutover-revision naming the revision that just became Ready, and it
may retarget only onto that name.

It also rejects plans that let the official apply or plan identity read secret
versions, or that open the secret-backup bucket beyond the backup job's
objectCreator and the two standing user: objectViewer members.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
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

# Exact retired-resource deletions approved for the cost/storage consolidation PR.
# Applies ONLY to actions == ["delete"] (never replace ["delete", "create"]).
# Active ingestion schedulers ["day"] and ["night"] remain protected by FORBIDDEN_DESTROY.
ALLOWED_RETIRED_DELETE_ADDRESSES = frozenset(
    {
        f'google_cloud_scheduler_job.ingestion["{key}"]'
        for key in (
            "daytime",
            "overnight",
            "peak_am_7",
            "peak_am_8",
            "peak_am_9",
            "peak_pm_17",
            "peak_pm_18_19",
            "peak_pm_20",
            "offpeak_6",
            "offpeak_7",
            "offpeak_9",
            "offpeak_17",
            "offpeak_20",
            "offpeak_21_23",
            "offpeak_0",
        )
    }
)
ALLOWED_RETIRED_DELETE_BASES = (
    "google_cloud_run_v2_job.history_capture",
    "google_cloud_run_v2_job_iam_member.history_capture_scheduler",
    "google_cloud_scheduler_job.history_capture",
    "google_cloud_run_v2_job.context_worker",
    "google_cloud_run_v2_job_iam_member.context_worker_scheduler",
    "google_cloud_scheduler_job.context_worker",
)

CLOUD_RUN_BACKEND = "google_cloud_run_v2_service.backend"
# Official server image pin. A mutable tag, a tag-only reference, or any other
# repository path (including an ingest image name) does not match.
HKPARKING_SERVER_DIGEST = re.compile(
    r"^asia-east2-docker\.pkg\.dev/"
    r"(?P<project>[a-z][a-z0-9-]{4,28}[a-z0-9])/"
    r"hkparking/server@sha256:(?P<digest>[0-9a-f]{64})$"
)
# Cloud Run revision ids are DNS labels. This is not an allow-list of one name.
_REVISION_NAME = re.compile(r"^[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_CLOUD_RUN_LOCATION = re.compile(r"^[a-z](?:[a-z0-9-]{0,30}[a-z0-9])?$")
_GCP_PROJECT = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
# Terraform JSON stores traffic blocks as a list: traffic[0].revision.
_TRAFFIC_REVISION_PATH = re.compile(r"^traffic\[\d+\]\.revision$")
_ALLOCATION_TYPE_REVISION = "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION"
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
# Optional+Computed config (ingress, scaling, probes, resources, env, and traffic
# percent/tag/type) is intentionally absent: unknown or changed values there still
# fail. A traffic revision name may change only on the traffic-revision-only path.
# Official knob values may change only on the knob path. An unknown knob value
# still fails, and the three allow paths cannot be mixed.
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
# Official Cloud Run knobs. Any other env name, an env rename, or another template
# setting is not a knob. Env knobs are identified by name, not by list index.
_KNOB_ENV_NAMES = frozenset(
    {
        "SECRET_RELOAD_TS",
        "SNAPSHOT_ON_DEMAND_REFRESH_ENABLED",
        "CAPACITY_BOOTSTRAP_ENABLED",
    }
)
_TEMPLATE_PREFIX = r"template(?:\[\d+\])?(?:\.template(?:\[\d+\])?)?"
_CONCURRENCY_PATH = re.compile(rf"^{_TEMPLATE_PREFIX}\.max_instance_request_concurrency$")
_ENV_VALUE_PATH = re.compile(rf"^{_TEMPLATE_PREFIX}\.containers\[\d+\]\.env\[\d+\]\.value$")
_RESOURCES_PREFIX = rf"{_TEMPLATE_PREFIX}\.containers\[\d+\]\.resources(?:\[\d+\])?"
_CPU_IDLE_PATH = re.compile(rf"^{_RESOURCES_PREFIX}\.cpu_idle$")
_CPU_LIMIT_PATH = re.compile(rf"^{_RESOURCES_PREFIX}\.limits\.cpu$")
_MEMORY_LIMIT_PATH = re.compile(rf"^{_RESOURCES_PREFIX}\.limits\.memory$")
_ALLOWED_CPU_LIMIT = re.compile(r"^[1-4]$")
_ALLOWED_MEMORY_LIMIT = re.compile(r"^(?:512Mi|1Gi|2Gi|4Gi)$")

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


@dataclass(frozen=True)
class TrafficIntent:
    """Git pin before and after the commit whose plan is being checked.

    cutover_revision is set only for the second plan inside one pin-only
    official apply, after that revision is Ready. Pull requests leave it unset.
    """

    git_before: str
    git_after: str
    cutover_revision: str | None = None


def _address_matches(address: str, base: str) -> bool:
    return address == base or address.startswith(base + "[") or address.startswith(base + ".")


def _is_forbidden_destroy(address: str) -> bool:
    return any(_address_matches(address, base) for base in FORBIDDEN_DESTROY)


def _is_allowed_retired_delete(address: str, actions: list[str]) -> bool:
    """True only for pure deletes of explicitly retired scheduler/context-job resources."""
    if actions != ["delete"]:
        return False
    if address in ALLOWED_RETIRED_DELETE_ADDRESSES:
        return True
    return any(_address_matches(address, base) for base in ALLOWED_RETIRED_DELETE_BASES)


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
            "only computed outputs may be unknown on an allowed Cloud Run update."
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
        "an allowed Cloud Run update must not change secrets or other settings."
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


def _gcloud_error_text(stdout: str, stderr: str) -> tuple[str, str]:
    blob = f"{stdout or ''}\n{stderr or ''}"
    compact = " ".join(blob.split())
    if len(compact) > 400:
        compact = compact[:400] + "..."
    return blob, compact


def _ready_condition_state(conditions: Any) -> str:
    """Return ready, not-ready, or unconfirmed from a Cloud Run conditions list."""
    if not isinstance(conditions, list):
        return "unconfirmed"
    saw = False
    for item in conditions:
        if not isinstance(item, dict) or item.get("type") != "Ready":
            continue
        saw = True
        status = item.get("status")
        state = item.get("state")
        status_text = status.strip().lower() if isinstance(status, str) else None
        status_true = status is True or status_text == "true"
        status_false = status is False or status_text in {"false", "unknown"}
        state_true = state == "CONDITION_SUCCEEDED"
        state_false = state in {
            "CONDITION_FAILED",
            "CONDITION_PENDING",
            "CONDITION_RECONCILING",
        }
        if status_false or state_false or not (status_true or state_true):
            return "not-ready"
    return "ready" if saw else "unconfirmed"


def _condition_list(payload: dict[str, Any]) -> Any:
    status = payload.get("status")
    if isinstance(status, dict) and isinstance(status.get("conditions"), list):
        return status.get("conditions")
    return payload.get("conditions")


def _payload_names_revision(payload: dict[str, Any], revision: str) -> bool:
    saw = False
    metadata = payload.get("metadata")
    if isinstance(metadata, dict) and "name" in metadata:
        saw = True
        if metadata.get("name") != revision:
            return False
    name = payload.get("name")
    if isinstance(name, str):
        saw = True
        if name != revision and not name.endswith("/revisions/" + revision):
            return False
    return saw


def _revision_ready_failure_from_gcloud(
    revision: str, returncode: int, stdout: str, stderr: str
) -> str | None:
    """Return None when describe showed this revision Ready, otherwise a fail-closed reason."""
    if returncode == 0:
        try:
            payload = json.loads(stdout or "")
        except json.JSONDecodeError:
            payload = None
        if not isinstance(payload, dict) or not _payload_names_revision(payload, revision):
            return (
                f"Cloud Run describe succeeded but did not return revision {revision}; failing closed"
            )
        signal = _ready_condition_state(_condition_list(payload))
        if signal == "ready":
            return None
        if signal == "not-ready":
            return f"revision {revision} is not Ready; failing closed"
        return f"could not confirm revision {revision} is Ready; failing closed"
    blob, compact = _gcloud_error_text(stdout, stderr)
    if re.search(r"PERMISSION_DENIED|permission denied|forbidden", blob, re.IGNORECASE):
        return (
            "Cloud Run denied the plan identity's read of this revision; "
            "failing closed. This check does not grant new IAM"
            + (f" ({compact})" if compact else "")
        )
    if re.search(r"NOT_FOUND|does not exist|not found", blob, re.IGNORECASE):
        return f"revision {revision} was not found; failing closed"
    return (
        f"could not confirm revision {revision} is Ready; failing closed"
        + (f" ({compact})" if compact else f" (gcloud exit {returncode})")
    )


def _revision_ready_failure(revision: str, *, region: str, project: str | None = None) -> str | None:
    """Read-only check that a named Cloud Run revision exists and is Ready. None means it is."""
    if _REVISION_NAME.fullmatch(revision) is None:
        return f"revision {revision!r} is not a Cloud Run revision name; failing closed"
    if _CLOUD_RUN_LOCATION.fullmatch(region) is None:
        return (
            f"Cloud Run region is missing or invalid, so revision {revision} "
            "could not be confirmed Ready; failing closed"
        )
    project_args: list[str] = []
    if project is not None:
        if _GCP_PROJECT.fullmatch(project) is None:
            return (
                f"Cloud Run project is invalid, so revision {revision} "
                "could not be confirmed Ready; failing closed"
            )
        project_args = [f"--project={project}"]
    env = os.environ.copy()
    env["CLOUDSDK_CORE_DISABLE_PROMPTS"] = "1"
    try:
        result = subprocess.run(
            [
                "gcloud",
                "run",
                "revisions",
                "describe",
                revision,
                f"--region={region}",
                "--platform=managed",
                *project_args,
                "--format=json",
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
            f"gcloud is not available, so revision {revision} could not be confirmed Ready; "
            "failing closed"
        )
    except subprocess.TimeoutExpired:
        return f"Cloud Run revision lookup timed out for {revision}; failing closed"
    return _revision_ready_failure_from_gcloud(revision, result.returncode, result.stdout, result.stderr)


def _traffic_entries(resource: Any) -> list[dict[str, Any]] | None:
    if not isinstance(resource, dict):
        return None
    traffic = resource.get("traffic")
    if not isinstance(traffic, list) or not traffic:
        return None
    entries: list[dict[str, Any]] = []
    for item in traffic:
        if not isinstance(item, dict):
            return None
        entries.append(item)
    return entries


def _revision_retarget_target(before: dict[str, Any], after: dict[str, Any]) -> str | None:
    """Return the single after revision when every block retargets onto that name.

    None means the traffic shape is not the allowed retarget. Percent, tag, and
    allocation type must stay as they were, and the after type must stay
    TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION. Every after block must name that
    same revision, and that name must differ from every before revision.
    """
    before_entries = _traffic_entries(before)
    after_entries = _traffic_entries(after)
    if before_entries is None or after_entries is None or len(before_entries) != len(after_entries):
        return None
    targets: list[str] = []
    for before_entry, after_entry in zip(before_entries, after_entries):
        if after_entry.get("type") != _ALLOCATION_TYPE_REVISION:
            return None
        revision = after_entry.get("revision")
        if not isinstance(revision, str) or _REVISION_NAME.fullmatch(revision) is None:
            return None
        targets.append(revision)
        before_rest = {key: value for key, value in before_entry.items() if key != "revision"}
        after_rest = {key: value for key, value in after_entry.items() if key != "revision"}
        if before_rest != after_rest:
            return None
    if len(set(targets)) != 1:
        return None
    target = targets[0]
    if any(entry.get("revision") == target for entry in before_entries):
        return None
    return target


def _confirm_revision_ready(
    address: str,
    target: str,
    after: dict[str, Any],
    revision_lookup: Callable[[str], str | None] | None,
) -> str | None:
    """Fail closed unless every distinct after revision name is confirmed Ready."""
    names: list[str] = []
    for entry in _traffic_entries(after) or []:
        revision = entry.get("revision")
        if isinstance(revision, str) and revision not in names:
            names.append(revision)
    if names != [target]:
        return (
            f"{address}: traffic retarget must name one revision, "
            f"found {names or ['none']}."
        )
    if revision_lookup is None:
        region = after.get("location") if isinstance(after.get("location"), str) else ""
        project = after.get("project") if isinstance(after.get("project"), str) else None

        def bound_lookup(
            revision: str, region: str = region, project: str | None = project
        ) -> str | None:
            return _revision_ready_failure(revision, region=region, project=project)

        lookup = bound_lookup
    else:
        lookup = revision_lookup
    for revision in names:
        try:
            failure = lookup(revision)
        except Exception as exc:
            return f"{address}: Cloud Run revision lookup failed ({exc}); failing closed."
        if failure:
            return f"{address}: {failure}."
    return None


def _path_value(resource: Any, path: str) -> Any:
    """Walk a Terraform JSON path. A missing key or index returns None."""
    current = resource
    for raw in path.split("."):
        if not raw:
            return None
        key, sep, index_text = raw.partition("[")
        if not isinstance(current, dict) or key not in current:
            return None
        current = current[key]
        if not sep:
            continue
        if not index_text.endswith("]"):
            return None
        try:
            index = int(index_text[:-1])
        except ValueError:
            return None
        if not isinstance(current, list) or index < 0 or index >= len(current):
            return None
        current = current[index]
    return current


def _is_official_knob_change(path: str, before: Any, after: Any, new: Any) -> bool:
    """True when this diff is only an official knob value.

    Concurrency must be template max_instance_request_concurrency, and the after
    value must be an integer. Container resource knobs allow cpu_idle (bool),
    limits.cpu ("1"-"4"), and limits.memory ("512Mi"/"1Gi"/"2Gi"/"4Gi"). An
    env diff counts only when both sides still name the same official env and
    the changed field is that env's string value.
    """
    if _CONCURRENCY_PATH.fullmatch(path):
        return isinstance(new, int) and not isinstance(new, bool)
    if _CPU_IDLE_PATH.fullmatch(path):
        return isinstance(new, bool)
    if _CPU_LIMIT_PATH.fullmatch(path):
        return isinstance(new, str) and _ALLOWED_CPU_LIMIT.fullmatch(new) is not None
    if _MEMORY_LIMIT_PATH.fullmatch(path):
        return isinstance(new, str) and _ALLOWED_MEMORY_LIMIT.fullmatch(new) is not None
    if _ENV_VALUE_PATH.fullmatch(path) is None or not isinstance(new, str):
        return False
    env_path = path[: -len(".value")]
    before_env = _path_value(before, env_path)
    after_env = _path_value(after, env_path)
    if not isinstance(before_env, dict) or not isinstance(after_env, dict):
        return False
    name = after_env.get("name")
    if not isinstance(name, str) or name not in _KNOB_ENV_NAMES:
        return False
    return before_env.get("name") == name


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
        reasons.append(
            "only an in-place hkparking/server sha256 digest pin, "
            "a traffic retarget onto one existing Ready revision, "
            "or an isolated official knob update "
            "(SECRET_RELOAD_TS, SNAPSHOT_ON_DEMAND_REFRESH_ENABLED, "
            "CAPACITY_BOOTSTRAP_ENABLED, max_instance_request_concurrency, "
            "resources.cpu_idle, resources.limits.cpu, resources.limits.memory) "
            "is allowed"
        )
    return f"{address}: " + "; ".join(reasons) + "."


def _configured_diff_buckets(
    before: dict[str, Any], after: dict[str, Any]
) -> tuple[
    list[tuple[str, Any, Any]],
    list[tuple[str, Any, Any]],
    list[tuple[str, Any, Any]],
    list[tuple[str, Any, Any]],
]:
    """Split configured Cloud Run diffs into image, traffic revision, knob, and other."""
    image_diffs: list[tuple[str, Any, Any]] = []
    revision_diffs: list[tuple[str, Any, Any]] = []
    knob_diffs: list[tuple[str, Any, Any]] = []
    other: list[tuple[str, Any, Any]] = []
    for entry in _diff_entries(before, after):
        path, _old, new = entry
        if _is_computed_output_path(path):
            continue
        if _IMAGE_PATH.fullmatch(path):
            image_diffs.append(entry)
        elif _TRAFFIC_REVISION_PATH.fullmatch(path):
            revision_diffs.append(entry)
        elif _is_official_knob_change(path, before, after, new):
            knob_diffs.append(entry)
        else:
            other.append(entry)
    return image_diffs, revision_diffs, knob_diffs, other


def _traffic_intent_failure(address: str, target: str, intent: TrafficIntent) -> str | None:
    """Reject a traffic move that is not an explicit git edit or the in-run cutover."""
    if _REVISION_NAME.fullmatch(intent.git_before) is None or _REVISION_NAME.fullmatch(intent.git_after) is None:
        return f"{address}: git traffic pin is not a revision name; failing closed."
    if intent.cutover_revision is not None:
        if _REVISION_NAME.fullmatch(intent.cutover_revision) is None:
            return f"{address}: cutover revision is not a revision name; failing closed."
        if intent.git_before != intent.git_after:
            return (
                f"{address}: in-run traffic cutover is only for a pin apply whose git pin "
                "did not change; failing closed."
            )
        if intent.cutover_revision == intent.git_after:
            return (
                f"{address}: traffic cutover must not retarget back onto the git pin "
                f"{intent.git_after}; failing closed."
            )
        if target != intent.cutover_revision:
            return (
                f"{address}: traffic cutover target {target} is not the Ready revision "
                f"{intent.cutover_revision}; failing closed."
            )
        return None
    if intent.git_before == intent.git_after:
        return (
            f"{address}: refusing unexpected traffic rollback. The git pin "
            f"{intent.git_after} did not change in this commit, so this plan must not "
            "move official traffic. Merge the recording pull request, or open an isolated "
            "traffic-revision change, before applying; failing closed."
        )
    if target != intent.git_after:
        return (
            f"{address}: traffic plan target {target} does not match the git pin "
            f"{intent.git_after}; failing closed."
        )
    return None


def _backend_service_failure(
    change: dict[str, Any],
    digest_lookup: Callable[[str], str | None] | None,
    revision_lookup: Callable[[str], str | None] | None,
    traffic_intent: TrafficIntent | None = None,
) -> str | None:
    """Return a failure for a backend service change, or None when it is allowed.

    Allowed only for actions == ["update"], and only for one isolated path:

    - Pin-only: the only configured difference is one container image, that image
      is a known digest-pinned hkparking/server reference, traffic and every other
      setting are unchanged, and the digest lookup confirms the image is already
      in the registry.
    - Traffic-revision-only: the only configured difference is every traffic block's
      revision name, all of those blocks name the same different revision, percent,
      tag, and allocation type stay unchanged (type stays
      TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION), and the revision lookup confirms
      that revision exists and is Ready.
    - Knobs: the only configured differences are one or more of SECRET_RELOAD_TS,
      SNAPSHOT_ON_DEMAND_REFRESH_ENABLED, CAPACITY_BOOTSTRAP_ENABLED env values,
      template max_instance_request_concurrency, and container resource knobs
      (cpu_idle, limits.cpu, limits.memory). Image, traffic, and every other
      setting stay unchanged. This path does not call gcloud.

    Mixing two paths fails closed. Computed outputs such as latest_ready_revision
    may be unknown or refreshed.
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
    image_diffs, revision_diffs, knob_diffs, other = _configured_diff_buckets(before, after)
    configured = other + image_diffs + revision_diffs + knob_diffs
    cutover = traffic_intent is not None and traffic_intent.cutover_revision is not None
    traffic_only = not other and not knob_diffs and not image_diffs and bool(revision_diffs)
    if cutover and not traffic_only:
        return (
            f"{address}: in-run traffic cutover requires a traffic-revision-only plan; failing closed."
        )
    if not other and not knob_diffs and len(image_diffs) == 1 and not revision_diffs:
        return _image_pin_failure(address, image_diffs[0], after, digest_lookup)
    if traffic_only:
        target = _revision_retarget_target(before, after)
        if target is None:
            return _backend_rejection(address, actions, before, after, revision_diffs)
        if traffic_intent is not None:
            intent_failure = _traffic_intent_failure(address, target, traffic_intent)
            if intent_failure:
                return intent_failure
        return _confirm_revision_ready(address, target, after, revision_lookup)
    if not other and not image_diffs and not revision_diffs and knob_diffs:
        return None
    return _backend_rejection(address, actions, before, after, configured or diffs)


def _image_pin_failure(
    address: str,
    image_diff: tuple[str, Any, Any],
    after: Any,
    digest_lookup: Callable[[str], str | None] | None,
) -> str | None:
    """Return a failure for a pin-only image diff, or None when the digest is confirmed."""
    _path, _old, new_image = image_diff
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


def official_plan_kind(plan: dict[str, Any]) -> str:
    """Classify a plan that has already passed, or would pass, the shape rules.

    Returns pin-only, traffic-revision-only, knob-only, no-change, or other.
    Digest and Ready lookups are not part of this label. Auto cutover runs only
    for pin-only. Any other change, including a knob or an unrelated resource,
    must not cut traffic.
    """
    changes = [
        change
        for change in plan.get("resource_changes") or []
        if isinstance(change, dict) and not _is_noop(_actions(change))
    ]
    if not changes:
        return "no-change"
    if len(changes) != 1 or not _is_backend_service(str(changes[0].get("address") or "")):
        return "other"
    change = changes[0]
    if _actions(change) != ["update"]:
        return "other"
    before = _before(change)
    after = _after(change)
    if not isinstance(before, dict) or not isinstance(after, dict):
        return "other"
    image_diffs, revision_diffs, knob_diffs, other = _configured_diff_buckets(before, after)
    if not other and not knob_diffs and len(image_diffs) == 1 and not revision_diffs:
        return "pin-only"
    if not other and not knob_diffs and not image_diffs and revision_diffs:
        if _revision_retarget_target(before, after) is None:
            return "other"
        return "traffic-revision-only"
    if not other and not image_diffs and not revision_diffs and knob_diffs:
        return "knob-only"
    return "other"


def evaluate(
    plan: dict[str, Any],
    *,
    digest_lookup: Callable[[str], str | None] | None = None,
    revision_lookup: Callable[[str], str | None] | None = None,
    traffic_intent: TrafficIntent | None = None,
) -> list[str]:
    """Return merge-check failures.

    digest_lookup and revision_lookup default to read-only gcloud checks.
    Self-tests pass stubs so they do not call Artifact Registry or Cloud Run.
    A real plan leaves them unset. The plan identity's roles/viewer can read
    hkparking image digests and describe Cloud Run revisions. A digest that is
    missing, or a target revision that is missing, not Ready, or unconfirmed,
    fails closed.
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

        if _is_allowed_retired_delete(address, actions):
            continue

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
            failure = _backend_service_failure(
                change, digest_lookup, revision_lookup, traffic_intent
            )
            if failure:
                failures.append(failure)

    if traffic_intent is not None and traffic_intent.cutover_revision is not None:
        if official_plan_kind(plan) != "traffic-revision-only":
            message = "in-run traffic cutover requires a traffic-revision-only plan; failing closed."
            if not any(message in item for item in failures):
                failures.append(message)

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
                                {"name": "SNAPSHOT_ON_DEMAND_REFRESH_ENABLED", "value": "true"},
                                {"name": "CAPACITY_BOOTSTRAP_ENABLED", "value": "true"},
                                {
                                    "name": "INTERNAL_API_KEY",
                                    "value_source": [
                                        {
                                            "secret_key_ref": [
                                                {
                                                    "secret": "hkparking-internal-api-key",
                                                    "version": "latest",
                                                }
                                            ]
                                        }
                                    ],
                                },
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

    # Not 00009-tfb: the allow path must accept whichever Ready revision the plan names.
    new_revision = "backend-ai-service-00010-abc"
    other_revision = "backend-ai-service-00011-def"

    def _retarget(resource: dict[str, Any], revision: str = new_revision) -> None:
        for block in resource["traffic"]:
            block["revision"] = revision

    def _split_traffic(resource: dict[str, Any]) -> None:
        resource["traffic"][0]["revision"] = new_revision
        resource["traffic"][1]["revision"] = other_revision

    def _to_latest(resource: dict[str, Any]) -> None:
        for block in resource["traffic"]:
            block["type"] = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
            block["revision"] = None

    def _env_item(resource: dict[str, Any], env_name: str) -> dict[str, Any]:
        for item in resource["template"][0]["containers"][0]["env"]:
            if item.get("name") == env_name:
                return item
        raise KeyError(env_name)

    def _secret_reload(resource: dict[str, Any]) -> None:
        _env_item(resource, "SECRET_RELOAD_TS")["value"] = "1800000000"

    def _snapshot_flag(resource: dict[str, Any]) -> None:
        _env_item(resource, "SNAPSHOT_ON_DEMAND_REFRESH_ENABLED")["value"] = "false"

    def _capacity_flag(resource: dict[str, Any]) -> None:
        _env_item(resource, "CAPACITY_BOOTSTRAP_ENABLED")["value"] = "false"

    def _concurrency(resource: dict[str, Any]) -> None:
        resource["template"][0]["max_instance_request_concurrency"] = 80

    def _knobs(resource: dict[str, Any]) -> None:
        _secret_reload(resource)
        _snapshot_flag(resource)
        _capacity_flag(resource)
        _concurrency(resource)

    def _project_env(resource: dict[str, Any]) -> None:
        _env_item(resource, "PROJECT_ID")["value"] = "other-project"

    def _secret_version(resource: dict[str, Any]) -> None:
        secret_ref = _env_item(resource, "INTERNAL_API_KEY")["value_source"][0]["secret_key_ref"][0]
        secret_ref["version"] = "2"

    def _cpu_idle(resource: dict[str, Any]) -> None:
        resource["template"][0]["containers"][0]["resources"][0]["cpu_idle"] = True

    def _memory(resource: dict[str, Any]) -> None:
        resource["template"][0]["containers"][0]["resources"][0]["limits"]["memory"] = "4Gi"

    def _cpu(resource: dict[str, Any]) -> None:
        resource["template"][0]["containers"][0]["resources"][0]["limits"]["cpu"] = "4"

    def _min_instances(resource: dict[str, Any]) -> None:
        resource["template"][0]["scaling"][0]["min_instance_count"] = 1

    def _max_instances(resource: dict[str, Any]) -> None:
        resource["template"][0]["scaling"][0]["max_instance_count"] = 20

    def _rename_reload(resource: dict[str, Any]) -> None:
        _env_item(resource, "SECRET_RELOAD_TS")["name"] = "SECRET_RELOAD_TIME"

    def _add_env(resource: dict[str, Any]) -> None:
        resource["template"][0]["containers"][0]["env"].append({"name": "EXTRA", "value": "1"})

    def _knob_and_retarget(resource: dict[str, Any]) -> None:
        _concurrency(resource)
        _retarget(resource)

    def _knob_and_project(resource: dict[str, Any]) -> None:
        _secret_reload(resource)
        _project_env(resource)

    def _knob_and_secret(resource: dict[str, Any]) -> None:
        _secret_reload(resource)
        _secret_version(resource)

    def _knob_and_ingress(resource: dict[str, Any]) -> None:
        _concurrency(resource)
        resource["ingress"] = "INGRESS_TRAFFIC_INTERNAL_ONLY"

    def _knob_and_percent(resource: dict[str, Any]) -> None:
        _secret_reload(resource)
        resource["traffic"][0]["percent"] = 90
        resource["traffic"][1]["percent"] = 10

    def _knob_and_cpu_idle(resource: dict[str, Any]) -> None:
        _concurrency(resource)
        _cpu_idle(resource)

    def _string_concurrency(resource: dict[str, Any]) -> None:
        resource["template"][0]["max_instance_request_concurrency"] = "80"

    def _invalid_cpu_idle(resource: dict[str, Any]) -> None:
        resource["template"][0]["containers"][0]["resources"][0]["cpu_idle"] = "true"

    def _invalid_cpu(resource: dict[str, Any]) -> None:
        resource["template"][0]["containers"][0]["resources"][0]["limits"]["cpu"] = "8"

    def _invalid_memory(resource: dict[str, Any]) -> None:
        resource["template"][0]["containers"][0]["resources"][0]["limits"]["memory"] = "16Gi"

    def _rightsize_backend(resource: dict[str, Any]) -> None:
        res = resource["template"][0]["containers"][0]["resources"][0]
        res["cpu_idle"] = True
        res["limits"]["cpu"] = "1"
        res["limits"]["memory"] = "1Gi"

    traffic_only = backend_plan(old_image, old_image, mutate_after=_retarget)
    computed_unknown = {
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
    }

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
            backend_plan(old_image, new_image, mutate_after=_retarget),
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
            "cloud run traffic tag change",
            backend_plan(
                old_image,
                old_image,
                mutate_after=lambda resource: resource["traffic"][1].update({"tag": "next"}),
            ),
            True,
        ),
        (
            "cloud run traffic allocation latest",
            backend_plan(old_image, old_image, mutate_after=_to_latest),
            True,
        ),
        (
            "cloud run traffic revision only",
            traffic_only,
            False,
        ),
        (
            "cloud run traffic revision only with unknown computed outputs",
            backend_plan(
                old_image,
                old_image,
                mutate_before=lambda resource: _stamp_computed_outputs(
                    resource, "backend-ai-service-00008-vef"
                ),
                mutate_after=lambda resource: (
                    _retarget(resource),
                    _stamp_computed_outputs(resource, None),
                ),
                after_unknown=computed_unknown,
            ),
            False,
        ),
        (
            "cloud run traffic revision not ready",
            traffic_only,
            True,
        ),
        (
            "cloud run traffic revision missing",
            traffic_only,
            True,
        ),
        (
            "cloud run traffic revision unconfirmed",
            traffic_only,
            True,
        ),
        (
            "cloud run traffic revision plus percent",
            backend_plan(
                old_image,
                old_image,
                mutate_after=lambda resource: (
                    _retarget(resource),
                    resource["traffic"][0].update({"percent": 90}),
                    resource["traffic"][1].update({"percent": 10}),
                ),
            ),
            True,
        ),
        (
            "cloud run traffic revision plus tag",
            backend_plan(
                old_image,
                old_image,
                mutate_after=lambda resource: (
                    _retarget(resource),
                    resource["traffic"][1].update({"tag": "next"}),
                ),
            ),
            True,
        ),
        (
            "cloud run traffic revision plus ingress",
            backend_plan(
                old_image,
                old_image,
                mutate_after=lambda resource: (
                    _retarget(resource),
                    resource.update({"ingress": "INGRESS_TRAFFIC_INTERNAL_ONLY"}),
                ),
            ),
            True,
        ),
        (
            "cloud run traffic split revisions",
            backend_plan(old_image, old_image, mutate_after=_split_traffic),
            True,
        ),
        (
            "cloud run traffic revision catch-up",
            backend_plan(
                old_image,
                old_image,
                mutate_before=lambda resource: resource["traffic"][1].update({"revision": new_revision}),
                mutate_after=_retarget,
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
        ("cloud run knob secret reload", backend_plan(old_image, old_image, mutate_after=_secret_reload), False),
        ("cloud run knob snapshot flag", backend_plan(old_image, old_image, mutate_after=_snapshot_flag), False),
        ("cloud run knob capacity flag", backend_plan(old_image, old_image, mutate_after=_capacity_flag), False),
        ("cloud run knob max concurrency", backend_plan(old_image, old_image, mutate_after=_concurrency), False),
        ("cloud run knobs together", backend_plan(old_image, old_image, mutate_after=_knobs), False),
        (
            "cloud run knobs with unknown computed outputs",
            backend_plan(
                old_image,
                old_image,
                mutate_before=lambda resource: _stamp_computed_outputs(
                    resource, "backend-ai-service-00008-vef"
                ),
                mutate_after=lambda resource: (
                    _knobs(resource),
                    _stamp_computed_outputs(resource, None),
                ),
                after_unknown=computed_unknown,
            ),
            False,
        ),
        (
            "cloud run knob concurrency dict template",
            {
                "resource_changes": [
                    {
                        "address": "google_cloud_run_v2_service.backend",
                        "change": {
                            "actions": ["update"],
                            "before": {
                                "template": {
                                    "max_instance_request_concurrency": 160,
                                    "containers": [{"image": old_image}],
                                }
                            },
                            "after": {
                                "template": {
                                    "max_instance_request_concurrency": 80,
                                    "containers": [{"image": old_image}],
                                }
                            },
                        },
                    }
                ]
            },
            False,
        ),
        (
            "cloud run knob secret reload dict template",
            {
                "resource_changes": [
                    {
                        "address": "google_cloud_run_v2_service.backend",
                        "change": {
                            "actions": ["update"],
                            "before": {
                                "template": {
                                    "containers": [
                                        {
                                            "image": old_image,
                                            "env": [{"name": "SECRET_RELOAD_TS", "value": "1795798559"}],
                                        }
                                    ]
                                }
                            },
                            "after": {
                                "template": {
                                    "containers": [
                                        {
                                            "image": old_image,
                                            "env": [{"name": "SECRET_RELOAD_TS", "value": "1800000000"}],
                                        }
                                    ]
                                }
                            },
                        },
                    }
                ]
            },
            False,
        ),
        ("cloud run knob plus image", backend_plan(old_image, new_image, mutate_after=_concurrency), True),
        ("cloud run knobs plus image", backend_plan(old_image, new_image, mutate_after=_knobs), True),
        (
            "cloud run knob plus traffic",
            backend_plan(old_image, old_image, mutate_after=_knob_and_retarget),
            True,
        ),
        (
            "cloud run knob plus other env",
            backend_plan(old_image, old_image, mutate_after=_knob_and_project),
            True,
        ),
        ("cloud run other env only", backend_plan(old_image, old_image, mutate_after=_project_env), True),
        (
            "cloud run secret version change",
            backend_plan(old_image, old_image, mutate_after=_secret_version),
            True,
        ),
        (
            "cloud run knob plus secret version",
            backend_plan(old_image, old_image, mutate_after=_knob_and_secret),
            True,
        ),
        ("cloud run cpu idle only", backend_plan(old_image, old_image, mutate_after=_cpu_idle), False),
        ("cloud run memory only", backend_plan(old_image, old_image, mutate_after=_memory), False),
        ("cloud run cpu only", backend_plan(old_image, old_image, mutate_after=_cpu), False),
        (
            "cloud run min instances only",
            backend_plan(old_image, old_image, mutate_after=_min_instances),
            True,
        ),
        (
            "cloud run max instances only",
            backend_plan(old_image, old_image, mutate_after=_max_instances),
            True,
        ),
        (
            "cloud run knob plus ingress",
            backend_plan(old_image, old_image, mutate_after=_knob_and_ingress),
            True,
        ),
        (
            "cloud run knob env rename",
            backend_plan(old_image, old_image, mutate_after=_rename_reload),
            True,
        ),
        ("cloud run knob add env", backend_plan(old_image, old_image, mutate_after=_add_env), True),
        (
            "cloud run unknown knob value",
            backend_plan(
                old_image,
                old_image,
                mutate_after=_secret_reload,
                after_unknown={
                    "template": [{"containers": [{"env": [{}, {"value": True}]}]}]
                },
            ),
            True,
        ),
        (
            "cloud run knob sensitive change",
            backend_plan(
                old_image,
                old_image,
                mutate_after=_secret_reload,
                before_sensitive={"template": [{"containers": [{"env": [{}, {"value": False}]}]}]},
                after_sensitive={"template": [{"containers": [{"env": [{}, {"value": True}]}]}]},
            ),
            True,
        ),
        (
            "cloud run knob plus traffic percent",
            backend_plan(old_image, old_image, mutate_after=_knob_and_percent),
            True,
        ),
        (
            "cloud run knob plus cpu idle",
            backend_plan(old_image, old_image, mutate_after=_knob_and_cpu_idle),
            False,
        ),
        (
            "cloud run knob non-string concurrency",
            backend_plan(old_image, old_image, mutate_after=_string_concurrency),
            True,
        ),
        (
            "cloud run knob invalid cpu idle type",
            backend_plan(old_image, old_image, mutate_after=_invalid_cpu_idle),
            True,
        ),
        (
            "cloud run knob invalid cpu limit",
            backend_plan(old_image, old_image, mutate_after=_invalid_cpu),
            True,
        ),
        (
            "cloud run knob invalid memory limit",
            backend_plan(old_image, old_image, mutate_after=_invalid_memory),
            True,
        ),
        (
            "retired ingestion scheduler delete allowed",
            {
                "resource_changes": [
                    {
                        "address": 'google_cloud_scheduler_job.ingestion["peak_am_8"]',
                        "change": {"actions": ["delete"]},
                    }
                ]
            },
            False,
        ),
        (
            "active ingestion day scheduler delete blocked",
            {
                "resource_changes": [
                    {
                        "address": 'google_cloud_scheduler_job.ingestion["day"]',
                        "change": {"actions": ["delete"]},
                    }
                ]
            },
            True,
        ),
        (
            "active ingestion night scheduler delete blocked",
            {
                "resource_changes": [
                    {
                        "address": 'google_cloud_scheduler_job.ingestion["night"]',
                        "change": {"actions": ["delete"]},
                    }
                ]
            },
            True,
        ),
        (
            "retired context job delete allowed",
            {
                "resource_changes": [
                    {
                        "address": "google_cloud_run_v2_job.history_capture[0]",
                        "change": {"actions": ["delete"]},
                    },
                    {
                        "address": "google_cloud_run_v2_job.context_worker[0]",
                        "change": {"actions": ["delete"]},
                    },
                    {
                        "address": 'google_cloud_scheduler_job.history_capture["daytime"]',
                        "change": {"actions": ["delete"]},
                    },
                    {
                        "address": "google_cloud_scheduler_job.context_worker[0]",
                        "change": {"actions": ["delete"]},
                    },
                ]
            },
            False,
        ),
        (
            "retired context job replace blocked",
            {
                "resource_changes": [
                    {
                        "address": "google_cloud_run_v2_job.history_capture[0]",
                        "change": {"actions": ["delete", "create"]},
                    }
                ]
            },
            True,
        ),
        (
            "combined cost optimization plan allowed",
            {
                "resource_changes": [
                    {
                        "address": "google_cloud_run_v2_service.backend",
                        "change": {
                            "actions": ["update"],
                            "before": backend_resource(old_image),
                            "after": (
                                lambda r: (_rightsize_backend(r), r)[1]
                            )(backend_resource(old_image)),
                        },
                    },
                    {
                        "address": "google_storage_bucket.state_snapshots",
                        "change": {"actions": ["update"], "before": {}, "after": {}},
                    },
                    {
                        "address": "google_cloud_run_v2_job.ingestion[0]",
                        "change": {"actions": ["update"], "before": {}, "after": {}},
                    },
                    {
                        "address": 'google_cloud_scheduler_job.ingestion["day"]',
                        "change": {"actions": ["create"], "after": {}},
                    },
                    {
                        "address": 'google_cloud_scheduler_job.ingestion["night"]',
                        "change": {"actions": ["create"], "after": {}},
                    },
                    {
                        "address": 'google_cloud_scheduler_job.ingestion["daytime"]',
                        "change": {"actions": ["delete"]},
                    },
                    {
                        "address": "google_cloud_run_v2_job.context_worker[0]",
                        "change": {"actions": ["delete"]},
                    },
                    {
                        "address": "google_cloud_run_v2_job_iam_member.context_worker_scheduler[0]",
                        "change": {"actions": ["delete"]},
                    },
                    {
                        "address": "google_cloud_scheduler_job.context_worker[0]",
                        "change": {"actions": ["delete"]},
                    },
                ]
            },
            False,
        ),
    ]
    # Self-test runs before WIF auth, so it must not call Artifact Registry or Cloud Run.
    # The real plan path leaves both lookups unset and fail-closes on gcloud.
    digest_present: Callable[[str], str | None] = lambda _image: None

    def digest_missing(_image: str) -> str | None:
        return f"digest sha256:{new_digest} is not in Artifact Registry hkparking; failing closed"

    def digest_unexpected(_image: str) -> str | None:
        return "digest lookup was not expected; failing closed"

    revision_ready: Callable[[str], str | None] = lambda _revision: None

    def revision_not_ready(revision: str) -> str | None:
        return f"revision {revision} is not Ready; failing closed"

    def revision_missing(revision: str) -> str | None:
        return f"revision {revision} was not found; failing closed"

    def revision_unconfirmed(revision: str) -> str | None:
        return f"could not confirm revision {revision} is Ready; failing closed"

    def revision_unexpected(revision: str) -> str | None:
        return f"revision lookup was not expected for {revision}; failing closed"

    # Shape checks that must fail even when a Ready lookup would succeed.
    revision_ready_cases = {
        "cloud run traffic revision change",
        "cloud run image plus traffic",
        "cloud run traffic percent change",
        "cloud run traffic tag change",
        "cloud run traffic allocation latest",
        "cloud run traffic revision only",
        "cloud run traffic revision only with unknown computed outputs",
        "cloud run traffic revision plus percent",
        "cloud run traffic revision plus tag",
        "cloud run traffic revision plus ingress",
        "cloud run traffic split revisions",
        "cloud run traffic revision catch-up",
        "cloud run knob plus traffic",
    }
    traffic_only_cases = {
        "cloud run traffic revision only",
        "cloud run traffic revision only with unknown computed outputs",
        "cloud run traffic revision not ready",
        "cloud run traffic revision missing",
        "cloud run traffic revision unconfirmed",
    }
    knob_only_cases = {
        "cloud run knob secret reload",
        "cloud run knob snapshot flag",
        "cloud run knob capacity flag",
        "cloud run knob max concurrency",
        "cloud run knobs together",
        "cloud run knobs with unknown computed outputs",
        "cloud run knob concurrency dict template",
        "cloud run knob secret reload dict template",
        "cloud run cpu idle only",
        "cloud run memory only",
        "cloud run cpu only",
        "cloud run knob plus cpu idle",
        "cloud run knob invalid cpu idle type",
        "cloud run knob invalid cpu limit",
        "cloud run knob invalid memory limit",
        "combined cost optimization plan allowed",
    }
    revision_snippets = {
        "cloud run traffic revision not ready": f"revision {new_revision} is not Ready",
        "cloud run traffic revision missing": f"revision {new_revision} was not found",
        "cloud run traffic revision unconfirmed": f"could not confirm revision {new_revision} is Ready",
    }

    def revision_describe(revision: str, *, status: str | None, state: str | None, name: str | None, metadata: bool) -> str:
        payload: dict[str, Any] = {}
        shown = revision if name is None else name
        if metadata:
            payload["metadata"] = {"name": shown}
            condition: dict[str, Any] = {"type": "Ready"}
            if status is not None:
                condition["status"] = status
            if state is not None:
                condition["state"] = state
            payload["status"] = {"conditions": [condition]}
        else:
            payload["name"] = shown
            condition = {"type": "Ready"}
            if status is not None:
                condition["status"] = status
            if state is not None:
                condition["state"] = state
            payload["conditions"] = [condition]
        return json.dumps(payload)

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
        (
            "gcloud revision ready",
            _revision_ready_failure_from_gcloud(
                new_revision,
                0,
                revision_describe(new_revision, status="True", state=None, name=None, metadata=True),
                "",
            ),
            None,
        ),
        (
            "gcloud revision ready v2",
            _revision_ready_failure_from_gcloud(
                other_revision,
                0,
                revision_describe(
                    other_revision,
                    status=None,
                    state="CONDITION_SUCCEEDED",
                    name=f"projects/{project}/locations/asia-east2/services/backend-ai-service/revisions/{other_revision}",
                    metadata=False,
                ),
                "",
            ),
            None,
        ),
        (
            "gcloud revision not ready",
            _revision_ready_failure_from_gcloud(
                new_revision,
                0,
                revision_describe(new_revision, status="False", state=None, name=None, metadata=True),
                "",
            ),
            "is not Ready",
        ),
        (
            "gcloud revision absent",
            _revision_ready_failure_from_gcloud(
                new_revision, 1, "", "ERROR: NOT_FOUND: Requested entity was not found."
            ),
            "was not found",
        ),
        (
            "gcloud revision denied",
            _revision_ready_failure_from_gcloud(
                new_revision, 1, "", "ERROR: PERMISSION_DENIED: caller does not have permission"
            ),
            "does not grant new IAM",
        ),
        (
            "gcloud revision unconfirmed",
            _revision_ready_failure_from_gcloud(new_revision, 1, "", "ERROR: transport closed"),
            "could not confirm",
        ),
        (
            "gcloud revision missing ready condition",
            _revision_ready_failure_from_gcloud(
                new_revision,
                0,
                json.dumps({"metadata": {"name": new_revision}, "status": {"conditions": []}}),
                "",
            ),
            "could not confirm",
        ),
        (
            "gcloud revision wrong name",
            _revision_ready_failure_from_gcloud(
                new_revision,
                0,
                revision_describe(other_revision, status="True", state=None, name=None, metadata=True),
                "",
            ),
            "did not return revision",
        ),
        (
            "revision name rejected before lookup",
            _revision_ready_failure("Backend-AI", region="asia-east2"),
            "not a Cloud Run revision name",
        ),
        (
            "revision region rejected before lookup",
            _revision_ready_failure(new_revision, region=""),
            "could not be confirmed Ready",
        ),
        (
            "revision project rejected before lookup",
            _revision_ready_failure(new_revision, region="asia-east2", project="NOT_A_PROJECT"),
            "could not be confirmed Ready",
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
        if name == "cloud run digest missing from registry":
            digest_lookup = digest_missing
        elif name in traffic_only_cases or name in knob_only_cases:
            digest_lookup = digest_unexpected
        else:
            digest_lookup = digest_present
        if name == "cloud run traffic revision not ready":
            revision_lookup = revision_not_ready
        elif name == "cloud run traffic revision missing":
            revision_lookup = revision_missing
        elif name == "cloud run traffic revision unconfirmed":
            revision_lookup = revision_unconfirmed
        elif name in revision_ready_cases:
            revision_lookup = revision_ready
        else:
            revision_lookup = revision_unexpected
        failures = evaluate(plan, digest_lookup=digest_lookup, revision_lookup=revision_lookup)
        got_fail = bool(failures)
        snippet = revision_snippets.get(name)
        snippet_ok = snippet is None or any(snippet in item for item in failures)
        if got_fail != expect_fail or not snippet_ok:
            print(
                f"SELF-TEST FAIL: {name}: expected fail={expect_fail}, got {failures}",
                file=sys.stderr,
            )
            failed += 1
        else:
            print(f"SELF-TEST OK: {name}")

    old_pin = "backend-ai-service-00008-vef"
    intent_cases: list[tuple[str, dict[str, Any], TrafficIntent, bool, str | None]] = [
        (
            "pin-only with unchanged git pin",
            backend_plan(old_image, new_image),
            TrafficIntent(old_pin, old_pin),
            False,
            None,
        ),
        (
            "knob-only with unchanged git pin",
            backend_plan(old_image, old_image, mutate_after=_secret_reload),
            TrafficIntent(old_pin, old_pin),
            False,
            None,
        ),
        (
            "explicit traffic revision matches git pin",
            traffic_only,
            TrafficIntent(old_pin, new_revision),
            False,
            None,
        ),
        (
            "unexpected rollback while git pin is unchanged",
            backend_plan(old_image, old_image, mutate_before=_retarget),
            TrafficIntent(old_pin, old_pin),
            True,
            "unexpected traffic rollback",
        ),
        (
            "explicit rollback onto an older ready revision",
            backend_plan(old_image, old_image, mutate_before=_retarget),
            TrafficIntent(new_revision, old_pin),
            False,
            None,
        ),
        (
            "traffic target does not match the git pin",
            traffic_only,
            TrafficIntent(old_pin, other_revision),
            True,
            "does not match the git pin",
        ),
        (
            "in-run cutover onto the ready revision",
            traffic_only,
            TrafficIntent(old_pin, old_pin, cutover_revision=new_revision),
            False,
            None,
        ),
        (
            "in-run cutover back onto the git pin",
            backend_plan(old_image, old_image, mutate_before=_retarget),
            TrafficIntent(old_pin, old_pin, cutover_revision=old_pin),
            True,
            "must not retarget back onto the git pin",
        ),
        (
            "cutover flag on a pin-only plan",
            backend_plan(old_image, new_image),
            TrafficIntent(old_pin, old_pin, cutover_revision=new_revision),
            True,
            "traffic-revision-only",
        ),
        (
            "cutover flag on a knob-only plan",
            backend_plan(old_image, old_image, mutate_after=_secret_reload),
            TrafficIntent(old_pin, old_pin, cutover_revision=new_revision),
            True,
            "traffic-revision-only",
        ),
        (
            "image plus traffic still fails with an explicit git pin change",
            backend_plan(old_image, new_image, mutate_after=_retarget),
            TrafficIntent(old_pin, new_revision),
            True,
            "only an in-place",
        ),
        (
            "LATEST still fails with an explicit git pin change",
            backend_plan(old_image, old_image, mutate_after=_to_latest),
            TrafficIntent(old_pin, new_revision),
            True,
            None,
        ),
        (
            "knob plus traffic still fails when the git pin changed",
            backend_plan(old_image, old_image, mutate_after=_knob_and_retarget),
            TrafficIntent(old_pin, new_revision),
            True,
            None,
        ),
    ]
    for name, plan, intent, expect_fail, snippet in intent_cases:
        if name.startswith("pin-only"):
            digest_lookup = digest_present
            revision_lookup = revision_unexpected
        elif name.startswith("knob-only") or name.startswith("knob plus") or name.startswith("cutover flag on a knob"):
            digest_lookup = digest_unexpected
            revision_lookup = revision_unexpected
        elif "LATEST" in name or name.startswith("image plus") or name.startswith("cutover flag on a pin"):
            digest_lookup = digest_present
            revision_lookup = revision_unexpected
        else:
            digest_lookup = digest_unexpected
            revision_lookup = revision_ready
        failures = evaluate(
            plan,
            digest_lookup=digest_lookup,
            revision_lookup=revision_lookup,
            traffic_intent=intent,
        )
        got_fail = bool(failures)
        snippet_ok = snippet is None or any(snippet in item for item in failures)
        if got_fail != expect_fail or not snippet_ok:
            print(
                f"SELF-TEST FAIL: {name}: expected fail={expect_fail}, got {failures}",
                file=sys.stderr,
            )
            failed += 1
        else:
            print(f"SELF-TEST OK: {name}")
        if name == "pin-only with unchanged git pin":
            kind_ok = official_plan_kind(plan) == "pin-only"
        elif name == "knob-only with unchanged git pin":
            kind_ok = official_plan_kind(plan) == "knob-only"
        elif name == "explicit traffic revision matches git pin":
            kind_ok = official_plan_kind(plan) == "traffic-revision-only"
        elif name == "image plus traffic still fails with an explicit git pin change":
            kind_ok = official_plan_kind(plan) == "other"
        else:
            kind_ok = True
        if not kind_ok:
            print(f"SELF-TEST FAIL: {name}: kind {official_plan_kind(plan)}", file=sys.stderr)
            failed += 1
    empty_kind = official_plan_kind({"resource_changes": []})
    if empty_kind != "no-change":
        print(f"SELF-TEST FAIL: empty kind {empty_kind}", file=sys.stderr)
        failed += 1
    else:
        print("SELF-TEST OK: empty plan kind")
    empty_cutover = evaluate(
        {"resource_changes": []},
        traffic_intent=TrafficIntent(old_pin, old_pin, cutover_revision=new_revision),
    )
    if any("traffic-revision-only" in item for item in empty_cutover):
        print("SELF-TEST OK: empty plan cannot be a cutover")
    else:
        print(f"SELF-TEST FAIL: empty cutover {empty_cutover}", file=sys.stderr)
        failed += 1
    return 1 if failed else 0


def _load_traffic_pin() -> Any:
    name = "traffic_pin"
    cached = sys.modules.get(name)
    if cached is not None and hasattr(cached, "head_pair"):
        return cached
    path = Path(__file__).with_name("traffic_pin.py")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not load ci/traffic_pin.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _parse_cli(argv: list[str]) -> tuple[str, dict[str, Any]] | int:
    """Return ('self-test', {}) or ('plan', options). An int is a usage exit code."""
    args = argv[1:]
    if args == ["--self-test"]:
        return ("self-test", {})
    options: dict[str, Any] = {
        "classify": False,
        "from_git": False,
        "git_before": None,
        "git_after": None,
        "cutover": None,
        "plan": None,
    }
    index = 0
    while index < len(args):
        item = args[index]
        if item == "--classify":
            options["classify"] = True
        elif item == "--from-git":
            options["from_git"] = True
        elif item in {"--git-traffic-before", "--git-traffic-after", "--cutover-revision"}:
            index += 1
            if index >= len(args):
                print(f"Missing value for {item}.", file=sys.stderr)
                return 2
            key = {
                "--git-traffic-before": "git_before",
                "--git-traffic-after": "git_after",
                "--cutover-revision": "cutover",
            }[item]
            options[key] = args[index]
        elif item.startswith("-"):
            print(f"Unknown argument {item}.", file=sys.stderr)
            return 2
        elif options["plan"] is None:
            options["plan"] = item
        else:
            print("Only one plan file is accepted.", file=sys.stderr)
            return 2
        index += 1
    if options["plan"] is None:
        print("Usage: check-terraform-plan.py [--from-git] [--classify] PLAN.json", file=sys.stderr)
        print("       check-terraform-plan.py --self-test", file=sys.stderr)
        return 2
    return ("plan", options)


def _intent_from_options(options: dict[str, Any]) -> TrafficIntent | None:
    git_before = options["git_before"]
    git_after = options["git_after"]
    if options["from_git"]:
        pair = _load_traffic_pin().head_pair()
        git_before, git_after = pair
    if git_before is None and git_after is None and options["cutover"] is None:
        return None
    if not isinstance(git_before, str) or not isinstance(git_after, str):
        raise RuntimeError(
            "Traffic intent needs both the parent git pin and the HEAD git pin. Failing closed."
        )
    cutover = options["cutover"] if isinstance(options["cutover"], str) else None
    return TrafficIntent(git_before, git_after, cutover)


def main(argv: list[str]) -> int:
    parsed = _parse_cli(argv)
    if isinstance(parsed, int):
        return parsed
    command, options = parsed
    if command == "self-test":
        return _self_test()

    path = options["plan"]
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

    if options["classify"]:
        print(official_plan_kind(plan))
        return 0

    try:
        intent = _intent_from_options(options)
    except Exception as exc:
        print(f"Could not read the git traffic pin: {exc}", file=sys.stderr)
        print("The traffic rollback guard fails closed.", file=sys.stderr)
        return 1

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

    failures = evaluate(plan, traffic_intent=intent)
    if failures:
        print("Terraform plan failed the merge checks in docs/CICD_DESIGN.md:", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print("Terraform plan passed the automated merge checks. Review the plan log before merging.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
