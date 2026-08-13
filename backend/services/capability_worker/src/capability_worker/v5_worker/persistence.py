from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from agent_contracts import LockedProviderExecutionRequest, LockedProviderExecutionResult
from agent_sdk.db.v5_models import InvocationRecord
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession


class InvocationDeliveryRepository:
    """Durable replay protection over Runtime-owned Invocation rows."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        worker_id: str,
    ) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.worker_id = worker_id

    async def reserve(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult | None:
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {"lock_key": f"v5-invocation:{self.workspace_id}:{request.idempotency_key}"},
        )
        row = await self.session.scalar(
            select(InvocationRecord)
            .where(
                InvocationRecord.workspace_id == self.workspace_id,
                InvocationRecord.id == request.invocation_id,
            )
            .with_for_update()
        )
        if row is None:
            raise KeyError("Runtime-owned Invocation is unavailable")
        payload = request.model_dump(mode="json")
        if (
            row.idempotency_key != request.idempotency_key
            or row.request_sha256 != request.request_sha256
            or (row.request and row.request != payload)
        ):
            raise ValueError("IDEMPOTENCY_CONFLICT")
        if row.result is not None:
            return LockedProviderExecutionResult.model_validate(row.result)
        row.request = payload
        row.status = "RUNNING"
        row.attempts += 1
        row.claimed_by = self.worker_id
        row.started_at = row.started_at or datetime.now(UTC)
        await self.session.flush()
        return None

    async def finalize(
        self,
        request: LockedProviderExecutionRequest,
        result: LockedProviderExecutionResult,
    ) -> None:
        row = await self.session.get(InvocationRecord, request.invocation_id)
        if row is None or row.workspace_id != self.workspace_id:
            raise KeyError("Runtime-owned Invocation is unavailable")
        if row.result is not None:
            existing = LockedProviderExecutionResult.model_validate(row.result)
            if existing != result:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return
        row.result = result.model_dump(mode="json")
        row.result_sha256 = result.result_sha256
        row.status = result.status
        row.error = result.error.model_dump(mode="json") if result.error else None
        row.lease_expires_at = None
        row.claimed_by = self.worker_id
        row.finished_at = result.completed_at
        await self.session.flush()

    async def abort(self, request: LockedProviderExecutionRequest) -> None:
        row = await self.session.get(InvocationRecord, request.invocation_id)
        if row is not None and row.workspace_id == self.workspace_id and row.result is None:
            row.status = "PENDING"
            row.claimed_by = None
            row.lease_expires_at = None
            await self.session.flush()
