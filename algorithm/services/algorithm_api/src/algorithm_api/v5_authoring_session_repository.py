"""Append-only persistence for V5 Authoring Sessions, Turns, Messages, Events."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, TypeVar, cast
from uuid import UUID

from agent_contracts import (
    AuthoringCandidateLink,
    AuthoringCandidateStatus,
    AuthoringMessage,
    AuthoringMessageKind,
    AuthoringMessageRole,
    AuthoringSession,
    AuthoringSessionEvent,
    AuthoringSessionMode,
    AuthoringTurn,
    SessionState,
    TurnState,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from algorithm_api.v5_authoring_model_route import AuthoringModelRoute
from algorithm_api.v5_models import (
    AuthoringCandidateLinkRecordV5,
    AuthoringMessageRecordV5,
    AuthoringSessionEventRecordV5,
    AuthoringSessionRecordV5,
    AuthoringTurnRecordV5,
)

_Record = TypeVar("_Record")


class V5AuthoringSessionRepository:
    def __init__(self, session: AsyncSession, *, workspace_id: UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def create_session(
        self,
        *,
        mode: AuthoringSessionMode,
        workflow_id: str | None,
        base_revision: int | None,
        base_content_sha256: str | None,
        route: AuthoringModelRoute,
        actor_id: str,
    ) -> AuthoringSessionRecordV5:
        row = AuthoringSessionRecordV5(
            workspace_id=self.workspace_id,
            mode=mode.value,
            workflow_id=workflow_id,
            base_revision=base_revision,
            base_content_sha256=base_content_sha256,
            state=SessionState.OPEN.value,
            provider_ref=route.provider_ref,
            model_route_ref=route.model_route_ref,
            model_route_version=route.model_route_version,
            provider_ref_hash=route.provider_ref_hash,
            model_route_ref_hash=route.model_route_ref_hash,
            created_by=actor_id,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def session_by_id(
        self, session_id: UUID, *, for_update: bool = False
    ) -> AuthoringSessionRecordV5:
        statement = select(AuthoringSessionRecordV5).where(
            AuthoringSessionRecordV5.workspace_id == self.workspace_id,
            AuthoringSessionRecordV5.id == session_id,
        )
        if for_update:
            statement = statement.with_for_update()
        row: Any = await self.session.scalar(statement)
        if row is None:
            raise KeyError("authoring session not found")
        return cast(AuthoringSessionRecordV5, row)

    async def update_session_workflow(
        self,
        row: AuthoringSessionRecordV5,
        *,
        workflow_id: str,
        base_revision: int,
        base_content_sha256: str,
    ) -> None:
        row.workflow_id = workflow_id
        row.base_revision = base_revision
        row.base_content_sha256 = base_content_sha256
        row.lock_version += 1
        await self.session.flush()
        await self.session.refresh(row)

    async def close_session(self, row: AuthoringSessionRecordV5) -> None:
        row.state = SessionState.CLOSED.value
        row.lock_version += 1
        await self.session.flush()
        await self.session.refresh(row)

    async def create_turn(
        self, *, session_id: UUID, user_text: str
    ) -> AuthoringTurnRecordV5:
        seq = await self._next_seq(AuthoringTurnRecordV5, session_id)
        row = AuthoringTurnRecordV5(
            workspace_id=self.workspace_id,
            session_id=session_id,
            seq=seq,
            state=TurnState.RUNNING.value,
            user_text=user_text,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def turn_by_id(self, turn_id: UUID) -> AuthoringTurnRecordV5:
        row: Any = await self.session.scalar(
            select(AuthoringTurnRecordV5).where(
                AuthoringTurnRecordV5.workspace_id == self.workspace_id,
                AuthoringTurnRecordV5.id == turn_id,
            )
        )
        if row is None:
            raise KeyError("authoring turn not found")
        return cast(AuthoringTurnRecordV5, row)

    async def finish_turn_success(
        self, turn: AuthoringTurnRecordV5, *, intent: Any
    ) -> None:
        turn.state = TurnState.SUCCEEDED.value
        turn.intent = intent.model_dump(mode="json")
        await self.session.flush()
        await self.session.refresh(turn)

    async def finish_turn_failure(
        self,
        turn: AuthoringTurnRecordV5,
        *,
        code: StrEnum,
        message: str,
    ) -> None:
        turn.state = TurnState.FAILED.value
        turn.error_code = code.value
        turn.error_message = message
        await self.session.flush()
        await self.session.refresh(turn)

    async def append_message(
        self,
        *,
        session_id: UUID,
        turn_id: UUID,
        role: AuthoringMessageRole,
        kind: AuthoringMessageKind,
        content: str,
    ) -> AuthoringMessageRecordV5:
        seq = await self._next_seq(AuthoringMessageRecordV5, session_id)
        row = AuthoringMessageRecordV5(
            workspace_id=self.workspace_id,
            session_id=session_id,
            turn_id=turn_id,
            seq=seq,
            role=role.value,
            kind=kind.value,
            content=content,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def list_messages(
        self, session_id: UUID, *, cursor: int | None = None, limit: int | None = None
    ) -> list[AuthoringMessageRecordV5]:
        statement = (
            select(AuthoringMessageRecordV5)
            .where(
                AuthoringMessageRecordV5.workspace_id == self.workspace_id,
                AuthoringMessageRecordV5.session_id == session_id,
            )
            .order_by(AuthoringMessageRecordV5.seq)
        )
        if cursor is not None:
            statement = statement.where(AuthoringMessageRecordV5.seq > cursor)
        if limit is not None:
            statement = statement.limit(limit)
        rows = (await self.session.scalars(statement)).all()
        return list(rows)

    async def append_event(
        self, *, session_id: UUID, event_type: str, payload: dict[str, Any]
    ) -> AuthoringSessionEventRecordV5:
        seq = await self._next_seq(AuthoringSessionEventRecordV5, session_id)
        row = AuthoringSessionEventRecordV5(
            workspace_id=self.workspace_id,
            session_id=session_id,
            seq=seq,
            event_type=event_type,
            payload=payload,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def create_candidate_link(
        self,
        *,
        session_id: UUID,
        turn_id: UUID,
        patch_id: UUID | None = None,
        candidate_id: UUID | None = None,
        candidate_content_hash: str | None = None,
        status: AuthoringCandidateStatus = AuthoringCandidateStatus.PENDING,
    ) -> AuthoringCandidateLinkRecordV5:
        row = AuthoringCandidateLinkRecordV5(
            workspace_id=self.workspace_id,
            session_id=session_id,
            turn_id=turn_id,
            patch_id=patch_id,
            candidate_id=candidate_id,
            candidate_content_hash=candidate_content_hash,
            status=status.value,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def candidate_links(
        self, session_id: UUID
    ) -> list[AuthoringCandidateLinkRecordV5]:
        rows = await self.session.scalars(
            select(AuthoringCandidateLinkRecordV5)
            .where(
                AuthoringCandidateLinkRecordV5.workspace_id == self.workspace_id,
                AuthoringCandidateLinkRecordV5.session_id == session_id,
            )
            .order_by(AuthoringCandidateLinkRecordV5.created_at)
        )
        return list(rows)

    async def pending_candidate_link(
        self, session_id: UUID
    ) -> AuthoringCandidateLinkRecordV5 | None:
        row: Any = await self.session.scalar(
            select(AuthoringCandidateLinkRecordV5)
            .where(
                AuthoringCandidateLinkRecordV5.workspace_id == self.workspace_id,
                AuthoringCandidateLinkRecordV5.session_id == session_id,
                AuthoringCandidateLinkRecordV5.status
                == AuthoringCandidateStatus.PENDING.value,
                AuthoringCandidateLinkRecordV5.patch_id.is_not(None),
            )
            .order_by(AuthoringCandidateLinkRecordV5.created_at.desc())
            .limit(1)
        )
        if row is None:
            return None
        return cast(AuthoringCandidateLinkRecordV5, row)

    async def supersede_candidate_link(
        self, link: AuthoringCandidateLinkRecordV5
    ) -> None:
        link.status = AuthoringCandidateStatus.SUPERSEDED.value
        await self.session.flush()

    async def _next_seq(self, model: Any, session_id: UUID) -> int:
        max_seq = await self.session.scalar(
            select(func.max(model.seq)).where(model.session_id == session_id)
        )
        return int(max_seq or 0) + 1

    @staticmethod
    def session_view(row: AuthoringSessionRecordV5) -> AuthoringSession:
        return AuthoringSession(
            id=row.id,
            workspace_id=row.workspace_id,
            mode=AuthoringSessionMode(row.mode),
            workflow_id=row.workflow_id,
            base_revision=row.base_revision,
            base_content_sha256=row.base_content_sha256,
            state=SessionState(row.state),
            provider_ref=row.provider_ref,
            model_route_ref=row.model_route_ref,
            model_route_version=row.model_route_version,
            provider_ref_hash=row.provider_ref_hash,
            model_route_ref_hash=row.model_route_ref_hash,
            created_by=row.created_by,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def turn_view(row: AuthoringTurnRecordV5) -> AuthoringTurn:
        return AuthoringTurn(
            id=row.id,
            session_id=row.session_id,
            seq=row.seq,
            state=TurnState(row.state),
            user_text=row.user_text,
            error_code=row.error_code,
            error_message=row.error_message,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def message_view(row: AuthoringMessageRecordV5) -> AuthoringMessage:
        return AuthoringMessage(
            id=row.id,
            session_id=row.session_id,
            turn_id=row.turn_id,
            seq=row.seq,
            role=AuthoringMessageRole(row.role),
            kind=AuthoringMessageKind(row.kind),
            content=row.content,
            created_at=row.created_at,
        )

    @staticmethod
    def link_view(row: AuthoringCandidateLinkRecordV5) -> AuthoringCandidateLink:
        return AuthoringCandidateLink(
            id=row.id,
            session_id=row.session_id,
            turn_id=row.turn_id,
            patch_id=row.patch_id,
            candidate_id=row.candidate_id,
            candidate_content_hash=row.candidate_content_hash,
            status=AuthoringCandidateStatus(row.status),
            created_at=row.created_at,
        )

    @staticmethod
    def event_view(row: AuthoringSessionEventRecordV5) -> AuthoringSessionEvent:
        return AuthoringSessionEvent(
            id=row.id,
            session_id=row.session_id,
            seq=row.seq,
            event_type=row.event_type,
            payload=row.payload,
            occurred_at=row.occurred_at,
        )
