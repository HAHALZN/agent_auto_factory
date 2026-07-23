from __future__ import annotations

import asyncio
import logging
import socket
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
from agent_contracts.enums import InvocationStatus
from agent_sdk.db.session import Database
from agent_sdk.settings import Settings, get_settings
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from redis.asyncio import Redis
from redis.exceptions import ResponseError
from sqlalchemy import text

from runtime_api.errors import Conflict
from runtime_api.graph import RuntimeGraphCompiler
from runtime_api.queue import RUN_QUEUE_STREAM, EventNotifier
from runtime_api.runner_repository import (
    RunAwaitingApproval,
    RunCancelled,
    RunnerRepository,
)
from runtime_api.schema_resolver import validate_entrypoint_output
from runtime_api.worker_client import WorkerClient

LOGGER = logging.getLogger(__name__)
RUNNER_GROUP = "runtime-runners"


class RuntimeRunner:
    def __init__(
        self,
        *,
        database: Database,
        worker: WorkerClient,
        checkpointer: Any,
        notifier: EventNotifier,
    ) -> None:
        self.database = database
        self.worker = worker
        self.checkpointer = checkpointer
        self.notifier = notifier
        self.compiler = RuntimeGraphCompiler()

    async def execute(self, *, workspace_id: UUID, run_id: UUID) -> None:
        try:
            cancelled_during_start = False
            async with self.database.session(workspace_id=workspace_id) as session:
                try:
                    run, manifest, solution_lock = await RunnerRepository(
                        session,
                        workspace_id,
                    ).start_run(run_id)
                    entrypoint = run.entrypoint
                    output_schema_ref = next(
                        item.output_schema_ref
                        for item in manifest.entrypoints
                        if item.name == entrypoint
                    )
                    initial_state = dict(run.input)
                    deadline_at = run.deadline_at
                except RunCancelled:
                    cancelled_during_start = True
            if cancelled_during_start:
                raise RunCancelled(str(run_id))
            await self.notifier.notify(run_id, 0)

            async def invoke(node: Any, state: dict[str, Any]) -> dict[str, Any]:
                deferred_exception: RunAwaitingApproval | RunCancelled | None = None
                async with self.database.session(workspace_id=workspace_id) as session:
                    try:
                        started = await RunnerRepository(session, workspace_id).begin_step(
                            run_id=run_id,
                            node=node,
                            state=state,
                            solution_lock=solution_lock,
                        )
                    except (RunAwaitingApproval, RunCancelled) as exc:
                        deferred_exception = exc
                await self.notifier.notify(run_id, 0)
                if deferred_exception is not None:
                    raise deferred_exception
                if started.envelope is None:
                    return started.cached_output or {}
                result = await self.worker.invoke(started.envelope)
                cancelled_during_finish: RunCancelled | None = None
                async with self.database.session(workspace_id=workspace_id) as session:
                    try:
                        output = await RunnerRepository(session, workspace_id).finish_step(result)
                    except RunCancelled as exc:
                        cancelled_during_finish = exc
                await self.notifier.notify(run_id, 0)
                if cancelled_during_finish is not None:
                    raise cancelled_during_finish
                if result.status is not InvocationStatus.SUCCEEDED:
                    message = result.error.message if result.error else str(result.status)
                    raise RuntimeError(f"capability invocation failed: {message}")
                return output

            graph = self.compiler.compile(
                manifest=manifest,
                entrypoint=entrypoint,
                invoker=invoke,
                checkpointer=self.checkpointer,
            )
            remaining = max((deadline_at - datetime.now(UTC)).total_seconds(), 0.001)
            async with asyncio.timeout(remaining):
                result = await graph.ainvoke(
                    initial_state,
                    config={
                        "configurable": {
                            "thread_id": f"{workspace_id}:{run_id}",
                            "checkpoint_ns": entrypoint,
                        }
                    },
                )
            public_result = validate_entrypoint_output(output_schema_ref, result)
            async with self.database.session(workspace_id=workspace_id) as session:
                await RunnerRepository(session, workspace_id).succeed_run(run_id, public_result)
            await self.notifier.notify(run_id, 0)
        except RunCancelled:
            await self.notifier.notify(run_id, 0)
        except RunAwaitingApproval as exc:
            LOGGER.info("run %s is waiting for approval %s", run_id, exc.approval_id)
            await self.notifier.notify(run_id, 0)
        except TimeoutError:
            LOGGER.warning("run %s reached its execution deadline", run_id)
            async with self.database.session(workspace_id=workspace_id) as session:
                await RunnerRepository(session, workspace_id).timeout_run(run_id)
            await self.notifier.notify(run_id, 0)
        except Conflict as exc:
            LOGGER.info("run %s was not executed: %s", run_id, exc)
        except Exception as exc:
            LOGGER.exception("run %s failed", run_id)
            async with self.database.session(workspace_id=workspace_id) as session:
                await RunnerRepository(session, workspace_id).fail_run(run_id, exc)
            await self.notifier.notify(run_id, 0)


