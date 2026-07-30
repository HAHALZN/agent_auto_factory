from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from agent_sdk.db.models import AgentCompileJobRecord
from agent_sdk.db.session import Database
from sqlalchemy import or_, select


class AgentCompileQueue:
    def __init__(
        self,
        database: Database,
        *,
        worker_id: str,
        lease_seconds: int = 300,
    ) -> None:
        self.database = database
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds

    async def claim(self) -> AgentCompileJobRecord | None:
        now = datetime.now(UTC)
        async with self.database.session() as session:
            job = await session.scalar(
                select(AgentCompileJobRecord)
                .where(
                    AgentCompileJobRecord.status.in_({"QUEUED", "FAILED"}),
                    AgentCompileJobRecord.available_at <= now,
                    or_(
                        AgentCompileJobRecord.lease_expires_at.is_(None),
                        AgentCompileJobRecord.lease_expires_at <= now,
                    ),
                )
                .order_by(AgentCompileJobRecord.available_at, AgentCompileJobRecord.created_at)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if job is None:
                return None
            job.attempts += 1
            job.claimed_by = self.worker_id
            job.lease_expires_at = now + timedelta(seconds=self.lease_seconds)
            job.status = "VALIDATING"
            await session.flush()
            return job

    async def fail(self, job_id: UUID, *, detail: str, attempts: int) -> None:
        async with self.database.session() as session:
            job = await session.scalar(
                select(AgentCompileJobRecord)
                .where(AgentCompileJobRecord.id == job_id)
                .with_for_update()
            )
            if job is None or job.claimed_by != self.worker_id:
                return
            job.status = "FAILED"
            job.error = {"stage": "compiler", "detail": detail}
            job.claimed_by = None
            job.lease_expires_at = None
            job.available_at = datetime.now(UTC) + timedelta(
                seconds=min(2 ** max(attempts - 1, 0), 60)
            )

    async def release_lease(self, job_id: UUID) -> None:
        async with self.database.session() as session:
            job = await session.scalar(
                select(AgentCompileJobRecord)
                .where(AgentCompileJobRecord.id == job_id)
                .with_for_update()
            )
            if job is not None and job.claimed_by == self.worker_id:
                job.claimed_by = None
                job.lease_expires_at = None
