from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Any, Protocol
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

RUN_QUEUE_STREAM = "agent-factory:runtime:runs"
RUN_EVENT_CHANNEL_PREFIX = "agent-factory:runtime:events"
LOGGER = logging.getLogger(__name__)


class RunQueue(Protocol):
    async def enqueue(self, *, workspace_id: UUID, run_id: UUID) -> None: ...

    async def enqueue_cancel(self, *, workspace_id: UUID, run_id: UUID) -> None: ...


class RedisRunQueue:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def enqueue(self, *, workspace_id: UUID, run_id: UUID) -> None:
        try:
            await self.redis.xadd(
                RUN_QUEUE_STREAM,
                {"workspace_id": str(workspace_id), "run_id": str(run_id)},
            )
        except RedisError:
            LOGGER.warning("run %s was persisted but Redis enqueue is unavailable", run_id)

    async def enqueue_cancel(self, *, workspace_id: UUID, run_id: UUID) -> None:
        try:
            await self.redis.xadd(
                RUN_QUEUE_STREAM,
                {
                    "workspace_id": str(workspace_id),
                    "run_id": str(run_id),
                    "action": "cancel",
                },
            )
        except RedisError:
            LOGGER.warning("run %s cancellation was persisted without Redis wake-up", run_id)


class EventSubscription:
    def __init__(self, pubsub: Any | None) -> None:
        self.pubsub = pubsub

    async def wait(self, *, timeout_seconds: float = 1.0) -> None:
        if self.pubsub is None:
            await asyncio.sleep(timeout_seconds)
            return
        try:
            await self.pubsub.get_message(
                ignore_subscribe_messages=True,
                timeout=timeout_seconds,
            )
        except RedisError:
            await asyncio.sleep(timeout_seconds)


class EventNotifier:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def notify(self, run_id: UUID, seq: int) -> None:
        try:
            await self.redis.publish(f"{RUN_EVENT_CHANNEL_PREFIX}:{run_id}", str(seq))
        except RedisError:
            LOGGER.warning("run %s event %s persisted without Redis notification", run_id, seq)

    @asynccontextmanager
    async def subscription(self, run_id: UUID) -> AsyncIterator[EventSubscription]:
        pubsub = self.redis.pubsub()
        subscribed = False
        try:
            try:
                await pubsub.subscribe(f"{RUN_EVENT_CHANNEL_PREFIX}:{run_id}")
                subscribed = True
            except RedisError:
                LOGGER.warning("run %s SSE is polling while Redis is unavailable", run_id)
            yield EventSubscription(pubsub if subscribed else None)
        finally:
            with suppress(RedisError):
                await pubsub.aclose()  # type: ignore[no-untyped-call]
