"""LLM adapter. Default is a local stub so tests need no cloud keys.

Vertex calls are allowed only against Project B. This module never
reads or writes the product cloud project.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

from parking_review.config import PRODUCT_CLOUD_PROJECT, parse_vertex_failover_projects

log = logging.getLogger(__name__)

# Official Gemini 4 thinking levels. MINIMAL and thinking_budget are invalid.
_ALLOWED_THINKING = {"low", "medium", "high", "xhigh"}


def _normalize_thinking(level: str | None, default: str = "high") -> str:
    value = (level or default or "high").strip().lower()
    if value not in _ALLOWED_THINKING:
        raise RuntimeError(f"unsupported thinking level: {level}")
    return value


def is_resource_exhausted(exc: BaseException) -> bool:
    """True for Vertex 429 / RESOURCE_EXHAUSTED. Used to decide project failover."""
    for attr in ("status_code", "status", "code"):
        val = getattr(exc, attr, None)
        if val is not None and str(val) == "429":
            return True
    blob = f"{type(exc).__name__}: {exc}"
    lowered = blob.lower()
    return "429" in blob or "resource_exhausted" in lowered or "resource exhausted" in lowered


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
    """Gemini on Vertex AI, Project B only, global endpoint by default.

    After a 429, the same model and thinking level are tried on the next
    Vertex project still at VERTEX_LOCATION (live home is global). Standbys
    are not pinned to eu/us as their home. eu/us rungs are not taken here.
    Everyday requests are not load-balanced; failover is 429-only.
    Each project is tried at most once per generate() call (no tight loop).
    """

    def __init__(
        self,
        project: str,
        location: str,
        model_fast: str,
        model_deep: str,
        thinking_level: str = "high",
        failover_projects: tuple[str, ...] = (),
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

    def _projects(self) -> tuple[str, ...]:
        # Primary first. Failover only after 429; never the product cloud.
        names = [self.project]
        for name in self.failover_projects:
            if name and name not in names and name != PRODUCT_CLOUD_PROJECT:
                names.append(name)
        return tuple(names)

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
        projects = self._projects()
        last_exc: BaseException | None = None
        for index, project in enumerate(projects):
            try:
                return self._invoke(primary, system, user, level, project)
            except Exception as exc:
                last_exc = exc
                if deep and self.model_deep != self.model_fast:
                    log.warning(
                        "deep model failed (%s); falling back to everyday model",
                        type(exc).__name__,
                    )
                    try:
                        return self._invoke(
                            self.model_fast, system, user, level, project
                        )
                    except Exception as fallback_exc:
                        last_exc = fallback_exc
                        if is_resource_exhausted(exc) or is_resource_exhausted(fallback_exc):
                            if index < len(projects) - 1:
                                log.warning(
                                    "vertex 429 on project %s; trying next Vertex project",
                                    project,
                                )
                                continue
                        raise
                if is_resource_exhausted(exc) and index < len(projects) - 1:
                    log.warning(
                        "vertex 429 on project %s; trying next Vertex project",
                        project,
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
    ) -> str:
        """Select the Vertex project, then call _call with the historical 4-arg seam.

        Tests (and older patches) may replace _call(model, system, user, thinking_level)
        without a project keyword. The active project is stored on the instance
        for the duration of the call.
        """
        self._active_project = project
        try:
            return self._call(model, system, user, thinking_level)
        finally:
            self._active_project = None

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
        # Home location stays VERTEX_LOCATION (live: global). Do not pin standbys to eu/us.
        loc = (location or self.location or "global").strip() or "global"
        from google import genai
        from google.genai import types

        client = genai.Client(vertexai=True, project=target, location=loc)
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
