from __future__ import annotations

import asyncio
import hashlib
import io
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID, uuid4

import httpx
from agent_contracts import (
    BuildStatus,
    BuildView,
    BusinessTaskType,
    CapabilityManifest,
    CreateBuildRequest,
    CreateBusinessTaskRequest,
    CreateEditProposalRequest,
    CreateRequirementRequest,
    CreateRequirementVersionRequest,
    EditProposalView,
    EvaluateSolutionPayload,
    PlanSolutionPayload,
    RequirementSpec,
    RequirementStatus,
    RequirementView,
    ReviewDecisionRequest,
    ReviewView,
    Role,
    SolutionManifest,
)
from agent_contracts.state_machine import BUILD_STATE_MACHINE, InvalidTransition
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.auth import AuthorizationError, Principal
from agent_sdk.db.models import CapabilityRecord, PublishedSolution
from agent_sdk.idempotency import RedisIdempotencyMiddleware
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from task_api.repository import BusinessTaskRepository

from builder_api.dependencies import (
    authenticated_principal,
    database,
    redis,
    settings,
    task_database,
)
from builder_api.errors import Conflict, InvalidRequest, ResourceNotFound
from builder_api.flows import schedule_build_evaluation, schedule_build_plan
from builder_api.repository import BuilderRepository
from builder_api.service import (
    BuilderService,
    build_view,
    proposal_view,
    requirement_view,
    review_view,
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await redis.aclose()
    await database.dispose()
    await task_database.dispose()


app = FastAPI(
    title="Agent Auto Factory Builder API",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    RedisIdempotencyMiddleware,
    redis=redis,
    service="builder-api",
    excluded_paths={"/api/v1/capabilities/search"},
)
artifact_store = ArtifactObjectStore(settings)


async def _record_prefect_run(
    *, principal: Principal, build_id: UUID, action: str, flow_run_id: str
) -> None:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        await repository.require_build(build_id)
        await repository.audit(
            action=action,
            resource_type="build",
            resource_id=str(build_id),
            detail={"flow_run_id": flow_run_id},
        )


async def _mark_orchestration_failure(
    *,
    principal: Principal,
    build_id: UUID,
    expected: BuildStatus,
    target: BuildStatus,
    action: str,
    exc: Exception,
) -> None:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        if BuildStatus(build.status) is expected:
            build.status = target
            await repository.audit(
                action=action,
                resource_type="build",
                resource_id=str(build_id),
                detail={"error_type": type(exc).__name__, "message": str(exc)[:1000]},
            )


@app.exception_handler(ResourceNotFound)
async def handle_not_found(_: Request, exc: ResourceNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(Conflict)
async def handle_conflict(_: Request, exc: Conflict) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidTransition)
async def handle_transition(_: Request, exc: InvalidTransition) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InvalidRequest)
async def handle_invalid(_: Request, exc: InvalidRequest) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "builder-api"}


@app.get("/ready")
async def ready() -> dict[str, str]:
    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        await asyncio.to_thread(artifact_store.ensure_bucket)
        if settings.prefect_orchestration_enabled:
            await _ensure_prefect_ready()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="builder dependencies are not ready") from exc
    return {"status": "ready", "service": "builder-api"}


async def _ensure_prefect_ready() -> None:
    async with httpx.AsyncClient(
        base_url=f"{settings.prefect_api_url.rstrip('/')}/",
        timeout=3,
    ) as client:
        for deployment in (
            "agent-factory-build-plan/default",
            "agent-factory-build-evaluation/default",
        ):
            response = await client.get(f"deployments/name/{deployment}")
            response.raise_for_status()
        pool = await client.get("work_pools/agent-factory")
        pool.raise_for_status()
        if pool.json().get("status") != "READY":
            raise RuntimeError("Prefect worker pool is not ready")


