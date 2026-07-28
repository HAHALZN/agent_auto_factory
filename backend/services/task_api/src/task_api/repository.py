from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4, uuid5

from agent_contracts import (
    AlgorithmTaskCallback,
    AlgorithmTaskError,
    AlgorithmTaskSignal,
    AlgorithmTaskStatus,
    AlgorithmTaskView,
    BusinessTaskEventView,
    BusinessTaskStatus,
    BusinessTaskView,
    CancelAlgorithmTaskRequest,
    CreateBusinessTaskRequest,
    SubmitAlgorithmTaskRequest,
    SubmitAlgorithmTaskResponse,
    content_sha256,
)
from agent_sdk.db.models import (
    AlgorithmCallbackInbox,
    BusinessOutbox,
    BusinessTask,
    BusinessTaskAttempt,
    BusinessTaskEvent,
)
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from task_api.errors import InvalidTaskTransition, TaskConflict, TaskNotFound
from task_api.projector import BusinessDomainProjector
from task_api.state_machine import (
    TERMINAL_BUSINESS_STATUSES,
    can_transition,
    map_algorithm_status,
)


class BusinessTaskRepository:
    def __init__(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        actor_user_id: UUID | None,
    ) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.actor_user_id = actor_user_id

    async def create(
        self,
        request: CreateBusinessTaskRequest,
        *,
        client_idempotency_key: str,
        default_timeout_seconds: int,
    ) -> BusinessTask:
        input_payload = request.payload.model_dump(mode="json")
        input_sha256 = content_sha256(input_payload)
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:idempotency_scope, 0))"),
            {"idempotency_scope": (f"business-task:{self.workspace_id}:{client_idempotency_key}")},
        )
        existing = await self.session.scalar(
            select(BusinessTask).where(
                BusinessTask.workspace_id == self.workspace_id,
                BusinessTask.client_idempotency_key == client_idempotency_key,
            )
        )
        if existing is not None:
            if (
                existing.input_sha256 != input_sha256
                or existing.task_type != request.task_type
                or existing.domain_type != request.domain_type
                or existing.domain_id != request.domain_id
            ):
                raise TaskConflict("Idempotency-Key was already used for different task input")
            return existing

        now = datetime.now(UTC)
        deadline_at = request.deadline_at or now + timedelta(seconds=default_timeout_seconds)
        if deadline_at <= now:
            raise TaskConflict("deadline_at must be in the future")
        if self.actor_user_id is None:
            raise TaskConflict("business tasks require an authenticated actor")
        task_id = uuid4()
        request_id = uuid5(task_id, "attempt:1")
        trace_id = str(uuid4())
        task = BusinessTask(
            id=task_id,
            workspace_id=self.workspace_id,
            created_by=self.actor_user_id,
            task_type=request.task_type,
            domain_type=request.domain_type,
            domain_id=request.domain_id,
            status=BusinessTaskStatus.CREATED,
            input=input_payload,
            input_sha256=input_sha256,
            result_artifacts=[],
            current_attempt_no=1,
            client_idempotency_key=client_idempotency_key,
            trace_id=trace_id,
            deadline_at=deadline_at,
        )
        self.session.add(task)
        await self.session.flush()
        await BusinessDomainProjector(self.session).bind(task)
        submission = SubmitAlgorithmTaskRequest(
            workspace_id=str(self.workspace_id),
            business_task_id=str(task.id),
            request_id=str(request_id),
            task_type=request.task_type,
            payload=request.payload,
            deadline_at=deadline_at,
            trace_id=trace_id,
        )
        attempt = BusinessTaskAttempt(
            workspace_id=self.workspace_id,
            business_task_id=task.id,
            attempt_no=1,
            request_id=request_id,
            request_sha256=content_sha256(submission),
            last_event_seq=0,
        )
        self.session.add(attempt)
        await self.session.flush()
        await self._append_event(task, "business_task.created", previous_status=None)
        await self._transition(task, BusinessTaskStatus.SUBMITTING, "business_task.submitting")
        self.session.add(
            BusinessOutbox(
                workspace_id=self.workspace_id,
                business_task_id=task.id,
                event_type="SUBMIT_ALGORITHM_TASK",
                payload=submission.model_dump(mode="json"),
            )
        )
        return task

    async def require(self, task_id: UUID, *, for_update: bool = False) -> BusinessTask:
        statement = select(BusinessTask).where(
            BusinessTask.id == task_id,
            BusinessTask.workspace_id == self.workspace_id,
        )
        if for_update:
            statement = statement.with_for_update()
        task = await self.session.scalar(statement)
        if task is None:
            raise TaskNotFound(f"business task not found: {task_id}")
        return task

    async def current_attempt(
        self,
        task: BusinessTask,
        *,
        for_update: bool = False,
    ) -> BusinessTaskAttempt:
        statement = select(BusinessTaskAttempt).where(
            BusinessTaskAttempt.business_task_id == task.id,
            BusinessTaskAttempt.attempt_no == task.current_attempt_no,
        )
        if for_update:
            statement = statement.with_for_update()
        attempt = await self.session.scalar(statement)
        if attempt is None:
            raise TaskConflict("business task has no current attempt")
        return attempt

    async def cancel(self, task: BusinessTask, *, reason: str) -> BusinessTask:
        current = BusinessTaskStatus(task.status)
        if current in TERMINAL_BUSINESS_STATUSES:
            return task
        now = datetime.now(UTC)
        task.cancel_requested_at = now
        attempt = await self.current_attempt(task, for_update=True)
        if attempt.algorithm_task_id is None:
            await self._transition(
                task,
                BusinessTaskStatus.CANCELLED,
                "business_task.cancelled_before_submission",
                payload={"reason": reason},
            )
            return task
        cancel_request = CancelAlgorithmTaskRequest(
            request_id=str(uuid5(task.id, f"cancel:{task.current_attempt_no}")),
            reason=reason,
        )
        self.session.add(
            BusinessOutbox(
                workspace_id=self.workspace_id,
                business_task_id=task.id,
                event_type="CANCEL_ALGORITHM_TASK",
                payload={
                    "algorithm_task_id": str(attempt.algorithm_task_id),
                    "request": cancel_request.model_dump(mode="json"),
                },
            )
        )
        await self._append_event(
            task,
            "business_task.cancellation_requested",
            previous_status=current,
            payload={"reason": reason},
        )
        return task

    async def retry(
        self,
        task: BusinessTask,
        *,
        idempotency_key: str,
        default_timeout_seconds: int,
    ) -> BusinessTask:
        current = BusinessTaskStatus(task.status)
        if current not in {BusinessTaskStatus.FAILED, BusinessTaskStatus.CANCELLED}:
            raise InvalidTaskTransition(f"cannot retry task while status is {current}")
        next_attempt_no = task.current_attempt_no + 1
        request_id = uuid5(task.id, f"retry:{idempotency_key}")
        existing = await self.session.scalar(
            select(BusinessTaskAttempt).where(BusinessTaskAttempt.request_id == request_id)
        )
        if existing is not None:
            return task
        task.current_attempt_no = next_attempt_no
        task.deadline_at = datetime.now(UTC) + timedelta(seconds=default_timeout_seconds)
        task.cancel_requested_at = None
        task.result = None
        task.result_artifacts = []
        task.error = None
        task.version += 1
        payload = dict(task.input)
        submission = SubmitAlgorithmTaskRequest(
            workspace_id=str(self.workspace_id),
            business_task_id=str(task.id),
            request_id=str(request_id),
            task_type=task.task_type,
            payload=payload,
            deadline_at=task.deadline_at,
            trace_id=task.trace_id,
        )
        self.session.add(
            BusinessTaskAttempt(
                workspace_id=self.workspace_id,
                business_task_id=task.id,
                attempt_no=next_attempt_no,
                request_id=request_id,
                request_sha256=content_sha256(submission),
                last_event_seq=0,
            )
        )
        self.session.add(
            BusinessOutbox(
                workspace_id=self.workspace_id,
                business_task_id=task.id,
                event_type="SUBMIT_ALGORITHM_TASK",
                payload=submission.model_dump(mode="json"),
            )
        )
        await self._transition(task, BusinessTaskStatus.SUBMITTING, "business_task.retried")
        return task

    async def signal_approval(
        self,
        task: BusinessTask,
        *,
        decision: str,
        comment: str,
    ) -> None:
        attempt = await self.current_attempt(task, for_update=True)
        if attempt.algorithm_task_id is None:
            raise TaskConflict("business task has no algorithm task to signal")
        signal = AlgorithmTaskSignal(
            request_id=str(
                uuid5(
                    task.id,
                    f"approval:{task.current_attempt_no}:{decision}",
                )
            ),
            signal="approval_resolved",
            payload={"decision": decision, "comment": comment},
        )
        self.session.add(
            BusinessOutbox(
                workspace_id=self.workspace_id,
                business_task_id=task.id,
                event_type="SIGNAL_ALGORITHM_TASK",
                payload={
                    "algorithm_task_id": str(attempt.algorithm_task_id),
                    "request": signal.model_dump(mode="json"),
                },
            )
        )
        await self._append_event(
            task,
            "business_task.approval_resolved",
            previous_status=BusinessTaskStatus(task.status),
            payload={"decision": decision},
        )

    async def accept_submission(
        self,
        task: BusinessTask,
        response: SubmitAlgorithmTaskResponse,
    ) -> None:
        attempt = await self.current_attempt(task, for_update=True)
        if str(attempt.request_id) != response.request_id:
            return
        if attempt.algorithm_task_id is not None and str(attempt.algorithm_task_id) != (
            response.algorithm_task_id
        ):
            raise TaskConflict("algorithm service changed task id for an existing request")
        attempt.algorithm_task_id = UUID(response.algorithm_task_id)
        attempt.algorithm_status = response.status
        attempt.submitted_at = response.accepted_at
        attempt.last_synced_at = datetime.now(UTC)
        if BusinessTaskStatus(task.status) is BusinessTaskStatus.SUBMITTING:
            await self._transition(
                task,
                BusinessTaskStatus.PROCESSING,
                "business_task.algorithm_accepted",
            )

    async def fail_submission(
        self,
        task: BusinessTask,
        *,
        code: str,
        message: str,
    ) -> None:
        if BusinessTaskStatus(task.status) is not BusinessTaskStatus.SUBMITTING:
            return
        error = AlgorithmTaskError(code=code, message=message, retryable=False)
        task.error = error.model_dump(mode="json")
        attempt = await self.current_attempt(task, for_update=True)
        attempt.error = task.error
        attempt.completed_at = datetime.now(UTC)
        await self._transition(
            task,
            BusinessTaskStatus.FAILED,
            "business_task.submission_failed",
            payload={"code": code},
        )

    async def apply_callback(
        self,
        callback: AlgorithmTaskCallback,
    ) -> BusinessTask:
        payload = callback.model_dump(mode="json")
        payload_sha256 = content_sha256(payload)
        event_id = UUID(callback.event_id)
        existing = await self.session.scalar(
            select(AlgorithmCallbackInbox).where(AlgorithmCallbackInbox.event_id == event_id)
        )
        if existing is not None:
            if existing.payload_sha256 != payload_sha256:
                raise TaskConflict("callback event_id was reused with different content")
            return await self.require(UUID(callback.business_task_id))

        task = await self.require(UUID(callback.business_task_id), for_update=True)
        inbox = AlgorithmCallbackInbox(
            workspace_id=self.workspace_id,
            business_task_id=task.id,
            algorithm_task_id=UUID(callback.algorithm_task_id),
            event_id=event_id,
            event_seq=callback.event_seq,
            payload_sha256=payload_sha256,
            payload=payload,
        )
        self.session.add(inbox)
        attempt = await self.current_attempt(task, for_update=True)
        if (
            attempt.algorithm_task_id != UUID(callback.algorithm_task_id)
            or str(attempt.request_id) != callback.request_id
            or callback.event_seq <= attempt.last_event_seq
        ):
            inbox.processed_at = datetime.now(UTC)
            return task
        attempt.last_event_seq = callback.event_seq
        result = callback.result
        if task.domain_type == "build_sandbox" and callback.steps:
            result = {
                "output": callback.result or {},
                "steps": [item.model_dump(mode="json") for item in callback.steps],
            }
        changed = await self._apply_algorithm_result(
            task=task,
            attempt=attempt,
            status=callback.status,
            result=result,
            artifacts=[item.model_dump(mode="json") for item in callback.artifacts],
            error=callback.error,
        )
        stream_event = _callback_stream_event(callback)
        if stream_event is not None:
            await self._append_event(
                task,
                "business_task.stream_event",
                previous_status=None,
                payload={"stream_event": stream_event},
            )
        for artifact in callback.artifacts:
            await self._append_event(
                task,
                "business_task.artifact_available",
                previous_status=None,
                payload={
                    "stream_event": {
                        "event_type": "artifact.available",
                        "display": {
                            "title": "已生成产物",
                            "summary": artifact.filename,
                            "status": "available",
                        },
                        "payload": {
                            "artifact_id": artifact.artifact_id,
                            "filename": artifact.filename,
                            "content_type": artifact.content_type,
                        },
                    }
                },
            )
        if callback.event_type == "approval_required":
            await BusinessDomainProjector(self.session).project_approval(
                task,
                node_id=str(callback.payload.get("node_id") or ""),
                required_role=str(callback.payload.get("required_role") or "Reviewer"),
            )
        if changed and BusinessTaskStatus(task.status) in TERMINAL_BUSINESS_STATUSES:
            await BusinessDomainProjector(self.session).project_terminal(task)
        inbox.processed_at = datetime.now(UTC)
        return task

    async def reconcile(
        self,
        task: BusinessTask,
        view: AlgorithmTaskView,
    ) -> BusinessTask:
        attempt = await self.current_attempt(task, for_update=True)
        if (
            attempt.algorithm_task_id != UUID(view.algorithm_task_id)
            or str(attempt.request_id) != view.request_id
        ):
            return task
        changed = await self._apply_algorithm_result(
            task=task,
            attempt=attempt,
            status=view.status,
            result=view.result,
            artifacts=[item.model_dump(mode="json") for item in view.artifacts],
            error=view.error,
        )
        if changed and BusinessTaskStatus(task.status) in TERMINAL_BUSINESS_STATUSES:
            await BusinessDomainProjector(self.session).project_terminal(task)
        return task

    async def _apply_algorithm_result(
        self,
        *,
        task: BusinessTask,
        attempt: BusinessTaskAttempt,
        status: AlgorithmTaskStatus,
        result: dict[str, object] | None,
        artifacts: list[dict[str, object]],
        error: AlgorithmTaskError | None,
    ) -> bool:
        attempt.algorithm_status = status
        attempt.last_synced_at = datetime.now(UTC)
        target = map_algorithm_status(status)
        current = BusinessTaskStatus(task.status)
        if current in TERMINAL_BUSINESS_STATUSES and current is not target:
            return False
        if not can_transition(current, target):
            return False
        changed = target is not current
        if target is not current:
            task.status = target
            task.version += 1
            await self._append_event(
                task,
                f"business_task.algorithm_{status.value.lower()}",
                previous_status=current,
                payload={"algorithm_status": status.value},
            )
        if target is BusinessTaskStatus.SUCCEEDED:
            task.result = result or {}
            task.result_artifacts = artifacts
            task.error = None
            attempt.completed_at = datetime.now(UTC)
        elif target in {BusinessTaskStatus.FAILED, BusinessTaskStatus.CANCELLED}:
            task.error = error.model_dump(mode="json") if error else None
            attempt.error = task.error
            attempt.completed_at = datetime.now(UTC)
        return changed

    async def list_events(self, task: BusinessTask) -> list[BusinessTaskEvent]:
        result = await self.session.scalars(
            select(BusinessTaskEvent)
            .where(BusinessTaskEvent.business_task_id == task.id)
            .order_by(BusinessTaskEvent.seq)
        )
        return list(result)

    async def _transition(
        self,
        task: BusinessTask,
        target: BusinessTaskStatus,
        event_type: str,
        *,
        payload: dict[str, object] | None = None,
    ) -> None:
        current = BusinessTaskStatus(task.status)
        if not can_transition(current, target):
            raise InvalidTaskTransition(f"invalid business task transition: {current} -> {target}")
        task.status = target
        task.version += 1
        await self._append_event(
            task,
            event_type,
            previous_status=current,
            payload=payload,
        )

    async def _append_event(
        self,
        task: BusinessTask,
        event_type: str,
        *,
        previous_status: BusinessTaskStatus | None,
        payload: dict[str, object] | None = None,
    ) -> None:
        request_id = await self.session.scalar(
            select(BusinessTaskAttempt.request_id).where(
                BusinessTaskAttempt.business_task_id == task.id,
                BusinessTaskAttempt.attempt_no == task.current_attempt_no,
            )
        )
        if request_id is None:
            raise TaskConflict("business task event has no current request")
        seq = await self.session.scalar(
            select(func.coalesce(func.max(BusinessTaskEvent.seq), 0)).where(
                BusinessTaskEvent.business_task_id == task.id
            )
        )
        self.session.add(
            BusinessTaskEvent(
                workspace_id=self.workspace_id,
                business_task_id=task.id,
                schema_version="business-task.event.v1",
                seq=int(seq or 0) + 1,
                request_id=request_id,
                trace_id=task.trace_id,
                event_type=event_type,
                previous_status=previous_status,
                status=task.status,
                actor_user_id=self.actor_user_id,
                payload=payload or {},
            )
        )


