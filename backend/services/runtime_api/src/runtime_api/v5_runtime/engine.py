"""Deterministic Snapshot-only V5 Human-primary runtime engine.

The engine owns domain behavior and is storage-agnostic. Its maps are an in-process
adapter used by unit tests and local development; the SQL repositories persist the
same frozen contracts in production.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    ActionExecution,
    ActionExecutionPlan,
    ActionExecutionStatus,
    CancelWorkflowRunV5Request,
    CancelWorkflowRunV5Response,
    ClaimHumanTaskV5Request,
    CreateWorkflowRunV5Request,
    ExecutionPlanSnapshot,
    GovernanceDecision,
    HumanProviderTemplate,
    HumanTaskStatus,
    HumanTaskSubmissionV5,
    HumanTaskV5,
    Invocation,
    ProcessCaptureEvent,
    ResourceRefV5,
    ResumeWorkflowRunV5Request,
    RuntimeDebuggerV5View,
    RuntimeEventV5,
    StageCheckpoint,
    SubmitHumanTaskV5Request,
    V5EventName,
    WorkflowRunV5View,
    content_sha256,
    resource_content_sha256,
)

from runtime_api.v5_runtime.langgraph_adapter import V5LangGraphRuntimeAdapter
from runtime_api.v5_runtime.state_machine import assert_transition
from runtime_api.v5_runtime.validators import validate_action, validate_stage


class RuntimeConflict(ValueError):
    pass


class SnapshotIntegrityError(RuntimeError):
    pass


class V5RuntimeEngine:
    def __init__(
        self,
        *,
        clock: Callable[[], datetime] | None = None,
        capture_enabled: bool = True,
    ) -> None:
        self.clock = clock or (lambda: datetime.now(UTC))
        self.capture_enabled = capture_enabled
        self.runs: dict[UUID, WorkflowRunV5View] = {}
        self.snapshots: dict[UUID, ExecutionPlanSnapshot] = {}
        self.action_executions: dict[UUID, list[ActionExecution]] = {}
        self.human_tasks: dict[UUID, HumanTaskV5] = {}
        self.governance_decisions: dict[UUID, list[GovernanceDecision]] = {}
        self.invocations: dict[UUID, list[Invocation]] = {}
        self.invocation_requests: dict[UUID, dict[str, object]] = {}
        self.process_capture_events: dict[UUID, list[ProcessCaptureEvent]] = {}
        self.checkpoints: dict[UUID, list[StageCheckpoint]] = {}
        self.events: dict[UUID, list[RuntimeEventV5]] = {}
        self.submissions: dict[tuple[UUID, str], HumanTaskSubmissionV5] = {}
        self._idempotent_runs: dict[tuple[UUID, str], tuple[str, UUID]] = {}
        self._selected_routes: dict[tuple[UUID, str], str] = {}
        self.langgraph = V5LangGraphRuntimeAdapter(self)

    def create_run(
        self, request: CreateWorkflowRunV5Request, *, actor_id: UUID
    ) -> WorkflowRunV5View:
        del actor_id
        actual_hash = resource_content_sha256(request.snapshot)
        if actual_hash != request.snapshot.content_sha256:
            raise SnapshotIntegrityError("snapshot content hash does not match Snapshot")
        request_hash = content_sha256(request.model_dump(mode="json"))
        key = (request.workspace_id, request.idempotency_key)
        existing = self._idempotent_runs.get(key)
        if existing is not None:
            if existing[0] != request_hash:
                raise RuntimeConflict("IDEMPOTENCY_CONFLICT")
            return self.runs[existing[1]]
        run_id = uuid5(
            NAMESPACE_URL,
            f"v5:run:{request.workspace_id}:{request.idempotency_key}:{request_hash}",
        )
        now = self.clock()
        snapshot_ref = _snapshot_ref(request.snapshot)
        run = WorkflowRunV5View(
            id=run_id,
            workspace_id=request.workspace_id,
            release_ref=request.release_ref,
            snapshot_ref=snapshot_ref,
            version=1,
            status="PENDING",
            input=request.input,
            trace_id=f"v5-run-{run_id}",
            created_at=now,
        )
        self.runs[run_id] = run
        self.snapshots[run_id] = request.snapshot
        self.action_executions[run_id] = []
        self.governance_decisions[run_id] = []
        self.invocations[run_id] = []
        self.process_capture_events[run_id] = []
        self.checkpoints[run_id] = []
        self.events[run_id] = []
        self._idempotent_runs[key] = (request_hash, run_id)
        self._event(run, V5EventName.RUN_CREATED, f"run-created:{run_id}", {})
        return self.advance(run_id)

    def advance(self, run_id: UUID) -> WorkflowRunV5View:
        return self.langgraph.advance(run_id)

    def advance_domain(self, run_id: UUID) -> WorkflowRunV5View:
        """Advance persisted V5 domain state; called only by the top-level adapter."""

        run = self.require_run(run_id)
        if run.status in {"COMPLETED", "FAILED", "CANCELLED"}:
            return run
        snapshot = self._verified_snapshot(run)
        if run.status == "PENDING":
            run = run.model_copy(
                update={
                    "status": "RUNNING",
                    "version": run.version + 1,
                    "started_at": self.clock(),
                }
            )
            self.runs[run_id] = run
            self._event(run, V5EventName.RUN_STARTED, f"run-started:{run_id}", {})
        current_id = snapshot.workflow_topology.start_node_id
        available = dict(run.input)
        while True:
            node = next(
                item
                for item in snapshot.workflow_topology.nodes
                if str(item.get("id")) == current_id
            )
            kind = str(node.get("kind"))
            if kind == "START":
                current_id = self._success_target(snapshot, current_id)
                continue
            if kind == "STAGE":
                stage_id = str(node["id"])
                checkpoint = next(
                    (item for item in self.checkpoints[run_id] if item.stage_id == stage_id),
                    None,
                )
                if checkpoint is None:
                    blocked = self._advance_stage(run, snapshot, stage_id, available)
                    if blocked is not None:
                        return blocked
                    checkpoint = self.checkpoints[run_id][-1]
                available = dict(checkpoint.state["standard_output"])
                current_id = self._success_target(snapshot, current_id)
                continue
            if kind == "HUMAN_GATE":
                gate_id = str(node["id"])
                selected = self._selected_routes.get((run_id, gate_id))
                if selected is None:
                    self._ensure_gate_task(run, snapshot, gate_id)
                    return self._set_run_status(run_id, "WAITING_FOR_HUMAN")
                current_id = self._route_target(snapshot, gate_id, selected)
                continue
            if kind in {"JOIN", "ROUTER"}:
                current_id = self._success_target(snapshot, current_id)
                continue
            if kind == "END":
                completed = self.require_run(run_id).model_copy(
                    update={
                        "status": "COMPLETED",
                        "version": self.require_run(run_id).version + 1,
                        "output": available,
                        "finished_at": self.clock(),
                    }
                )
                self.runs[run_id] = completed
                self._event(
                    completed,
                    V5EventName.RUN_COMPLETED,
                    f"run-completed:{run_id}",
                    {"output": available},
                )
                return completed
            raise RuntimeConflict(f"Unsupported Snapshot node kind: {kind}")

    def claim_task(
        self,
        task_id: UUID,
        request: ClaimHumanTaskV5Request,
        *,
        actor_id: UUID,
    ) -> HumanTaskV5:
        task = self.require_task(task_id)
        if (
            task.deadline_at is not None
            and task.deadline_at <= self.clock()
            and task.status
            in {
                HumanTaskStatus.AVAILABLE,
                HumanTaskStatus.ASSIGNED,
                HumanTaskStatus.CLAIMED,
                HumanTaskStatus.NEEDS_REVISION,
            }
        ):
            return self._escalate_task(task, reason="SLA_EXPIRED")
        if task.status == HumanTaskStatus.CLAIMED and task.claimed_by == actor_id:
            return task
        if task.version != request.expected_version:
            raise RuntimeConflict("STALE_REVISION")
        if task.status not in {
            HumanTaskStatus.AVAILABLE,
            HumanTaskStatus.NEEDS_REVISION,
            HumanTaskStatus.ASSIGNED,
        }:
            raise RuntimeConflict("INVALID_STATE_TRANSITION")
        claimed = task.model_copy(
            update={
                "status": HumanTaskStatus.CLAIMED,
                "claimed_by": actor_id,
                "version": task.version + 1,
                "updated_at": self.clock(),
            }
        )
        self.human_tasks[task_id] = claimed
        self._event_for_task(claimed, V5EventName.HUMAN_TASK_CLAIMED, request.idempotency_key)
        return claimed

    def submit_task(
        self,
        task_id: UUID,
        request: SubmitHumanTaskV5Request,
        *,
        actor_id: UUID,
    ) -> HumanTaskSubmissionV5:
        request_hash = content_sha256(request.model_dump(mode="json"))
        replay = self.submissions.get((task_id, request.submission_id))
        if replay is not None:
            if replay.request_sha256 != request_hash:
                raise RuntimeConflict("IDEMPOTENCY_CONFLICT")
            return replay.model_copy(update={"replayed": True})
        task = self.require_task(task_id)
        if task.version != request.expected_version:
            raise RuntimeConflict("STALE_REVISION")
        if task.claimed_by != actor_id or task.status not in {
            HumanTaskStatus.CLAIMED,
            HumanTaskStatus.NEEDS_REVISION,
        }:
            raise RuntimeConflict("FORBIDDEN")
        now = self.clock()
        if task.kind == "ACTION_WORK":
            if request.output is None:
                raise RuntimeConflict("ACTION_WORK requires standard Action output")
            task = self._submit_action(task, request)
        else:
            if request.output is not None or request.selected_route is None:
                raise RuntimeConflict("GATE_DECISION requires a Snapshot-locked branch")
            task = self._submit_gate(task, request)
        result = HumanTaskSubmissionV5(
            human_task_id=task.id,
            submission_id=request.submission_id,
            request_sha256=request_hash,
            task=task,
            replayed=False,
            created_at=now,
        )
        self.submissions[(task_id, request.submission_id)] = result
        self._event_for_task(
            task,
            V5EventName.HUMAN_TASK_SUBMITTED,
            f"human-submission:{request.submission_id}",
        )
        if task.status == HumanTaskStatus.COMPLETED:
            self._event_for_task(
                task,
                V5EventName.HUMAN_TASK_COMPLETED,
                f"human-completed:{request.submission_id}",
            )
            self.advance(task.run_id)
            result = result.model_copy(update={"task": self.human_tasks[task_id]})
            self.submissions[(task_id, request.submission_id)] = result
        return result

    def resume(self, run_id: UUID, request: ResumeWorkflowRunV5Request) -> WorkflowRunV5View:
        run = self.require_run(run_id)
        if run.version != request.expected_run_version:
            raise RuntimeConflict("STALE_REVISION")
        if request.checkpoint_ref not in [
            _checkpoint_ref(item) for item in self.checkpoints[run_id]
        ]:
            raise RuntimeConflict("SNAPSHOT_MISMATCH")
        return self.advance(run_id)

    def cancel(
        self, run_id: UUID, request: CancelWorkflowRunV5Request
    ) -> CancelWorkflowRunV5Response:
        run = self.require_run(run_id)
        if run.version != request.expected_run_version:
            raise RuntimeConflict("STALE_REVISION")
        cancelled_actions: list[UUID] = []
        for index, action in enumerate(self.action_executions[run_id]):
            if action.status in {"COMPLETED", "FAILED", "CANCELLED", "ESCALATED"}:
                continue
            assert_transition(action.status, ActionExecutionStatus.CANCELLED)
            action = action.model_copy(
                update={
                    "status": ActionExecutionStatus.CANCELLED,
                    "version": action.version + 1,
                    "updated_at": self.clock(),
                }
            )
            self.action_executions[run_id][index] = action
            cancelled_actions.append(action.id)
        cancelled_tasks: list[UUID] = []
        for task_id, task in list(self.human_tasks.items()):
            if task.run_id != run_id or task.status in {
                HumanTaskStatus.COMPLETED,
                HumanTaskStatus.CANCELLED,
            }:
                continue
            self.human_tasks[task_id] = task.model_copy(
                update={
                    "status": HumanTaskStatus.CANCELLED,
                    "version": task.version + 1,
                    "updated_at": self.clock(),
                }
            )
            cancelled_tasks.append(task_id)
        run = run.model_copy(
            update={
                "status": "CANCELLED",
                "version": run.version + 1,
                "finished_at": self.clock(),
            }
        )
        self.runs[run_id] = run
        self._event(
            run,
            V5EventName.RUN_CANCELLED,
            request.source_event_id,
            {"reason": request.reason},
        )
        return CancelWorkflowRunV5Response(
            run=run,
            cancelled_action_execution_ids=cancelled_actions,
            cancelled_human_task_ids=cancelled_tasks,
        )

    def debugger(self, run_id: UUID) -> RuntimeDebuggerV5View:
        run = self.require_run(run_id)
        snapshot = self._verified_snapshot(run)
        return RuntimeDebuggerV5View(
            run=run,
            snapshot_ref=run.snapshot_ref,
            workflow_topology=snapshot.workflow_topology,
            action_executions=self.action_executions[run_id],
            invocations=self.invocations[run_id],
            human_tasks=sorted(
                (task for task in self.human_tasks.values() if task.run_id == run_id),
                key=lambda task: (task.created_at, str(task.id)),
            ),
            checkpoints=self.checkpoints[run_id],
            governance_decisions=self.governance_decisions[run_id],
            process_capture_events=self.process_capture_events[run_id],
            events=self.events[run_id],
            next_event_sequence=len(self.events[run_id]) + 1,
        )

    def list_tasks(self, run_id: UUID) -> list[HumanTaskV5]:
        return [task for task in self.human_tasks.values() if task.run_id == run_id]

    def reconcile_overdue_tasks(self, run_id: UUID | None = None) -> list[HumanTaskV5]:
        now = self.clock()
        eligible = {
            HumanTaskStatus.AVAILABLE,
            HumanTaskStatus.ASSIGNED,
            HumanTaskStatus.CLAIMED,
            HumanTaskStatus.NEEDS_REVISION,
        }
        overdue = sorted(
            (
                task
                for task in self.human_tasks.values()
                if (run_id is None or task.run_id == run_id)
                and task.deadline_at is not None
                and task.deadline_at <= now
                and task.status in eligible
            ),
            key=lambda item: (item.deadline_at or item.created_at, str(item.id)),
        )
        return [self._escalate_task(task, reason="SLA_EXPIRED") for task in overdue]

    def require_run(self, run_id: UUID) -> WorkflowRunV5View:
        try:
            return self.runs[run_id]
        except KeyError as exc:
            raise KeyError("V5 Workflow Run not found") from exc

    def require_task(self, task_id: UUID) -> HumanTaskV5:
        try:
            return self.human_tasks[task_id]
        except KeyError as exc:
            raise KeyError("V5 Human Task not found") from exc

    def _verified_snapshot(self, run: WorkflowRunV5View) -> ExecutionPlanSnapshot:
        try:
            snapshot = self.snapshots[run.id]
        except KeyError as exc:
            raise SnapshotIntegrityError("Run Snapshot is unavailable") from exc
        if _snapshot_ref(snapshot) != run.snapshot_ref:
            raise SnapshotIntegrityError("snapshot content hash does not match persisted Run")
        return snapshot

    def _advance_stage(
        self,
        run: WorkflowRunV5View,
        snapshot: ExecutionPlanSnapshot,
        stage_id: str,
        stage_input: dict[str, object],
    ) -> WorkflowRunV5View | None:
        plans = [plan for plan in snapshot.action_plans if plan.stage_id == stage_id]
        available = dict(stage_input)
        outputs: dict[str, dict[str, object]] = {}
        for plan in plans:
            existing = next(
                (
                    action
                    for action in self.action_executions[run.id]
                    if action.stage_id == stage_id and action.action_id == plan.action_id
                ),
                None,
            )
            if existing is None:
                execution = self._create_action_execution(run, snapshot, plan, available)
                if plan.strategy in {"HUMAN_PRIMARY", "HUMAN_ASSISTED"}:
                    execution = self._wait_for_human(execution)
                    self._replace_action(run.id, execution)
                    self._ensure_action_task(run, snapshot, execution, plan)
                    return self._set_run_status(run.id, "WAITING_FOR_HUMAN")
                return self._set_run_status(run.id, "RUNNING")
            if existing.status != "COMPLETED":
                if existing.status == "WAITING_FOR_HUMAN":
                    self._ensure_action_task(run, snapshot, existing, plan)
                    return self._set_run_status(run.id, "WAITING_FOR_HUMAN")
                if existing.status == "FAILED":
                    return self._fail_run(run.id, existing)
                return self._set_run_status(run.id, "RUNNING")
            output = dict(existing.standard_output or {})
            outputs[plan.action_id] = output
            available = output
        stage = next(item for item in snapshot.workflow_topology.stages if item.id == stage_id)
        validation = validate_stage(snapshot, stage, outputs)
        if not validation.accepted:
            raise RuntimeConflict("VALIDATION_FAILED")
        checkpoint = StageCheckpoint(
            id=uuid5(NAMESPACE_URL, f"v5:checkpoint:{run.id}:{stage_id}:1"),
            workspace_id=run.workspace_id,
            run_id=run.id,
            stage_id=stage_id,
            sequence=len(self.checkpoints[run.id]) + 1,
            snapshot_ref=run.snapshot_ref,
            state={"standard_output": validation.standard_output},
            output_refs=list(validation.output_refs),
            validator_result={"accepted": True, "errors": []},
            content_sha256="0" * 64,
            created_at=self.clock(),
        )
        checkpoint = checkpoint.model_copy(
            update={"content_sha256": resource_content_sha256(checkpoint)}
        )
        self.checkpoints[run.id].append(checkpoint)
        checkpoint_plan = next(item for item in snapshot.action_plans if item.stage_id == stage_id)
        checkpoint_action = next(
            item for item in reversed(self.action_executions[run.id]) if item.stage_id == stage_id
        )
        self._capture(
            run,
            checkpoint_action,
            checkpoint_plan,
            V5EventName.STAGE_CHECKPOINT_CREATED,
            f"capture:checkpoint:{checkpoint.id}",
            output=validation.standard_output,
            handoff={"checkpoint_id": str(checkpoint.id), "stage_id": stage_id},
        )
        self._event(
            run,
            V5EventName.STAGE_CHECKPOINT_CREATED,
            f"checkpoint:{checkpoint.id}",
            {"stage_id": stage_id, "checkpoint_id": str(checkpoint.id)},
        )
        self._set_run_status(run.id, "RUNNING")
        return None

    def _create_action_execution(
        self,
        run: WorkflowRunV5View,
        snapshot: ExecutionPlanSnapshot,
        plan: ActionExecutionPlan,
        value: dict[str, object],
    ) -> ActionExecution:
        now = self.clock()
        execution = ActionExecution(
            id=uuid5(NAMESPACE_URL, f"v5:action:{run.id}:{plan.stage_id}:{plan.action_id}:1"),
            workspace_id=run.workspace_id,
            run_id=run.id,
            stage_id=plan.stage_id,
            action_id=plan.action_id,
            snapshot_ref=_snapshot_ref(snapshot),
            strategy=plan.strategy,
            status="PENDING",
            version=1,
            attempt=1,
            input=value,
            created_at=now,
            updated_at=now,
        )
        self.action_executions[run.id].append(execution)
        self._event(
            run,
            V5EventName.ACTION_EXECUTION_STARTED,
            f"action-started:{execution.id}",
            {"stage_id": plan.stage_id, "action_id": plan.action_id},
            aggregate_id=execution.id,
            aggregate_type="ACTION_EXECUTION",
        )
        return execution

    def pending_automatic_action(
        self, run_id: UUID
    ) -> tuple[ActionExecution, ActionExecutionPlan] | None:
        run = self.require_run(run_id)
        snapshot = self._verified_snapshot(run)
        for execution in self.action_executions[run_id]:
            if execution.strategy in {
                "HUMAN_PRIMARY",
                "HUMAN_ASSISTED",
            } or execution.status not in {
                "PENDING",
                "RESOLVING",
                "RUNNING",
            }:
                continue
            plan = next(
                item
                for item in snapshot.action_plans
                if item.stage_id == execution.stage_id and item.action_id == execution.action_id
            )
            return execution, plan
        return None

    def pending_assisted_action(
        self, run_id: UUID
    ) -> tuple[ActionExecution, ActionExecutionPlan, HumanTaskV5] | None:
        run = self.require_run(run_id)
        snapshot = self._verified_snapshot(run)
        for execution in self.action_executions[run_id]:
            if execution.strategy != "HUMAN_ASSISTED" or execution.status != "WAITING_FOR_HUMAN":
                continue
            task = next(
                (
                    item
                    for item in self.human_tasks.values()
                    if item.action_execution_id == execution.id
                ),
                None,
            )
            if task is None or "assistance" in task.request:
                continue
            plan = next(
                item
                for item in snapshot.action_plans
                if item.stage_id == execution.stage_id and item.action_id == execution.action_id
            )
            return execution, plan, task
        return None

    def apply_assisted_suggestion(
        self,
        run_id: UUID,
        *,
        task_id: UUID,
        assistance: dict[str, object],
        decisions: tuple[GovernanceDecision, ...],
        invocations: tuple[Invocation, ...],
        requests: tuple[dict[str, object], ...],
    ) -> HumanTaskV5:
        task = self.require_task(task_id)
        if task.run_id != run_id or task.kind != "ACTION_WORK":
            raise RuntimeConflict("Assisted suggestion target is not an Action work task")
        if "assistance" in task.request:
            return task
        for decision in decisions:
            if not any(item.id == decision.id for item in self.governance_decisions[run_id]):
                self.governance_decisions[run_id].append(decision)
        for invocation, request in zip(invocations, requests, strict=True):
            self._upsert_invocation(run_id, invocation)
            self.invocation_requests[invocation.id] = request
        updated = task.model_copy(
            update={
                "request": {**task.request, "assistance": assistance},
                "version": task.version + 1,
                "updated_at": self.clock(),
            }
        )
        self.human_tasks[task_id] = updated
        return updated

    def record_automatic_attempt(
        self,
        run_id: UUID,
        *,
        action: ActionExecution,
        decision: GovernanceDecision,
        invocation: Invocation | None = None,
        request: dict[str, object] | None = None,
    ) -> None:
        self._replace_action(run_id, action)
        if not any(item.id == decision.id for item in self.governance_decisions[run_id]):
            self.governance_decisions[run_id].append(decision)
            self._event(
                self.require_run(run_id),
                V5EventName.GOVERNANCE_DECISION_RECORDED,
                f"governance:{decision.id}",
                {
                    "action_execution_id": str(action.id),
                    "candidate_ordinal": decision.candidate_ordinal,
                    "outcome": decision.outcome.value,
                    "reason_codes": decision.reason_codes,
                },
                aggregate_id=action.id,
                aggregate_type="ACTION_EXECUTION",
            )
        if invocation is not None:
            self._upsert_invocation(run_id, invocation)
            if request is None:
                raise ValueError("automatic Invocation request is required")
            self.invocation_requests[invocation.id] = request
            self._event(
                self.require_run(run_id),
                V5EventName.INVOCATION_STARTED,
                f"invocation-started:{invocation.id}",
                {"invocation_id": str(invocation.id)},
                aggregate_id=action.id,
                aggregate_type="ACTION_EXECUTION",
            )

    def apply_automatic_result(
        self,
        run_id: UUID,
        *,
        action: ActionExecution,
        decisions: tuple[GovernanceDecision, ...],
        invocations: tuple[Invocation, ...],
        requests: tuple[dict[str, object], ...],
        human_fallback_required: bool,
    ) -> WorkflowRunV5View:
        if len(invocations) != len(requests):
            raise ValueError("automatic Invocation audit closure is incomplete")
        for decision in decisions:
            self.record_automatic_attempt(
                run_id,
                action=action,
                decision=decision,
            )
        for invocation, request in zip(invocations, requests, strict=True):
            self._upsert_invocation(run_id, invocation)
            self.invocation_requests[invocation.id] = request
            event_name = (
                V5EventName.INVOCATION_COMPLETED
                if invocation.status == "SUCCEEDED"
                else V5EventName.INVOCATION_FAILED
            )
            self._event(
                self.require_run(run_id),
                event_name,
                f"invocation-finished:{invocation.id}:{invocation.status}",
                {
                    "invocation_id": str(invocation.id),
                    "status": invocation.status.value,
                },
                aggregate_id=action.id,
                aggregate_type="ACTION_EXECUTION",
            )
        self._replace_action(run_id, action)
        if human_fallback_required:
            snapshot = self._verified_snapshot(self.require_run(run_id))
            plan = next(
                item
                for item in snapshot.action_plans
                if item.stage_id == action.stage_id and item.action_id == action.action_id
            )
            self._ensure_action_task(self.require_run(run_id), snapshot, action, plan)
            self._event(
                self.require_run(run_id),
                V5EventName.ACTION_EXECUTION_WAITING_FOR_HUMAN,
                f"automatic-human-fallback:{action.id}:{action.version}",
                {"action_id": action.action_id},
                aggregate_id=action.id,
                aggregate_type="ACTION_EXECUTION",
            )
            self._capture(
                self.require_run(run_id),
                action,
                plan,
                V5EventName.ACTION_EXECUTION_WAITING_FOR_HUMAN,
                f"capture:automatic-fallback:{action.id}:{action.version}",
                fallback_reason="automatic candidates exhausted or denied",
            )
            return self._set_run_status(run_id, "WAITING_FOR_HUMAN")
        if action.status == "COMPLETED":
            self._event(
                self.require_run(run_id),
                V5EventName.ACTION_EXECUTION_COMPLETED,
                f"automatic-completed:{action.id}:{action.version}",
                {"action_id": action.action_id},
                aggregate_id=action.id,
                aggregate_type="ACTION_EXECUTION",
            )
            snapshot = self._verified_snapshot(self.require_run(run_id))
            plan = next(
                item
                for item in snapshot.action_plans
                if item.stage_id == action.stage_id and item.action_id == action.action_id
            )
            self._capture(
                self.require_run(run_id),
                action,
                plan,
                V5EventName.ACTION_EXECUTION_COMPLETED,
                f"capture:automatic-completed:{action.id}:{action.version}",
                output=action.standard_output,
            )
            return self.advance(run_id)
        if action.status == "FAILED":
            return self._fail_run(run_id, action)
        return self.require_run(run_id)

    def _wait_for_human(self, execution: ActionExecution) -> ActionExecution:
        assert_transition(execution.status, ActionExecutionStatus.RESOLVING)
        execution = execution.model_copy(
            update={"status": ActionExecutionStatus.RESOLVING, "version": 2}
        )
        assert_transition(execution.status, ActionExecutionStatus.WAITING_FOR_HUMAN)
        return execution.model_copy(
            update={
                "status": ActionExecutionStatus.WAITING_FOR_HUMAN,
                "version": 3,
                "updated_at": self.clock(),
            }
        )

    def _replace_action(self, run_id: UUID, action: ActionExecution) -> None:
        for index, existing in enumerate(self.action_executions[run_id]):
            if existing.id == action.id:
                self.action_executions[run_id][index] = action
                return
        raise KeyError("Action Execution not found")

    def _upsert_invocation(self, run_id: UUID, invocation: Invocation) -> None:
        for index, existing in enumerate(self.invocations[run_id]):
            if existing.id == invocation.id:
                self.invocations[run_id][index] = invocation
                return
        self.invocations[run_id].append(invocation)

    def _fail_run(self, run_id: UUID, action: ActionExecution) -> WorkflowRunV5View:
        run = self.require_run(run_id)
        failed = run.model_copy(
            update={
                "status": "FAILED",
                "version": run.version + 1,
                "error": action.error,
                "finished_at": self.clock(),
            }
        )
        self.runs[run_id] = failed
        self._event(
            failed,
            V5EventName.ACTION_EXECUTION_FAILED,
            f"action-failed:{action.id}:{action.version}",
            {"action_id": action.action_id},
            aggregate_id=action.id,
            aggregate_type="ACTION_EXECUTION",
        )
        self._event(
            failed,
            V5EventName.RUN_FAILED,
            f"run-failed:{run_id}:{action.id}",
            {"action_execution_id": str(action.id)},
        )
        return failed

    def _ensure_action_task(
        self,
        run: WorkflowRunV5View,
        snapshot: ExecutionPlanSnapshot,
        execution: ActionExecution,
        plan: ActionExecutionPlan,
    ) -> None:
        if any(task.action_execution_id == execution.id for task in self.human_tasks.values()):
            return
        stage = next(item for item in snapshot.workflow_topology.stages if item.id == plan.stage_id)
        action = next(item for item in stage.flow.actions if item.id == plan.action_id)
        template = _human_template(snapshot, plan)
        now = self.clock()
        task = HumanTaskV5(
            id=uuid5(NAMESPACE_URL, f"v5:task:action:{execution.id}"),
            workspace_id=run.workspace_id,
            run_id=run.id,
            action_execution_id=execution.id,
            stage_id=plan.stage_id,
            action_id=plan.action_id,
            kind="ACTION_WORK",
            template_ref=plan.human_template_ref,
            request={
                "instructions": template.task_instructions,
                "input": execution.input,
                "action_contract_ref": plan.action_contract_ref.model_dump(mode="json"),
                "standard_output_schema": action.contract.standard_output_schema,
                "acceptance": [item.model_dump(mode="json") for item in action.contract.acceptance],
                "failure_semantics": action.contract.failure_semantics,
                "data_classification": action.contract.data_classification,
                "eligible_roles": template.eligible_roles,
                "assignment_policy": template.assignment_policy,
                "output_ui_schema": template.output_ui_schema,
                "sla_seconds": template.sla_seconds,
                "escalation_policy": template.escalation_policy,
                "revision_policy": template.revision_policy,
                "rejection_semantics": template.rejection_semantics,
                "notification_policy": template.notification_policy,
            },
            status="AVAILABLE",
            version=1,
            deadline_at=now + timedelta(seconds=template.sla_seconds),
            created_at=now,
            updated_at=now,
        )
        self.human_tasks[task.id] = task
        self._event_for_task(task, V5EventName.HUMAN_TASK_CREATED, f"task-created:{task.id}")
        self._capture(
            run,
            execution,
            plan,
            V5EventName.HUMAN_TASK_CREATED,
            f"capture:task-created:{task.id}",
        )

    def _ensure_gate_task(
        self, run: WorkflowRunV5View, snapshot: ExecutionPlanSnapshot, gate_id: str
    ) -> None:
        if any(
            task.gate_id == gate_id and task.run_id == run.id for task in self.human_tasks.values()
        ):
            return
        gate = next(
            item for item in snapshot.workflow_topology.human_gates if item.gate_id == gate_id
        )
        now = self.clock()
        task = HumanTaskV5(
            id=uuid5(NAMESPACE_URL, f"v5:task:gate:{run.id}:{gate_id}"),
            workspace_id=run.workspace_id,
            run_id=run.id,
            stage_id=self.checkpoints[run.id][-1].stage_id,
            gate_id=gate_id,
            kind="GATE_DECISION",
            request={
                "title": gate.title,
                "instructions": gate.instructions,
                "decision_schema": gate.decision_schema,
                "routes": gate.routes,
            },
            status="AVAILABLE",
            version=1,
            created_at=now,
            updated_at=now,
        )
        self.human_tasks[task.id] = task
        self._event_for_task(task, V5EventName.HUMAN_TASK_CREATED, f"task-created:{task.id}")

    def _submit_action(self, task: HumanTaskV5, request: SubmitHumanTaskV5Request) -> HumanTaskV5:
        run = self.require_run(task.run_id)
        snapshot = self._verified_snapshot(run)
        execution = next(
            item
            for item in self.action_executions[task.run_id]
            if item.id == task.action_execution_id
        )
        plan = next(
            item
            for item in snapshot.action_plans
            if item.stage_id == task.stage_id and item.action_id == task.action_id
        )
        assert_transition(execution.status, ActionExecutionStatus.VALIDATING)
        execution = execution.model_copy(
            update={
                "status": ActionExecutionStatus.VALIDATING,
                "version": execution.version + 1,
            }
        )
        validation = validate_action(snapshot, plan, request.output or {})
        escalated = False
        if validation.accepted:
            assert_transition(execution.status, ActionExecutionStatus.COMPLETED)
            execution = execution.model_copy(
                update={
                    "status": ActionExecutionStatus.COMPLETED,
                    "version": execution.version + 1,
                    "standard_output": validation.standard_output,
                    "validation_result": {"accepted": True, "errors": []},
                    "updated_at": self.clock(),
                }
            )
            task = task.model_copy(
                update={
                    "status": HumanTaskStatus.COMPLETED,
                    "version": task.version + 1,
                    "submission": request.model_dump(mode="json"),
                    "validation_errors": [],
                    "updated_at": self.clock(),
                }
            )
            self._event(
                run,
                V5EventName.ACTION_EXECUTION_COMPLETED,
                f"action-completed:{execution.id}:{request.submission_id}",
                {"action_id": execution.action_id},
                aggregate_id=execution.id,
                aggregate_type="ACTION_EXECUTION",
            )
        else:
            assert_transition(execution.status, ActionExecutionStatus.NEEDS_REVISION)
            execution = execution.model_copy(
                update={
                    "status": ActionExecutionStatus.NEEDS_REVISION,
                    "version": execution.version + 1,
                    "standard_output": request.output,
                    "validation_result": {
                        "accepted": False,
                        "errors": [issue.__dict__ for issue in validation.errors],
                    },
                }
            )
            template = _human_template(snapshot, plan)
            revision_policy = template.revision_policy
            raw_maximum = revision_policy.get("max_rounds", 0)
            maximum = (
                raw_maximum
                if isinstance(raw_maximum, int) and not isinstance(raw_maximum, bool)
                else 0
            )
            previous_revisions = sum(
                1
                for (submitted_task_id, _), submission in self.submissions.items()
                if submitted_task_id == task.id
                and submission.task.status == HumanTaskStatus.NEEDS_REVISION
            )
            escalated = (
                revision_policy.get("allowed") is not True
                or maximum < 1
                or previous_revisions + 1 >= maximum
            )
            target = (
                ActionExecutionStatus.ESCALATED
                if escalated
                else ActionExecutionStatus.WAITING_FOR_HUMAN
            )
            assert_transition(execution.status, target)
            execution = execution.model_copy(
                update={
                    "status": target,
                    "version": execution.version + 1,
                    "updated_at": self.clock(),
                }
            )
            errors = [issue.__dict__ for issue in validation.errors]
            revision_history = _revision_history(task)
            revision_history.append(
                {
                    "round": previous_revisions + 1,
                    "submission_id": request.submission_id,
                    "submitted_at": self.clock().isoformat(),
                    "output_summary": _redacted_summary(request.output or {}),
                    "validation_errors": errors,
                    "escalated": escalated,
                }
            )
            task = task.model_copy(
                update={
                    "status": (
                        HumanTaskStatus.ESCALATED if escalated else HumanTaskStatus.NEEDS_REVISION
                    ),
                    "version": task.version + 1,
                    "request": {
                        **task.request,
                        "revision_history": revision_history,
                    },
                    "submission": request.model_dump(mode="json"),
                    "validation_errors": errors,
                    "updated_at": self.clock(),
                }
            )
        index = self.action_executions[task.run_id].index(
            next(item for item in self.action_executions[task.run_id] if item.id == execution.id)
        )
        self.action_executions[task.run_id][index] = execution
        self.human_tasks[task.id] = task
        if escalated:
            self._event_for_task(
                task,
                V5EventName.HUMAN_TASK_ESCALATED,
                f"human-escalated:revision-limit:{request.submission_id}",
            )
        if validation.accepted:
            self._capture(
                run,
                execution,
                plan,
                V5EventName.ACTION_EXECUTION_COMPLETED,
                f"capture:human-completed:{execution.id}:{request.submission_id}",
                output=validation.standard_output,
                evidence_refs=[
                    ResourceRefV5(
                        id=f"attachment:{content_sha256({'id': attachment_id})}",
                        version=1,
                        content_sha256=content_sha256({"attachment_id": attachment_id}),
                    )
                    for attachment_id in request.attachment_ids
                ],
            )
        else:
            self._capture(
                run,
                execution,
                plan,
                (
                    V5EventName.HUMAN_TASK_ESCALATED
                    if escalated
                    else V5EventName.ACTION_EXECUTION_NEEDS_REVISION
                ),
                f"capture:needs-revision:{execution.id}:{request.submission_id}",
                output=request.output,
                validation_errors=[issue.__dict__ for issue in validation.errors],
                escalation=(
                    {
                        "reason": "REVISION_LIMIT_REACHED",
                        "policy": template.escalation_policy,
                    }
                    if escalated
                    else None
                ),
            )
        return task

    def _escalate_task(self, task: HumanTaskV5, *, reason: str) -> HumanTaskV5:
        if task.status == HumanTaskStatus.ESCALATED:
            return task
        escalated = task.model_copy(
            update={
                "status": HumanTaskStatus.ESCALATED,
                "version": task.version + 1,
                "updated_at": self.clock(),
            }
        )
        self.human_tasks[task.id] = escalated
        self._event_for_task(
            escalated,
            V5EventName.HUMAN_TASK_ESCALATED,
            f"human-escalated:{reason}:{task.id}",
        )
        if task.action_execution_id is not None:
            actions = self.action_executions[task.run_id]
            index = next(
                index
                for index, action in enumerate(actions)
                if action.id == task.action_execution_id
            )
            action = actions[index]
            if action.status == ActionExecutionStatus.WAITING_FOR_HUMAN:
                assert_transition(action.status, ActionExecutionStatus.ESCALATED)
                action = action.model_copy(
                    update={
                        "status": ActionExecutionStatus.ESCALATED,
                        "version": action.version + 1,
                        "updated_at": self.clock(),
                    }
                )
                actions[index] = action
                snapshot = self._verified_snapshot(self.require_run(task.run_id))
                plan = next(
                    item
                    for item in snapshot.action_plans
                    if item.stage_id == action.stage_id and item.action_id == action.action_id
                )
                self._capture(
                    self.require_run(task.run_id),
                    action,
                    plan,
                    V5EventName.HUMAN_TASK_ESCALATED,
                    f"capture:human-escalated:{reason}:{task.id}",
                    escalation={
                        "reason": reason,
                        "policy": _human_template(snapshot, plan).escalation_policy,
                    },
                )
        return escalated

    def _submit_gate(self, task: HumanTaskV5, request: SubmitHumanTaskV5Request) -> HumanTaskV5:
        snapshot = self._verified_snapshot(self.require_run(task.run_id))
        gate = next(
            item for item in snapshot.workflow_topology.human_gates if item.gate_id == task.gate_id
        )
        if request.selected_route not in gate.routes:
            raise RuntimeConflict("GATE_DECISION requires a Snapshot-locked branch")
        assert task.gate_id is not None
        self._selected_routes[(task.run_id, task.gate_id)] = request.selected_route
        task = task.model_copy(
            update={
                "status": HumanTaskStatus.COMPLETED,
                "version": task.version + 1,
                "submission": request.model_dump(mode="json"),
                "updated_at": self.clock(),
            }
        )
        self.human_tasks[task.id] = task
        return task

    def _set_run_status(self, run_id: UUID, status: str) -> WorkflowRunV5View:
        run = self.require_run(run_id)
        if run.status == status:
            return run
        run = run.model_copy(update={"status": status, "version": run.version + 1})
        self.runs[run_id] = run
        return run

    def _success_target(self, snapshot: ExecutionPlanSnapshot, node_id: str) -> str:
        edges = [edge for edge in snapshot.workflow_topology.edges if edge.get("source") == node_id]
        successful = [edge for edge in edges if edge.get("control", {}).get("type") == "SUCCESS"]
        if not successful:
            successful = [edge for edge in edges if edge.get("control", {}).get("default") is True]
        if len(successful) != 1:
            raise RuntimeConflict(f"Snapshot node {node_id} has no unique success route")
        return str(successful[0]["target"])

    def _route_target(
        self, snapshot: ExecutionPlanSnapshot, gate_id: str, selected_route: str
    ) -> str:
        edge = next(
            (
                item
                for item in snapshot.workflow_topology.edges
                if item.get("source") == gate_id
                and item.get("control", {}).get("route") == selected_route
            ),
            None,
        )
        if edge is None:
            raise RuntimeConflict("GATE_DECISION requires a Snapshot-locked branch")
        return str(edge["target"])

    def _event_for_task(self, task: HumanTaskV5, name: V5EventName, source_event_id: str) -> None:
        self._event(
            self.require_run(task.run_id),
            name,
            source_event_id,
            {"task_id": str(task.id), "kind": task.kind.value},
            aggregate_id=task.id,
            aggregate_type="HUMAN_TASK",
        )

    def _capture(
        self,
        run: WorkflowRunV5View,
        action: ActionExecution,
        plan: ActionExecutionPlan,
        event_name: V5EventName,
        source_event_id: str,
        *,
        output: dict[str, object] | None = None,
        validation_errors: list[dict[str, object]] | None = None,
        fallback_reason: str | None = None,
        handoff: dict[str, object] | None = None,
        evidence_refs: list[ResourceRefV5] | None = None,
        escalation: dict[str, object] | None = None,
    ) -> None:
        if not self.capture_enabled:
            return
        if any(
            item.source_event_id == source_event_id for item in self.process_capture_events[run.id]
        ):
            return
        snapshot = self._verified_snapshot(run)
        task = next(
            (item for item in self.human_tasks.values() if item.action_execution_id == action.id),
            None,
        )
        invocations = [
            item for item in self.invocations[run.id] if item.action_execution_id == action.id
        ]
        provider_ref = invocations[-1].provider_ref if invocations else None
        queue_ms = (
            max(0, int((task.updated_at - task.created_at).total_seconds() * 1000))
            if task is not None and task.claimed_by is not None
            else None
        )
        work_ms = (
            max(0, int((self.clock() - task.updated_at).total_seconds() * 1000))
            if task is not None and task.claimed_by is not None
            else None
        )
        end_to_end_ms = max(0, int((self.clock() - action.created_at).total_seconds() * 1000))
        revision_count = sum(
            1
            for (submitted_task_id, _), submission in self.submissions.items()
            if task is not None
            and submitted_task_id == task.id
            and submission.task.status
            in {HumanTaskStatus.NEEDS_REVISION, HumanTaskStatus.ESCALATED}
        ) + (1 if validation_errors else 0)
        assistance = (
            task.request.get("assistance")
            if task is not None and isinstance(task.request.get("assistance"), dict)
            else None
        )
        suggested_output = (
            assistance.get("suggestion")
            if isinstance(assistance, dict) and isinstance(assistance.get("suggestion"), dict)
            else None
        )
        human_output = (
            task.submission.get("output")
            if task is not None
            and isinstance(task.submission, dict)
            and isinstance(task.submission.get("output"), dict)
            else None
        )
        dataset_eligible = (
            action.status == "COMPLETED" and not (validation_errors or []) and output is not None
        )
        retention_until = self.clock() + timedelta(days=30)
        capture = ProcessCaptureEvent(
            id=uuid5(NAMESPACE_URL, f"v5:process-capture:{run.id}:{source_event_id}"),
            workspace_id=run.workspace_id,
            run_id=run.id,
            action_execution_id=action.id,
            event_name=event_name,
            sequence=len(self.process_capture_events[run.id]) + 1,
            source_event_id=source_event_id,
            workflow_revision_ref=snapshot.workflow_revision_ref,
            stage_id=action.stage_id,
            action_contract_ref=plan.action_contract_ref,
            human_template_ref=plan.human_template_ref,
            binding_ref=plan.execution_binding_ref,
            provider_ref=provider_ref,
            snapshot_ref=run.snapshot_ref,
            input_summary=_redacted_summary(action.input),
            output_summary=_redacted_summary(output or {}),
            suggestion_summary=(
                {
                    "status": assistance.get("status"),
                    "provider_ref": assistance.get("provider_ref"),
                    "suggestion": _redacted_summary(suggested_output or {}),
                }
                if isinstance(assistance, dict)
                else None
            ),
            human_edit_summary=(
                {
                    "submitted": True,
                    "accepted_suggestion_without_edit": (
                        suggested_output == human_output
                        if suggested_output is not None and human_output is not None
                        else False
                    ),
                    "changed_fields": (
                        sorted(
                            key
                            for key in set(suggested_output or {}) | set(human_output or {})
                            if (suggested_output or {}).get(key) != (human_output or {}).get(key)
                        )
                        if suggested_output is not None and human_output is not None
                        else []
                    ),
                    "attachment_count": len(task.submission.get("attachment_ids", [])),
                }
                if task is not None and task.submission is not None
                else None
            ),
            evidence_refs=evidence_refs or [],
            queue_duration_ms=queue_ms,
            work_duration_ms=work_ms,
            end_to_end_duration_ms=end_to_end_ms,
            validation_errors=validation_errors or [],
            revision_count=revision_count,
            fallback_reason=fallback_reason,
            handoff=handoff,
            escalation=escalation,
            data_classification=next(
                item.contract.data_classification
                for stage in snapshot.workflow_topology.stages
                if stage.id == action.stage_id
                for item in stage.flow.actions
                if item.id == action.action_id
            ),
            purpose="workflow_execution_observability",
            consent_policy_ref=ResourceRefV5(
                id="consent.process-observation",
                version=1,
                content_sha256="d" * 64,
            ),
            redaction_policy_ref=ResourceRefV5(
                id="redaction.metadata-only",
                version=1,
                content_sha256="e" * 64,
            ),
            occurred_at=self.clock(),
            retention_until=retention_until,
            dataset_eligible=dataset_eligible,
            content_sha256="0" * 64,
        )
        capture = capture.model_copy(update={"content_sha256": resource_content_sha256(capture)})
        self.process_capture_events[run.id].append(capture)
        self._event(
            run,
            V5EventName.PROCESS_CAPTURE_RECORDED,
            f"process-capture-recorded:{capture.id}",
            {
                "capture_event_id": str(capture.id),
                "source_event_id": source_event_id,
                "dataset_eligible": dataset_eligible,
            },
            aggregate_id=action.id,
            aggregate_type="ACTION_EXECUTION",
        )

    def _event(
        self,
        run: WorkflowRunV5View,
        name: V5EventName,
        source_event_id: str,
        payload: dict[str, object],
        *,
        aggregate_id: UUID | None = None,
        aggregate_type: str = "RUN",
    ) -> None:
        if any(item.source_event_id == source_event_id for item in self.events[run.id]):
            return
        sequence = len(self.events[run.id]) + 1
        self.events[run.id].append(
            RuntimeEventV5(
                id=uuid5(NAMESPACE_URL, f"v5:event:{run.id}:{source_event_id}"),
                workspace_id=run.workspace_id,
                aggregate_type=aggregate_type,
                aggregate_id=aggregate_id or run.id,
                run_id=run.id,
                event_name=name,
                sequence=sequence,
                source_event_id=source_event_id,
                payload=payload,
                occurred_at=self.clock(),
            )
        )


def _snapshot_ref(snapshot: ExecutionPlanSnapshot) -> ResourceRefV5:
    return ResourceRefV5(
        id=snapshot.id,
        version=snapshot.version,
        content_sha256=snapshot.content_sha256,
    )


def _checkpoint_ref(checkpoint: StageCheckpoint) -> ResourceRefV5:
    return ResourceRefV5(
        id=str(checkpoint.id),
        version=checkpoint.sequence,
        content_sha256=checkpoint.content_sha256,
    )


def _human_template(
    snapshot: ExecutionPlanSnapshot, plan: ActionExecutionPlan
) -> HumanProviderTemplate:
    descriptor = next(
        (
            item
            for item in snapshot.human_tasks
            if item.get("kind") == "ACTION_WORK"
            and item.get("stage_id") == plan.stage_id
            and item.get("action_id") == plan.action_id
        ),
        None,
    )
    if descriptor is None:
        raise SnapshotIntegrityError("Snapshot has no locked Human template descriptor")
    try:
        template = HumanProviderTemplate.model_validate(descriptor.get("template"))
    except ValueError as exc:
        raise SnapshotIntegrityError("Snapshot Human template is invalid") from exc
    template_ref = ResourceRefV5(
        id=template.id,
        version=template.version,
        content_sha256=template.content_sha256,
    )
    if (
        plan.human_template_ref != template_ref
        or template.content_sha256 != resource_content_sha256(template)
    ):
        raise SnapshotIntegrityError("Snapshot Human template lock does not match Action plan")
    return template


def _revision_history(task: HumanTaskV5) -> list[dict[str, object]]:
    value = task.request.get("revision_history")
    if not isinstance(value, list):
        return []
    return [dict(item) for item in value if isinstance(item, dict)]


def _redacted_summary(value: dict[str, object]) -> dict[str, object]:
    return {
        "field_names": sorted(value),
        "field_count": len(value),
        "values_redacted": True,
        "content_sha256": content_sha256(value),
    }
