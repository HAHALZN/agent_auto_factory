from __future__ import annotations

import asyncio
import logging
import socket
from contextlib import suppress
from datetime import UTC, datetime
from uuid import UUID

from agent_contracts import AlgorithmTaskError, BusinessTaskType
from agent_contracts.base import JsonObject
from agent_contracts.solutions import ManifestNode
from algorithm_api.database import AlgorithmDatabase
from algorithm_api.outbox import ALGORITHM_TASK_STREAM
from algorithm_api.repository import AlgorithmTaskRepository
from algorithm_api.settings import AlgorithmSettings
from algorithm_core import (
    AlgorithmExecutionContext,
    AlgorithmExecutionObserver,
    AlgorithmTaskHandler,
    AlgorithmTaskResult,
    create_handler_registry,
)
from algorithm_core.handlers import ApprovalRequired
from redis.asyncio import Redis
from redis.exceptions import ResponseError

WORKER_GROUP = "algorithm-task-workers"
LOGGER = logging.getLogger(__name__)


class TaskExecutionCancelled(RuntimeError):
    pass


class DatabaseStepObserver(AlgorithmExecutionObserver):
    def __init__(self, database: AlgorithmDatabase, task_id: UUID) -> None:
        self.database = database
        self.task_id = task_id

    async def step_started(self, node: ManifestNode, input: JsonObject) -> None:
        async with self.database.session() as session:
            await AlgorithmTaskRepository(session).start_step(
                self.task_id,
                node_id=node.id,
                capability_id=node.capability.id,
                capability_version=node.capability.version,
                input=input,
            )

    async def step_succeeded(
        self,
        node: ManifestNode,
        output: JsonObject,
    ) -> None:
        async with self.database.session() as session:
            await AlgorithmTaskRepository(session).succeed_step(
                self.task_id,
                node_id=node.id,
                output=output,
            )

    async def step_failed(self, node: ManifestNode, error: Exception) -> None:
        async with self.database.session() as session:
            await AlgorithmTaskRepository(session).fail_step(
                self.task_id,
                node_id=node.id,
                error=AlgorithmTaskError(
                    code="CAPABILITY_EXECUTION_FAILED",
                    message=str(error)[:2000] or type(error).__name__,
                    retryable=not isinstance(error, (KeyError, TypeError, ValueError)),
                    details={"error_type": type(error).__name__},
                ),
            )