async def run_forever(settings: Settings) -> None:
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    database = Database(settings.runtime_database_url)
    consumer = socket.gethostname()
    await _ensure_consumer_group(redis)
    try:
        async with httpx.AsyncClient(
            base_url=settings.capability_worker_base_url,
            timeout=settings.default_capability_timeout_seconds + 5,
        ) as http_client:
            worker = WorkerClient(settings, http_client, redis)
            async with AsyncPostgresSaver.from_conn_string(
                settings.runtime_checkpoint_url
            ) as checkpointer:
                runner = RuntimeRunner(
                    database=database,
                    worker=worker,
                    checkpointer=checkpointer,
                    notifier=EventNotifier(redis),
                )
                await _recover_database_runs(database, redis, include_running=True)
                await _recover_pending(redis, consumer, runner)
                while True:
                    messages = await redis.xreadgroup(
                        RUNNER_GROUP,
                        consumer,
                        {RUN_QUEUE_STREAM: ">"},
                        count=1,
                        block=5000,
                    )
                    for _, entries in messages:
                        for message_id, fields in entries:
                            await _process_message(runner, fields)
                            await redis.xack(RUN_QUEUE_STREAM, RUNNER_GROUP, message_id)
                    await _recover_database_runs(database, redis, include_running=False)
    finally:
        await redis.aclose()
        await database.dispose()


async def _recover_pending(
    redis: Redis,
    consumer: str,
    runner: RuntimeRunner,
) -> None:
    next_id = "0-0"
    while True:
        claimed = await redis.xautoclaim(
            RUN_QUEUE_STREAM,
            RUNNER_GROUP,
            consumer,
            min_idle_time=0,
            start_id=next_id,
            count=10,
        )
        next_id = claimed[0]
        entries = claimed[1]
        for message_id, fields in entries:
            await _process_message(runner, fields)
            await redis.xack(RUN_QUEUE_STREAM, RUNNER_GROUP, message_id)
        if next_id == "0-0" or not entries:
            return


async def _process_message(runner: RuntimeRunner, fields: dict[str, str]) -> None:
    workspace_id = UUID(fields["workspace_id"])
    run_id = UUID(fields["run_id"])
    await runner.execute(workspace_id=workspace_id, run_id=run_id)


async def _recover_database_runs(
    database: Database,
    redis: Redis,
    *,
    include_running: bool,
) -> None:
    async with database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "SELECT workspace_id, run_id "
                    "FROM runtime.recoverable_runs(:include_running)"
                ),
                {"include_running": include_running},
            )
        ).all()
    for workspace_id, run_id in rows:
        await redis.xadd(
            RUN_QUEUE_STREAM,
            {"workspace_id": str(workspace_id), "run_id": str(run_id)},
        )


async def _ensure_consumer_group(redis: Redis) -> None:
    try:
        await redis.xgroup_create(
            RUN_QUEUE_STREAM,
            RUNNER_GROUP,
            id="0-0",
            mkstream=True,
        )
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level)
    asyncio.run(run_forever(settings))


if __name__ == "__main__":
    main()
