from __future__ import annotations

from uuid import uuid4

import pytest
from redis.exceptions import ConnectionError
from runtime_api.queue import EventNotifier, RedisRunQueue


class UnavailableRedis:
    async def xadd(self, *_: object, **__: object) -> None:
        raise ConnectionError("redis unavailable")

    async def publish(self, *_: object, **__: object) -> None:
        raise ConnectionError("redis unavailable")


@pytest.mark.asyncio
async def test_redis_wakeup_failure_does_not_fail_persisted_work() -> None:
    redis = UnavailableRedis()
    queue = RedisRunQueue(redis)  # type: ignore[arg-type]
    notifier = EventNotifier(redis)  # type: ignore[arg-type]
    workspace_id = uuid4()
    run_id = uuid4()

    await queue.enqueue(workspace_id=workspace_id, run_id=run_id)
    await queue.enqueue_cancel(workspace_id=workspace_id, run_id=run_id)
    await notifier.notify(run_id, 7)
