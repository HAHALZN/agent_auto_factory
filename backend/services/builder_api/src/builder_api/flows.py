from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Awaitable
from io import BytesIO
from typing import Any, cast
from uuid import UUID, uuid4

from agent_contracts import BuildStatus, MRONJResult, Role, SolutionManifest, content_sha256
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.auth import Principal
from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings
from builtin_capabilities.mronj.pipeline import run_text_consultation
from prefect import flow
from prefect.deployments import run_deployment

from builder_api.manifest_factory import build_mronj_manifest

BUILD_PLAN_DEPLOYMENT = "agent-factory-build-plan/default"
BUILD_EVALUATION_DEPLOYMENT = "agent-factory-build-evaluation/default"


@flow(name="agent-factory-plan-solution", persist_result=False, log_prints=False)
async def plan_solution_flow(solution_version: str) -> dict[str, object]:
    return build_mronj_manifest(version=solution_version).model_dump(mode="json")


@flow(name="agent-factory-evaluate-mronj", persist_result=False, log_prints=False)
async def evaluate_mronj_flow(manifest_data: dict[str, object]) -> dict[str, object]:
    manifest = SolutionManifest.model_validate(manifest_data)
    result = run_text_consultation(
        # 肺癌患者使用贝伐珠单抗，近期拔牙后创口不愈并出现骨暴露。
        message=(
            "lung cancer patient taking bevacizumab, recently had a tooth extraction "
            "that failed to heal and revealed bone exposure."
        ),
        manifest_sha256=content_sha256(manifest),
        solution_version=manifest.version,
    )
    return result.model_dump(mode="json")


def _designer_principal(*, workspace_id: UUID, user_id: UUID) -> Principal:
    return Principal(
        subject=str(user_id),
        user_id=user_id,
        workspace_id=workspace_id,
        roles=frozenset({Role.BUSINESS_DESIGNER}),
    )


@flow(name="agent-factory-build-plan", persist_result=False, log_prints=True)
async def build_plan_flow(
    workspace_id: str,
    user_id: str,
    build_id: str,
    solution_version: str,
) -> None:
    from builder_api.repository import BuilderRepository
    from builder_api.service import BuilderService

    workspace_uuid = UUID(workspace_id)
    user_uuid = UUID(user_id)
    build_uuid = UUID(build_id)
    settings = get_settings()
    database = Database(settings.builder_database_url)
    principal = _designer_principal(workspace_id=workspace_uuid, user_id=user_uuid)
    try:
        async with database.session(workspace_id=workspace_uuid) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_uuid, for_update=True)
            await BuilderService(repository).complete_planning(
                build,
                solution_version=solution_version,
            )
    except Exception as exc:
        async with database.session(workspace_id=workspace_uuid) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_uuid, for_update=True)
            if BuildStatus(build.status) is BuildStatus.PLANNING:
                build.status = BuildStatus.CANCELLED
                await repository.audit(
                    action="build.planning_failed",
                    resource_type="build",
                    resource_id=str(build.id),
                    detail={"error_type": type(exc).__name__, "message": str(exc)[:1000]},
                )
        raise
    finally:
        await database.dispose()


@flow(name="agent-factory-build-evaluation", persist_result=False, log_prints=True)
async def build_evaluation_flow(
    workspace_id: str,
    user_id: str,
    build_id: str,
) -> None:
    from builder_api.repository import BuilderRepository
    from builder_api.service import BuilderService

    workspace_uuid = UUID(workspace_id)
    user_uuid = UUID(user_id)
    build_uuid = UUID(build_id)
    settings = get_settings()
    database = Database(settings.builder_database_url)
    principal = _designer_principal(workspace_id=workspace_uuid, user_id=user_uuid)
    try:
        async with database.session(workspace_id=workspace_uuid) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_uuid, for_update=True)
            report = await BuilderService(repository).complete_evaluation(build)
            revision = build.current_manifest_revision

        content = report.model_dump_json(indent=2).encode("utf-8")
        artifact_id = uuid4()
        object_key = (
            f"workspaces/{workspace_uuid}/evaluations/{build_uuid}/{artifact_id}.json"
        )
        object_store = ArtifactObjectStore(settings)
        await asyncio.to_thread(
            object_store.upload,
            object_key,
            BytesIO(content),
            content_type="application/json",
        )
        try:
            async with database.session(workspace_id=workspace_uuid) as session:
                repository = BuilderRepository(session, principal)
                build = await repository.require_build(build_uuid)
                if build.current_manifest_revision != revision:
                    raise RuntimeError("manifest changed while evaluation artifact was stored")
                artifact = await repository.create_release_artifact(
                    artifact_id=artifact_id,
                    object_key=object_key,
                    filename=f"evaluation-{build_uuid}-r{revision}.json",
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                )
                await repository.attach_evaluation_artifact(
                    build=build,
                    artifact_id=artifact.id,
                )
        except BaseException:
            await asyncio.to_thread(object_store.delete, object_key)
            raise
    except Exception as exc:
        async with database.session(workspace_id=workspace_uuid) as session:
            repository = BuilderRepository(session, principal)
            build = await repository.require_build(build_uuid, for_update=True)
            if BuildStatus(build.status) is BuildStatus.EVALUATING:
                build.status = BuildStatus.EVALUATION_FAILED
                await repository.audit(
                    action="build.evaluation_failed",
                    resource_type="build",
                    resource_id=str(build.id),
                    detail={"error_type": type(exc).__name__, "message": str(exc)[:1000]},
                )
        raise
    finally:
        await database.dispose()


async def schedule_build_plan(
    *,
    workspace_id: UUID,
    user_id: UUID,
    build_id: UUID,
    solution_version: str,
) -> str:
    flow_run = await cast(
        Awaitable[Any],
        run_deployment(
            BUILD_PLAN_DEPLOYMENT,
            parameters={
                "workspace_id": str(workspace_id),
                "user_id": str(user_id),
                "build_id": str(build_id),
                "solution_version": solution_version,
            },
            flow_run_name=f"build-plan-{build_id}",
            timeout=0,
            as_subflow=False,
            idempotency_key=f"build-plan:{build_id}",
        ),
    )
    return str(flow_run.id)


async def schedule_build_evaluation(
    *, workspace_id: UUID, user_id: UUID, build_id: UUID
) -> str:
    flow_run = await cast(
        Awaitable[Any],
        run_deployment(
            BUILD_EVALUATION_DEPLOYMENT,
            parameters={
                "workspace_id": str(workspace_id),
                "user_id": str(user_id),
                "build_id": str(build_id),
            },
            flow_run_name=f"build-evaluation-{build_id}",
            timeout=0,
            as_subflow=False,
            idempotency_key=f"build-evaluation:{build_id}",
        ),
    )
    return str(flow_run.id)


async def plan_solution(solution_version: str) -> SolutionManifest:
    settings = get_settings()
    if settings.prefect_orchestration_enabled:
        result = await plan_solution_flow(solution_version)
    else:
        result = await plan_solution_flow.fn(solution_version)
    return SolutionManifest.model_validate(result)


async def evaluate_mronj(manifest: SolutionManifest) -> MRONJResult:
    settings = get_settings()
    payload = manifest.model_dump(mode="json")
    if settings.prefect_orchestration_enabled:
        result = await evaluate_mronj_flow(payload)
    else:
        result = await evaluate_mronj_flow.fn(payload)
    return MRONJResult.model_validate(result)
