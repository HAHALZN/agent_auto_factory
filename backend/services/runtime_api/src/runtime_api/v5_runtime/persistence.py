"""PostgreSQL adapter for the Snapshot-only V5 runtime domain engine."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    ActionExecution,
    CreateWorkflowRunV5Request,
    ExecutionPlanSnapshot,
    GovernanceDecision,
    HumanTaskSubmissionV5,
    HumanTaskV5,
    Invocation,
    ProcessCaptureEvent,
    ResourceRefV5,
    RuntimeEventV5,
    StageCheckpoint,
    SubmitHumanTaskV5Request,
    WorkflowRunV5View,
    content_sha256,
)
from agent_sdk.db.v5_models import (
    ActionExecutionRecord,
    ExecutionPlanSnapshotRecord,
    GovernanceDecisionRecord,
    HumanTaskSubmissionRecord,
    HumanTaskV5Record,
    InvocationRecord,
    ProcessCaptureEventRecord,
    RuntimeEventV5Record,
    StageCheckpointRecord,
    WorkflowReleaseRecordV5,
    WorkflowRunV5Record,
)
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from runtime_api.v5_runtime.engine import (
    RuntimeConflict,
    SnapshotIntegrityError,
    V5RuntimeEngine,
)


class V5RuntimeRepository:
    def __init__(self, session: AsyncSession, *, workspace_id: UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def create_run(
        self, request: CreateWorkflowRunV5Request, *, actor_id: UUID
    ) -> WorkflowRunV5View:
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {"lock_key": f"v5-run:{self.workspace_id}:{request.idempotency_key}"},
        )
        existing = await self.session.scalar(
            select(WorkflowRunV5Record).where(
                WorkflowRunV5Record.workspace_id == self.workspace_id,
                WorkflowRunV5Record.idempotency_key == request.idempotency_key,
            )
        )
        if existing is not None:
            release = await self._release(existing.release_id)
            snapshot_record = await self._snapshot(existing.snapshot_id)
            persisted_snapshot = ExecutionPlanSnapshot.model_validate(snapshot_record.content)
            if (
                request.workspace_id != existing.workspace_id
                or request.release_ref != _release_ref(release)
                or UUID(request.snapshot.id) != existing.snapshot_id
                or request.snapshot.content_sha256 != existing.snapshot_sha256
                or request.snapshot != persisted_snapshot
                or request.input != existing.input
            ):
                raise RuntimeConflict("IDEMPOTENCY_CONFLICT")
            engine = await self.load(existing.id)
            return engine.require_run(existing.id)
        release = await self._release(UUID(request.release_ref.id))
        snapshot_record = await self._snapshot(UUID(request.snapshot.id))
        if (
            request.workspace_id != self.workspace_id
            or request.release_ref != _release_ref(release)
            or snapshot_record.content_hash != request.snapshot.content_sha256
            or ExecutionPlanSnapshot.model_validate(snapshot_record.content) != request.snapshot
        ):
            raise SnapshotIntegrityError("release or Snapshot lock does not match persisted source")
        engine = V5RuntimeEngine()
        run = engine.create_run(request, actor_id=actor_id)
        await self.persist(
            engine,
            run.id,
            idempotency_key=request.idempotency_key,
            actor_id=actor_id,
        )
        return run

    async def load(self, run_id: UUID, *, for_update: bool = False) -> V5RuntimeEngine:
        statement = select(WorkflowRunV5Record).where(
            WorkflowRunV5Record.workspace_id == self.workspace_id,
            WorkflowRunV5Record.id == run_id,
        )
        if for_update:
            statement = statement.with_for_update()
        run_row = await self.session.scalar(statement)
        if run_row is None:
            raise KeyError("V5 Workflow Run not found")
        snapshot_row = await self._snapshot(run_row.snapshot_id)
        release_row = await self._release(run_row.release_id)
        snapshot = ExecutionPlanSnapshot.model_validate(snapshot_row.content)
        if (
            snapshot.content_sha256 != run_row.snapshot_sha256
            or snapshot_row.content_hash != run_row.snapshot_sha256
        ):
            raise SnapshotIntegrityError("snapshot content hash does not match persisted Run")
        engine = V5RuntimeEngine()
        run = WorkflowRunV5View(
            id=run_row.id,
            workspace_id=run_row.workspace_id,
            release_ref=_release_ref(release_row),
            snapshot_ref=ResourceRefV5(
                id=str(run_row.snapshot_id),
                version=snapshot.version,
                content_sha256=run_row.snapshot_sha256,
            ),
            version=run_row.version,
            status=run_row.status,
            input=run_row.input,
            output=run_row.output,
            error=run_row.error,
            trace_id=run_row.trace_id,
            created_at=run_row.created_at,
            started_at=run_row.started_at,
            finished_at=run_row.finished_at,
        )
        engine.runs[run_id] = run
        engine.snapshots[run_id] = snapshot
        engine.action_executions[run_id] = [
            _action(row, snapshot)
            for row in (
                await self.session.scalars(
                    select(ActionExecutionRecord)
                    .where(
                        ActionExecutionRecord.workspace_id == self.workspace_id,
                        ActionExecutionRecord.run_id == run_id,
                    )
                    .order_by(ActionExecutionRecord.created_at, ActionExecutionRecord.id)
                )
            ).all()
        ]
        engine.governance_decisions[run_id] = [
            GovernanceDecision.model_validate(row.decision)
            for row in (
                await self.session.scalars(
                    select(GovernanceDecisionRecord)
                    .where(
                        GovernanceDecisionRecord.workspace_id == self.workspace_id,
                        GovernanceDecisionRecord.run_id == run_id,
                    )
                    .order_by(
                        GovernanceDecisionRecord.decided_at,
                        GovernanceDecisionRecord.id,
                    )
                )
            ).all()
        ]
        invocation_rows = (
            await self.session.scalars(
                select(InvocationRecord)
                .join(
                    ActionExecutionRecord,
                    ActionExecutionRecord.id == InvocationRecord.action_execution_id,
                )
                .where(
                    InvocationRecord.workspace_id == self.workspace_id,
                    ActionExecutionRecord.run_id == run_id,
                )
                .order_by(InvocationRecord.available_at, InvocationRecord.id)
            )
        ).all()
        engine.invocations[run_id] = [_invocation(row) for row in invocation_rows]
        engine.invocation_requests.update(
            {row.id: row.request for row in invocation_rows if row.request}
        )
        engine.process_capture_events[run_id] = [
            _capture(row)
            for row in (
                await self.session.scalars(
                    select(ProcessCaptureEventRecord)
                    .where(
                        ProcessCaptureEventRecord.workspace_id == self.workspace_id,
                        ProcessCaptureEventRecord.run_id == run_id,
                    )
                    .order_by(
                        ProcessCaptureEventRecord.sequence,
                        ProcessCaptureEventRecord.id,
                    )
                )
            ).all()
        ]
        task_rows = (
            await self.session.scalars(
                select(HumanTaskV5Record)
                .where(
                    HumanTaskV5Record.workspace_id == self.workspace_id,
                    HumanTaskV5Record.run_id == run_id,
                )
                .order_by(HumanTaskV5Record.created_at, HumanTaskV5Record.id)
            )
        ).all()
        for row in task_rows:
            task = _task(row)
            engine.human_tasks[task.id] = task
            if task.gate_id and task.submission:
                route = task.submission.get("selected_route")
                if isinstance(route, str):
                    engine._selected_routes[(run_id, task.gate_id)] = route
        engine.checkpoints[run_id] = [
            _checkpoint(row)
            for row in (
                await self.session.scalars(
                    select(StageCheckpointRecord)
                    .where(
                        StageCheckpointRecord.workspace_id == self.workspace_id,
                        StageCheckpointRecord.run_id == run_id,
                    )
                    .order_by(StageCheckpointRecord.sequence)
                )
            ).all()
        ]
        engine.events[run_id] = [
            _event(row)
            for row in (
                await self.session.scalars(
                    select(RuntimeEventV5Record)
                    .where(
                        RuntimeEventV5Record.workspace_id == self.workspace_id,
                        RuntimeEventV5Record.run_id == run_id,
                    )
                    .order_by(RuntimeEventV5Record.sequence)
                )
            ).all()
        ]
        task_ids = [row.id for row in task_rows]
        if task_ids:
            submission_rows = (
                await self.session.scalars(
                    select(HumanTaskSubmissionRecord)
                    .where(
                        HumanTaskSubmissionRecord.workspace_id == self.workspace_id,
                        HumanTaskSubmissionRecord.human_task_id.in_(task_ids),
                    )
                    .order_by(HumanTaskSubmissionRecord.created_at)
                )
            ).all()
            for submission_row in submission_rows:
                result = HumanTaskSubmissionV5(
                    human_task_id=submission_row.human_task_id,
                    submission_id=submission_row.submission_id,
                    request_sha256=submission_row.request_sha256,
                    task=HumanTaskV5.model_validate(submission_row.result_task),
                    replayed=False,
                    created_at=submission_row.created_at,
                )
                engine.submissions[(submission_row.human_task_id, submission_row.submission_id)] = (
                    result
                )
        engine._idempotent_runs[(self.workspace_id, run_row.idempotency_key)] = (
            "persisted",
            run_id,
        )
        return engine

    async def run_id_for_task(self, task_id: UUID) -> UUID:
        run_id = await self.session.scalar(
            select(HumanTaskV5Record.run_id).where(
                HumanTaskV5Record.workspace_id == self.workspace_id,
                HumanTaskV5Record.id == task_id,
            )
        )
        if run_id is None:
            raise KeyError("V5 Human Task not found")
        return run_id

    async def list_tasks(self, *, actor_id: UUID, scope: str) -> list[HumanTaskV5]:
        await self.reconcile_overdue_tasks()
        statement = select(HumanTaskV5Record).where(
            HumanTaskV5Record.workspace_id == self.workspace_id
        )
        if scope == "available":
            statement = statement.where(HumanTaskV5Record.status == "AVAILABLE")
        elif scope == "mine":
            statement = statement.where(HumanTaskV5Record.claimed_by == actor_id)
        elif scope != "all":
            raise ValueError("scope must be available, mine, or all")
        rows = (
            await self.session.scalars(
                statement.order_by(HumanTaskV5Record.created_at, HumanTaskV5Record.id)
            )
        ).all()
        return [_task(row) for row in rows]

    async def reconcile_overdue_tasks(self) -> list[UUID]:
        rows = (
            await self.session.scalars(
                select(HumanTaskV5Record)
                .where(
                    HumanTaskV5Record.workspace_id == self.workspace_id,
                    HumanTaskV5Record.deadline_at.is_not(None),
                    HumanTaskV5Record.deadline_at <= datetime.now(UTC),
                    HumanTaskV5Record.status.in_(
                        ["AVAILABLE", "ASSIGNED", "CLAIMED", "NEEDS_REVISION"]
                    ),
                )
                .order_by(HumanTaskV5Record.deadline_at, HumanTaskV5Record.id)
                .with_for_update(skip_locked=True)
            )
        ).all()
        changed: list[UUID] = []
        for run_id in dict.fromkeys(row.run_id for row in rows):
            engine = await self.load(run_id, for_update=True)
            changed.extend(task.id for task in engine.reconcile_overdue_tasks(run_id))
            await self.persist(engine, run_id)
        return changed

    async def persist(
        self,
        engine: V5RuntimeEngine,
        run_id: UUID,
        *,
        idempotency_key: str | None = None,
        actor_id: UUID | None = None,
        submission_requests: dict[tuple[UUID, str], SubmitHumanTaskV5Request] | None = None,
    ) -> None:
        run = engine.require_run(run_id)
        row = await self.session.get(WorkflowRunV5Record, run_id)
        if row is None:
            if idempotency_key is None:
                raise ValueError("idempotency_key is required for a new V5 Run")
            row = WorkflowRunV5Record(
                id=run.id,
                workspace_id=self.workspace_id,
                release_id=UUID(run.release_ref.id),
                snapshot_id=UUID(run.snapshot_ref.id),
                snapshot_sha256=run.snapshot_ref.content_sha256,
                version=run.version,
                status=run.status,
                input=run.input,
                output=run.output,
                error=run.error.model_dump(mode="json") if run.error else None,
                idempotency_key=idempotency_key,
                trace_id=run.trace_id,
                created_by=str(actor_id or UUID(int=0)),
                started_at=run.started_at,
                finished_at=run.finished_at,
                created_at=run.created_at,
                updated_at=run.created_at,
            )
            self.session.add(row)
        else:
            row.version = run.version
            row.status = run.status
            row.output = run.output
            row.error = run.error.model_dump(mode="json") if run.error else None
            row.started_at = run.started_at
            row.finished_at = run.finished_at
        for action in engine.action_executions[run_id]:
            action_row = await self.session.get(ActionExecutionRecord, action.id)
            if action_row is None:
                action_row = ActionExecutionRecord(
                    id=action.id,
                    workspace_id=self.workspace_id,
                    run_id=run_id,
                    stage_id=action.stage_id,
                    action_id=action.action_id,
                    snapshot_id=UUID(action.snapshot_ref.id),
                    strategy=action.strategy,
                    status=action.status,
                    version=action.version,
                    attempt=action.attempt,
                    input=action.input,
                    standard_output=action.standard_output,
                    validation_result=action.validation_result,
                    error=action.error.model_dump(mode="json") if action.error else None,
                    created_at=action.created_at,
                    updated_at=action.updated_at,
                )
                self.session.add(action_row)
            else:
                action_row.status = action.status
                action_row.version = action.version
                action_row.standard_output = action.standard_output
                action_row.validation_result = action.validation_result
                action_row.error = action.error.model_dump(mode="json") if action.error else None
                action_row.updated_at = action.updated_at
        for decision in engine.governance_decisions[run_id]:
            if await self.session.get(GovernanceDecisionRecord, decision.id) is None:
                self.session.add(
                    GovernanceDecisionRecord(
                        id=decision.id,
                        workspace_id=self.workspace_id,
                        run_id=run_id,
                        action_execution_id=decision.action_execution_id,
                        candidate_index=decision.candidate_ordinal,
                        outcome=decision.outcome,
                        decision=decision.model_dump(mode="json"),
                        policy_ref=decision.policy_ref.model_dump(mode="json"),
                        content_sha256=decision.content_sha256,
                        decided_at=decision.decided_at,
                    )
                )
        for invocation in engine.invocations[run_id]:
            invocation_row = await self.session.get(InvocationRecord, invocation.id)
            if invocation_row is None:
                request_payload = engine.invocation_requests.get(invocation.id)
                if request_payload is None:
                    raise ValueError("Locked Invocation request must persist before dispatch")
                invocation_row = InvocationRecord(
                    id=invocation.id,
                    workspace_id=self.workspace_id,
                    action_execution_id=invocation.action_execution_id,
                    candidate_index=invocation.candidate_ordinal,
                    attempt=invocation.attempt,
                    provider_ref=invocation.provider_ref.model_dump(mode="json"),
                    executor_ref=invocation.executor_ref.model_dump(mode="json"),
                    governance_decision_id=invocation.governance_decision_id,
                    idempotency_key=invocation.idempotency_key,
                    request_sha256=invocation.request_sha256,
                    request=request_payload,
                    result=invocation.result,
                    result_sha256=(
                        str(invocation.result.get("result_sha256")) if invocation.result else None
                    ),
                    status=invocation.status,
                    attempts=invocation.attempts,
                    available_at=invocation.available_at,
                    lease_expires_at=invocation.lease_expires_at,
                    claimed_by=invocation.claimed_by,
                    error=(invocation.error.model_dump(mode="json") if invocation.error else None),
                    started_at=invocation.started_at,
                    finished_at=invocation.finished_at,
                )
                self.session.add(invocation_row)
            else:
                invocation_row.result = invocation.result
                invocation_row.result_sha256 = (
                    str(invocation.result.get("result_sha256")) if invocation.result else None
                )
                invocation_row.status = invocation.status
                invocation_row.attempts = invocation.attempts
                invocation_row.lease_expires_at = invocation.lease_expires_at
                invocation_row.claimed_by = invocation.claimed_by
                invocation_row.error = (
                    invocation.error.model_dump(mode="json") if invocation.error else None
                )
                invocation_row.started_at = invocation.started_at
                invocation_row.finished_at = invocation.finished_at
        # Business state is flushed before capture savepoints so a capture-table
        # outage cannot roll back Action, Task, output, route, or checkpoint state.
        await self.session.flush()
        failed_capture_ids: set[str] = set()
        for capture in engine.process_capture_events[run_id]:
            if await self.session.get(ProcessCaptureEventRecord, capture.id) is not None:
                continue
            try:
                async with self.session.begin_nested():
                    self.session.add(_capture_record(capture, self.workspace_id, run_id))
                    await self.session.flush()
            except SQLAlchemyError:
                failed_capture_ids.add(str(capture.id))
        for task in engine.list_tasks(run_id):
            task_row = await self.session.get(HumanTaskV5Record, task.id)
            if task_row is None:
                task_row = HumanTaskV5Record(
                    id=task.id,
                    workspace_id=self.workspace_id,
                    action_execution_id=task.action_execution_id,
                    run_id=run_id,
                    stage_id=task.stage_id,
                    action_id=task.action_id,
                    gate_id=task.gate_id,
                    kind=task.kind,
                    template_ref=(
                        task.template_ref.model_dump(mode="json") if task.template_ref else None
                    ),
                    request=task.request,
                    submission=task.submission,
                    validation_errors=task.validation_errors,
                    status=task.status,
                    version=task.version,
                    assigned_to=task.assigned_to,
                    claimed_by=task.claimed_by,
                    claimed_at=task.updated_at if task.claimed_by else None,
                    submitted_at=task.updated_at if task.submission else None,
                    deadline_at=task.deadline_at,
                    escalation_count=0,
                    created_at=task.created_at,
                    updated_at=task.updated_at,
                )
                self.session.add(task_row)
            else:
                task_row.request = task.request
                task_row.submission = task.submission
                task_row.validation_errors = task.validation_errors
                task_row.status = task.status
                task_row.version = task.version
                task_row.claimed_by = task.claimed_by
                task_row.claimed_at = task.updated_at if task.claimed_by else None
                task_row.submitted_at = task.updated_at if task.submission else None
                task_row.deadline_at = task.deadline_at
                task_row.escalation_count = (
                    1 if task.status == "ESCALATED" else task_row.escalation_count
                )
                task_row.updated_at = task.updated_at
        for checkpoint in engine.checkpoints[run_id]:
            if await self.session.get(StageCheckpointRecord, checkpoint.id) is None:
                self.session.add(
                    StageCheckpointRecord(
                        id=checkpoint.id,
                        workspace_id=self.workspace_id,
                        run_id=run_id,
                        stage_id=checkpoint.stage_id,
                        sequence=checkpoint.sequence,
                        snapshot_id=UUID(checkpoint.snapshot_ref.id),
                        snapshot_sha256=checkpoint.snapshot_ref.content_sha256,
                        state=checkpoint.state,
                        output_refs=[ref.model_dump(mode="json") for ref in checkpoint.output_refs],
                        validator_result=checkpoint.validator_result,
                        content_sha256=checkpoint.content_sha256,
                        created_at=checkpoint.created_at,
                    )
                )
        for event in engine.events[run_id]:
            if (
                event.event_name == "v5.process_capture.recorded"
                and str(event.payload.get("capture_event_id")) in failed_capture_ids
            ):
                continue
            if await self.session.get(RuntimeEventV5Record, event.id) is None:
                self.session.add(
                    RuntimeEventV5Record(
                        id=event.id,
                        workspace_id=self.workspace_id,
                        aggregate_type=event.aggregate_type,
                        aggregate_id=event.aggregate_id,
                        run_id=run_id,
                        event_name=event.event_name,
                        sequence=event.sequence,
                        source_event_id=event.source_event_id,
                        payload=event.payload,
                        occurred_at=event.occurred_at,
                    )
                )
        for (task_id, submission_id), submission in engine.submissions.items():
            record_id = uuid5(NAMESPACE_URL, f"v5:submission:{task_id}:{submission_id}")
            if await self.session.get(HumanTaskSubmissionRecord, record_id) is not None:
                continue
            task = submission.task
            request = (submission_requests or {}).get((task_id, submission_id))
            request_payload = (
                request.model_dump(mode="json") if request is not None else task.submission or {}
            )
            validation_result = None
            if task.action_execution_id is not None:
                action = next(
                    item
                    for item in engine.action_executions[run_id]
                    if item.id == task.action_execution_id
                )
                validation_result = action.validation_result
            self.session.add(
                HumanTaskSubmissionRecord(
                    id=record_id,
                    workspace_id=self.workspace_id,
                    human_task_id=task_id,
                    submission_id=submission_id,
                    expected_task_version=(
                        request.expected_version if request is not None else task.version - 1
                    ),
                    kind=task.kind,
                    request_sha256=submission.request_sha256,
                    submission=request_payload,
                    validation_result=validation_result,
                    result_task=task.model_dump(mode="json"),
                    created_by=actor_id or task.claimed_by or UUID(int=0),
                    created_at=submission.created_at,
                )
            )
        await self.session.flush()

    async def _snapshot(self, snapshot_id: UUID) -> ExecutionPlanSnapshotRecord:
        row = await self.session.scalar(
            select(ExecutionPlanSnapshotRecord).where(
                ExecutionPlanSnapshotRecord.workspace_id == self.workspace_id,
                ExecutionPlanSnapshotRecord.id == snapshot_id,
            )
        )
        if row is None:
            raise SnapshotIntegrityError("Execution Plan Snapshot is unavailable")
        return row

    async def _release(self, release_id: UUID) -> WorkflowReleaseRecordV5:
        row = await self.session.scalar(
            select(WorkflowReleaseRecordV5).where(
                WorkflowReleaseRecordV5.workspace_id == self.workspace_id,
                WorkflowReleaseRecordV5.id == release_id,
            )
        )
        if row is None:
            raise KeyError("Workflow Release not found")
        return row


def _release_ref(row: WorkflowReleaseRecordV5) -> ResourceRefV5:
    return ResourceRefV5(
        id=str(row.id),
        version=row.version,
        content_sha256=row.manifest_hash,
    )


def _capture_record(
    capture: ProcessCaptureEvent, workspace_id: UUID, run_id: UUID
) -> ProcessCaptureEventRecord:
    return ProcessCaptureEventRecord(
        id=capture.id,
        workspace_id=workspace_id,
        source_event_id=capture.source_event_id,
        run_id=run_id,
        action_execution_id=capture.action_execution_id,
        event_name=capture.event_name,
        sequence=capture.sequence,
        workflow_revision_ref=capture.workflow_revision_ref.model_dump(mode="json"),
        stage_id=capture.stage_id,
        action_contract_ref=capture.action_contract_ref.model_dump(mode="json"),
        human_template_ref=(
            capture.human_template_ref.model_dump(mode="json")
            if capture.human_template_ref
            else None
        ),
        binding_ref=(capture.binding_ref.model_dump(mode="json") if capture.binding_ref else None),
        provider_ref=(
            capture.provider_ref.model_dump(mode="json") if capture.provider_ref else None
        ),
        snapshot_ref=capture.snapshot_ref.model_dump(mode="json"),
        input_summary=capture.input_summary,
        output_summary=capture.output_summary,
        suggestion_summary=capture.suggestion_summary,
        human_edit_summary=capture.human_edit_summary,
        evidence_refs=[item.model_dump(mode="json") for item in capture.evidence_refs],
        timing={
            "queue_duration_ms": capture.queue_duration_ms,
            "work_duration_ms": capture.work_duration_ms,
            "end_to_end_duration_ms": capture.end_to_end_duration_ms,
        },
        validation_errors=capture.validation_errors,
        revision_count=capture.revision_count,
        rejection_reason=capture.rejection_reason,
        fallback_reason=capture.fallback_reason,
        handoff=capture.handoff,
        escalation=capture.escalation,
        interruption=capture.interruption,
        data_classification=capture.data_classification,
        purpose=capture.purpose,
        consent_policy_ref=capture.consent_policy_ref.model_dump(mode="json"),
        redaction_policy_ref=capture.redaction_policy_ref.model_dump(mode="json"),
        retention_until=capture.retention_until,
        dataset_eligible=capture.dataset_eligible,
        occurred_at=capture.occurred_at,
        content_sha256=capture.content_sha256,
    )


def _action(row: ActionExecutionRecord, snapshot: ExecutionPlanSnapshot) -> ActionExecution:
    return ActionExecution(
        id=row.id,
        workspace_id=row.workspace_id,
        run_id=row.run_id,
        stage_id=row.stage_id,
        action_id=row.action_id,
        snapshot_ref=ResourceRefV5(
            id=str(row.snapshot_id),
            version=snapshot.version,
            content_sha256=snapshot.content_sha256,
        ),
        strategy=row.strategy,
        status=row.status,
        version=row.version,
        attempt=row.attempt,
        input=row.input,
        standard_output=row.standard_output,
        validation_result=row.validation_result,
        error=row.error,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _task(row: HumanTaskV5Record) -> HumanTaskV5:
    return HumanTaskV5(
        id=row.id,
        workspace_id=row.workspace_id,
        run_id=row.run_id,
        action_execution_id=row.action_execution_id,
        stage_id=row.stage_id,
        action_id=row.action_id,
        gate_id=row.gate_id,
        kind=row.kind,
        template_ref=row.template_ref,
        request=row.request,
        status=row.status,
        version=row.version,
        assigned_to=row.assigned_to,
        claimed_by=row.claimed_by,
        submission=row.submission,
        validation_errors=row.validation_errors,
        deadline_at=row.deadline_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _checkpoint(row: StageCheckpointRecord) -> StageCheckpoint:
    return StageCheckpoint(
        id=row.id,
        workspace_id=row.workspace_id,
        run_id=row.run_id,
        stage_id=row.stage_id,
        sequence=row.sequence,
        snapshot_ref=ResourceRefV5(
            id=str(row.snapshot_id),
            version=1,
            content_sha256=row.snapshot_sha256,
        ),
        state=row.state,
        output_refs=row.output_refs,
        validator_result=row.validator_result,
        content_sha256=row.content_sha256,
        created_at=row.created_at,
    )


def _event(row: RuntimeEventV5Record) -> RuntimeEventV5:
    return RuntimeEventV5(
        id=row.id,
        workspace_id=row.workspace_id,
        aggregate_type=row.aggregate_type,
        aggregate_id=row.aggregate_id,
        run_id=row.run_id,
        event_name=row.event_name,
        sequence=row.sequence,
        source_event_id=row.source_event_id,
        payload=row.payload,
        occurred_at=row.occurred_at,
    )


def _invocation(row: InvocationRecord) -> Invocation:
    result = row.result or {}
    input_payload = row.request.get("input", {}) if row.request else {}
    return Invocation(
        id=row.id,
        action_execution_id=row.action_execution_id,
        candidate_ordinal=row.candidate_index,
        attempt=row.attempt,
        provider_ref=row.provider_ref,
        executor_ref=row.executor_ref,
        governance_decision_id=row.governance_decision_id,
        idempotency_key=row.idempotency_key,
        request_sha256=row.request_sha256,
        status=row.status,
        attempts=row.attempts,
        available_at=row.available_at,
        lease_expires_at=row.lease_expires_at,
        claimed_by=row.claimed_by,
        input_sha256=content_sha256(input_payload),
        output_sha256=result.get("output_sha256"),
        result=row.result,
        error=row.error,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


def _capture(row: ProcessCaptureEventRecord) -> ProcessCaptureEvent:
    timing = row.timing or {}
    return ProcessCaptureEvent(
        id=row.id,
        workspace_id=row.workspace_id,
        run_id=row.run_id,
        action_execution_id=row.action_execution_id,
        event_name=row.event_name,
        sequence=row.sequence,
        source_event_id=row.source_event_id,
        workflow_revision_ref=row.workflow_revision_ref,
        stage_id=row.stage_id,
        action_contract_ref=row.action_contract_ref,
        human_template_ref=row.human_template_ref,
        binding_ref=row.binding_ref,
        provider_ref=row.provider_ref,
        snapshot_ref=row.snapshot_ref,
        input_summary=row.input_summary,
        output_summary=row.output_summary,
        suggestion_summary=row.suggestion_summary,
        human_edit_summary=row.human_edit_summary,
        evidence_refs=row.evidence_refs,
        queue_duration_ms=timing.get("queue_duration_ms"),
        work_duration_ms=timing.get("work_duration_ms"),
        end_to_end_duration_ms=timing.get("end_to_end_duration_ms"),
        validation_errors=row.validation_errors,
        revision_count=row.revision_count,
        rejection_reason=row.rejection_reason,
        fallback_reason=row.fallback_reason,
        handoff=row.handoff,
        escalation=row.escalation,
        interruption=row.interruption,
        data_classification=row.data_classification,
        purpose=row.purpose,
        consent_policy_ref=row.consent_policy_ref,
        redaction_policy_ref=row.redaction_policy_ref,
        occurred_at=row.occurred_at,
        retention_until=row.retention_until,
        dataset_eligible=row.dataset_eligible,
        content_sha256=row.content_sha256,
    )
