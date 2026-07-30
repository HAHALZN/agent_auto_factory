from __future__ import annotations

import re
from collections.abc import Iterable

from agent_contracts import (
    CapabilityPackageSpec,
    CapabilitySpec,
    SkillSpec,
    WorkflowTemplateSpec,
    canonical_json,
)
from sqlalchemy import delete, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from algorithm_api.database import AlgorithmDatabase
from algorithm_api.models import CapabilityProjectionRecord
from algorithm_api.v2_feedback_repository import PlanningFeedbackRepository


class CapabilityProjectionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def replace_scope(
        self,
        *,
        workspace_id: str,
        packages: Iterable[CapabilityPackageSpec] = (),
    ) -> int:
        package_list = list(packages)
        spec_entries = [
            *(
                (item, workspace_id)
                for package in package_list
                for item in package.capabilities
            ),
        ]
        skills = [item for package in package_list for item in package.skills]
        templates = [
            item for package in package_list for item in package.workflow_templates
        ]
        await self.session.execute(
            delete(CapabilityProjectionRecord).where(
                CapabilityProjectionRecord.scope_key == workspace_id
            )
        )
        for spec, scope_key in spec_entries:
            if scope_key not in {"global", workspace_id}:
                continue
            statement = insert(CapabilityProjectionRecord).values(
                scope_key=scope_key,
                capability_id=spec.id,
                version=spec.version,
                artifact_kind="capability",
                status=spec.status,
                spec=spec.model_dump(mode="json"),
                search_document=_search_document(spec),
            )
            statement = statement.on_conflict_do_update(
                index_elements=["scope_key", "artifact_kind", "capability_id", "version"],
                set_={
                    "artifact_kind": "capability",
                    "status": spec.status,
                    "spec": spec.model_dump(mode="json"),
                    "search_document": _search_document(spec),
                },
            )
            await self.session.execute(statement)
        for artifact_kind, artifacts in (("skill", skills), ("template", templates)):
            for artifact in artifacts:
                statement = insert(CapabilityProjectionRecord).values(
                    scope_key=workspace_id,
                    capability_id=artifact.id,
                    version=artifact.version,
                    artifact_kind=artifact_kind,
                    status=artifact.status,
                    spec=artifact.model_dump(mode="json"),
                    search_document=_artifact_search_document(artifact),
                )
                statement = statement.on_conflict_do_update(
                    index_elements=[
                        "scope_key",
                        "artifact_kind",
                        "capability_id",
                        "version",
                    ],
                    set_={
                        "artifact_kind": artifact_kind,
                        "status": artifact.status,
                        "spec": artifact.model_dump(mode="json"),
                        "search_document": _artifact_search_document(artifact),
                    },
                )
                await self.session.execute(statement)
        return len(spec_entries) + len(skills) + len(templates)

    async def search(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[CapabilitySpec]:
        records = await self._search_records(
            workspace_id=workspace_id,
            query=query,
            artifact_kind="capability",
            limit=limit,
        )
        return [CapabilitySpec.model_validate(item.spec) for item in records]

    async def search_skills(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[SkillSpec]:
        records = await self._search_records(
            workspace_id=workspace_id,
            query=query,
            artifact_kind="skill",
            limit=limit,
        )
        return [SkillSpec.model_validate(item.spec) for item in records]

    async def search_templates(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[WorkflowTemplateSpec]:
        records = await self._search_records(
            workspace_id=workspace_id,
            query=query,
            artifact_kind="template",
            limit=limit,
        )
        return [WorkflowTemplateSpec.model_validate(item.spec) for item in records]

    async def _search_records(
        self,
        *,
        workspace_id: str,
        query: str,
        artifact_kind: str,
        limit: int,
    ) -> list[CapabilityProjectionRecord]:
        statement = select(CapabilityProjectionRecord).where(
            CapabilityProjectionRecord.scope_key.in_({"global", workspace_id}),
            CapabilityProjectionRecord.artifact_kind == artifact_kind,
            CapabilityProjectionRecord.status.in_({"verified", "stable"}),
        )
        normalized = query.strip()
        if normalized:
            terms = _query_terms(normalized)
            statement = statement.where(
                or_(
                    text("search_vector @@ websearch_to_tsquery('simple', :catalog_query)"),
                    CapabilityProjectionRecord.search_document.ilike(f"%{normalized}%"),
                    *(
                        CapabilityProjectionRecord.search_document.ilike(f"%{term}%")
                        for term in terms
                    ),
                )
            ).params(catalog_query=normalized)
        records = await self.session.scalars(
            statement.order_by(
                CapabilityProjectionRecord.capability_id,
                CapabilityProjectionRecord.version,
            ).limit(limit)
        )
        return list(records)


def _search_document(spec: CapabilitySpec) -> str:
    values = [
        spec.id,
        *spec.planning.domains,
        *spec.planning.intents,
        *spec.planning.business_roles,
        *spec.requires,
        *spec.provides,
        canonical_json(spec.input_schema),
        canonical_json(spec.output_schema),
        *(
            str(value)
            for localized in spec.display.values()
            for value in localized.values()
        ),
    ]
    return " ".join(item for item in values if item)


def _artifact_search_document(spec: SkillSpec | WorkflowTemplateSpec) -> str:
    if isinstance(spec, SkillSpec):
        values = [
            spec.id,
            *spec.planning.domains,
            *spec.planning.intents,
            *spec.planning.business_roles,
            canonical_json(spec.input_schema),
            canonical_json(spec.output_schema),
        ]
    else:
        values = [spec.id, *spec.goal_patterns, *spec.recommended_skills, spec.graph.name]
    return " ".join(item for item in values if item)


def _query_terms(query: str) -> list[str]:
    lowered = query.lower()
    latin = re.findall(r"[a-z0-9_.-]{2,}", lowered)
    chinese = [
        run[index : index + 2]
        for run in re.findall(r"[\u4e00-\u9fff]+", lowered)
        for index in range(max(len(run) - 1, 1))
    ]
    return sorted(set([*latin, *chinese]))[:30]


class PostgresCapabilityCatalogProjection:
    def __init__(self, database: AlgorithmDatabase) -> None:
        self.database = database

    async def search(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[CapabilitySpec]:
        async with self.database.session() as session:
            return await CapabilityProjectionRepository(session).search(
                workspace_id=workspace_id,
                query=query,
                limit=limit,
            )

    async def search_skills(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[SkillSpec]:
        async with self.database.session() as session:
            return await CapabilityProjectionRepository(session).search_skills(
                workspace_id=workspace_id,
                query=query,
                limit=limit,
            )

    async def search_templates(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[WorkflowTemplateSpec]:
        async with self.database.session() as session:
            return await CapabilityProjectionRepository(session).search_templates(
                workspace_id=workspace_id,
                query=query,
                limit=limit,
            )

    async def quality_scores(
        self,
        *,
        workspace_id: str,
        subject_ids: list[str],
        scenario_id: str = "global",
    ) -> dict[str, float]:
        async with self.database.session() as session:
            return await PlanningFeedbackRepository(session).scores(
                workspace_id=workspace_id,
                subject_ids=subject_ids,
                scenario_id=scenario_id,
            )
