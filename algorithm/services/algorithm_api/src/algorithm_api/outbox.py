from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from agent_contracts import AlgorithmTaskCallback
from redis.asyncio import Redis
from sqlalchemy import or_, select

from algorithm_api.auth import issue_callback_token
from algorithm_api.database import AlgorithmDatabase
from algorithm_api.models import AlgorithmOutbox
from algorithm_api.settings import AlgorithmSettings

ALGORITHM_TASK_STREAM = "agent-factory:algorithm:tasks"
LOGGER = logging.getLogger(__name__)


class AlgorithmOutboxDispatcher:
    def __init__(
        self,
        *,
        database: AlgorithmDatabase,
        redis: Redis,
        settings: AlgorithmSettings,
    ) -> None:
        self.database = database
        self.redis = redis
        self.settings = settings

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            processed = await self.dispatch_batch()
            if not processed:
                try:
                    await asyncio.wait_for(
                        stop.wait(),
                        timeout=self.settings.algorithm_dispatch_interval_seconds,
                    )
                except TimeoutError:
                    pass

    async def dispatch_batch(self) -> int:
        now = datetime.now(UTC)
        async with self.database.session() as session:
            rows = list(
                (
                    await session.scalars(
                        select(AlgorithmOutbox)
                        .where(
                            AlgorithmOutbox.processed_at.is_(None),
                            AlgorithmOutbox.next_attempt_at <= now,
                            or_(
                                AlgorithmOutbox.locked_until.is_(None),
                                AlgorithmOutbox.locked_until < now,
                            ),
                        )
                        .order_by(AlgorithmOutbox.created_at)
                        .with_for_update(skip_locked=True)
                        .limit(20)
                    )
                ).all()
            )
            claimed = [(item.id, item.event_type) for item in rows]
            for item in rows:
                item.locked_until = now + timedelta(seconds=30)
        for outbox_id, _ in claimed:
            await self._dispatch_one(outbox_id)
        return len(claimed)

    async def _dispatch_one(self, outbox_id: UUID) -> None:
        try:
            async with self.database.session() as session:
                item = await session.scalar(
                    select(AlgorithmOutbox)
                    .where(AlgorithmOutbox.id == outbox_id)
                    .with_for_update()
                )
                if item is None or item.processed_at is not None:
                    return
                if item.event_type == "ENQUEUE_TASK":
                    await self.redis.xadd(
                        ALGORITHM_TASK_STREAM,
                        {"algorithm_task_id": str(item.payload["algorithm_task_id"])},
                    )
                elif item.event_type == "CALLBACK":
                    callback = AlgorithmTaskCallback.model_validate(item.payload)
                    token = issue_callback_token(callback, self.settings)
                    async with httpx.AsyncClient(
                        timeout=httpx.Timeout(10.0, connect=3.0)
                    ) as client:
                        response = await client.post(
                            self.settings.business_callback_url,
                            json=callback.model_dump(mode="json"),
                            headers={"Authorization": f"Bearer {token}"},
                        )
                    response.raise_for_status()
                else:
                    raise ValueError(f"unknown algorithm outbox event: {item.event_type}")
                item.processed_at = datetime.now(UTC)
                item.locked_until = None
                item.last_error = None
        except Exception as exc:
            LOGGER.warning("algorithm outbox %s delivery failed: %s", outbox_id, exc)
            async with self.database.session() as session:
                item = await session.scalar(
                    select(AlgorithmOutbox)
                    .where(AlgorithmOutbox.id == outbox_id)
                    .with_for_update()
                )
                if item is None or item.processed_at is not None:
                    return
                item.attempts += 1
                delay = min(60.0, float(2 ** min(item.attempts - 1, 6)))
                item.next_attempt_at = datetime.now(UTC) + timedelta(seconds=delay)
                item.locked_until = None
                item.last_error = f"{type(exc).__name__}: {str(exc)[:1000]}"
