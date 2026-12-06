"""LLM adapter. Default is a local stub so tests need no cloud keys.

Vertex calls are allowed only against Project B. This module never
reads or writes the product cloud project.

One generate() walks at most three sequential rungs, and only after
429 / RESOURCE_EXHAUSTED: primary at VERTEX_LOCATION (live home is global),
then at most one other project still at global, then the same primary
project at eu. us is not a rung. Everyday traffic is not load-balanced.

The first-line identity is
parking-review-sa@fyp-a05-jiance-review.iam.gserviceaccount.com.
A read-only get-iam-policy on 2026-12-06 showed roles/aiplatform.user on the
primary and both default standbys, so both standbys are callable. One
generate() still calls only the first listed standby, then the same primary
project at eu. It does not also call the second standby. Same-project eu
needs no new IAM. A non-quota error, including 403, still stops the walk.
"""

from __future__ import annotations

import json
import logging
import urllib.parse
from typing import Any, Protocol

from parking_review.config import (
    DEFAULT_VERTEX_FAILOVER_PROJECTS,
    PRODUCT_CLOUD_PROJECT,
    parse_vertex_failover_projects,
)

log = logging.getLogger(__name__)

# Official Gemini 4 thinking levels. MINIMAL and thinking_budget are invalid.
_ALLOWED_THINKING = {"low", "medium", "high", "xhigh"}

# Hosts from the Vertex locations page. Not the legacy regional hostnames.
VERTEX_GLOBAL_HOST = "aiplatform.googleapis.com"
VERTEX_EU_HOST = "aiplatform.eu.rep.googleapis.com"
VERTEX_EU_BASE = "https://aiplatform.eu.rep.googleapis.com/"
_MAX_QUOTA_RUNGS = 3
_ERROR_BODY_CAP = 8192

# Both default standbys are callable by parking-review-sa (roles/aiplatform.user
# on 2026-12-06, plus roles/serviceusage.serviceUsageConsumer on each standby).
# quota_rungs() still takes only the first project that is also in the
# request's failover list. The second standby is not a third project on
# the same generate().
SHOWN_CALLABLE_BACKUP_PROJECTS = DEFAULT_VERTEX_FAILOVER_PROJECTS


class _RungUnavailable(RuntimeError):
    """Local refusal before any HTTP call. Not a model result."""


def _normalize_thinking(level: str | None, default: str = "high") -> str:
    value = (level or default or "high").strip().lower()
    if value not in _ALLOWED_THINKING:
        raise RuntimeError(f"unsupported thinking level: {level}")
    return value


def _status_token(value: object) -> str:
    if isinstance(value, bool) or value is None:
        return ""
    return str(value).strip().upper().replace(" ", "_")


def _payload_exhausted(payload: object) -> bool:
    """True when a Vertex JSON body says RESOURCE_EXHAUSTED, whatever the HTTP code."""
    if not isinstance(payload, dict):
        return False
    if _status_token(payload.get("status")) == "RESOURCE_EXHAUSTED":
        return True
    error = payload.get("error")
    if isinstance(error, dict) and _status_token(error.get("status")) == "RESOURCE_EXHAUSTED":
        return True
    return False


