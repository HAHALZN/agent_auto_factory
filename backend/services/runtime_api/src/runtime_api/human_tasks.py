from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from agent_contracts import (
    HumanTaskListView,
    HumanTaskRequest,
    HumanTaskStatus,
    HumanTaskSubmissionRequest,
    HumanTaskView,
    StageAcceptancePolicy,
    WorkflowRunStatus,
)
from agent_sdk.db.models import (
    HumanTaskEventRecord,
    HumanTaskRecord,
    WorkflowRunQueueRecord,
    WorkflowRunRecord,
)
from jsonschema import Draft202012Validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


class HumanTaskConflict(RuntimeError):
    pass


class HumanTaskRepository:
    def __init__(self, session: AsyncSession, workspace_id: UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def create_for_stage(
        self,
        *,
        run: WorkflowRunRecord,
        stage_id: str,
        node_id: str,
        delegation_sequence: int,
        request: HumanTaskRequest,
    ) -> HumanTaskRecord:
        existing = await self.session.scalar(
            select(HumanTaskRecord).where(
                HumanTaskRecord.workspace_id == self.workspace_id,
                HumanTaskRecord.run_id == run.id,
                HumanTaskRecord.stage_id == stage_id,
                HumanTaskRecord.delegation_sequence == delegation_sequence,
            )
        )
        if existing is not None:
            return existing
        deadline = (
            datetime.now(UTC) + timedelta(seconds=request.deadline_seconds)
            if request.deadline_seconds is not None
            else None
        )
        task = HumanTaskRecord(
            workspace_id=self.workspace_id,
            run_id=run.id,
            stage_id=stage_id,
            node_id=node_id,
            delegation_sequence=delegation_sequence,
            status=HumanTaskStatus.OPEN.value,
            version=1,
            request=request.model_dump(mode="json"),
            validation_errors=[],
            deadline_at=deadline,
        )
        self.session.add(task)
        await self.session.flush()
        await self.append_event(task, "task.created", payload={"stage_id": stage_id})
        return task

    async def require(self, task_id: UUID, *, for_update: bool = False) -> HumanTaskRecord:
        statement = select(HumanTaskRecord).where(
            HumanTaskRecord.id == task_id,
            HumanTaskRecord.workspace_id == self.workspace_id,
        )
        # A read can persist an EXPIRED transition, so it must also serialize with
        # claim/submit to avoid duplicate lifecycle events at the deadline boundary.
        statement = statement.with_for_update()
        task = await self.session.scalar(statement)
        if task is None:
            raise KeyError("human task not found")
        await self._expire_if_needed(task)
        return task

    async def list_tasks(
        self,
        *,
        actor_id: UUID,
        scope: str = "available",
    ) -> HumanTaskListView:
        await self._expire_due_tasks()
        statement = select(HumanTaskRecord).where(
            HumanTaskRecord.workspace_id == self.workspace_id
        )
        if scope == "mine":
            statement = statement.where(
                HumanTaskRecord.claimed_by == actor_id,
                HumanTaskRecord.status.in_(
                    [
                        HumanTaskStatus.CLAIMED.value,
                        HumanTaskStatus.NEEDS_REVISION.value,
                    ]
                ),
            )
        elif scope == "available":
            statement = statement.where(
                or_(
                    HumanTaskRecord.status == HumanTaskStatus.OPEN.value,
                    (
                        (HumanTaskRecord.status == HumanTaskStatus.ASSIGNED.value)
                        & (HumanTaskRecord.assigned_to == actor_id)
                    ),
                )
            )
        elif scope != "all":
            raise ValueError("human task scope must be available, mine, or all")
        records = list(
            (
                await self.session.scalars(
                    statement.order_by(HumanTaskRecord.created_at, HumanTaskRecord.id)
                )
            ).all()
        )
        return HumanTaskListView(tasks=[human_task_view(task) for task in records])

    async def claim(
        self,
        task_id: UUID,
        *,
        actor_id: UUID,
        expected_version: int,
    ) -> HumanTaskRecord:
        task = await self.require(task_id, for_update=True)
        if task.version != expected_version:
            raise HumanTaskConflict("human task version is stale")
        if task.status not in {
            HumanTaskStatus.OPEN.value,
            HumanTaskStatus.ASSIGNED.value,
        }:
            raise HumanTaskConflict("human task is not available")
        if task.assigned_to is not None and task.assigned_to != actor_id:
            raise PermissionError("human task is assigned to another member")
        task.status = HumanTaskStatus.CLAIMED.value
        task.claimed_by = actor_id
        task.claimed_at = datetime.now(UTC)
        task.version += 1
        await self.append_event(task, "task.claimed", actor_id=actor_id)
        return task

    async def release(
        self,
        task_id: UUID,
        *,
        actor_id: UUID,
        expected_version: int,
    ) -> HumanTaskRecord:
        task = await self.require(task_id, for_update=True)
        self._require_claimant(task, actor_id)
        if task.version != expected_version:
            raise HumanTaskConflict("human task version is stale")
        if task.status not in {
            HumanTaskStatus.CLAIMED.value,
            HumanTaskStatus.NEEDS_REVISION.value,
        }:
            raise HumanTaskConflict("human task cannot be released")
        task.status = (
            HumanTaskStatus.ASSIGNED.value
            if task.assigned_to is not None
            else HumanTaskStatus.OPEN.value
        )
        task.claimed_by = None
        task.claimed_at = None
        task.validation_errors = []
        task.version += 1
        await self.append_event(task, "task.released", actor_id=actor_id)
        return task

    async def assign(
        self,
        task_id: UUID,
        *,
        actor_id: UUID,
        assigned_to: UUID,
        expected_version: int,
    ) -> HumanTaskRecord:
        task = await self.require(task_id, for_update=True)
        if task.version != expected_version:
            raise HumanTaskConflict("human task version is stale")
        if task.status not in {HumanTaskStatus.OPEN.value, HumanTaskStatus.ASSIGNED.value}:
            raise HumanTaskConflict("human task cannot be assigned in its current state")
        task.assigned_to = assigned_to
        task.assigned_by = actor_id
        task.assigned_at = datetime.now(UTC)
        task.status = HumanTaskStatus.ASSIGNED.value
        task.version += 1
        await self.append_event(
            task,
            "task.assigned",
            actor_id=actor_id,
            payload={"assigned_to": str(assigned_to)},
        )
        return task

    async def unassign(
        self,
        task_id: UUID,
        *,
        actor_id: UUID,
        expected_version: int,
    ) -> HumanTaskRecord:
        task = await self.require(task_id, for_update=True)
        if task.version != expected_version:
            raise HumanTaskConflict("human task version is stale")
        if task.status != HumanTaskStatus.ASSIGNED.value:
            raise HumanTaskConflict("only an unclaimed assigned task can be unassigned")
        previous = task.assigned_to
        task.assigned_to = None
        task.assigned_by = None
        task.assigned_at = None
        task.status = HumanTaskStatus.OPEN.value
        task.version += 1
        await self.append_event(
            task,
            "task.unassigned",
            actor_id=actor_id,
            payload={"previous_assignee": str(previous) if previous else None},
        )
        return task

    async def submit(
        self,
        task_id: UUID,
        *,
        actor_id: UUID,
        submission: HumanTaskSubmissionRequest,
    ) -> tuple[HumanTaskRecord, WorkflowRunRecord | None]:
        task = await self.require(task_id, for_update=True)
        self._require_claimant(task, actor_id)
        duplicate = await self.session.scalar(
            select(HumanTaskEventRecord).where(
                HumanTaskEventRecord.task_id == task.id,
                HumanTaskEventRecord.source_event_id == submission.submission_id,
            )
        )
        if duplicate is not None:
            return task, None
        if task.status not in {
            HumanTaskStatus.CLAIMED.value,
            HumanTaskStatus.NEEDS_REVISION.value,
        }:
            raise HumanTaskConflict("human task is not accepting submissions")
        request = HumanTaskRequest.model_validate(task.request)
        task.status = HumanTaskStatus.SUBMITTED.value
        task.submitted_output = submission.output
        task.version += 1
        await self.append_event(
            task,
            "task.submitted",
            actor_id=actor_id,
            source_event_id=submission.submission_id,
            payload={"attachment_ids": submission.attachment_ids},
        )
        errors = validate_stage_output(
            submission.output,
            output_schema=request.output_schema,
            acceptance_policy=request.acceptance_policy,
        )
        if errors:
            task.status = HumanTaskStatus.NEEDS_REVISION.value
            task.validation_errors = errors
            task.version += 1
            await self.append_event(
                task,
                "task.revision_requested",
                payload={"errors": errors},
            )
            return task, None
        task.status = HumanTaskStatus.COMPLETED.value
        task.validation_errors = []
        task.version += 1
        await self.append_event(task, "task.completed", actor_id=actor_id)
        run = await self.session.scalar(
            select(WorkflowRunRecord)
            .where(
                WorkflowRunRecord.id == task.run_id,
                WorkflowRunRecord.workspace_id == self.workspace_id,
            )
            .with_for_update()
        )
        if run is None:
            raise KeyError("human task workflow run not found")
        checkpoint = dict(run.checkpoint)
        results = dict(checkpoint.get("human_task_results") or {})
        results[str(task.id)] = submission.output
        checkpoint["human_task_results"] = results
        run.checkpoint = checkpoint
        run.waiting_task_id = None
        run.waiting_node_id = None
        run.status = WorkflowRunStatus.QUEUED.value
        run.error = None
        queued = await self.session.scalar(
            select(WorkflowRunQueueRecord).where(WorkflowRunQueueRecord.run_id == run.id)
        )
        if queued is None:
            self.session.add(
                WorkflowRunQueueRecord(workspace_id=self.workspace_id, run_id=run.id)
            )
        return task, run

    async def cancel_for_run(self, run_id: UUID) -> list[HumanTaskRecord]:
        records = list(
            (
                await self.session.scalars(
                    select(HumanTaskRecord)
                    .where(
                        HumanTaskRecord.workspace_id == self.workspace_id,
                        HumanTaskRecord.run_id == run_id,
                        HumanTaskRecord.status.in_(
                            [
                                HumanTaskStatus.OPEN.value,
                                HumanTaskStatus.ASSIGNED.value,
                                HumanTaskStatus.CLAIMED.value,
                                HumanTaskStatus.NEEDS_REVISION.value,
                            ]
                        ),
                    )
                    .with_for_update()
                )
            ).all()
        )
        for task in records:
            task.status = HumanTaskStatus.CANCELLED.value
            task.version += 1
            await self.append_event(task, "task.cancelled")
        return records

    async def append_event(
        self,
        task: HumanTaskRecord,
        event_type: str,
        *,
        actor_id: UUID | None = None,
        source_event_id: str | None = None,
        payload: dict[str, object] | None = None,
    ) -> HumanTaskEventRecord:
        last_sequence = await self.session.scalar(
            select(func.max(HumanTaskEventRecord.sequence)).where(
                HumanTaskEventRecord.task_id == task.id
            )
        )
        event = HumanTaskEventRecord(
            workspace_id=self.workspace_id,
            task_id=task.id,
            sequence=int(last_sequence or 0) + 1,
            source_event_id=source_event_id or str(uuid4()),
            event_type=event_type,
            actor_id=actor_id,
            payload=payload or {},
            occurred_at=datetime.now(UTC),
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def _expire_if_needed(self, task: HumanTaskRecord) -> None:
        if (
            task.deadline_at is not None
            and task.deadline_at <= datetime.now(UTC)
            and task.status
            in {
                HumanTaskStatus.OPEN.value,
                HumanTaskStatus.ASSIGNED.value,
                HumanTaskStatus.CLAIMED.value,
                HumanTaskStatus.NEEDS_REVISION.value,
            }
        ):
            task.status = HumanTaskStatus.EXPIRED.value
            task.version += 1
            await self.append_event(task, "task.expired")

    async def _expire_due_tasks(self) -> None:
        due = list(
            (
                await self.session.scalars(
                    select(HumanTaskRecord)
                    .where(
                        HumanTaskRecord.workspace_id == self.workspace_id,
                        HumanTaskRecord.deadline_at.is_not(None),
                        HumanTaskRecord.deadline_at <= datetime.now(UTC),
                        HumanTaskRecord.status.in_(
                            [
                                HumanTaskStatus.OPEN.value,
                                HumanTaskStatus.ASSIGNED.value,
                                HumanTaskStatus.CLAIMED.value,
                                HumanTaskStatus.NEEDS_REVISION.value,
                            ]
                        ),
                    )
                    .with_for_update()
                )
            ).all()
        )
        for task in due:
            await self._expire_if_needed(task)

    @staticmethod
    def _require_claimant(task: HumanTaskRecord, actor_id: UUID) -> None:
        if task.claimed_by != actor_id:
            raise PermissionError("human task is claimed by another member")


def validate_stage_output(
    output: dict[str, object],
    *,
    output_schema: dict[str, object],
    acceptance_policy: StageAcceptancePolicy,
) -> list[str]:
    errors = validate_contract_object(output, schema=output_schema)
    if acceptance_policy.min_confidence is not None:
        confidence = output.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            errors.append("confidence: a numeric confidence value is required")
        elif confidence < acceptance_policy.min_confidence:
            errors.append(
                f"confidence: must be at least {acceptance_policy.min_confidence}"
            )
    if acceptance_policy.evidence_field is not None:
        evidence = output.get(acceptance_policy.evidence_field)
        if evidence is None or evidence == "" or evidence == []:
            errors.append(f"{acceptance_policy.evidence_field}: evidence is required")
    return errors


def validate_contract_object(
    value: dict[str, object],
    *,
    schema: dict[str, object],
) -> list[str]:
    return [
        f"{'.'.join(str(part) for part in error.absolute_path) or '$'}: {error.message}"
        for error in sorted(
            Draft202012Validator(schema).iter_errors(value),
            key=lambda item: tuple(str(part) for part in item.absolute_path),
        )
    ]


def human_task_view(task: HumanTaskRecord) -> HumanTaskView:
    return HumanTaskView(
        id=str(task.id),
        workspace_id=str(task.workspace_id),
        run_id=str(task.run_id),
        stage_id=task.stage_id,
        node_id=task.node_id,
        delegation_sequence=task.delegation_sequence,
        status=HumanTaskStatus(task.status),
        version=task.version,
        request=HumanTaskRequest.model_validate(task.request),
        assigned_to=str(task.assigned_to) if task.assigned_to is not None else None,
        assigned_by=str(task.assigned_by) if task.assigned_by is not None else None,
        assigned_at=task.assigned_at,
        claimed_by=str(task.claimed_by) if task.claimed_by is not None else None,
        claimed_at=task.claimed_at,
        submitted_output=task.submitted_output,
        validation_errors=list(task.validation_errors),
        deadline_at=task.deadline_at,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )
