from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

TASK_EVENT_CHANNEL_PREFIX = "agent-factory:tasks:events"
LOGGER = logging.getLogger(__name__)


class TaskEventSubscription:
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


class TaskEventNotifier:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def notify(self, task_id: UUID, seq: int) -> None:
        try:
            await self.redis.publish(f"{TASK_EVENT_CHANNEL_PREFIX}:{task_id}", str(seq))
        except RedisError:
            LOGGER.warning(
                "business task %s event %s persisted without Redis notification",
                task_id,
                seq,
            )

    @asynccontextmanager
    async def subscription(self, task_id: UUID) -> AsyncIterator[TaskEventSubscription]:
        pubsub = self.redis.pubsub()
        subscribed = False
        try:
            try:
                await pubsub.subscribe(f"{TASK_EVENT_CHANNEL_PREFIX}:{task_id}")
                subscribed = True
            except RedisError:
                LOGGER.warning(
                    "business task %s SSE is polling while Redis is unavailable",
                    task_id,
                )
            yield TaskEventSubscription(pubsub if subscribed else None)
        finally:
            with suppress(RedisError):
                await pubsub.aclose()  # type: ignore[no-untyped-call]