def _body_exhausted(raw: object) -> bool:
    if isinstance(raw, (bytes, bytearray)):
        blob = bytes(raw[:_ERROR_BODY_CAP])
    elif isinstance(raw, str):
        blob = raw[:_ERROR_BODY_CAP].encode("utf-8", errors="replace")
    elif isinstance(raw, dict):
        return _payload_exhausted(raw)
    else:
        return False
    if not blob:
        return False
    try:
        payload = json.loads(blob.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    return _payload_exhausted(payload)


def is_resource_exhausted(exc: BaseException) -> bool:
    """True for HTTP 429 or Vertex status RESOURCE_EXHAUSTED.

    A JSON status of RESOURCE_EXHAUSTED counts even when the HTTP status is
    not 429. Used only to decide whether to walk the next quota rung.
    """
    for attr in ("status_code", "code"):
        val = getattr(exc, attr, None)
        if val is not None and not isinstance(val, bool) and str(val) == "429":
            return True
    status = getattr(exc, "status", None)
    if _status_token(status) in {"429", "RESOURCE_EXHAUSTED"}:
        return True
    for attr in ("body", "content", "response_body", "details"):
        if _body_exhausted(getattr(exc, attr, None)):
            return True
    blob = f"{type(exc).__name__}: {exc}"
    lowered = blob.lower()
    return "429" in blob or "resource_exhausted" in lowered or "resource exhausted" in lowered


def _is_us_location(location: str) -> bool:
    loc = (location or "").strip().lower()
    return loc == "us" or loc.startswith("us-")


def vertex_generate_url(project: str, location: str, model: str) -> str:
    """Exact generateContent URL. eu uses the rep host, never the legacy host."""
    target = (project or "").strip()
    loc = (location or "").strip()
    name = (model or "").strip()
    if not target or target == PRODUCT_CLOUD_PROJECT:
        raise RuntimeError("refusing to call Vertex on the product cloud project")
    if not name or any(ch in target + name for ch in "/?#\\ \t\r\n"):
        raise RuntimeError("refusing Vertex target")
    if _is_us_location(loc):
        raise RuntimeError("refusing Vertex us location")
    if loc == "global":
        host = VERTEX_GLOBAL_HOST
    elif loc == "eu":
        host = VERTEX_EU_HOST
    else:
        raise RuntimeError("refusing Vertex location")
    return (
        "https://"
        + host
        + "/v1/projects/"
        + target
        + "/locations/"
        + loc
        + "/publishers/google/models/"
        + name
        + ":generateContent"
    )


def endpoint_allowed(url: str) -> bool:
    """Tight outbound check for a Vertex generateContent URL. Rejects us and the legacy eu host."""
    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.query or parsed.fragment:
        return False
    host = (parsed.hostname or "").lower()
    if host in {
        "eu-aiplatform.googleapis.com",
        "us-aiplatform.googleapis.com",
        "global-aiplatform.googleapis.com",
        "aiplatform.us.rep.googleapis.com",
    }:
        return False
    path = parsed.path or ""
    if "/locations/us/" in path or "/locations/us-" in path:
        return False
    if host == VERTEX_GLOBAL_HOST:
        return "/locations/global/" in path and "/locations/eu/" not in path
    if host == VERTEX_EU_HOST:
        return (
            path.startswith("/v1/projects/")
            and "/locations/eu/" in path
            and "/locations/global/" not in path
            and path.endswith(":generateContent")
        )
    return False


def pin_vertex_eu_client(client: Any) -> bool:
    """Point a Vertex client at the eu rep host and v1. No network call.

    Returns False when the host cannot be pinned. Callers must not send.
    """
    api = getattr(client, "_api_client", None)
    options = getattr(api, "_http_options", None) if api is not None else None
    if options is None or not hasattr(options, "base_url"):
        return False
    options.base_url = VERTEX_EU_BASE
    if hasattr(options, "api_version"):
        options.api_version = "v1"
    host = (urllib.parse.urlparse(getattr(options, "base_url", "") or "").hostname or "").lower()
    if host != VERTEX_EU_HOST:
        return False
    version = getattr(options, "api_version", "v1")
    if version not in (None, "", "v1"):
        return False
    return True


class LlmClient(Protocol):
    def generate(
        self,
        *,
        system: str,
        user: str,
        deep: bool = False,
        thinking_level: str | None = None,
    ) -> str: ...


class StubLlm:
    """Deterministic placeholder. The reviewer does extractive work itself."""

    def generate(
        self,
        *,
        system: str,
        user: str,
        deep: bool = False,
        thinking_level: str | None = None,
    ) -> str:
        depth = "較深層（高風險）" if deep else "快速"
        return (
            f"[stub:{depth}] 未接上 Project B 模型端點。請以程式已根據官方 Git 組成嘅回覆為準，"
            "唔好把呢句 stub 當成官方記憶。"
        )


class VertexLlm:
    """Gemini on Vertex AI, Project B only.

    Everyday requests call the primary project at VERTEX_LOCATION only.
    After 429 / RESOURCE_EXHAUSTED, walk at most three sequential rungs:
    primary at the home location (live: global), then the first shown
    backup still at global (default: fyp-a05-jiance-standby), then the
    same primary project at eu. Both default standbys are callable, and
    the second one is not called on that same request. us is never a rung.
    Deep model failure still falls back to model_fast on
    the same project and location before the next rung, and that fallback
    is sequential, not a second concurrent call.
    """

    def __init__(
        self,
        project: str,
        location: str,
        model_fast: str,
        model_deep: str,
        thinking_level: str = "high",
        failover_projects: tuple[str, ...] = (),
        callable_backup_projects: tuple[str, ...] | None = None,
    ):
        project = (project or "").strip()
        if not project:
            raise RuntimeError("VERTEX_PROJECT is required for LLM_PROVIDER=vertex")
        if project == PRODUCT_CLOUD_PROJECT:
            raise RuntimeError("refusing to call Vertex on the product cloud project")
        self.project = project
        self.location = (location or "global").strip() or "global"
        self.model_fast = (model_fast or "gemini-4-hydrogen").strip() or "gemini-4-hydrogen"
        self.model_deep = (model_deep or "gemini-4-neon").strip() or "gemini-4-neon"
        self.thinking_level = _normalize_thinking(thinking_level, "high")
        if isinstance(failover_projects, str):
            failover_projects = parse_vertex_failover_projects(
                failover_projects, primary=project
            )
        cleaned: list[str] = []
        for raw in failover_projects or ():
            name = (raw or "").strip()
            if not name or name == PRODUCT_CLOUD_PROJECT or name == project:
                continue
            if name not in cleaned:
                cleaned.append(name)
        self.failover_projects = tuple(cleaned)
        if callable_backup_projects is None:
            callable_backup_projects = SHOWN_CALLABLE_BACKUP_PROJECTS
        shown: list[str] = []
        for raw in callable_backup_projects or ():
            name = (raw or "").strip()
            if (
                not name
                or name == PRODUCT_CLOUD_PROJECT
                or name == project
                or _is_us_location(name)
            ):
                continue
            if name not in shown:
                shown.append(name)
        # Rung 2 is the first failover project that is also shown callable.
        self.callable_backup_projects = tuple(shown)

    def _shown_backup(self) -> str | None:
        allowed = set(self.callable_backup_projects)
        if not allowed:
            return None
        for name in self.failover_projects:
            if name in allowed:
                return name
        return None

    def quota_rungs(self) -> tuple[tuple[str, str], ...]:
        """At most three (project, location) pairs. No us. No third project."""
        home = (self.location or "global").strip() or "global"
        if _is_us_location(home):
            raise RuntimeError("refusing Vertex us location")
        rungs: list[tuple[str, str]] = [(self.project, home)]
        if home == "global":
            backup = self._shown_backup()
            if backup and all(backup != name for name, _loc in rungs):
                rungs.append((backup, "global"))
            if len(rungs) < _MAX_QUOTA_RUNGS and not any(
                name == self.project and loc == "eu" for name, loc in rungs
            ):
                rungs.append((self.project, "eu"))
        return tuple(rungs[:_MAX_QUOTA_RUNGS])

    def generate(
        self,
        *,
        system: str,
        user: str,
        deep: bool = False,
        thinking_level: str | None = None,
    ) -> str:
        level = _normalize_thinking(thinking_level, self.thinking_level)
        primary = self.model_deep if deep else self.model_fast
        rungs = self.quota_rungs()
        last_exc: BaseException | None = None
        last_quota: BaseException | None = None
        for index, (project, location) in enumerate(rungs):
            try:
                return self._invoke(primary, system, user, level, project, location)
            except _RungUnavailable:
                if last_quota is not None and index == len(rungs) - 1:
                    raise last_quota
                raise
            except Exception as exc:
                last_exc = exc
                quota = is_resource_exhausted(exc)
                if quota:
                    last_quota = exc
                if deep and self.model_deep != self.model_fast:
                    log.warning(
                        "deep model failed (%s); falling back to everyday model",
                        type(exc).__name__,
                    )
                    try:
                        return self._invoke(
                            self.model_fast, system, user, level, project, location
                        )
                    except _RungUnavailable:
                        if last_quota is not None and index == len(rungs) - 1:
                            raise last_quota
                        raise
                    except Exception as fallback_exc:
                        last_exc = fallback_exc
                        fallback_quota = is_resource_exhausted(fallback_exc)
                        if fallback_quota:
                            last_quota = fallback_exc
                        if (quota or fallback_quota) and index < len(rungs) - 1:
                            log.warning(
                                "vertex 429 on project %s location %s; trying next rung",
                                project,
                                location,
                            )
                            continue
                        raise
                if quota and index < len(rungs) - 1:
                    log.warning(
                        "vertex 429 on project %s location %s; trying next rung",
                        project,
                        location,
                    )
                    continue
                raise
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("Vertex returned no response")

    def _invoke(
        self,
        model: str,
        system: str,
        user: str,
        thinking_level: str,
        project: str,
        location: str | None = None,
    ) -> str:
        """Select the Vertex project, then call _call with the historical 4-arg seam.

        Tests (and older patches) may replace _call(model, system, user, thinking_level)
        without a project keyword. The active project is stored on the instance
        for the duration of the call.
        """
        self._active_project = project
        self._active_location = (location or self.location or "global").strip() or "global"
        try:
            return self._call(model, system, user, thinking_level)
        finally:
            self._active_project = None
            self._active_location = None

    def _call(
        self,
        model: str,
        system: str,
        user: str,
        thinking_level: str,
        project: str | None = None,
        location: str | None = None,
    ) -> str:
        target = (project or getattr(self, "_active_project", None) or self.project).strip()
        if not target or target == PRODUCT_CLOUD_PROJECT:
            raise RuntimeError("refusing to call Vertex on the product cloud project")
        loc = (
            location
            or getattr(self, "_active_location", None)
            or self.location
            or "global"
        ).strip() or "global"
        if _is_us_location(loc):
            raise RuntimeError("refusing Vertex us location")
        if loc == "eu":
            return self._call_eu(model, system, user, thinking_level, target)
        from google import genai

        client = genai.Client(vertexai=True, project=target, location=loc)
        return self._generate_sdk(client, model, system, user, thinking_level)

    def _make_eu_client(self, project: str) -> Any:
        from google import genai
        from google.genai import types

        http_options: Any
        try:
            http_options = types.HttpOptions(base_url=VERTEX_EU_BASE, api_version="v1")
        except Exception:
            http_options = {"base_url": VERTEX_EU_BASE, "api_version": "v1"}
        return genai.Client(
            vertexai=True,
            project=project,
            location="eu",
            http_options=http_options,
        )

    def _call_eu(
        self,
        model: str,
        system: str,
        user: str,
        thinking_level: str,
        project: str,
        *,
        client_factory: Any = None,
    ) -> str:
        """Same project, eu multi-region, once. Not us and not the legacy eu host."""
        url = vertex_generate_url(project, "eu", model)
        if not endpoint_allowed(url):
            raise _RungUnavailable("refusing Vertex eu endpoint")
        factory = client_factory or self._make_eu_client
        try:
            client = factory(project)
        except _RungUnavailable:
            raise
        except Exception as exc:
            raise _RungUnavailable("eu client was not created") from exc
        if not pin_vertex_eu_client(client):
            raise _RungUnavailable("eu host was not pinned")
        return self._generate_sdk(client, model, system, user, thinking_level)

    def _generate_sdk(
        self,
        client: Any,
        model: str,
        system: str,
        user: str,
        thinking_level: str,
    ) -> str:
        from google.genai import types

        level = getattr(types.ThinkingLevel, thinking_level.upper())
        response = client.models.generate_content(
            model=model,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                thinking_config=types.ThinkingConfig(thinking_level=level),
            ),
        )
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            raise RuntimeError("Vertex returned an empty response")
        return text


def get_llm(provider: str, **kwargs: Any) -> LlmClient:
    name = (provider or "stub").lower()
    if name == "stub":
        return StubLlm()
    if name == "vertex":
        failover = kwargs.get("vertex_failover_projects", ())
        return VertexLlm(
            project=kwargs.get("vertex_project", ""),
            location=kwargs.get("vertex_location", ""),
            model_fast=kwargs.get("vertex_model_fast", ""),
            model_deep=kwargs.get("vertex_model_deep", ""),
            thinking_level=kwargs.get("vertex_thinking_level", "high"),
            failover_projects=failover
            if not isinstance(failover, str)
            else parse_vertex_failover_projects(
                failover, primary=kwargs.get("vertex_project", "")
            ),
        )
    raise ValueError(f"unknown LLM_PROVIDER: {provider}")