@app.post(
    "/api/v1/workspaces/{workspace_id}/requirements",
    response_model=RequirementView,
    status_code=201,
)
async def create_requirement(
    workspace_id: UUID,
    request: CreateRequirementRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RequirementView:
    _require_workspace(principal, workspace_id)
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.create_requirement(request.spec)
        return requirement_view(requirement, request.spec)


@app.get("/api/v1/requirements/{requirement_id}", response_model=RequirementView)
async def get_requirement(
    requirement_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RequirementView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.require_requirement(requirement_id)
        version = await repository.current_requirement_version(requirement)
        return requirement_view(requirement, RequirementSpec.model_validate(version.spec))


@app.post("/api/v1/requirements/{requirement_id}/analyze", response_model=RequirementView)
async def analyze_requirement(
    requirement_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RequirementView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.require_requirement(requirement_id)
        await BuilderService(repository).analyze_requirement(requirement)
        spec = RequirementSpec.model_validate(
            (await repository.current_requirement_version(requirement)).spec
        )
        return requirement_view(requirement, spec)


@app.post(
    "/api/v1/requirements/{requirement_id}/versions",
    response_model=RequirementView,
    status_code=201,
)
async def create_requirement_version(
    requirement_id: UUID,
    request: CreateRequirementVersionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RequirementView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.require_requirement(requirement_id)
        if RequirementStatus(requirement.status) is RequirementStatus.CONFIRMED:
            raise Conflict("a confirmed requirement is immutable; create a new requirement")
        await repository.add_requirement_version(
            requirement,
            base_version=request.base_version,
            spec=request.spec,
            change_summary=request.change_summary,
        )
        return requirement_view(requirement, request.spec)


@app.post("/api/v1/requirements/{requirement_id}/confirm", response_model=RequirementView)
async def confirm_requirement(
    requirement_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> RequirementView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.require_requirement(requirement_id)
        await BuilderService(repository).confirm_requirement(requirement)
        spec = RequirementSpec.model_validate(
            (await repository.current_requirement_version(requirement)).spec
        )
        return requirement_view(requirement, spec)


@app.post("/api/v1/builds", response_model=BuildView, status_code=201)
async def create_build(
    request: CreateBuildRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> BuildView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    try:
        requirement_id = UUID(request.requirement_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="requirement_id must be a UUID") from exc
    use_algorithm_service = settings.algorithm_task_plan_enabled
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        requirement = await repository.require_requirement(requirement_id)
        requirement_spec = RequirementSpec.model_validate(
            (
                await repository.requirement_version(
                    requirement.id,
                    request.requirement_version,
                )
            ).spec
        )
        build = await BuilderService(repository).create_build(
            requirement=requirement,
            requirement_version=request.requirement_version,
            solution_version=request.solution_version,
            defer_execution=(
                use_algorithm_service or settings.prefect_orchestration_enabled
            ),
        )
        response = await build_view(repository, build)
        build_id = build.id
    if use_algorithm_service:
        try:
            async with task_database.session(
                workspace_id=principal.workspace_id
            ) as session:
                await BusinessTaskRepository(
                    session,
                    workspace_id=principal.workspace_id,
                    actor_user_id=principal.user_id,
                ).create(
                    CreateBusinessTaskRequest(
                        task_type=BusinessTaskType.PLAN_SOLUTION,
                        domain_type="build",
                        domain_id=str(build_id),
                        payload=PlanSolutionPayload(
                            requirement=requirement_spec,
                            solution_version=request.solution_version,
                        ),
                    ),
                    client_idempotency_key=f"build:{build_id}:plan",
                    default_timeout_seconds=(
                        settings.default_business_task_timeout_seconds
                    ),
                )
                await session.flush()
        except Exception as exc:
            await _mark_orchestration_failure(
                principal=principal,
                build_id=build_id,
                expected=BuildStatus.PLANNING,
                target=BuildStatus.CANCELLED,
                action="build.business_task_creation_failed",
                exc=exc,
            )
            raise HTTPException(
                status_code=503,
                detail="business task control plane is unavailable",
            ) from exc
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            response = await build_view(repository, await repository.require_build(build_id))
        return response
    if settings.prefect_orchestration_enabled:
        try:
            flow_run_id = await schedule_build_plan(
                workspace_id=principal.workspace_id,
                user_id=principal.user_id,
                build_id=build_id,
                solution_version=request.solution_version,
            )
        except Exception as exc:
            await _mark_orchestration_failure(
                principal=principal,
                build_id=build_id,
                expected=BuildStatus.PLANNING,
                target=BuildStatus.CANCELLED,
                action="build.planning_schedule_failed",
                exc=exc,
            )
            raise HTTPException(status_code=503, detail="Prefect planning is unavailable") from exc
        await _record_prefect_run(
            principal=principal,
            build_id=build_id,
            action="build.planning_scheduled",
            flow_run_id=flow_run_id,
        )
    return response


@app.get("/api/v1/builds/{build_id}", response_model=BuildView)
async def get_build(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> BuildView:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        return await build_view(repository, await repository.require_build(build_id))


@app.get("/api/v1/builds/{build_id}/events")
async def build_events(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        events = await BuilderRepository(session, principal).build_events(build_id)
        return {
            "events": [
                {
                    "event_id": str(event.id),
                    "event_type": event.action,
                    "occurred_at": event.occurred_at,
                    "detail": event.detail,
                    "before_sha256": event.before_sha256,
                    "after_sha256": event.after_sha256,
                }
                for event in events
            ]
        }


@app.get("/api/v1/builds/{build_id}/manifest-revisions")
async def manifest_revisions(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = await BuilderRepository(session, principal).manifest_revisions(build_id)
        return {
            "revisions": [
                {
                    "revision": record.revision,
                    "content_sha256": record.content_sha256,
                    "manifest": record.manifest,
                    "created_at": record.created_at,
                    "created_by": str(record.created_by),
                }
                for record in records
            ]
        }


@app.post(
    "/api/v1/builds/{build_id}/edit-proposals",
    response_model=EditProposalView,
    status_code=201,
)
async def create_edit_proposal(
    build_id: UUID,
    request: CreateEditProposalRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> EditProposalView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id)
        proposal = await BuilderService(repository).propose_edit(
            build=build,
            kind=request.kind,
            base_revision=request.base_revision,
            instruction=request.instruction,
            requested_patch=request.patch,
        )
        return proposal_view(proposal)


@app.post(
    "/api/v1/builds/{build_id}/edit-proposals/{proposal_id}/apply",
    response_model=BuildView,
)
async def apply_edit_proposal(
    build_id: UUID,
    proposal_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> BuildView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        proposal = await repository.require_edit_proposal(build_id, proposal_id)
        await BuilderService(repository).apply_edit(build=build, proposal=proposal)
        return await build_view(repository, build)


@app.post("/api/v1/builds/{build_id}/evaluate")
async def evaluate_build(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    if settings.algorithm_task_evaluation_enabled:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_id, for_update=True)
            await BuilderService(repository).start_evaluation(build)
            manifest = SolutionManifest.model_validate(
                (await repository.current_manifest(build)).manifest
            )
        try:
            async with task_database.session(
                workspace_id=principal.workspace_id
            ) as session:
                task = await BusinessTaskRepository(
                    session,
                    workspace_id=principal.workspace_id,
                    actor_user_id=principal.user_id,
                ).create(
                    CreateBusinessTaskRequest(
                        task_type=BusinessTaskType.EVALUATE_SOLUTION,
                        domain_type="build",
                        domain_id=str(build_id),
                        payload=EvaluateSolutionPayload(manifest=manifest),
                    ),
                    client_idempotency_key=(
                        f"build:{build_id}:evaluate:{build.current_manifest_revision}"
                    ),
                    default_timeout_seconds=(
                        settings.default_business_task_timeout_seconds
                    ),
                )
                await session.flush()
                return {
                    "build_id": str(build_id),
                    "business_task_id": str(task.id),
                    "status": BuildStatus.EVALUATING,
                }
        except Exception as exc:
            await _mark_orchestration_failure(
                principal=principal,
                build_id=build_id,
                expected=BuildStatus.EVALUATING,
                target=BuildStatus.EVALUATION_FAILED,
                action="build.evaluation_task_creation_failed",
                exc=exc,
            )
            raise HTTPException(
                status_code=503,
                detail="business task control plane is unavailable",
            ) from exc
    if settings.prefect_orchestration_enabled:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_id, for_update=True)
            await BuilderService(repository).start_evaluation(build)
        try:
            flow_run_id = await schedule_build_evaluation(
                workspace_id=principal.workspace_id,
                user_id=principal.user_id,
                build_id=build_id,
            )
        except Exception as exc:
            await _mark_orchestration_failure(
                principal=principal,
                build_id=build_id,
                expected=BuildStatus.EVALUATING,
                target=BuildStatus.EVALUATION_FAILED,
                action="build.evaluation_schedule_failed",
                exc=exc,
            )
            raise HTTPException(
                status_code=503,
                detail="Prefect evaluation is unavailable",
            ) from exc
        await _record_prefect_run(
            principal=principal,
            build_id=build_id,
            action="build.evaluation_scheduled",
            flow_run_id=flow_run_id,
        )
        return {
            "build_id": str(build_id),
            "status": BuildStatus.EVALUATING,
            "flow_run_id": flow_run_id,
        }
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        report = await BuilderService(repository).evaluate(build)
        revision = build.current_manifest_revision
    content = report.model_dump_json(indent=2).encode("utf-8")
    artifact_id = uuid4()
    object_key = f"workspaces/{principal.workspace_id}/evaluations/{build_id}/{artifact_id}.json"
    await asyncio.to_thread(
        artifact_store.upload,
        object_key,
        io.BytesIO(content),
        content_type="application/json",
    )
    try:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_id)
            if build.current_manifest_revision != revision:
                raise Conflict("manifest changed while the evaluation report was stored")
            artifact = await repository.create_release_artifact(
                artifact_id=artifact_id,
                object_key=object_key,
                filename=f"evaluation-{build_id}-r{revision}.json",
                size_bytes=len(content),
                sha256=hashlib.sha256(content).hexdigest(),
            )
            await repository.attach_evaluation_artifact(build=build, artifact_id=artifact.id)
    except BaseException:
        await asyncio.to_thread(artifact_store.delete, object_key)
        raise
    return report.model_dump(mode="json")


@app.get("/api/v1/builds/{build_id}/evaluation")
async def get_build_evaluation(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id)
        evaluation = await repository.latest_evaluation(build)
        return dict(evaluation.report)


@app.post(
    "/api/v1/builds/{build_id}/submit-review",
    response_model=ReviewView,
    status_code=201,
)
async def submit_review(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ReviewView:
    _require_role(principal, Role.BUSINESS_DESIGNER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id, for_update=True)
        review = await BuilderService(repository).submit_review(build)
        return review_view(review)


@app.post("/api/v1/reviews/{review_id}/decision", response_model=ReviewView)
async def decide_review(
    review_id: UUID,
    request: ReviewDecisionRequest,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> ReviewView:
    _require_role(principal, Role.REVIEWER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        review = await repository.require_review(review_id, for_update=True)
        await BuilderService(repository).decide_review(
            review=review,
            decision=request.decision,
            comment=request.comment,
            clinical_signoff=request.clinical_signoff,
            allow_self_approval=settings.allow_self_approval,
        )
        return review_view(review)


@app.post("/api/v1/builds/{build_id}/publish", status_code=201)
async def publish_build(
    build_id: UUID,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    _require_role(principal, Role.REVIEWER)
    async with database.session(workspace_id=principal.workspace_id) as session:
        repository = BuilderRepository(session, principal)
        build = await repository.require_build(build_id)
        release_package = await BuilderService(repository).prepare_release(build)
    if settings.is_production and not release_package.clinical_approved:
        raise Conflict("clinical signoff is required for a production MRONJ release")
    if settings.is_production and any(
        capability.image_digest is None
        for capability in release_package.solution_lock.capabilities
    ):
        raise Conflict("production release requires immutable capability image digests")
    artifact_id = uuid4()
    object_key = (
        f"workspaces/{principal.workspace_id}/solutions/"
        f"{release_package.manifest.id}/{release_package.manifest.version}/{artifact_id}.zip"
    )
    digest = hashlib.sha256(release_package.content).hexdigest()
    await asyncio.to_thread(
        artifact_store.upload,
        object_key,
        io.BytesIO(release_package.content),
        content_type="application/zip",
    )
    try:
        async with database.session(workspace_id=principal.workspace_id) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_id, for_update=True)
            current = SolutionManifest.model_validate(
                (await repository.current_manifest(build)).manifest
            )
            if current != release_package.manifest:
                raise Conflict("manifest changed while the release package was stored")
            artifact = await repository.create_release_artifact(
                artifact_id=artifact_id,
                object_key=object_key,
                filename=(f"{release_package.manifest.id}-{release_package.manifest.version}.zip"),
                size_bytes=len(release_package.content),
                sha256=digest,
            )
            release = await repository.publish(
                build=build,
                manifest=release_package.manifest,
                solution_lock=release_package.solution_lock,
                artifact=artifact,
                clinical_approved=release_package.clinical_approved,
            )
            BUILD_STATE_MACHINE.require_transition(
                BuildStatus(build.status),
                BuildStatus.PUBLISHED,
            )
            build.status = BuildStatus.PUBLISHED
            result = {
                "solution_id": release.solution_id,
                "version": release.version,
                "artifact_id": str(release.artifact_id),
                "artifact_sha256": release.artifact_sha256,
                "clinical_approved": release.clinical_approved,
            }
    except BaseException:
        await asyncio.to_thread(artifact_store.delete, object_key)
        raise
    return result


@app.get("/api/v1/capabilities")
async def list_capabilities(
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = await session.scalars(
            select(CapabilityRecord).order_by(
                CapabilityRecord.capability_id,
                CapabilityRecord.version,
            )
        )
        return {"capabilities": [record.manifest for record in records]}


@app.get("/api/v1/capabilities/{capability_id}/versions")
async def capability_versions(
    capability_id: str,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = await session.scalars(
            select(CapabilityRecord)
            .where(CapabilityRecord.capability_id == capability_id)
            .order_by(CapabilityRecord.version)
        )
        return {"versions": [record.manifest for record in records]}


@app.post("/api/v1/capabilities/search")
async def search_capabilities(
    query: dict[str, object],
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    phrase = str(query.get("query") or "").lower()
    async with database.session(workspace_id=principal.workspace_id) as session:
        records = await session.scalars(select(CapabilityRecord))
        manifests = [CapabilityManifest.model_validate(record.manifest) for record in records]
        matches = [
            manifest
            for manifest in manifests
            if phrase in manifest.id.lower() or phrase in manifest.description.lower()
        ]
        return {"capabilities": [item.model_dump(mode="json") for item in matches]}


@app.get("/api/v1/solutions")
async def list_solutions(
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        releases = await session.scalars(
            select(PublishedSolution).order_by(
                PublishedSolution.solution_id,
                PublishedSolution.version,
            )
        )
        return {
            "solutions": [
                {
                    "solution_id": release.solution_id,
                    "version": release.version,
                    "artifact_sha256": release.artifact_sha256,
                    "clinical_approved": release.clinical_approved,
                }
                for release in releases
            ]
        }


@app.get("/api/v1/solutions/{solution_id}/versions")
async def solution_versions(
    solution_id: str,
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> dict[str, object]:
    async with database.session(workspace_id=principal.workspace_id) as session:
        releases = await session.scalars(
            select(PublishedSolution)
            .where(PublishedSolution.solution_id == solution_id)
            .order_by(PublishedSolution.version)
        )
        return {
            "versions": [
                {
                    "version": release.version,
                    "manifest": release.manifest,
                    "solution_lock": release.solution_lock,
                    "artifact_sha256": release.artifact_sha256,
                    "clinical_approved": release.clinical_approved,
                }
                for release in releases
            ]
        }


def _require_workspace(principal: Principal, workspace_id: UUID) -> None:
    if principal.workspace_id != workspace_id:
        raise HTTPException(status_code=403, detail="workspace path does not match token")


def _require_role(principal: Principal, *roles: Role) -> None:
    try:
        principal.require_any_role(*roles)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
