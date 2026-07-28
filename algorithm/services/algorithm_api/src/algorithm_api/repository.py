from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from agent_contracts import (
    AlgorithmTaskCallback,
    AlgorithmTaskError,
    AlgorithmTaskSignal,
    AlgorithmTaskStatus,
    AlgorithmTaskView,
    CancelAlgorithmTaskRequest,
    SubmitAlgorithmTaskRequest,
    SubmitAlgorithmTaskResponse,
    content_sha256,
)
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from algorithm_api.errors import AlgorithmTaskConflict, AlgorithmTaskNotFound
from algorithm_api.models import (
    AlgorithmOutbox,
    AlgorithmTask,
    AlgorithmTaskAttempt,
    AlgorithmTaskEvent,
    AlgorithmTaskStep,
)

TERMINAL_STATUSES = frozenset(
    {
        AlgorithmTaskStatus.SUCCEEDED,
        AlgorithmTaskStatus.FAILED,
        AlgorithmTaskStatus.TIMEOUT,
        AlgorithmTaskStatus.CANCELLED,
    }
)


class AlgorithmTaskRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def submit(
        self,
        request: SubmitAlgorithmTaskRequest,
    ) -> tuple[AlgorithmTask, bool]:
        payload = request.payload.model_dump(mode="json")
        payload_sha256 = content_sha256(payload)
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:idempotency_scope, 0))"),
            {"idempotency_scope": f"algorithm-task:{request.request_id}"},
        )
        existing = await self.session.scalar(
            select(AlgorithmTask).where(AlgorithmTask.request_id == request.request_id)
        )
        if existing is not None:
            if (
                existing.payload_sha256 != payload_sha256
                or existing.workspace_id != request.workspace_id
                or existing.business_task_id != request.business_task_id
                or existing.task_type != request.task_type
            ):
                raise AlgorithmTaskConflict("request_id was already used with a different payload")
            return existing, False
        task = AlgorithmTask(
            workspace_id=request.workspace_id,
            business_task_id=request.business_task_id,
            request_id=request.request_id,
            task_type=request.task_type,
            status=AlgorithmTaskStatus.QUEUED,
            payload=payload,
            payload_sha256=payload_sha256,
            artifacts=[],
            priority=request.priority,
            max_attempts=request.max_attempts,
            deadline_at=request.deadline_at,
            trace_id=request.trace_id,
            checkpoint={},
        )
        self.session.add(task)
        await self.session.flush()
        await self._append_event(task, "algorithm_task.queued")
        self._enqueue(task)
        return task, True

    async def require(
        self,
        task_id: UUID,
        *,
        for_update: bool = False,
    ) -> AlgorithmTask:
        statement = select(AlgorithmTask).where(AlgorithmTask.id == task_id)
        if for_update:
            statement = statement.with_for_update()
        task = await self.session.scalar(statement)
        if task is None:
            raise AlgorithmTaskNotFound(f"algorithm task not found: {task_id}")
        return task

    async def cancel(
        self,
        task: AlgorithmTask,
        request: CancelAlgorithmTaskRequest,
    ) -> AlgorithmTask:
        del request
        current = AlgorithmTaskStatus(task.status)
        if current in TERMINAL_STATUSES:
            return task
        task.cancel_requested_at = datetime.now(UTC)
        task.status = AlgorithmTaskStatus.CANCELLED
        task.wait_reason = None
        task.version += 1
        await self._finish_current_attempt(task, AlgorithmTaskStatus.CANCELLED)
        await self._append_event(task, "algorithm_task.cancelled")
        return task

    async def signal(
        self,
        task: AlgorithmTask,
        signal: AlgorithmTaskSignal,
    ) -> AlgorithmTask:
        if task.wait_reason != "approval":
            raise AlgorithmTaskConflict("algorithm task is not waiting for approval")
        checkpoint = dict(task.checkpoint)
        pending = checkpoint.get("pending_approval")
        if not isinstance(pending, dict):
            raise AlgorithmTaskConflict("approval checkpoint is missing")
        decision = str(signal.payload.get("decision") or "")
        if decision == "approve":
            approved = {str(item) for item in checkpoint.get("approved_nodes", []) if str(item)}
            approved.add(str(pending["node_id"]))
            checkpoint["approved_nodes"] = sorted(approved)
            checkpoint.pop("pending_approval", None)
            task.checkpoint = checkpoint
            task.wait_reason = None
            task.status = AlgorithmTaskStatus.QUEUED
            task.next_retry_at = None
            task.version += 1
            await self._append_event(task, "algorithm_task.approval_resolved")
            self._enqueue(task)
            return task
        if decision == "reject":
            task.status = AlgorithmTaskStatus.CANCELLED
            task.wait_reason = None
            task.checkpoint = checkpoint
            task.version += 1
            await self._append_event(task, "algorithm_task.approval_rejected")
            return task
        raise AlgorithmTaskConflict("approval signal decision must be approve or reject")

    async def claim(
        self,
        task_id: UUID,
        *,
        worker_id: str,
        lease_seconds: int,
    ) -> AlgorithmTask | None:
        task = await self.require(task_id, for_update=True)
        now = datetime.now(UTC)
        current = AlgorithmTaskStatus(task.status)
        if current not in {AlgorithmTaskStatus.QUEUED, AlgorithmTaskStatus.RETRYING}:
            return None
        if task.next_retry_at is not None and task.next_retry_at > now:
            return None
        if task.deadline_at <= now:
            task.status = AlgorithmTaskStatus.TIMEOUT
            task.error = AlgorithmTaskError(
                code="TASK_TIMEOUT",
                message="algorithm task deadline elapsed before execution",
                retryable=False,
            ).model_dump(mode="json")
            await self._append_event(task, "algorithm_task.timeout")
            return None
        task.status = AlgorithmTaskStatus.RUNNING
        task.attempt_count += 1
        task.next_retry_at = None
        task.version += 1
        lease_expires_at = now + timedelta(seconds=lease_seconds)
        self.session.add(
            AlgorithmTaskAttempt(
                task_id=task.id,
                attempt_no=task.attempt_count,
                worker_id=worker_id,
                status=AlgorithmTaskStatus.RUNNING,
                lease_expires_at=lease_expires_at,
                heartbeat_at=now,
                started_at=now,
                metrics={},
            )
        )
        await self._append_event(task, "algorithm_task.running")
        return task

    async def heartbeat(
        self,
        task_id: UUID,
        *,
        attempt_no: int,
        worker_id: str,
        lease_seconds: int,
    ) -> bool:
        attempt = await self.session.scalar(
            select(AlgorithmTaskAttempt)
            .where(
                AlgorithmTaskAttempt.task_id == task_id,
                AlgorithmTaskAttempt.attempt_no == attempt_no,
                AlgorithmTaskAttempt.worker_id == worker_id,
                AlgorithmTaskAttempt.status == AlgorithmTaskStatus.RUNNING,
            )
            .with_for_update()
        )
        if attempt is None:
            return False
        now = datetime.now(UTC)
        attempt.heartbeat_at = now
        attempt.lease_expires_at = now + timedelta(seconds=lease_seconds)
        return True

    async def start_step(
        self,
        task_id: UUID,
        *,
        node_id: str,
        capability_id: str,
        capability_version: str,
        input: dict[str, object],
    ) -> None:
        step = await self.session.scalar(
            select(AlgorithmTaskStep)
            .where(
                AlgorithmTaskStep.task_id == task_id,
                AlgorithmTaskStep.node_id == node_id,
            )
            .with_for_update()
        )
        if step is None:
            step = AlgorithmTaskStep(
                task_id=task_id,
                node_id=node_id,
                capability_id=capability_id,
                capability_version=capability_version,
                status=AlgorithmTaskStatus.RUNNING,
                input=input,
                attempt_count=1,
            )
            self.session.add(step)
        else:
            step.capability_id = capability_id
            step.capability_version = capability_version
            step.status = AlgorithmTaskStatus.RUNNING
            step.input = input
            step.output = None
            step.error = None
            step.attempt_count += 1
        task = await self.require(task_id)
        await self._append_event(
            task,
            "workflow.step",
            payload={
                "node_id": node_id,
                "capability_id": capability_id,
                "capability_version": capability_version,
                "phase": "started",
            },
        )

    async def succeed_step(
        self,
        task_id: UUID,
        *,
        node_id: str,
        output: dict[str, object],
    ) -> None:
        step = await self._require_step(task_id, node_id)
        step.status = AlgorithmTaskStatus.SUCCEEDED
        step.output = output
        step.error = None
        task = await self.require(task_id)
        await self._append_event(
            task,
            "workflow.step",
            payload={
                "node_id": node_id,
                "capability_id": step.capability_id,
                "capability_version": step.capability_version,
                "phase": "succeeded",
            },
        )

    async def fail_step(
        self,
        task_id: UUID,
        *,
        node_id: str,
        error: AlgorithmTaskError,
    ) -> None:
        step = await self._require_step(task_id, node_id)
        step.status = AlgorithmTaskStatus.FAILED
        step.error = error.model_dump(mode="json")
        task = await self.require(task_id)
        await self._append_event(
            task,
            "workflow.step",
            payload={
                "node_id": node_id,
                "capability_id": step.capability_id,
                "capability_version": step.capability_version,
                "phase": "failed",
            },
        )

    async def record_planning_stage(
        self,
        task_id: UUID,
        *,
        stage: str,
        status: str,
        summary: str,
        metrics: dict[str, int | float] | None = None,
    ) -> None:
        """Persist a safe, streaming progress update for design-time planning."""

        task = await self.require(task_id)
        await self._append_event(
            task,
            "planning.stage",
            payload={
                "stage": stage,
                "status": status,
                "summary": summary,
                "metrics": metrics or {},
            },
        )

    async def _require_step(
        self,
        task_id: UUID,
        node_id: str,
    ) -> AlgorithmTaskStep:
        step = await self.session.scalar(
            select(AlgorithmTaskStep)
            .where(
                AlgorithmTaskStep.task_id == task_id,
                AlgorithmTaskStep.node_id == node_id,
            )
            .with_for_update()
        )
        if step is None:
            raise AlgorithmTaskConflict(f"algorithm task step not found: {node_id}")
        return step

    async def succeed(
        self,
        task: AlgorithmTask,
        *,
        result: dict[str, object],
        metrics: dict[str, float],
        artifacts: list[dict[str, object]] | None = None,
    ) -> None:
        if AlgorithmTaskStatus(task.status) is AlgorithmTaskStatus.CANCELLED:
            return
        if AlgorithmTaskStatus(task.status) is not AlgorithmTaskStatus.RUNNING:
            raise AlgorithmTaskConflict("only a running task can succeed")
        task.status = AlgorithmTaskStatus.SUCCEEDED
        task.result = result
        task.artifacts = artifacts or []
        task.error = None
        task.version += 1
        await self._finish_current_attempt(
            task,
            AlgorithmTaskStatus.SUCCEEDED,
            metrics=metrics,
        )
        await self._append_event(task, "algorithm_task.succeeded")

    async def fail(
        self,
        task: AlgorithmTask,
        *,
        error: AlgorithmTaskError,
        retryable: bool,
    ) -> None:
        if AlgorithmTaskStatus(task.status) is AlgorithmTaskStatus.CANCELLED:
            return
        now = datetime.now(UTC)
        await self._finish_current_attempt(
            task,
            AlgorithmTaskStatus.FAILED,
            error=error.model_dump(mode="json"),
        )
        can_retry = retryable and task.attempt_count < task.max_attempts and now < task.deadline_at
        if can_retry:
            task.status = AlgorithmTaskStatus.RETRYING
            delay = min(60.0, float(5 * (2 ** max(task.attempt_count - 1, 0))))
            task.next_retry_at = now + timedelta(seconds=delay)
            task.error = error.model_dump(mode="json")
            task.version += 1
            await self._append_event(task, "algorithm_task.retrying")
            self._enqueue(task, available_at=task.next_retry_at)
            return
        task.status = (
            AlgorithmTaskStatus.TIMEOUT
            if now >= task.deadline_at or error.code == "TASK_TIMEOUT"
            else AlgorithmTaskStatus.FAILED
        )
        task.error = error.model_dump(mode="json")
        task.version += 1
        await self._append_event(task, f"algorithm_task.{task.status.lower()}")

    async def wait_for_approval(
        self,
        task: AlgorithmTask,
        *,
        node_id: str,
        required_role: str,
    ) -> None:
        checkpoint = dict(task.checkpoint)
        checkpoint["pending_approval"] = {
            "node_id": node_id,
            "required_role": required_role,
        }
        task.checkpoint = checkpoint
        task.wait_reason = "approval"
        task.version += 1
        await self._finish_current_attempt(task, "WAITING_APPROVAL")
        await self._append_event(
            task,
            "approval_required",
            payload={
                "node_id": node_id,
                "required_role": required_role,
            },
        )

    async def recover_expired_leases(self) -> int:
        now = datetime.now(UTC)
        attempts = list(
            (
                await self.session.scalars(
                    select(AlgorithmTaskAttempt)
                    .where(
                        AlgorithmTaskAttempt.status == AlgorithmTaskStatus.RUNNING,
                        AlgorithmTaskAttempt.lease_expires_at < now,
                    )
                    .with_for_update(skip_locked=True)
                    .limit(20)
                )
            ).all()
        )
        recovered = 0
        for attempt in attempts:
            task = await self.require(attempt.task_id, for_update=True)
            if (
                AlgorithmTaskStatus(task.status) is not AlgorithmTaskStatus.RUNNING
                or task.wait_reason is not None
                or attempt.attempt_no != task.attempt_count
            ):
                continue
            error = AlgorithmTaskError(
                code="WORKER_LEASE_EXPIRED",
                message="algorithm worker stopped heartbeating",
                retryable=True,
            )
            await self.fail(task, error=error, retryable=True)
            recovered += 1
        return recovered

    async def _finish_current_attempt(
        self,
        task: AlgorithmTask,
        status: AlgorithmTaskStatus | str,
        *,
        error: dict[str, object] | None = None,
        metrics: dict[str, float] | None = None,
    ) -> None:
        if task.attempt_count == 0:
            return
        attempt = await self.session.scalar(
            select(AlgorithmTaskAttempt)
            .where(
                AlgorithmTaskAttempt.task_id == task.id,
                AlgorithmTaskAttempt.attempt_no == task.attempt_count,
            )
            .with_for_update()
        )
        if attempt is None or attempt.finished_at is not None:
            return
        attempt.status = str(status)
        attempt.finished_at = datetime.now(UTC)
        attempt.error = error
        attempt.metrics = metrics or {}

    async def _append_event(
        self,
        task: AlgorithmTask,
        event_type: str,
        *,
        payload: dict[str, object] | None = None,
    ) -> AlgorithmTaskEvent:
        seq = await self.session.scalar(
            select(func.coalesce(func.max(AlgorithmTaskEvent.seq), 0)).where(
                AlgorithmTaskEvent.task_id == task.id
            )
        )
        event = AlgorithmTaskEvent(
            id=uuid4(),
            task_id=task.id,
            schema_version="algorithm-task.event.v1",
            seq=int(seq or 0) + 1,
            request_id=task.request_id,
            trace_id=task.trace_id,
            event_type=event_type,
            status=task.status,
            payload=payload or {},
        )
        self.session.add(event)
        steps = []
        if task.status in {
            AlgorithmTaskStatus.SUCCEEDED,
            AlgorithmTaskStatus.FAILED,
            AlgorithmTaskStatus.TIMEOUT,
            AlgorithmTaskStatus.CANCELLED,
        }:
            records = await self.session.scalars(
                select(AlgorithmTaskStep)
                .where(AlgorithmTaskStep.task_id == task.id)
                .order_by(AlgorithmTaskStep.created_at, AlgorithmTaskStep.id)
            )
            steps = [
                {
                    "sequence": index,
                    "node_id": step.node_id,
                    "capability_id": step.capability_id,
                    "capability_version": step.capability_version,
                    "status": step.status,
                    "input": step.input,
                    "output": step.output,
                    "error": step.error,
                    "started_at": step.created_at,
                    "updated_at": step.updated_at,
                }
                for index, step in enumerate(records, start=1)
            ]
        callback = AlgorithmTaskCallback(
            event_id=str(event.id),
            event_seq=event.seq,
            algorithm_task_id=str(task.id),
            workspace_id=task.workspace_id,
            business_task_id=task.business_task_id,
            request_id=task.request_id,
            status=task.status,
            result=task.result,
            steps=steps,
            artifacts=task.artifacts,
            error=task.error,
            event_type=event_type,
            payload=payload or {},
            trace_id=task.trace_id,
            occurred_at=datetime.now(UTC),
        )
        self.session.add(
            AlgorithmOutbox(
                task_id=task.id,
                event_type="CALLBACK",
                payload=callback.model_dump(mode="json"),
            )
        )
        return event

    def _enqueue(
        self,
        task: AlgorithmTask,
        *,
        available_at: datetime | None = None,
    ) -> None:
        self.session.add(
            AlgorithmOutbox(
                task_id=task.id,
                event_type="ENQUEUE_TASK",
                payload={"algorithm_task_id": str(task.id)},
                next_attempt_at=available_at or datetime.now(UTC),
            )
        )


def submission_response(task: AlgorithmTask) -> SubmitAlgorithmTaskResponse:
    return SubmitAlgorithmTaskResponse(
        algorithm_task_id=str(task.id),
        status=task.status,
        request_id=task.request_id,
        accepted_at=task.created_at,
    )


def algorithm_task_view(task: AlgorithmTask) -> AlgorithmTaskView:
    return AlgorithmTaskView(
        algorithm_task_id=str(task.id),
        workspace_id=task.workspace_id,
        business_task_id=task.business_task_id,
        request_id=task.request_id,
        task_type=task.task_type,
        status=task.status,
        attempt_count=task.attempt_count,
        result=task.result,
        artifacts=task.artifacts,
        error=task.error,
        wait_reason=task.wait_reason,
        trace_id=task.trace_id,
        deadline_at=task.deadline_at,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )
