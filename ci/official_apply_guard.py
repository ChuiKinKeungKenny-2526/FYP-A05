#!/usr/bin/env python3
"""Guards for the official pin-only apply traffic cut.

This module does not run terraform apply. The apply workflow calls it
between the pin apply and the traffic cut, and again before the recording
pull request. A failed check means do not apply and do not open a pull
request that claims the cut happened.

Ready wait defaults are fixed. Tests can shorten them only outside GitHub
Actions, via READY_WAIT_TEST=1. Official apply must not set that variable.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

READY_TIMEOUT_S = 180
READY_POLL_S = 10
CLOCK_SKEW_S = 120
_SHA = re.compile(r"^[0-9a-f]{40}$")
_REVISION = re.compile(r"^[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_REGION = re.compile(r"^[a-z](?:[a-z0-9-]{0,30}[a-z0-9])?$")
_PROJECT = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
_IMAGE = re.compile(
    r"^asia-east2-docker\.pkg\.dev/"
    r"[a-z][a-z0-9-]{4,28}[a-z0-9]/"
    r"hkparking/server@sha256:[0-9a-f]{64}$"
)
CAND_TAG = "cand"


class GuardError(Exception):
    """Fail closed. Callers must not apply or open a recording pull request."""


def tip_failure(head: str, origin: str, approved: str) -> str | None:
    """None when the checkout is still the approved origin/main tip."""
    for label, value in (("HEAD", head), ("origin/main", origin), ("approved SHA", approved)):
        if _SHA.fullmatch(value or "") is None:
            return f"{label} is not a full git SHA ({value!r}). Refusing to apply."
    if head != approved:
        return (
            f"Checkout {head} is not the approved SHA {approved}. "
            "Refusing to apply a different commit than the one that was approved."
        )
    if head != origin:
        return (
            f"Approved SHA {approved} is not the current tip of origin/main ({origin}). "
            "Refusing to apply. Not rebasing onto a newer tip."
        )
    return None


_PLAN_CHECK: Any = None


def _load_plan_check() -> Any:
    global _PLAN_CHECK
    if _PLAN_CHECK is not None:
        return _PLAN_CHECK
    path = Path(__file__).with_name("check-terraform-plan.py")
    name = "check_terraform_plan"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise GuardError("Could not load ci/check-terraform-plan.py.")
    module = importlib.util.module_from_spec(spec)
    # dataclass looks the class module up in sys.modules while the file executes.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    _PLAN_CHECK = module
    return module


def _backend_after(plan: dict[str, Any]) -> dict[str, Any]:
    changes = plan.get("resource_changes") or []
    found: list[dict[str, Any]] = []
    for change in changes:
        if not isinstance(change, dict):
            continue
        address = str(change.get("address") or "")
        if address == "google_cloud_run_v2_service.backend" or address.startswith(
            "google_cloud_run_v2_service.backend["
        ):
            after = (change.get("change") or {}).get("after")
            if isinstance(after, dict):
                found.append(after)
    if len(found) != 1:
        raise GuardError(
            f"Expected one Cloud Run backend in the plan, found {len(found)}. Failing closed."
        )
    return found[0]


def _container_image(resource: dict[str, Any]) -> str:
    template = resource.get("template")
    blocks: list[dict[str, Any]] = []
    if isinstance(template, dict):
        blocks.append(template)
    elif isinstance(template, list):
        blocks.extend(item for item in template if isinstance(item, dict))
    images: list[str] = []
    for block in blocks:
        containers = block.get("containers") or []
        if isinstance(containers, list):
            for container in containers:
                if isinstance(container, dict) and isinstance(container.get("image"), str):
                    images.append(container["image"])
    if len(images) != 1:
        raise GuardError(f"Expected one backend image, found {images}. Failing closed.")
    if _IMAGE.fullmatch(images[0]) is None:
        raise GuardError(
            f"Backend image {images[0]} is not a digest-pinned hkparking/server image. Failing closed."
        )
    return images[0]


def pinned_image(plan: dict[str, Any]) -> str:
    return _container_image(_backend_after(plan))


def service_location(plan: dict[str, Any]) -> tuple[str, str, str]:
    after = _backend_after(plan)
    service = after.get("name")
    region = after.get("location")
    project = after.get("project")
    if not isinstance(service, str) or _REVISION.fullmatch(service) is None:
        raise GuardError(f"Plan backend name {service!r} is not usable. Failing closed.")
    if not isinstance(region, str) or _REGION.fullmatch(region) is None:
        raise GuardError(f"Plan backend region {region!r} is not usable. Failing closed.")
    if not isinstance(project, str) or _PROJECT.fullmatch(project) is None:
        raise GuardError(f"Plan backend project {project!r} is not usable. Failing closed.")
    return service, region, project


def _wait_bounds() -> tuple[int, int]:
    if os.environ.get("READY_WAIT_TEST") == "1" and os.environ.get("GITHUB_ACTIONS") != "true":
        timeout = int(os.environ.get("READY_TIMEOUT_S", str(READY_TIMEOUT_S)))
        poll = int(os.environ.get("READY_POLL_S", str(READY_POLL_S)))
        if timeout < 0 or poll < 0:
            raise GuardError("Test wait bounds must not be negative.")
        return timeout, poll
    return READY_TIMEOUT_S, READY_POLL_S


def _parse_time(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _leaf_name(value: str) -> str:
    return value.rstrip("/").split("/")[-1]


def latest_created_name(payload: dict[str, Any]) -> str | None:
    status = payload.get("status") if isinstance(payload.get("status"), dict) else {}
    for source in (status, payload):
        for key in ("latestCreatedRevisionName", "latestCreatedRevision"):
            raw = source.get(key)
            if isinstance(raw, str) and raw.strip():
                return _leaf_name(raw.strip())
    return None


def revision_image(payload: dict[str, Any]) -> str | None:
    candidates: list[Any] = []
    spec = payload.get("spec")
    if isinstance(spec, dict):
        candidates.append(spec.get("containers"))
    candidates.append(payload.get("containers"))
    template = payload.get("template")
    if isinstance(template, dict):
        candidates.append(template.get("containers"))
    elif isinstance(template, list) and template and isinstance(template[0], dict):
        candidates.append(template[0].get("containers"))
    for containers in candidates:
        if isinstance(containers, list) and containers and isinstance(containers[0], dict):
            image = containers[0].get("image")
            if isinstance(image, str) and image:
                return image
    return None


def revision_created(payload: dict[str, Any]) -> datetime | None:
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    for source in (metadata, payload):
        for key in ("creationTimestamp", "createTime"):
            raw = source.get(key)
            if isinstance(raw, str) and raw.strip():
                try:
                    return _parse_time(raw)
                except ValueError:
                    return None
    return None


Runner = Callable[[list[str]], tuple[int, str, str]]


def _gcloud_args(kind: str, name: str, region: str, project: str) -> list[str]:
    noun = "services" if kind == "service" else "revisions"
    return [
        "run",
        noun,
        "describe",
        name,
        f"--region={region}",
        f"--project={project}",
        "--platform=managed",
        "--format=json",
        "--quiet",
    ]


def _run_gcloud(args: list[str]) -> tuple[int, str, str]:
    env = os.environ.copy()
    env["CLOUDSDK_CORE_DISABLE_PROMPTS"] = "1"
    try:
        result = subprocess.run(
            ["gcloud", *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", f"gcloud failed to run ({exc})"
    return result.returncode, result.stdout, result.stderr


def _json_payload(stdout: str) -> dict[str, Any] | None:
    try:
        payload = json.loads(stdout or "")
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def discover_ready_revision(
    *,
    service: str,
    region: str,
    project: str,
    image: str,
    previous_revision: str,
    started_at: str,
    runner: Runner | None = None,
    sleep: Callable[[float], None] | None = None,
    now: Callable[[], float] | None = None,
    timeout_s: int | None = None,
    poll_s: int | None = None,
) -> str:
    """Return the new Ready revision, or raise GuardError without cutting traffic."""
    if _IMAGE.fullmatch(image) is None:
        raise GuardError(f"Pinned image {image!r} is not a hkparking/server digest. Failing closed.")
    if _REVISION.fullmatch(previous_revision) is None:
        raise GuardError(f"Previous revision {previous_revision!r} is not a revision name.")
    if _REVISION.fullmatch(service) is None or _REGION.fullmatch(region) is None:
        raise GuardError("Service or region is invalid. Failing closed.")
    if _PROJECT.fullmatch(project) is None:
        raise GuardError("Project is invalid. Failing closed.")
    try:
        started = _parse_time(started_at)
    except ValueError as exc:
        raise GuardError(f"PIN_APPLY_STARTED_AT {started_at!r} is not a timestamp.") from exc

    call = runner or _run_gcloud
    pause = sleep or time.sleep
    clock = now or time.monotonic
    plan_check = _load_plan_check()
    default_timeout, default_poll = _wait_bounds()
    if timeout_s is None:
        timeout_s = default_timeout
    if poll_s is None:
        poll_s = default_poll
    if timeout_s < 0 or poll_s < 0:
        raise GuardError("Ready wait bounds must not be negative.")

    code, stdout, stderr = call(_gcloud_args("service", service, region, project))
    if code != 0:
        raise GuardError(
            "Could not describe the Cloud Run service after the pin apply. "
            f"Traffic stays on {previous_revision}. No recording pull request. {stderr.strip()}"
        )
    service_payload = _json_payload(stdout)
    if service_payload is None:
        raise GuardError("Cloud Run service describe did not return JSON. Failing closed.")
    created = latest_created_name(service_payload)
    if created is None or _REVISION.fullmatch(created) is None:
        raise GuardError(
            "Cloud Run did not report a new revision name. "
            f"Traffic stays on {previous_revision}. No recording pull request."
        )
    if created == previous_revision:
        raise GuardError(
            "Pin apply did not create a new Cloud Run revision "
            f"(latest created is still {previous_revision}). "
            "Traffic stays there. No recording pull request."
        )

    deadline = clock() + timeout_s
    last_error = "revision was not described"
    while True:
        code, stdout, stderr = call(_gcloud_args("revision", created, region, project))
        if code != 0 and re.search(r"PERMISSION_DENIED|permission denied", stderr, re.IGNORECASE):
            raise GuardError(
                f"Cloud Run denied describe of {created}. "
                f"Traffic stays on {previous_revision}. No recording pull request."
            )
        payload = _json_payload(stdout) if code == 0 else None
        if payload is None:
            last_error = stderr.strip() or f"gcloud exit {code}"
        else:
            image_now = revision_image(payload)
            if image_now != image:
                raise GuardError(
                    f"Revision {created} image {image_now!r} does not match the pinned image. "
                    f"Traffic stays on {previous_revision}. No recording pull request."
                )
            created_at = revision_created(payload)
            if created_at is None:
                raise GuardError(
                    f"Revision {created} has no create time. "
                    f"Traffic stays on {previous_revision}. No recording pull request."
                )
            if created_at < started - timedelta(seconds=CLOCK_SKEW_S):
                raise GuardError(
                    f"Revision {created} was created before this pin apply. "
                    f"Traffic stays on {previous_revision}. No recording pull request."
                )
            ready_failure = plan_check._revision_ready_failure_from_gcloud(created, code, stdout, stderr)
            if ready_failure is None:
                return created
            last_error = ready_failure
        if clock() >= deadline:
            raise GuardError(
                f"Revision {created} did not become Ready ({last_error}). "
                f"Traffic stays on {previous_revision}. No recording pull request."
            )
        pause(poll_s)


def _traffic_blocks(payload: dict[str, Any]) -> list[dict[str, Any]] | None:
    status = payload.get("status") if isinstance(payload.get("status"), dict) else {}
    raw = status.get("traffic")
    if not isinstance(raw, list):
        raw = payload.get("traffic")
    if not isinstance(raw, list) or not raw:
        return None
    blocks: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        blocks.append(item)
    return blocks


def _block_revision(block: dict[str, Any]) -> str | None:
    for key in ("revision", "revisionName"):
        raw = block.get(key)
        if isinstance(raw, str) and raw.strip():
            return _leaf_name(raw.strip())
    return None


def _block_percent(block: dict[str, Any]) -> int | None:
    raw = block.get("percent")
    if isinstance(raw, bool) or not isinstance(raw, int):
        return None
    return raw


def _block_tag(block: dict[str, Any]) -> str:
    raw = block.get("tag")
    return raw if isinstance(raw, str) else ""


def _block_type(block: dict[str, Any]) -> str | None:
    raw = block.get("type")
    if raw is None:
        return None
    if not isinstance(raw, str):
        return ""
    return raw


def live_traffic_failure(payload: dict[str, Any], revision: str) -> str | None:
    """None when 100% and the cand tag both name this revision, still not LATEST."""
    if _REVISION.fullmatch(revision) is None:
        return f"{revision!r} is not a revision name."
    blocks = _traffic_blocks(payload)
    if blocks is None:
        return "Cloud Run service did not return traffic blocks."
    hundred: list[dict[str, Any]] = []
    cand: list[dict[str, Any]] = []
    for block in blocks:
        percent = _block_percent(block)
        tag = _block_tag(block)
        allocation = _block_type(block)
        if allocation is not None and allocation not in {
            "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION",
            "REVISION",
        }:
            return f"Traffic allocation {allocation} is not a named revision."
        if percent == 100 and tag in {"", None}:
            hundred.append(block)
        elif percent == 0 and tag == CAND_TAG:
            cand.append(block)
        elif percent not in (0, 100) or (percent == 100 and tag not in {"", CAND_TAG}):
            return f"Unexpected traffic block percent={percent} tag={tag!r}."
        elif percent == 0 and tag != CAND_TAG:
            return f"Unexpected 0% tag {tag!r}."
        elif percent == 100 and tag == CAND_TAG:
            return "The cand tag must stay on the 0% block."
    if len(hundred) != 1 or len(cand) != 1:
        return f"Expected one 100% block and one 0% cand block, found {len(blocks)} blocks."
    if _block_revision(hundred[0]) != revision or _block_revision(cand[0]) != revision:
        return (
            "Live traffic is not on "
            f"{revision} (100%={_block_revision(hundred[0])}, cand={_block_revision(cand[0])})."
        )
    return None


def verify_live_traffic(
    *,
    service: str,
    region: str,
    project: str,
    revision: str,
    runner: Runner | None = None,
) -> None:
    call = runner or _run_gcloud
    code, stdout, stderr = call(_gcloud_args("service", service, region, project))
    if code != 0:
        raise GuardError(
            f"Could not verify live traffic on {revision}. No recording pull request. {stderr.strip()}"
        )
    payload = _json_payload(stdout)
    if payload is None:
        raise GuardError("Live traffic describe did not return JSON. No recording pull request.")
    failure = live_traffic_failure(payload, revision)
    if failure:
        raise GuardError(f"{failure} No recording pull request.")


def _self_test() -> int:
    failed = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failed
        if ok:
            print(f"SELF-TEST OK: {name}")
            return
        failed += 1
        print(f"SELF-TEST FAIL: {name} {detail}", file=sys.stderr)

    sha = "a" * 40
    other = "b" * 40
    check("matching tip", tip_failure(sha, sha, sha) is None)
    moved = tip_failure(sha, other, sha)
    check("moved main is refused", moved is not None and "origin/main" in (moved or ""))
    swapped = tip_failure(other, other, sha)
    check("different checkout is refused", swapped is not None and "approved" in (swapped or "").lower())
    check("short sha is refused", tip_failure("abc", "abc", "abc") is not None)

    old = "asia-east2-docker.pkg.dev/total-velocity-507606-q2/hkparking/server@sha256:" + ("a" * 64)
    new = "asia-east2-docker.pkg.dev/total-velocity-507606-q2/hkparking/server@sha256:" + ("b" * 64)
    pin = "backend-ai-service-00009-tfb"
    created = "backend-ai-service-00010-abc"

    def resource(image: str, revision: str) -> dict[str, Any]:
        return {
            "name": "backend-ai-service",
            "location": "asia-east2",
            "project": "total-velocity-507606-q2",
            "template": [{"containers": [{"image": image}]}],
            "traffic": [
                {
                    "percent": 100,
                    "revision": revision,
                    "tag": "",
                    "type": "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION",
                },
                {
                    "percent": 0,
                    "revision": revision,
                    "tag": "cand",
                    "type": "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION",
                },
            ],
        }

    plan = {
        "resource_changes": [
            {
                "address": "google_cloud_run_v2_service.backend",
                "change": {"actions": ["update"], "before": resource(old, pin), "after": resource(new, pin)},
            }
        ]
    }
    try:
        check("pinned image", pinned_image(plan) == new)
        check("service location", service_location(plan) == ("backend-ai-service", "asia-east2", "total-velocity-507606-q2"))
    except GuardError as exc:
        check("plan fields", False, str(exc))

    started = "2026-12-01T00:00:00Z"
    service_json = json.dumps({"status": {"latestCreatedRevisionName": created}})
    ready_revision = {
        "metadata": {"name": created, "creationTimestamp": "2026-12-01T00:00:05Z"},
        "spec": {"containers": [{"image": new}]},
        "status": {"conditions": [{"type": "Ready", "status": "True"}]},
    }
    not_ready = {
        "metadata": {"name": created, "creationTimestamp": "2026-12-01T00:00:05Z"},
        "spec": {"containers": [{"image": new}]},
        "status": {"conditions": [{"type": "Ready", "status": "False"}]},
    }

    def scripted(responses: list[tuple[int, str, str]]) -> Runner:
        queue = list(responses)

        def run(_args: list[str]) -> tuple[int, str, str]:
            if not queue:
                return 1, "", "no more scripted responses"
            return queue.pop(0)

        return run

    os.environ["READY_WAIT_TEST"] = "1"
    os.environ["READY_TIMEOUT_S"] = "30"
    os.environ["READY_POLL_S"] = "0"
    ticks = {"n": 0.0}

    def advancing_clock() -> float:
        ticks["n"] += 1.0
        return ticks["n"]

    try:
        got = discover_ready_revision(
            service="backend-ai-service",
            region="asia-east2",
            project="total-velocity-507606-q2",
            image=new,
            previous_revision=pin,
            started_at=started,
            runner=scripted(
                [
                    (0, service_json, ""),
                    (0, json.dumps(not_ready), ""),
                    (0, json.dumps(ready_revision), ""),
                ]
            ),
            sleep=lambda _seconds: None,
            now=advancing_clock,
            timeout_s=30,
            poll_s=0,
        )
        # clock stuck at 0 never reaches the deadline after the first not-ready
        # if timeout is 30 and now stays 0. The second call sees ready. Good.
        check("becomes ready on the next poll", got == created)
    except GuardError as exc:
        check("becomes ready on the next poll", False, str(exc))

    os.environ["READY_TIMEOUT_S"] = "0"
    try:
        discover_ready_revision(
            service="backend-ai-service",
            region="asia-east2",
            project="total-velocity-507606-q2",
            image=new,
            previous_revision=pin,
            started_at=started,
            runner=scripted([(0, service_json, ""), (0, json.dumps(not_ready), "")]),
            sleep=lambda _seconds: None,
            now=lambda: 0.0,
            timeout_s=0,
            poll_s=0,
        )
        check("not ready fails closed", False, "did not raise")
    except GuardError as exc:
        text = str(exc)
        check(
            "not ready fails closed",
            created in text and pin in text and "No recording pull request" in text,
            text,
        )

    try:
        discover_ready_revision(
            service="backend-ai-service",
            region="asia-east2",
            project="total-velocity-507606-q2",
            image=new,
            previous_revision=pin,
            started_at=started,
            runner=scripted([(0, json.dumps({"status": {"latestCreatedRevisionName": pin}}), "")]),
            sleep=lambda _seconds: None,
            now=lambda: 0.0,
            timeout_s=0,
            poll_s=0,
        )
        check("no new revision fails closed", False, "did not raise")
    except GuardError as exc:
        check("no new revision fails closed", "did not create" in str(exc), str(exc))

    old_revision = dict(ready_revision)
    old_revision["metadata"] = {"name": created, "creationTimestamp": "2026-11-01T00:00:00Z"}
    try:
        discover_ready_revision(
            service="backend-ai-service",
            region="asia-east2",
            project="total-velocity-507606-q2",
            image=new,
            previous_revision=pin,
            started_at=started,
            runner=scripted([(0, service_json, ""), (0, json.dumps(old_revision), "")]),
            sleep=lambda _seconds: None,
            now=lambda: 0.0,
            timeout_s=0,
            poll_s=0,
        )
        check("older revision is refused", False, "did not raise")
    except GuardError as exc:
        check("older revision is refused", "before this pin apply" in str(exc), str(exc))

    wrong_image = dict(ready_revision)
    wrong_image["spec"] = {"containers": [{"image": old}]}
    try:
        discover_ready_revision(
            service="backend-ai-service",
            region="asia-east2",
            project="total-velocity-507606-q2",
            image=new,
            previous_revision=pin,
            started_at=started,
            runner=scripted([(0, service_json, ""), (0, json.dumps(wrong_image), "")]),
            sleep=lambda _seconds: None,
            now=lambda: 0.0,
            timeout_s=0,
            poll_s=0,
        )
        check("image mismatch is refused", False, "did not raise")
    except GuardError as exc:
        check("image mismatch is refused", "does not match" in str(exc), str(exc))

    live = {
        "status": {
            "traffic": [
                {"percent": 100, "revisionName": created, "tag": ""},
                {"percent": 0, "revisionName": created, "tag": "cand"},
            ]
        }
    }
    check("live traffic matches", live_traffic_failure(live, created) is None)
    rolled = {
        "traffic": [
            {
                "percent": 100,
                "revision": pin,
                "tag": "",
                "type": "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION",
            },
            {
                "percent": 0,
                "revision": pin,
                "tag": "cand",
                "type": "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION",
            },
        ]
    }
    check("live traffic on the old pin is refused", live_traffic_failure(rolled, created) is not None)
    latest = {
        "traffic": [
            {"percent": 100, "revision": created, "type": "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"},
            {"percent": 0, "revision": created, "tag": "cand", "type": "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION"},
        ]
    }
    check("LATEST allocation is refused", live_traffic_failure(latest, created) is not None)
    wrong_tag = {
        "traffic": [
            {"percent": 100, "revision": created, "tag": ""},
            {"percent": 0, "revision": created, "tag": "next"},
        ]
    }
    check("other tag is refused", live_traffic_failure(wrong_tag, created) is not None)

    os.environ.pop("READY_WAIT_TEST", None)
    return 1 if failed else 0


def _print_error(exc: GuardError) -> int:
    print(f"::error::{exc}", file=sys.stderr)
    return 1


def main(argv: list[str]) -> int:
    if argv[1:] == ["--self-test"]:
        return _self_test()
    if argv[1:2] == ["require-tip"] and len(argv) == 8:
        values = {}
        args = argv[2:]
        index = 0
        while index < len(args):
            flag = args[index]
            if flag not in {"--head", "--origin", "--approved"} or index + 1 >= len(args):
                print("usage: official_apply_guard.py require-tip --head SHA --origin SHA --approved SHA", file=sys.stderr)
                return 2
            values[flag] = args[index + 1]
            index += 2
        failure = tip_failure(values.get("--head", ""), values.get("--origin", ""), values.get("--approved", ""))
        if failure:
            print(f"::error::{failure}", file=sys.stderr)
            return 1
        print("Checkout is still the approved origin/main tip.")
        return 0
    if len(argv) == 3 and argv[1] == "pinned-image":
        try:
            plan = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
            print(pinned_image(plan))
        except (OSError, json.JSONDecodeError, GuardError) as exc:
            return _print_error(GuardError(str(exc)))
        return 0
    if len(argv) == 3 and argv[1] == "service-location":
        try:
            plan = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
            service, region, project = service_location(plan)
        except (OSError, json.JSONDecodeError, GuardError) as exc:
            return _print_error(GuardError(str(exc)))
        print(f"{service} {region} {project}")
        return 0
    if argv[1:2] == ["wait-ready"]:
        values: dict[str, str] = {}
        args = argv[2:]
        index = 0
        flags = {
            "--service",
            "--region",
            "--project",
            "--image",
            "--previous",
            "--started-at",
        }
        while index < len(args):
            flag = args[index]
            if flag not in flags or index + 1 >= len(args):
                print("usage: official_apply_guard.py wait-ready --service --region --project --image --previous --started-at", file=sys.stderr)
                return 2
            values[flag] = args[index + 1]
            index += 2
        if set(values) != flags:
            print("wait-ready is missing a required flag.", file=sys.stderr)
            return 2
        try:
            revision = discover_ready_revision(
                service=values["--service"],
                region=values["--region"],
                project=values["--project"],
                image=values["--image"],
                previous_revision=values["--previous"],
                started_at=values["--started-at"],
            )
        except GuardError as exc:
            return _print_error(exc)
        print(revision)
        return 0
    if argv[1:2] == ["verify-traffic"]:
        values = {}
        args = argv[2:]
        index = 0
        flags = {"--service", "--region", "--project", "--revision"}
        while index < len(args):
            flag = args[index]
            if flag not in flags or index + 1 >= len(args):
                print("usage: official_apply_guard.py verify-traffic --service --region --project --revision", file=sys.stderr)
                return 2
            values[flag] = args[index + 1]
            index += 2
        if set(values) != flags:
            print("verify-traffic is missing a required flag.", file=sys.stderr)
            return 2
        try:
            verify_live_traffic(
                service=values["--service"],
                region=values["--region"],
                project=values["--project"],
                revision=values["--revision"],
            )
        except GuardError as exc:
            return _print_error(exc)
        print(f"Live traffic is on {values['--revision']}.")
        return 0
    print(
        "usage: official_apply_guard.py --self-test | require-tip | pinned-image | service-location | wait-ready | verify-traffic",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
