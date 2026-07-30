from __future__ import annotations

from agent_contracts import (
    AgentAssetIntelligenceReport,
    AnalyzeAgentAssetsRequest,
    EvolutionProposal,
    content_sha256,
)
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from algorithm_api.models import AgentAssetProjectionRecord, EvolutionProposalRecord


class AgentAssetProjectionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(
        self,
        *,
        workspace_id: str,
        request: AnalyzeAgentAssetsRequest,
    ) -> AgentAssetIntelligenceReport | None:
        cache_id = _cache_id(workspace_id, request)
        record = await self.session.scalar(
            select(AgentAssetProjectionRecord).where(
                AgentAssetProjectionRecord.id == cache_id,
                AgentAssetProjectionRecord.workspace_id == workspace_id,
            )
        )
        if record is None:
            return None
        return AgentAssetIntelligenceReport.model_validate(record.report)

    async def put(
        self,
        *,
        workspace_id: str,
        request: AnalyzeAgentAssetsRequest,
        report: AgentAssetIntelligenceReport,
    ) -> None:
        cache_id = _cache_id(workspace_id, request)
        statement = insert(AgentAssetProjectionRecord).values(
            id=cache_id,
            workspace_id=workspace_id,
            agent_version_id=request.version.id,
            source_hash=content_sha256(request),
            report=report.model_dump(mode="json"),
        )
        await self.session.execute(
            statement.on_conflict_do_update(
                index_elements=["id"],
                set_={
                    "source_hash": content_sha256(request),
                    "report": report.model_dump(mode="json"),
                },
            )
        )

    async def save_evolution(
        self,
        *,
        workspace_id: str,
        proposal: EvolutionProposal,
    ) -> None:
        storage_id = content_sha256(
            {"workspace_id": workspace_id, "proposal_id": proposal.id}
        )
        statement = insert(EvolutionProposalRecord).values(
            id=storage_id,
            workspace_id=workspace_id,
            target_agent_id=proposal.target_agent_id,
            status=proposal.review_status,
            proposal=proposal.model_dump(mode="json"),
        )
        await self.session.execute(statement.on_conflict_do_nothing(index_elements=["id"]))


def _cache_id(workspace_id: str, request: AnalyzeAgentAssetsRequest) -> str:
    return content_sha256(
        {
            "workspace_id": workspace_id,
            "request": request.model_dump(mode="json"),
        }
    )