class AlgorithmTaskWorker:
    def __init__(
        self,
        *,
        database: AlgorithmDatabase,
        redis: Redis,
        settings: AlgorithmSettings,
        worker_id: str | None = None,
    ) -> None:
        self.database = database
        self.redis = redis
        self.settings = settings
        self.worker_id = worker_id or socket.gethostname()
        self.handlers = create_handler_registry()

    async def run_forever(self) -> None:
        await self._ensure_group()
        while True:
            await self.recover_expired_leases()
            reclaimed = await self.redis.xautoclaim(
                ALGORITHM_TASK_STREAM,
                WORKER_GROUP,
                self.worker_id,
                min_idle_time=self.settings.worker_lease_seconds * 1000,
                start_id="0-0",
                count=10,
            )
            for message_id, fields in reclaimed[1]:
                await self._process_message(message_id, fields)
            messages = await self.redis.xreadgroup(
                WORKER_GROUP,
                self.worker_id,
                {ALGORITHM_TASK_STREAM: ">"},
                count=1,
                block=self.settings.worker_block_milliseconds,
            )
            for _, entries in messages:
                for message_id, fields in entries:
                    await self._process_message(message_id, fields)

    async def _process_message(
        self,
        message_id: str,
        fields: dict[str, str],
    ) -> None:
        try:
            await self.process(UUID(str(fields["algorithm_task_id"])))
        finally:
            await self.redis.xack(
                ALGORITHM_TASK_STREAM,
                WORKER_GROUP,
                message_id,
            )

    async def process(self, task_id: UUID) -> None:
        async with self.database.session() as session:
            repository = AlgorithmTaskRepository(session)
            task = await repository.claim(
                task_id,
                worker_id=self.worker_id,
                lease_seconds=self.settings.worker_lease_seconds,
            )
            if task is None:
                return
            await session.flush()
            attempt_no = task.attempt_count
            task_type = BusinessTaskType(task.task_type)
            payload = dict(task.payload)
            deadline_at = task.deadline_at
            trace_id = task.trace_id
            checkpoint = dict(task.checkpoint)

        handler = self.handlers[task_type]
        approved_nodes = frozenset(
            str(item) for item in checkpoint.get("approved_nodes", []) if str(item)
        )
        context = AlgorithmExecutionContext(
            algorithm_task_id=str(task_id),
            trace_id=trace_id,
            approved_nodes=approved_nodes,
            observer=DatabaseStepObserver(self.database, task_id),
        )
        try:
            remaining = max((deadline_at - datetime.now(UTC)).total_seconds(), 0.001)
            async with asyncio.timeout(remaining):
                result = await self._execute_with_heartbeat(
                    task_id=task_id,
                    attempt_no=attempt_no,
                    handler=handler,
                    context=context,
                    payload=payload,
                )
            async with self.database.session() as session:
                repository = AlgorithmTaskRepository(session)
                current = await repository.require(task_id, for_update=True)
                await repository.succeed(
                    current,
                    result=result.output,
                    metrics=result.metrics,
                )
        except ApprovalRequired as exc:
            async with self.database.session() as session:
                repository = AlgorithmTaskRepository(session)
                current = await repository.require(task_id, for_update=True)
                await repository.wait_for_approval(
                    current,
                    node_id=exc.node_id,
                    required_role=exc.required_role,
                )
        except TaskExecutionCancelled:
            return
        except TimeoutError:
            await self._record_failure(
                task_id,
                AlgorithmTaskError(
                    code="TASK_TIMEOUT",
                    message="algorithm task exceeded its execution deadline",
                    retryable=False,
                ),
                retryable=False,
            )
        except Exception as exc:
            retryable = not isinstance(exc, (KeyError, TypeError, ValueError))
            await self._record_failure(
                task_id,
                AlgorithmTaskError(
                    code="ALGORITHM_EXECUTION_FAILED",
                    message=str(exc)[:2000] or type(exc).__name__,
                    retryable=retryable,
                    details={"error_type": type(exc).__name__},
                ),
                retryable=retryable,
            )

    async def _execute_with_heartbeat(
        self,
        *,
        task_id: UUID,
        attempt_no: int,
        handler: AlgorithmTaskHandler,
        context: AlgorithmExecutionContext,
        payload: dict[str, object],
    ) -> AlgorithmTaskResult:
        execution = asyncio.create_task(handler.execute(context, payload))
        try:
            while not execution.done():
                try:
                    return await asyncio.wait_for(
                        asyncio.shield(execution),
                        timeout=self.settings.worker_heartbeat_seconds,
                    )
                except TimeoutError:
                    async with self.database.session() as session:
                        alive = await AlgorithmTaskRepository(session).heartbeat(
                            task_id,
                            attempt_no=attempt_no,
                            worker_id=self.worker_id,
                            lease_seconds=self.settings.worker_lease_seconds,
                        )
                    if not alive:
                        execution.cancel()
                        with suppress(asyncio.CancelledError):
                            await execution
                        raise TaskExecutionCancelled(str(task_id)) from None
            return await execution
        finally:
            if not execution.done():
                execution.cancel()

    async def _record_failure(
        self,
        task_id: UUID,
        error: AlgorithmTaskError,
        *,
        retryable: bool,
    ) -> None:
        async with self.database.session() as session:
            repository = AlgorithmTaskRepository(session)
            current = await repository.require(task_id, for_update=True)
            await repository.fail(current, error=error, retryable=retryable)

    async def recover_expired_leases(self) -> int:
        async with self.database.session() as session:
            return await AlgorithmTaskRepository(session).recover_expired_leases()

    async def _ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(
                ALGORITHM_TASK_STREAM,
                WORKER_GROUP,
                id="0",
                mkstream=True,
            )
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise
