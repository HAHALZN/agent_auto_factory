from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from agent_contracts import (
    AlgorithmTaskSignal,
    CancelAlgorithmTaskRequest,
    SubmitAlgorithmTaskRequest,
)
from agent_sdk.db.models import BusinessOutbox
from agent_sdk.db.session import Database
from agent_sdk.settings import Settings
from sqlalchemy import select, text

from task_api.client import AlgorithmClient
from task_api.repository import BusinessTaskRepository

LOGGER = logging.getLogger(__name__)


class BusinessTaskDispatcher:
    def __init__(
        self,
        *,
        database: Database,
        client: AlgorithmClient,
        settings: Settings,
    ) -> None:
        self.database = database
        self.client = client
        self.settings = settings

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            processed = await self.dispatch_batch()
            if not processed:
                try:
                    await asyncio.wait_for(
                        stop.wait(),
                        timeout=self.settings.task_dispatch_interval_seconds,
                    )
                except TimeoutError:
                    pass

    async def dispatch_batch(self) -> int:
        async with self.database.session() as session:
            rows = (
                await session.execute(
                    text("SELECT * FROM tasks.claim_business_outbox(:batch_size)"),
                    {"batch_size": 20},
                )
            ).all()
        for workspace_id, outbox_id in rows:
            await self._dispatch_one(UUID(str(workspace_id)), UUID(str(outbox_id)))
        return len(rows)

    async def _dispatch_one(self, workspace_id: UUID, outbox_id: UUID) -> None:
        try:
            async with self.database.session(workspace_id=workspace_id) as session:
                outbox = await session.scalar(
                    select(BusinessOutbox)
                    .where(BusinessOutbox.id == outbox_id)
                    .with_for_update()
                )
                if outbox is None or outbox.processed_at is not None:
                    return
                repository = BusinessTaskRepository(
                    session,
                    workspace_id=workspace_id,
                    actor_user_id=None,
                )
                task = await repository.require(outbox.business_task_id, for_update=True)
                if outbox.event_type == "SUBMIT_ALGORITHM_TASK":
                    if task.status == "CANCELLED":
                        outbox.processed_at = datetime.now(UTC)
                        return
                    request = SubmitAlgorithmTaskRequest.model_validate(outbox.payload)
                    if datetime.now(UTC) >= request.deadline_at:
                        await repository.fail_submission(
                            task,
                            code="SUBMISSION_TIMEOUT",
                            message="algorithm task could not be submitted before its deadline",
                        )
                        outbox.processed_at = datetime.now(UTC)
                        return
                    response = await self.client.submit(request)
                    await repository.accept_submission(task, response)
                elif outbox.event_type == "CANCEL_ALGORITHM_TASK":
                    algorithm_task_id = UUID(str(outbox.payload["algorithm_task_id"]))
                    cancel_request = CancelAlgorithmTaskRequest.model_validate(
                        outbox.payload["request"]
                    )
                    view = await self.client.cancel(
                        algorithm_task_id,
                        cancel_request,
                        workspace_id=str(workspace_id),
                        business_task_id=str(task.id),
                    )
                    await repository.reconcile(task, view)
                elif outbox.event_type == "SIGNAL_ALGORITHM_TASK":
                    algorithm_task_id = UUID(str(outbox.payload["algorithm_task_id"]))
                    signal_request = AlgorithmTaskSignal.model_validate(
                        outbox.payload["request"]
                    )
                    view = await self.client.signal(
                        algorithm_task_id,
                        signal_request,
                        workspace_id=str(workspace_id),
                        business_task_id=str(task.id),
                    )
                    await repository.reconcile(task, view)
                else:
                    raise ValueError(f"unknown business outbox event: {outbox.event_type}")
                outbox.processed_at = datetime.now(UTC)
                outbox.locked_until = None
                outbox.last_error = None
        except (httpx.HTTPError, OSError, TimeoutError) as exc:
            await self._reschedule(workspace_id, outbox_id, exc)
        except Exception as exc:
            LOGGER.exception("business outbox %s failed", outbox_id)
            await self._reschedule(workspace_id, outbox_id, exc)

    async def _reschedule(
        self,
        workspace_id: UUID,
        outbox_id: UUID,
        exc: Exception,
    ) -> None:
        async with self.database.session(workspace_id=workspace_id) as session:
            outbox = await session.scalar(
                select(BusinessOutbox)
                .where(BusinessOutbox.id == outbox_id)
                .with_for_update()
            )
            if outbox is None or outbox.processed_at is not None:
                return
            outbox.attempts += 1
            delay = min(60.0, float(2 ** min(outbox.attempts - 1, 6)))
            outbox.next_attempt_at = datetime.now(UTC) + timedelta(seconds=delay)
            outbox.locked_until = None
            outbox.last_error = f"{type(exc).__name__}: {str(exc)[:1000]}"


