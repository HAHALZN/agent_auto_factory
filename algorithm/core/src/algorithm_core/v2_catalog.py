from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Protocol

from agent_contracts import (
    CapabilitySpec,
    SkillSpec,
    WorkflowTemplateSpec,
)


class CapabilityCatalogProjection:
    def __init__(
        self,
        capabilities: Iterable[CapabilitySpec],
        *,
        skills: Iterable[SkillSpec] = (),
        templates: Iterable[WorkflowTemplateSpec] = (),
        quality: Mapping[str, float] | None = None,
    ) -> None:
        self._items = {(item.id, item.version): item for item in capabilities}
        self._skills = {(item.id, item.version): item for item in skills}
        self._templates = {(item.id, item.version): item for item in templates}
        self._quality = dict(quality or {})

    def all(self) -> list[CapabilitySpec]:
        return sorted(self._items.values(), key=lambda item: (item.id, item.version))

    async def search(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[CapabilitySpec]:
        del workspace_id, query
        return self.all()[:limit]

    async def search_skills(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[SkillSpec]:
        del workspace_id, query
        return sorted(self._skills.values(), key=lambda item: (item.id, item.version))[:limit]

    async def search_templates(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[WorkflowTemplateSpec]:
        del workspace_id, query
        return sorted(self._templates.values(), key=lambda item: (item.id, item.version))[:limit]

    async def quality_scores(
        self,
        *,
        workspace_id: str,
        subject_ids: list[str],
        scenario_id: str = "global",
    ) -> dict[str, float]:
        del workspace_id, scenario_id
        return {item: self._quality[item] for item in subject_ids if item in self._quality}


class CapabilityCatalogSearch(Protocol):
    async def search(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[CapabilitySpec]: ...

    async def search_skills(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[SkillSpec]: ...

    async def search_templates(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[WorkflowTemplateSpec]: ...

    async def quality_scores(
        self,
        *,
        workspace_id: str,
        subject_ids: list[str],
        scenario_id: str = "global",
    ) -> dict[str, float]: ...


class EmbeddingProvider(Protocol):
    """Optional semantic recall channel; V2 does not require an embedding service."""

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class DisabledEmbeddingProvider:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[] for _ in texts]
