from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from agent_contracts import (
    ArtifactRef,
    CapabilityManifest,
    CapabilityResult,
    InvocationEnvelope,
    Role,
    RunStatus,
    SecretRef,
    SolutionLock,
    SolutionManifest,
    content_sha256,
)
from agent_contracts.base import JsonObject
from agent_contracts.enums import InvocationStatus
from agent_contracts.solutions import ManifestNode
from agent_sdk.auth import Principal
from agent_sdk.db.models import Approval, Artifact, CapabilityRecord, Invocation, Run, Step
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from runtime_api.errors import Conflict, ResourceNotFound
from runtime_api.repository import RuntimeRepository


class RunCancelled(Exception):
    pass


class RunAwaitingApproval(Exception):
    def __init__(self, approval_id: UUID) -> None:
        self.approval_id = approval_id
        super().__init__(str(approval_id))


@dataclass(frozen=True)
class StepStart:
    envelope: InvocationEnvelope | None
    cached_output: JsonObject | None = None


class RunnerRepository:
    def __init__(self, session: AsyncSession, workspace_id: UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def start_run(self, run_id: UUID) -> tuple[Run, SolutionManifest, SolutionLock]:
        run = await self._require_run(run_id, for_update=True)
        if RunStatus(run.status) is RunStatus.CANCELLING:
            await self._set_cancelled(run)
            raise RunCancelled(str(run.id))
        if RunStatus(run.status) in {
            RunStatus.CANCELLED,
            RunStatus.SUCCEEDED,
            RunStatus.FAILED,
            RunStatus.TIMED_OUT,
        }:
            raise Conflict(f"run is already terminal: {run.status}")
        release, manifest, solution_lock = await self._runtime_repository(run).require_release(
            solution_id=run.solution_id,
            solution_version=run.solution_version,
        )
        if (
            solution_lock.artifact_sha256 is not None
            and release.artifact_sha256 != solution_lock.artifact_sha256
        ):
            raise ValueError("release artifact hash does not match solution lock")
        if solution_lock.manifest_sha256 != content_sha256(manifest):
            raise ValueError("release manifest hash does not match solution lock")
        manifest_resources = [
            *manifest.schema_refs,
            *manifest.prompt_refs,
            *manifest.policy_refs,
            *manifest.knowledge_refs,
            *manifest.model_profile_refs,
            *manifest.evaluation_refs,
        ]
        if solution_lock.resources != manifest_resources:
            raise ValueError("release resources do not match solution lock")
        if RunStatus(run.status) is RunStatus.QUEUED:
            run.status = RunStatus.RUNNING
            await self._runtime_repository(run).append_event(
                run=run,
                event_type="run.started",
                status=RunStatus.RUNNING,
            )
        return run, manifest, solution_lock

    async def begin_step(
        self,
        *,
        run_id: UUID,
        node: ManifestNode,
        state: JsonObject,
        solution_lock: SolutionLock,
    ) -> StepStart:
        run = await self._require_run(run_id, for_update=True)
        if RunStatus(run.status) is RunStatus.CANCELLING:
            await self._set_cancelled(run)
            raise RunCancelled(str(run.id))
        step = await self.session.scalar(
            select(Step).where(Step.run_id == run.id, Step.node_id == node.id)
        )
        if step is not None:
            if InvocationStatus(step.status) is InvocationStatus.SUCCEEDED:
                return StepStart(envelope=None, cached_output=step.output or {})
            await self._check_existing_approval(run=run, step=step, node=node)
            invocation = await self.session.scalar(
                select(Invocation).where(Invocation.step_id == step.id)
            )
            if invocation is None:
                raise RuntimeError("persisted step has no invocation")
            return StepStart(envelope=InvocationEnvelope.model_validate(invocation.envelope))

        locked = next(
            (item for item in solution_lock.capabilities if item.node_id == node.id),
            None,
        )
        if locked is None or locked.capability != node.capability:
            raise ValueError(f"node {node.id} is not pinned by the solution lock")
        capability_record = await self.session.scalar(
            select(CapabilityRecord).where(
                CapabilityRecord.capability_id == node.capability.id,
                CapabilityRecord.version == node.capability.version,
            )
        )
        if capability_record is None:
            raise ResourceNotFound(f"capability is not registered: {node.capability.id}")
        capability = CapabilityManifest.model_validate(capability_record.manifest)
        if capability.executor_ref != locked.executor_ref:
            raise ValueError(f"node {node.id} executor does not match solution lock")
        if capability.content_sha256 != node.capability.content_sha256:
            raise ValueError(f"node {node.id} capability hash does not match solution lock")

        artifact_ids = [UUID(item) for item in run.artifact_refs]
        artifacts = list(
            (
                await self.session.scalars(select(Artifact).where(Artifact.id.in_(artifact_ids)))
            ).all()
        )
        if len(artifacts) != len(artifact_ids):
            raise ResourceNotFound("one or more run artifacts are unavailable")
        requires_approval = node.approval.required or capability.side_effects.requires_approval
        step = Step(
            workspace_id=run.workspace_id,
            run_id=run.id,
            node_id=node.id,
            capability_id=node.capability.id,
            capability_version=node.capability.version,
            status=(InvocationStatus.QUEUED if requires_approval else InvocationStatus.RUNNING),
            input=state,
        )
        self.session.add(step)
        await self.session.flush()
        invocation_id = uuid4()
        envelope = InvocationEnvelope(
            workspace_id=str(run.workspace_id),
            run_id=str(run.id),
            step_id=str(step.id),
            invocation_id=str(invocation_id),
            solution_id=run.solution_id,
            solution_version=run.solution_version,
            solution_lock_sha256=content_sha256(solution_lock),
            capability=node.capability,
            input=state,
            artifact_refs=[_artifact_ref(item) for item in artifacts],
            secret_refs=[
                SecretRef(
                    provider=str(node.config.get("secret_provider") or "environment"),
                    name=name,
                )
                for name in capability.secret_refs
            ],
            permissions=capability.permissions,
            deadline=datetime.now(UTC) + timedelta(seconds=node.timeout_seconds),
            idempotency_key=f"{run.id}:{node.id}",
            trace_id=run.trace_id,
        )
        self.session.add(
            Invocation(
                id=invocation_id,
                workspace_id=run.workspace_id,
                run_id=run.id,
                step_id=step.id,
                capability_id=node.capability.id,
                capability_version=node.capability.version,
                idempotency_key=envelope.idempotency_key,
                status=InvocationStatus.QUEUED,
                envelope=envelope.model_dump(mode="json"),
            )
        )
        if requires_approval:
            expires_at = (
                datetime.now(UTC) + timedelta(seconds=node.approval.expires_after_seconds)
                if node.approval.expires_after_seconds is not None
                else None
            )
            approval = Approval(
                workspace_id=run.workspace_id,
                run_id=run.id,
                step_id=step.id,
                status="PENDING",
                required_role=node.approval.role,
                requested_by=run.created_by,
                expires_at=expires_at,
            )
            self.session.add(approval)
            await self.session.flush()
            run.status = RunStatus.WAITING_APPROVAL
            await self._runtime_repository(run).append_event(
                run=run,
                event_type="approval.requested",
                status=RunStatus.WAITING_APPROVAL,
                step_id=step.id,
                invocation_id=invocation_id,
                capability_id=node.capability.id,
                capability_version=node.capability.version,
                payload={
                    "approval_id": str(approval.id),
                    "required_role": approval.required_role,
                    "expires_at": approval.expires_at.isoformat()
                    if approval.expires_at
                    else None,
                },
            )
            raise RunAwaitingApproval(approval.id)
        await self._runtime_repository(run).append_event(
            run=run,
            event_type="step.started",
            status=RunStatus.RUNNING,
            step_id=step.id,
            invocation_id=invocation_id,
            capability_id=node.capability.id,
            capability_version=node.capability.version,
            payload={"node_id": node.id},
        )
        return StepStart(envelope=envelope)

    async def _check_existing_approval(
        self,
        *,
        run: Run,
        step: Step,
        node: ManifestNode,
    ) -> None:
        approval = await self.session.scalar(
            select(Approval).where(Approval.run_id == run.id, Approval.step_id == step.id)
        )
        if approval is None:
            return
        if approval.status == "PENDING":
            if approval.expires_at is not None and approval.expires_at <= datetime.now(UTC):
                approval.status = "EXPIRED"
                await self._set_cancelled(run, reason="approval_expired")
                raise RunCancelled(str(run.id))
            run.status = RunStatus.WAITING_APPROVAL
            raise RunAwaitingApproval(approval.id)
        if approval.status != "APPROVED":
            await self._set_cancelled(run, reason="approval_rejected")
            raise RunCancelled(str(run.id))
        if InvocationStatus(step.status) is InvocationStatus.QUEUED:
            step.status = InvocationStatus.RUNNING
            invocation = await self.session.scalar(
                select(Invocation).where(Invocation.step_id == step.id)
            )
            await self._runtime_repository(run).append_event(
                run=run,
                event_type="step.started",
                status=RunStatus.RUNNING,
                step_id=step.id,
                invocation_id=invocation.id if invocation else None,
                capability_id=node.capability.id,
                capability_version=node.capability.version,
                payload={"node_id": node.id},
            )

    async def finish_step(self, result: CapabilityResult) -> JsonObject:
        invocation_id = UUID(result.invocation_id)
        invocation = await self.session.scalar(
            select(Invocation).where(Invocation.id == invocation_id).with_for_update()
        )
        if invocation is None:
            raise ResourceNotFound("invocation not found")
        run = await self._require_run(invocation.run_id)
        step = await self.session.scalar(select(Step).where(Step.id == invocation.step_id))
        if step is None:
            raise RuntimeError("invocation has no persisted step")
        invocation.status = result.status
        invocation.result = result.output if result.status is InvocationStatus.SUCCEEDED else None
        invocation.error = result.error.model_dump(mode="json") if result.error else None
        step.status = result.status
        step.output = result.output if result.status is InvocationStatus.SUCCEEDED else None
        step.error = result.error.model_dump(mode="json") if result.error else None
        if (
            RunStatus(run.status) is RunStatus.CANCELLING
            or result.status is InvocationStatus.CANCELLED
        ):
            await self._set_cancelled(run)
            raise RunCancelled(str(run.id))
        event_type = (
            "step.succeeded" if result.status is InvocationStatus.SUCCEEDED else "step.failed"
        )
        await self._runtime_repository(run).append_event(
            run=run,
            event_type=event_type,
            status=RunStatus.RUNNING,
            step_id=step.id,
            invocation_id=invocation.id,
            capability_id=step.capability_id,
            capability_version=step.capability_version,
            payload={
                "node_id": step.node_id,
                "invocation_status": result.status,
                "metrics": result.metrics,
                "warnings": result.warnings,
                "error_code": result.error.code if result.error else None,
            },
        )
        return result.output

    async def succeed_run(self, run_id: UUID, result: JsonObject) -> None:
        run = await self._require_run(run_id, for_update=True)
        run.status = RunStatus.SUCCEEDED
        run.result = result
        await self._runtime_repository(run).append_event(
            run=run,
            event_type="run.succeeded",
            status=RunStatus.SUCCEEDED,
        )

    async def fail_run(self, run_id: UUID, exc: Exception) -> None:
        run = await self._require_run(run_id, for_update=True)
        if RunStatus(run.status) is RunStatus.CANCELLED:
            return
        run.status = RunStatus.FAILED
        run.error = {"type": type(exc).__name__, "code": "run_execution_failed"}
        await self._runtime_repository(run).append_event(
            run=run,
            event_type="run.failed",
            status=RunStatus.FAILED,
            payload={"error_type": type(exc).__name__},
        )

    async def timeout_run(self, run_id: UUID) -> None:
        run = await self._require_run(run_id, for_update=True)
        if RunStatus(run.status) in {
            RunStatus.CANCELLED,
            RunStatus.SUCCEEDED,
            RunStatus.FAILED,
            RunStatus.TIMED_OUT,
        }:
            return
        run.status = RunStatus.TIMED_OUT
        run.error = {"type": "TimeoutError", "code": "run_timeout"}
        await self._runtime_repository(run).append_event(
            run=run,
            event_type="run.timed_out",
            status=RunStatus.TIMED_OUT,
        )

    async def _set_cancelled(self, run: Run, *, reason: str | None = None) -> None:
        if RunStatus(run.status) is RunStatus.CANCELLED:
            return
        run.status = RunStatus.CANCELLED
        await self._runtime_repository(run).append_event(
            run=run,
            event_type="run.cancelled",
            status=RunStatus.CANCELLED,
            payload={"reason": reason} if reason else {},
        )

    async def _require_run(self, run_id: UUID, *, for_update: bool = False) -> Run:
        statement = select(Run).where(Run.id == run_id)
        if for_update:
            statement = statement.with_for_update()
        run = await self.session.scalar(statement)
        if run is None:
            raise ResourceNotFound("run not found")
        return run

    def _runtime_repository(self, run: Run) -> RuntimeRepository:
        principal = Principal(
            subject="runtime-runner",
            user_id=run.created_by,
            workspace_id=run.workspace_id,
            roles=frozenset({Role.OPERATOR}),
        )
        return RuntimeRepository(self.session, principal)


def _artifact_ref(artifact: Artifact) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=str(artifact.id),
        filename=artifact.filename,
        content_type=artifact.content_type,
        sha256=artifact.sha256,
        size_bytes=artifact.size_bytes,
        sensitivity=artifact.sensitivity,
    )
