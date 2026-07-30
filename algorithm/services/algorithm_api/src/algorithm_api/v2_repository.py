from __future__ import annotations

from uuid import UUID

from agent_contracts import AgentSessionView, RequirementContextRevision, WorkflowDraft
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from algorithm_api.models import (
    AgentSessionEventRecord,
    AgentSessionRecord,
    RequirementContextRecord,
    WorkflowDraftRecord,
)


class AgentSessionNotFound(LookupError):
    pass


class AgentSessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        view: AgentSessionView,
        *,
        owner_subject: str,
        client_session_id: str,
    ) -> AgentSessionRecord:
        record = AgentSessionRecord(
            id=UUID(view.id),
            workspace_id=view.workspace_id,
            owner_subject=owner_subject,
            client_session_id=client_session_id,
            phase=view.phase.value,
            current_requirement_revision=view.requirement_context.revision,
            state=view.model_dump(mode="json"),
            event_count=0,
            version=1,
        )
        self.session.add(record)
        await self.session.flush()
        await self._persist_context(record.id, view.requirement_context)
        await self._persist_draft(record.id, view.draft)
        await self._append_events(record, view.events)
        return record

    async def require(
        self,
        session_id: UUID,
        *,
        workspace_id: str,
        owner_subject: str,
        for_update: bool = False,
    ) -> AgentSessionRecord:
        statement = select(AgentSessionRecord).where(
            AgentSessionRecord.id == session_id,
            AgentSessionRecord.workspace_id == workspace_id,
            AgentSessionRecord.owner_subject == owner_subject,
        )
        if for_update:
            statement = statement.with_for_update()
        record = await self.session.scalar(statement)
        if record is None:
            raise AgentSessionNotFound(str(session_id))
        return record

    async def find_by_client_session(
        self,
        *,
        workspace_id: str,
        owner_subject: str,
        client_session_id: str,
    ) -> AgentSessionRecord | None:
        record: AgentSessionRecord | None = await self.session.scalar(
            select(AgentSessionRecord).where(
                AgentSessionRecord.workspace_id == workspace_id,
                AgentSessionRecord.owner_subject == owner_subject,
                AgentSessionRecord.client_session_id == client_session_id,
            )
        )
        return record

    async def save(self, record: AgentSessionRecord, view: AgentSessionView) -> None:
        if view.requirement_context.revision < record.current_requirement_revision:
            raise ValueError("requirement revision cannot move backwards")
        previous_count = record.event_count
        record.phase = view.phase.value
        record.current_requirement_revision = view.requirement_context.revision
        record.state = view.model_dump(mode="json")
        record.version += 1
        await self._persist_context(record.id, view.requirement_context)
        await self._persist_draft(record.id, view.draft)
        await self._append_events(record, view.events[previous_count:])

    async def require_by_draft(
        self,
        draft_id: str,
        *,
        workspace_id: str,
        owner_subject: str,
        for_update: bool = False,
    ) -> tuple[AgentSessionRecord, WorkflowDraft]:
        statement = (
            select(AgentSessionRecord, WorkflowDraftRecord)
            .join(
                WorkflowDraftRecord,
                WorkflowDraftRecord.session_id == AgentSessionRecord.id,
            )
            .where(
                WorkflowDraftRecord.draft_id == draft_id,
                AgentSessionRecord.workspace_id == workspace_id,
                AgentSessionRecord.owner_subject == owner_subject,
            )
        )
        if for_update:
            statement = statement.with_for_update(of=AgentSessionRecord)
        row = (await self.session.execute(statement)).one_or_none()
        if row is None:
            raise AgentSessionNotFound(f"draft:{draft_id}")
        record, draft_record = row
        return record, WorkflowDraft.model_validate(draft_record.draft)

    @staticmethod
    def view(record: AgentSessionRecord) -> AgentSessionView:
        return AgentSessionView.model_validate(record.state)

    async def _persist_context(
        self,
        session_id: UUID,
        context: RequirementContextRevision,
    ) -> None:
        existing = await self.session.scalar(
            select(RequirementContextRecord.id).where(
                RequirementContextRecord.session_id == session_id,
                RequirementContextRecord.revision == context.revision,
            )
        )
        if existing is None:
            self.session.add(
                RequirementContextRecord(
                    session_id=session_id,
                    revision=context.revision,
                    context=context.model_dump(mode="json"),
                )
            )

    async def _persist_draft(self, session_id: UUID, draft: WorkflowDraft | None) -> None:
        if draft is None:
            return
        existing = await self.session.scalar(
            select(WorkflowDraftRecord).where(WorkflowDraftRecord.draft_id == draft.id)
        )
        if existing is None:
            self.session.add(
                WorkflowDraftRecord(
                    draft_id=draft.id,
                    session_id=session_id,
                    graph_revision=draft.graph.revision,
                    draft=draft.model_dump(mode="json"),
                )
            )
        else:
            existing.graph_revision = draft.graph.revision
            existing.draft = draft.model_dump(mode="json")

    async def _append_events(
        self,
        record: AgentSessionRecord,
        events: list[dict[str, object]],
    ) -> None:
        for event in events:
            record.event_count += 1
            event_type = str(event.get("type") or "session.event")
            self.session.add(
                AgentSessionEventRecord(
                    session_id=record.id,
                    seq=record.event_count,
                    event_type=event_type,
                    payload=event,
                )
            )
