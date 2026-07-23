from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from agent_contracts import (
    ApprovalResolution,
    ApprovalView,
    Role,
    RunEvent,
    RunStatus,
    SolutionLock,
    SolutionManifest,
)
from agent_contracts.base import JsonObject
from agent_sdk.auth import Principal
from agent_sdk.db.models import (
    Approval,
    Artifact,
    AuditLog,
    Invocation,
    PublishedSolution,
    Run,
    RunEventRecord,
    Thread,
)
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from runtime_api.errors import Conflict, ResourceNotFound


class RuntimeRepository:
    def __init__(self, session: AsyncSession, principal: Principal) -> None:
        self.session = session
        self.principal = principal

    async def create_thread(self, *, title: str) -> Thread:
        thread = Thread(
            workspace_id=self.principal.workspace_id,
            title=title,
            created_by=self.principal.user_id,
        )
        self.session.add(thread)
        await self.session.flush()
        await self.audit(
            action="thread.created",
            resource_type="thread",
            resource_id=str(thread.id),
            detail={"title_length": len(title)},
        )
        return thread

    async def list_threads(self, *, include_archived: bool = False) -> list[Thread]:
        statement = select(Thread).order_by(Thread.updated_at.desc())
        if not include_archived:
            statement = statement.where(Thread.archived.is_(False))
        return list((await self.session.scalars(statement)).all())

    async def require_thread(self, thread_id: UUID) -> Thread:
        thread = await self.session.scalar(select(Thread).where(Thread.id == thread_id))
        if thread is None:
            raise ResourceNotFound("thread not found")
        return thread

    async def update_thread(
        self,
        thread_id: UUID,
        *,
        title: str | None,
        archived: bool | None,
    ) -> Thread:
        thread = await self.require_thread(thread_id)
        if title is not None:
            thread.title = title
        if archived is not None:
            thread.archived = archived
        await self.session.flush()
        await self.audit(
            action="thread.updated",
            resource_type="thread",
            resource_id=str(thread.id),
            detail={"archived": thread.archived},
        )
        return thread

    async def require_release(
        self,
        *,
        solution_id: str,
        solution_version: str,
    ) -> tuple[PublishedSolution, SolutionManifest, SolutionLock]:
        release = await self.session.scalar(
            select(PublishedSolution).where(
                PublishedSolution.solution_id == solution_id,
                PublishedSolution.version == solution_version,
            )
        )
        if release is None:
            raise ResourceNotFound("published solution version not found")
        return (
            release,
            SolutionManifest.model_validate(release.manifest),
            SolutionLock.model_validate(release.solution_lock),
        )

    async def list_releases(self) -> list[PublishedSolution]:
        return list(
            (
                await self.session.scalars(
                    select(PublishedSolution).order_by(
                        PublishedSolution.solution_id,
                        PublishedSolution.version.desc(),
                    )
                )
            ).all()
        )

    async def create_run(
        self,
        *,
        thread: Thread,
        solution_id: str,
        solution_version: str,
        entrypoint: str,
        run_input: JsonObject,
        artifact_refs: list[str],
        trace_id: str,
        idempotency_key: str,
        timeout_seconds: int = 600,
    ) -> tuple[Run, bool]:
        run_id = uuid4()
        statement = (
            insert(Run)
            .values(
                id=run_id,
                workspace_id=self.principal.workspace_id,
                thread_id=thread.id,
                solution_id=solution_id,
                solution_version=solution_version,
                entrypoint=entrypoint,
                status=RunStatus.QUEUED,
                input=run_input,
                artifact_refs=artifact_refs,
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                deadline_at=datetime.now(UTC) + timedelta(seconds=timeout_seconds),
                created_by=self.principal.user_id,
            )
            .on_conflict_do_nothing(index_elements=[Run.workspace_id, Run.idempotency_key])
            .returning(Run.id)
        )
        inserted_id = await self.session.scalar(statement)
        if inserted_id is not None:
            inserted = await self.require_run(inserted_id)
            await self.audit(
                action="run.created",
                resource_type="run",
                resource_id=str(inserted.id),
                detail={
                    "solution_id": solution_id,
                    "solution_version": solution_version,
                    "entrypoint": entrypoint,
                    "artifact_count": len(artifact_refs),
                },
            )
            return inserted, True
        existing = await self.session.scalar(
            select(Run).where(Run.idempotency_key == idempotency_key)
        )
        if existing is None:
            raise RuntimeError("idempotent run insert did not return an existing row")
        if (
            existing.thread_id != thread.id
            or existing.solution_id != solution_id
            or existing.solution_version != solution_version
            or existing.entrypoint != entrypoint
            or existing.input != run_input
            or existing.artifact_refs != artifact_refs
        ):
            raise Conflict("idempotency key was already used for a different run request")
        return existing, False

    async def active_invocation_ids(self, run_id: UUID) -> list[UUID]:
        await self.require_run(run_id)
        return list(
            (
                await self.session.scalars(
                    select(Invocation.id).where(
                        Invocation.run_id == run_id,
                        Invocation.status.in_(["QUEUED", "RUNNING"]),
                    )
                )
            ).all()
        )

    async def resolve_approval(
        self,
        *,
        run_id: UUID,
        approval_id: UUID,
        resolution: ApprovalResolution,
    ) -> tuple[Approval, Run, list[RunEvent], bool]:
        run = await self.require_run(run_id, for_update=True)
        approval = await self.session.scalar(
            select(Approval)
            .where(Approval.id == approval_id, Approval.run_id == run_id)
            .with_for_update()
        )
        if approval is None:
            raise ResourceNotFound("approval not found")
        try:
            required_role = Role(approval.required_role)
        except ValueError as exc:
            raise Conflict("approval has an invalid required role") from exc
        self.principal.require_any_role(required_role)
        if approval.requested_by == self.principal.user_id:
            raise Conflict("approval requester cannot resolve their own approval")
        if approval.status != "PENDING":
            if approval.resolution == resolution.decision:
                return approval, run, [], False
            raise Conflict("approval is already resolved")
        if approval.expires_at is not None and approval.expires_at <= datetime.now(UTC):
            approval.status = "EXPIRED"
            approval.updated_at = datetime.now(UTC)
            run.status = RunStatus.CANCELLED
            expired_events = [
                await self.append_event(
                    run=run,
                    event_type="approval.expired",
                    status=RunStatus.CANCELLED,
                    step_id=approval.step_id,
                    payload={"approval_id": str(approval.id)},
                ),
                await self.append_event(
                    run=run,
                    event_type="run.cancelled",
                    status=RunStatus.CANCELLED,
                    payload={"reason": "approval_expired"},
                ),
            ]
            await self.audit(
                action="approval.expired",
                resource_type="approval",
                resource_id=str(approval.id),
                detail={"run_id": str(run.id), "step_id": str(approval.step_id)},
            )
            return approval, run, expired_events, False

        approval.status = "APPROVED" if resolution.decision == "approve" else "REJECTED"
        approval.resolution = resolution.decision
        approval.comment = resolution.comment
        approval.resolved_by = self.principal.user_id
        approval.updated_at = datetime.now(UTC)
        events: list[RunEvent] = []
        if resolution.decision == "approve":
            run.status = RunStatus.RUNNING
            events.append(
                await self.append_event(
                    run=run,
                    event_type="approval.approved",
                    status=RunStatus.RUNNING,
                    step_id=approval.step_id,
                    payload={"approval_id": str(approval.id)},
                )
            )
        else:
            run.status = RunStatus.CANCELLED
            events.append(
                await self.append_event(
                    run=run,
                    event_type="approval.rejected",
                    status=RunStatus.CANCELLED,
                    step_id=approval.step_id,
                    payload={"approval_id": str(approval.id)},
                )
            )
            events.append(
                await self.append_event(
                    run=run,
                    event_type="run.cancelled",
                    status=RunStatus.CANCELLED,
                    payload={"reason": "approval_rejected"},
                )
            )
        await self.session.flush()
        await self.audit(
            action=f"approval.{resolution.decision}",
            resource_type="approval",
            resource_id=str(approval.id),
            detail={"run_id": str(run.id), "step_id": str(approval.step_id)},
        )
        return approval, run, events, True

    async def require_artifacts(self, artifact_ids: list[UUID]) -> list[Artifact]:
        if not artifact_ids:
            return []
        artifacts = list(
            (
                await self.session.scalars(select(Artifact).where(Artifact.id.in_(artifact_ids)))
            ).all()
        )
        if {artifact.id for artifact in artifacts} != set(artifact_ids):
            raise ResourceNotFound("one or more artifacts were not found")
        return artifacts

    async def create_artifact(
        self,
        *,
        artifact_id: UUID,
        object_key: str,
        filename: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        sensitivity: str,
    ) -> Artifact:
        artifact = Artifact(
            id=artifact_id,
            workspace_id=self.principal.workspace_id,
            object_key=object_key,
            filename=filename,
            content_type=content_type,
            size_bytes=size_bytes,
            sha256=sha256,
            sensitivity=sensitivity,
            created_by=self.principal.user_id,
        )
        self.session.add(artifact)
        await self.session.flush()
        await self.audit(
            action="artifact.created",
            resource_type="artifact",
            resource_id=str(artifact.id),
            after_sha256=sha256,
            detail={
                "content_type": content_type,
                "size_bytes": size_bytes,
                "sensitivity": sensitivity,
            },
        )
        return artifact

    async def require_artifact(self, artifact_id: UUID) -> Artifact:
        artifact = await self.session.scalar(select(Artifact).where(Artifact.id == artifact_id))
        if artifact is None:
            raise ResourceNotFound("artifact not found")
        return artifact

    async def require_run(self, run_id: UUID, *, for_update: bool = False) -> Run:
        statement = select(Run).where(Run.id == run_id)
        if for_update:
            statement = statement.with_for_update()
        run = await self.session.scalar(statement)
        if run is None:
            raise ResourceNotFound("run not found")
        return run

    async def append_event(
        self,
        *,
        run: Run,
        event_type: str,
        status: RunStatus,
        payload: JsonObject | None = None,
        step_id: UUID | None = None,
        invocation_id: UUID | None = None,
        capability_id: str | None = None,
        capability_version: str | None = None,
    ) -> RunEvent:
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:run_id, 0))"),
            {"run_id": str(run.id)},
        )
        last_seq = await self.session.scalar(
            select(func.max(RunEventRecord.seq)).where(RunEventRecord.run_id == run.id)
        )
        record = RunEventRecord(
            workspace_id=run.workspace_id,
            run_id=run.id,
            thread_id=run.thread_id,
            step_id=step_id,
            invocation_id=invocation_id,
            seq=(last_seq or 0) + 1,
            event_type=event_type,
            solution_id=run.solution_id,
            solution_version=run.solution_version,
            capability_id=capability_id,
            capability_version=capability_version,
            status=status,
            trace_id=run.trace_id,
            payload=sanitize_event_payload(payload or {}),
        )
        self.session.add(record)
        await self.session.flush()
        await self.session.refresh(record)
        return event_from_record(record)

    async def list_events(self, run_id: UUID, *, after_seq: int = 0) -> list[RunEvent]:
        await self.require_run(run_id)
        records = await self.session.scalars(
            select(RunEventRecord)
            .where(RunEventRecord.run_id == run_id, RunEventRecord.seq > after_seq)
            .order_by(RunEventRecord.seq)
        )
        return [event_from_record(record) for record in records]

    async def audit(
        self,
        *,
        action: str,
        resource_type: str,
        resource_id: str,
        before_sha256: str | None = None,
        after_sha256: str | None = None,
        detail: JsonObject | None = None,
    ) -> None:
        self.session.add(
            AuditLog(
                workspace_id=self.principal.workspace_id,
                actor_user_id=self.principal.user_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                before_sha256=before_sha256,
                after_sha256=after_sha256,
                detail=sanitize_event_payload(detail or {}),
            )
        )


