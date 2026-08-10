from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

from agent_sdk.db.models import WorkflowRunQueueRecord
from agent_sdk.db.session import Database
from sqlalchemy import delete, or_, select

RunHandler = Callable[[UUID, UUID], Awaitable[None]]


class DurableWorkflowQueue:
    """PostgreSQL-backed lease queue for durable graph runs.

    The queue table contains no business payload and is visible only to the runtime
    service. Actual run state is always read through a workspace-scoped transaction.
    """

    def __init__(
        self,
        database: Database,
        *,
        worker_id: str,
        lease_seconds: int = 120,
        poll_seconds: float = 0.5,
    ) -> None:
        self.database = database
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        self.poll_seconds = poll_seconds

    async def run(self, stop: asyncio.Event, handler: RunHandler) -> None:
        while not stop.is_set():
            job = await self.claim()
            if job is None:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=self.poll_seconds)
                except TimeoutError:
                    pass
                continue
            try:
                await handler(job.run_id, job.workspace_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                await self.release(job.id, attempts=job.attempts)
            else:
                await self.complete(job.id)

    async def claim(self) -> WorkflowRunQueueRecord | None:
        now = datetime.now(UTC)
        async with self.database.session() as session:
            statement = (
                select(WorkflowRunQueueRecord)
                .where(
                    WorkflowRunQueueRecord.available_at <= now,
                    or_(
                        WorkflowRunQueueRecord.lease_expires_at.is_(None),
                        WorkflowRunQueueRecord.lease_expires_at <= now,
                    ),
                )
                .order_by(
                    WorkflowRunQueueRecord.available_at,
                    WorkflowRunQueueRecord.created_at,
                )
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            job = await session.scalar(statement)
            if job is None:
                return None
            job.attempts += 1
            job.claimed_by = self.worker_id
            job.lease_expires_at = now + timedelta(seconds=self.lease_seconds)
            await session.flush()
            return job

    async def complete(self, queue_id: UUID) -> None:
        async with self.database.session() as session:
            await session.execute(
                delete(WorkflowRunQueueRecord).where(
                    WorkflowRunQueueRecord.id == queue_id,
                    WorkflowRunQueueRecord.claimed_by == self.worker_id,
                )
            )

    async def release(self, queue_id: UUID, *, attempts: int) -> None:
        delay = min(2 ** max(attempts - 1, 0), 30)
        async with self.database.session() as session:
            job = await session.scalar(
                select(WorkflowRunQueueRecord)
                .where(WorkflowRunQueueRecord.id == queue_id)
                .with_for_update()
            )
            if job is None or job.claimed_by != self.worker_id:
                return
            job.claimed_by = None
            job.lease_expires_at = None
            job.available_at = datetime.now(UTC) + timedelta(seconds=delay)