class BusinessTaskReconciler:
    def __init__(
        self,
        *,
        database: Database,
        client: AlgorithmClient,
        settings: Settings,
    ) -> None:
        self.database = database
        self.client = client
        self.settings = settings

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self.reconcile_batch()
            try:
                await asyncio.wait_for(
                    stop.wait(),
                    timeout=self.settings.task_reconcile_interval_seconds,
                )
            except TimeoutError:
                pass

    async def reconcile_batch(self) -> int:
        stale_before = datetime.now(UTC) - timedelta(
            seconds=self.settings.task_reconcile_interval_seconds
        )
        async with self.database.session() as session:
            rows = (
                await session.execute(
                    text("SELECT * FROM tasks.reconcilable_business_tasks(:stale_before)"),
                    {"stale_before": stale_before},
                )
            ).all()
        for workspace_id, task_id in rows:
            await self._reconcile_one(UUID(str(workspace_id)), UUID(str(task_id)))
        return len(rows)

    async def _reconcile_one(self, workspace_id: UUID, task_id: UUID) -> None:
        async with self.database.session(workspace_id=workspace_id) as session:
            repository = BusinessTaskRepository(
                session,
                workspace_id=workspace_id,
                actor_user_id=None,
            )
            task = await repository.require(task_id, for_update=True)
            attempt = await repository.current_attempt(task, for_update=True)
            if attempt.algorithm_task_id is None:
                return
            algorithm_task_id = attempt.algorithm_task_id
            request_id = str(attempt.request_id)
            submission = SubmitAlgorithmTaskRequest(
                workspace_id=str(workspace_id),
                business_task_id=str(task.id),
                request_id=request_id,
                task_type=task.task_type,
                payload=task.input,
                deadline_at=task.deadline_at,
                trace_id=task.trace_id,
            )
        try:
            view = await self.client.get(
                algorithm_task_id,
                workspace_id=str(workspace_id),
                business_task_id=str(task_id),
                request_id=request_id,
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                LOGGER.warning(
                    "algorithm reconciliation failed for business task %s",
                    task_id,
                )
                return
            try:
                accepted = await self.client.submit(submission)
            except httpx.HTTPError:
                LOGGER.warning(
                    "algorithm resubmission failed for business task %s",
                    task_id,
                )
                return
            async with self.database.session(workspace_id=workspace_id) as session:
                repository = BusinessTaskRepository(
                    session,
                    workspace_id=workspace_id,
                    actor_user_id=None,
                )
                task = await repository.require(task_id, for_update=True)
                await repository.accept_submission(task, accepted)
            return
        except httpx.HTTPError:
            LOGGER.warning("algorithm reconciliation failed for business task %s", task_id)
            return
        async with self.database.session(workspace_id=workspace_id) as session:
            repository = BusinessTaskRepository(
                session,
                workspace_id=workspace_id,
                actor_user_id=None,
            )
            task = await repository.require(task_id, for_update=True)
            await repository.reconcile(task, view)