def event_from_record(record: RunEventRecord) -> RunEvent:
    return RunEvent(
        event_id=str(record.id),
        seq=record.seq,
        event_type=record.event_type,
        occurred_at=record.occurred_at,
        workspace_id=str(record.workspace_id),
        thread_id=str(record.thread_id),
        run_id=str(record.run_id),
        step_id=str(record.step_id) if record.step_id else None,
        invocation_id=str(record.invocation_id) if record.invocation_id else None,
        solution_id=record.solution_id,
        solution_version=record.solution_version,
        capability_id=record.capability_id,
        capability_version=record.capability_version,
        status=RunStatus(record.status),
        trace_id=record.trace_id,
        payload=record.payload,
    )


def approval_view(record: Approval) -> ApprovalView:
    return ApprovalView(
        id=str(record.id),
        workspace_id=str(record.workspace_id),
        run_id=str(record.run_id),
        step_id=str(record.step_id),
        status=record.status,
        required_role=record.required_role,
        requested_by=str(record.requested_by),
        resolved_by=str(record.resolved_by) if record.resolved_by else None,
        resolution=record.resolution,
        comment=record.comment,
        expires_at=record.expires_at,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


_SENSITIVE_EVENT_KEYS = {
    "content",
    "content_base64",
    "input",
    "message",
    "patient",
    "prompt",
    "raw_text",
    "secret",
}


def sanitize_event_payload(payload: JsonObject) -> JsonObject:
    sanitized: JsonObject = {}
    for key, value in payload.items():
        if key.lower() in _SENSITIVE_EVENT_KEYS:
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, dict):
            sanitized[key] = sanitize_event_payload(value)
        elif isinstance(value, str) and len(value) > 500:
            sanitized[key] = f"{value[:500]}…"
        else:
            sanitized[key] = value
    return sanitized