def business_task_view(task: BusinessTask) -> BusinessTaskView:
    return BusinessTaskView(
        business_task_id=str(task.id),
        workspace_id=str(task.workspace_id),
        task_type=task.task_type,
        domain_type=task.domain_type,
        domain_id=task.domain_id,
        status=task.status,
        result=task.result,
        result_artifacts=task.result_artifacts,
        error=task.error,
        cancel_requested=task.cancel_requested_at is not None,
        current_attempt_no=task.current_attempt_no,
        trace_id=task.trace_id,
        deadline_at=task.deadline_at,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def business_task_event_view(event: BusinessTaskEvent) -> BusinessTaskEventView:
    return BusinessTaskEventView(
        schema_version=event.schema_version,
        event_id=str(event.id),
        seq=event.seq,
        request_id=str(event.request_id),
        trace_id=event.trace_id,
        event_type=event.event_type,
        previous_status=event.previous_status,
        status=event.status,
        occurred_at=event.occurred_at,
        payload=event.payload,
    )


def _callback_stream_event(callback: AlgorithmTaskCallback) -> dict[str, object] | None:
    if callback.event_type == "planning.stage":
        stage = str(callback.payload.get("stage") or "")
        status = str(callback.payload.get("status") or "")
        summary = str(callback.payload.get("summary") or "")
        if not stage or status not in {"running", "succeeded", "failed", "waiting_user"}:
            return None
        title = {
            "requirement_understanding": "理解需求",
            "capability_retrieval": "检索流程与能力",
            "goal_decomposition": "拆解业务目标",
            "candidate_synthesis": "生成候选流程",
            "graph_validation": "校验候选流程",
            "candidate_ready": "候选流程就绪",
        }.get(stage, "规划流程")
        metrics = callback.payload.get("metrics")
        safe_metrics = metrics if isinstance(metrics, dict) else {}
        return {
            "event_type": "task.lifecycle",
            "display": {
                "title": title,
                "summary": summary or "正在更新规划状态。",
                "status": status,
            },
            "payload": {
                "stage": stage,
                "status": status,
                "metrics": safe_metrics,
            },
        }
    if callback.event_type != "workflow.step":
        return None
    phase = str(callback.payload.get("phase") or "")
    node_id = str(callback.payload.get("node_id") or "")
    capability_id = str(callback.payload.get("capability_id") or "")
    if phase not in {"started", "succeeded", "failed"} or not node_id or not capability_id:
        return None
    summary = {
        "started": "节点开始执行。",
        "succeeded": "节点已完成。",
        "failed": "节点执行失败。",
    }[phase]
    return {
        "event_type": "workflow.step",
        "display": {
            "title": node_id,
            "summary": summary,
            "status": phase,
            "node_id": node_id,
            "capability_id": capability_id,
        },
        "payload": {
            "node_id": node_id,
            "capability_id": capability_id,
            "capability_version": str(callback.payload.get("capability_version") or ""),
            "phase": phase,
        },
    }
