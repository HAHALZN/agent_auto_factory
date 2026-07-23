from __future__ import annotations

from uuid import UUID, uuid4

from agent_contracts import (
    ArtifactView,
    RunEvent,
    RunStatus,
    RunView,
    ThreadView,
    content_sha256,
)
from agent_contracts.runtime import CreateRunRequest
from agent_sdk.db.models import Artifact, Run, Thread

from runtime_api.errors import Conflict, InvalidRunRequest
from runtime_api.repository import RuntimeRepository
from runtime_api.schema_resolver import validate_entrypoint_input

TERMINAL_RUN_STATUSES = {
    RunStatus.CANCELLED,
    RunStatus.SUCCEEDED,
    RunStatus.FAILED,
    RunStatus.TIMED_OUT,
}


class RuntimeService:
    def __init__(
        self,
        repository: RuntimeRepository,
        *,
        require_clinical_approval: bool = False,
        run_timeout_seconds: int = 600,
    ) -> None:
        self.repository = repository
        self.require_clinical_approval = require_clinical_approval
        self.run_timeout_seconds = run_timeout_seconds

    async def create_run(
        self,
        request: CreateRunRequest,
        *,
        idempotency_key: str,
    ) -> tuple[Run, RunEvent | None, bool]:
        try:
            thread_id = UUID(request.thread_id)
            artifact_ids = [UUID(item) for item in request.artifact_refs]
        except ValueError as exc:
            raise InvalidRunRequest("thread_id and artifact_refs must contain UUIDs") from exc
        thread = await self.repository.require_thread(thread_id)
        release, manifest, solution_lock = await self.repository.require_release(
            solution_id=request.solution_id,
            solution_version=request.solution_version,
        )
        if self.require_clinical_approval and not release.clinical_approved:
            raise InvalidRunRequest("solution has no clinical approval for production execution")
        if (
            solution_lock.solution_id != manifest.id
            or solution_lock.solution_version != manifest.version
        ):
            raise InvalidRunRequest("published manifest and solution lock identity do not match")
        if solution_lock.manifest_sha256 != content_sha256(manifest):
            raise InvalidRunRequest("published manifest hash does not match solution lock")
        entrypoint = next(
            (item for item in manifest.entrypoints if item.name == request.entrypoint),
            None,
        )
        if entrypoint is None:
            raise InvalidRunRequest("entrypoint is not present in the published solution")
        artifacts = await self.repository.require_artifacts(artifact_ids)
        normalized_input = validate_entrypoint_input(
            entrypoint.input_schema_ref,
            request.input,
            artifacts,
        )
        if entrypoint.output_schema_ref.endswith("mronj-result.v1.json"):
            normalized_input["provenance"] = {
                "manifest_sha256": solution_lock.manifest_sha256,
                "solution_version": manifest.version,
                "ruleset_version": "1.0.0",
                "prompt_versions": [
                    f"{item.id}@{item.version}" for item in manifest.prompt_refs
                ],
                "model_profile": (
                    f"{manifest.model_profile_refs[0].id}@"
                    f"{manifest.model_profile_refs[0].version}"
                    if manifest.model_profile_refs
                    else None
                ),
                "metadata": {
                    "resource_hashes": {
                        item.id: item.content_sha256
                        for item in [
                            *manifest.schema_refs,
                            *manifest.prompt_refs,
                            *manifest.policy_refs,
                            *manifest.knowledge_refs,
                            *manifest.model_profile_refs,
                            *manifest.evaluation_refs,
                        ]
                    }
                },
            }
        run, created = await self.repository.create_run(
            thread=thread,
            solution_id=request.solution_id,
            solution_version=request.solution_version,
            entrypoint=request.entrypoint,
            run_input=normalized_input,
            artifact_refs=[str(item) for item in artifact_ids],
            trace_id=uuid4().hex,
            idempotency_key=idempotency_key,
            timeout_seconds=self.run_timeout_seconds,
        )
        if not created:
            return run, None, False
        event = await self.repository.append_event(
            run=run,
            event_type="run.queued",
            status=RunStatus.QUEUED,
            payload={"entrypoint": request.entrypoint, "artifact_count": len(artifacts)},
        )
        return run, event, True

    async def cancel_run(self, run_id: UUID) -> tuple[Run, RunEvent]:
        run = await self.repository.require_run(run_id, for_update=True)
        current_status = RunStatus(run.status)
        if current_status in TERMINAL_RUN_STATUSES:
            raise Conflict(f"run is already terminal: {current_status}")
        run.status = RunStatus.CANCELLING
        event = await self.repository.append_event(
            run=run,
            event_type="run.cancelling",
            status=RunStatus.CANCELLING,
        )
        await self.repository.audit(
            action="run.cancel_requested",
            resource_type="run",
            resource_id=str(run.id),
        )
        return run, event


def thread_view(thread: Thread) -> ThreadView:
    return ThreadView(
        id=str(thread.id),
        workspace_id=str(thread.workspace_id),
        title=thread.title,
        archived=thread.archived,
        created_by=str(thread.created_by),
        created_at=thread.created_at,
        updated_at=thread.updated_at,
    )


def artifact_view(artifact: Artifact) -> ArtifactView:
    return ArtifactView(
        id=str(artifact.id),
        workspace_id=str(artifact.workspace_id),
        filename=artifact.filename,
        content_type=artifact.content_type,
        size_bytes=artifact.size_bytes,
        sha256=artifact.sha256,
        sensitivity=artifact.sensitivity,
        created_by=str(artifact.created_by),
        created_at=artifact.created_at,
    )


def run_view(run: Run) -> RunView:
    return RunView(
        id=str(run.id),
        workspace_id=str(run.workspace_id),
        thread_id=str(run.thread_id),
        solution_id=run.solution_id,
        solution_version=run.solution_version,
        entrypoint=run.entrypoint,
        status=RunStatus(run.status),
        input=run.input,
        artifact_refs=run.artifact_refs,
        result=run.result,
        error=run.error,
        trace_id=run.trace_id,
        idempotency_key=run.idempotency_key,
        business_task_id=str(run.business_task_id) if run.business_task_id else None,
        created_by=str(run.created_by),
        created_at=run.created_at,
        updated_at=run.updated_at,
    )
