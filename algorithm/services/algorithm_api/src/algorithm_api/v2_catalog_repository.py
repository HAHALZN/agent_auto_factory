from __future__ import annotations

import re
from collections.abc import Iterable
from uuid import UUID

from agent_contracts import (
    CapabilityPackageSpec,
    CapabilitySpec,
    SkillSpec,
    WorkflowTemplateSpec,
    canonical_json,
)
from algorithm_core.v2_catalog import EmbeddingProvider
from sqlalchemy import delete, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from algorithm_api.database import AlgorithmDatabase
from algorithm_api.models import CapabilityProjectionRecord
from algorithm_api.v2_feedback_repository import PlanningFeedbackRepository


class CapabilityProjectionRepository:
    def __init__(
        self,
        session: AsyncSession,
        *,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self.session = session
        self.embedding_provider = embedding_provider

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
            await self._store_embedding(
                scope_key=scope_key,
                artifact_kind="capability",
                capability_id=spec.id,
                version=spec.version,
                document=_search_document(spec),
            )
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
                await self._store_embedding(
                    scope_key=workspace_id,
                    artifact_kind=artifact_kind,
                    capability_id=artifact.id,
                    version=artifact.version,
                    document=_artifact_search_document(artifact),
                )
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
        base_statement = select(CapabilityProjectionRecord).where(
            CapabilityProjectionRecord.scope_key.in_({"global", workspace_id}),
            CapabilityProjectionRecord.artifact_kind == artifact_kind,
            CapabilityProjectionRecord.status.in_({"verified", "stable"}),
        )
        normalized = query.strip()
        if normalized:
            terms = _query_terms(normalized)
            lexical_statement = base_statement.where(
                or_(
                    text("search_vector @@ websearch_to_tsquery('simple', :catalog_query)"),
                    CapabilityProjectionRecord.search_document.ilike(f"%{normalized}%"),
                    *(
                        CapabilityProjectionRecord.search_document.ilike(f"%{term}%")
                        for term in terms
                    ),
                )
            )
            lexical_order = [
                text(
                    "ts_rank(search_vector, "
                    "websearch_to_tsquery('simple', :catalog_query)) DESC"
                )
            ]
        else:
            lexical_statement = base_statement
            lexical_order = []
        lexical_query = lexical_statement.order_by(
            *lexical_order,
            CapabilityProjectionRecord.capability_id,
            CapabilityProjectionRecord.version,
        ).limit(max(limit * 3, 100))
        if normalized:
            # Apply parameters after every clause has been attached. The rank
            # expression also references catalog_query and would otherwise add
            # an unbound parameter after an earlier Statement.params() call.
            lexical_query = lexical_query.params(catalog_query=normalized)
        lexical_records = list(
            await self.session.scalars(lexical_query)
        )
        broad_records = list(
            await self.session.scalars(
                base_statement.order_by(
                    CapabilityProjectionRecord.capability_id,
                    CapabilityProjectionRecord.version,
                ).limit(max(limit * 5, 200))
            )
        )
        vector_records = await self._vector_search(
            workspace_id=workspace_id,
            query=normalized,
            artifact_kind=artifact_kind,
            limit=max(limit * 3, 100),
        )
        record_by_id = {
            str(record.id): record
            for record in [*lexical_records, *vector_records, *broad_records]
        }
        contract_records = sorted(
            (
                record
                for record in broad_records
                if _contract_score(normalized, record.search_document) > 0
            ),
            key=lambda record: (
                -_contract_score(normalized, record.search_document),
                record.capability_id,
                record.version,
            ),
        )
        ordered_ids = reciprocal_rank_fusion(
            [
                [str(record.id) for record in lexical_records],
                [str(record.id) for record in vector_records],
                [str(record.id) for record in contract_records],
            ]
        )
        return [record_by_id[record_id] for record_id in ordered_ids[:limit]]

    async def _store_embedding(
        self,
        *,
        scope_key: str,
        artifact_kind: str,
        capability_id: str,
        version: str,
        document: str,
    ) -> None:
        if self.embedding_provider is None:
            return
        embeddings = await self.embedding_provider.embed([document])
        if not embeddings:
            return
        await self.session.execute(
            text(
                "UPDATE capability_catalog_projection "
                "SET embedding = CAST(:embedding AS vector) "
                "WHERE scope_key = :scope_key AND artifact_kind = :artifact_kind "
                "AND capability_id = :capability_id AND version = :version"
            ),
            {
                "embedding": _vector_literal(embeddings[0]),
                "scope_key": scope_key,
                "artifact_kind": artifact_kind,
                "capability_id": capability_id,
                "version": version,
            },
        )

    async def _vector_search(
        self,
        *,
        workspace_id: str,
        query: str,
        artifact_kind: str,
        limit: int,
    ) -> list[CapabilityProjectionRecord]:
        if self.embedding_provider is None or not query:
            return []
        embeddings = await self.embedding_provider.embed([query])
        if not embeddings:
            return []
        rows = await self.session.execute(
            text(
                "SELECT id FROM capability_catalog_projection "
                "WHERE scope_key IN ('global', :workspace_id) "
                "AND artifact_kind = :artifact_kind "
                "AND status IN ('verified', 'stable') AND embedding IS NOT NULL "
                "ORDER BY embedding <=> CAST(:embedding AS vector) LIMIT :limit"
            ),
            {
                "workspace_id": workspace_id,
                "artifact_kind": artifact_kind,
                "embedding": _vector_literal(embeddings[0]),
                "limit": limit,
            },
        )
        ids = [UUID(str(row[0])) for row in rows]
        if not ids:
            return []
        records = list(
            await self.session.scalars(
                select(CapabilityProjectionRecord).where(
                    CapabilityProjectionRecord.id.in_(ids)
                )
            )
        )
        by_id = {record.id: record for record in records}
        return [by_id[item] for item in ids if item in by_id]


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
    def __init__(
        self,
        database: AlgorithmDatabase,
        *,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self.database = database
        self.embedding_provider = embedding_provider

    async def search(
        self,
        *,
        workspace_id: str,
        query: str,
        limit: int = 100,
    ) -> list[CapabilitySpec]:
        async with self.database.session() as session:
            return await CapabilityProjectionRepository(
                session, embedding_provider=self.embedding_provider
            ).search(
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
            return await CapabilityProjectionRepository(
                session, embedding_provider=self.embedding_provider
            ).search_skills(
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
            return await CapabilityProjectionRepository(
                session, embedding_provider=self.embedding_provider
            ).search_templates(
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


def reciprocal_rank_fusion(
    rankings: list[list[str]],
    *,
    rank_constant: int = 60,
) -> list[str]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, subject_id in enumerate(ranking, start=1):
            scores[subject_id] = scores.get(subject_id, 0.0) + 1 / (
                rank_constant + rank
            )
    return sorted(scores, key=lambda subject_id: (-scores[subject_id], subject_id))


def _vector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{value:.10g}" for value in values) + "]"


def _contract_score(query: str, document: str) -> float:
    query_terms = set(_query_terms(query))
    if not query_terms:
        return 0.0
    document_terms = set(_query_terms(document))
    return len(query_terms.intersection(document_terms)) / len(query_terms)
