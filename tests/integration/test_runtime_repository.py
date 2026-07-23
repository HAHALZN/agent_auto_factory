from __future__ import annotations

import asyncio
import hashlib
import os
from io import BytesIO
from uuid import UUID, uuid4

import httpx
import pytest
from agent_contracts import (
    ApprovalResolution,
    CapabilityResult,
    RequirementSpec,
    Role,
    RunStatus,
    SolutionLock,
    content_sha256,
)
from agent_contracts.common import ApprovalPolicy
from agent_contracts.enums import InvocationStatus
from agent_contracts.runtime import CreateRunRequest
from agent_contracts.solutions import LockedCapability
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.auth import Principal
from agent_sdk.db.models import (
    Approval,
    CapabilityRecord,
    Membership,
    Organization,
    PublishedSolution,
    User,
    Workspace,
)
from agent_sdk.db.session import Database
from agent_sdk.settings import Settings
from builder_api.errors import ResourceNotFound as BuilderResourceNotFound
from builder_api.manifest_factory import build_mronj_manifest
from builder_api.repository import BuilderRepository
from capability_worker.manager import InvocationManager
from capability_worker.persistence import CAPABILITY_RESULT_STREAM, WorkerPersistence
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from model_gateway import ModelGateway, ModelProfile
from redis.asyncio import Redis
from runtime_api.errors import Conflict, ResourceNotFound
from runtime_api.repository import RuntimeRepository
from runtime_api.runner import RuntimeRunner
from runtime_api.runner_repository import RunnerRepository
from runtime_api.service import RuntimeService
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from builtin_capabilities.catalog import builtin_manifests
from builtin_capabilities.executors import create_executor_registry

MIGRATOR_URL = os.environ.get("TEST_DATABASE_URL")
RUNTIME_URL = os.environ.get("TEST_RUNTIME_DATABASE_URL")
BUILDER_URL = os.environ.get("TEST_BUILDER_DATABASE_URL")
WORKER_URL = os.environ.get("TEST_WORKER_DATABASE_URL")
REDIS_URL = os.environ.get("TEST_REDIS_URL")
MINIO_ENDPOINT = os.environ.get("TEST_MINIO_ENDPOINT")

pytestmark = pytest.mark.skipif(
    not MIGRATOR_URL or not RUNTIME_URL,
    reason="real PostgreSQL integration URLs are required",
)


def executor_ref_for(capability_id: str, version: str) -> str:
    return next(
        capability.executor_ref
        for capability in builtin_manifests()
        if capability.id == capability_id and capability.version == version
    )


async def seed_workspace(
    database: Database,
    *,
    include_release: bool = True,
) -> tuple[UUID, UUID]:
    workspace_id = uuid4()
    organization_id = uuid4()
    user_id = uuid4()
    async with database.session(workspace_id=workspace_id) as session:
        session.add(Organization(id=organization_id, name=f"org-{organization_id}"))
        await session.flush()
        session.add(
            Workspace(
                id=workspace_id,
                organization_id=organization_id,
                name="Runtime Integration",
                slug=f"runtime-{workspace_id}",
            )
        )
        session.add(
            User(
                id=user_id,
                issuer="integration",
                subject=str(user_id),
                display_name="Runtime Operator",
            )
        )
        await session.flush()
        session.add(
            Membership(
                workspace_id=workspace_id,
                user_id=user_id,
                roles=[Role.OPERATOR],
            )
        )
        if include_release:
            manifest = build_mronj_manifest()
            manifest_hash = content_sha256(manifest)
            lock = SolutionLock(
                solution_id=manifest.id,
                solution_version=manifest.version,
                manifest_sha256=manifest_hash,
                runtime_version="1.0.0",
                capabilities=[
                    LockedCapability(
                        node_id=node.id,
                        capability=node.capability,
                        executor_ref=executor_ref_for(
                            node.capability.id, node.capability.version
                        ),
                    )
                    for node in manifest.nodes
                ],
                resources=[
                    *manifest.schema_refs,
                    *manifest.prompt_refs,
                    *manifest.policy_refs,
                    *manifest.knowledge_refs,
                    *manifest.model_profile_refs,
                    *manifest.evaluation_refs,
                ],
                artifact_sha256="1" * 64,
            )
            session.add(
                PublishedSolution(
                    workspace_id=workspace_id,
                    solution_id=manifest.id,
                    version=manifest.version,
                    manifest=manifest.model_dump(mode="json"),
                    solution_lock=lock.model_dump(mode="json"),
                    artifact_id=uuid4(),
                    artifact_sha256="1" * 64,
                    clinical_approved=True,
                    published_by=user_id,
                )
            )
            for capability in builtin_manifests():
                await session.execute(
                    insert(CapabilityRecord)
                    .values(
                        workspace_id=None,
                        capability_id=capability.id,
                        version=capability.version,
                        status=capability.status,
                        visibility=capability.visibility,
                        manifest=capability.model_dump(mode="json"),
                        content_sha256=capability.content_sha256,
                    )
                    .on_conflict_do_nothing(
                        index_elements=[
                            CapabilityRecord.capability_id,
                            CapabilityRecord.version,
                        ]
                    )
                )
    return workspace_id, user_id


def principal(workspace_id: UUID, user_id: UUID) -> Principal:
    return Principal(
        subject=str(user_id),
        user_id=user_id,
        workspace_id=workspace_id,
        roles=frozenset({Role.OPERATOR}),
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_run_idempotency_event_sequence_and_rls() -> None:
    assert MIGRATOR_URL is not None
    assert RUNTIME_URL is not None
    assert BUILDER_URL is not None
    migrator_database = Database(MIGRATOR_URL)
    runtime_database = Database(RUNTIME_URL)
    builder_database = Database(BUILDER_URL)
    workspace_id, user_id = await seed_workspace(migrator_database)
    actor = principal(workspace_id, user_id)

    async with builder_database.session(workspace_id=workspace_id) as session:
        builder_repository = BuilderRepository(session, actor)
        requirement = await builder_repository.create_requirement(
            RequirementSpec(
                business_goal="Assess MRONJ risk",
                audience_roles=["oral_clinician"],
                input_schema={"type": "object"},
                output_schema={"type": "object"},
            )
        )
        build = await builder_repository.create_build(
            requirement=requirement,
            requirement_version=1,
        )
        await builder_repository.add_manifest_revision(build, build_mronj_manifest())
        requirement_id = requirement.id
        build_id = build.id

    async with runtime_database.session(workspace_id=workspace_id) as session:
        repository = RuntimeRepository(session, actor)
        artifact_id = uuid4()
        await repository.create_artifact(
            artifact_id=artifact_id,
            object_key=f"workspaces/{workspace_id}/rls/{artifact_id}.txt",
            filename="rls-record.txt",
            content_type="text/plain",
            size_bytes=8,
            sha256="a" * 64,
            sensitivity="restricted",
        )
        thread = await repository.create_thread(title="MRONJ case")
        run, created = await repository.create_run(
            thread=thread,
            solution_id="mronj.consultation",
            solution_version="1.0.0",
            entrypoint="consult_text",
            run_input={"message": "redacted at event boundary"},
            artifact_refs=[],
            trace_id=uuid4().hex,
            idempotency_key="same-request",
        )
        assert created is True
        run_id = run.id
        await repository.append_event(
            run=run,
            event_type="run.queued",
            status=RunStatus.QUEUED,
        )

    async with runtime_database.session(workspace_id=workspace_id) as session:
        repository = RuntimeRepository(session, actor)
        thread = await repository.require_thread(thread.id)
        replay, created = await repository.create_run(
            thread=thread,
            solution_id="mronj.consultation",
            solution_version="1.0.0",
            entrypoint="consult_text",
            run_input={"message": "redacted at event boundary"},
            artifact_refs=[],
            trace_id=uuid4().hex,
            idempotency_key="same-request",
        )
        assert created is False
        assert replay.id == run_id
        with pytest.raises(Conflict):
            await repository.create_run(
                thread=thread,
                solution_id="mronj.consultation",
                solution_version="1.0.0",
                entrypoint="consult_text",
                run_input={"message": "different"},
                artifact_refs=[],
                trace_id=uuid4().hex,
                idempotency_key="same-request",
            )

    async def append(event_type: str) -> int:
        async with runtime_database.session(workspace_id=workspace_id) as session:
            repository = RuntimeRepository(session, actor)
            current = await repository.require_run(run_id)
            event = await repository.append_event(
                run=current,
                event_type=event_type,
                status=RunStatus.RUNNING,
            )
            return event.seq

    sequences = await asyncio.gather(append("step.a"), append("step.b"))
    assert sorted(sequences) == [2, 3]

    from runtime_api.main import _event_cursor, _event_stream

    class ConnectedRequest:
        async def is_disconnected(self) -> bool:
            return False

    first_stream = _event_stream(
        ConnectedRequest(),
        actor,
        run_id,
        _event_cursor(1, None),
    )
    assert (await anext(first_stream)).startswith("id: 2\n")
    await first_stream.aclose()
    resumed_stream = _event_stream(
        ConnectedRequest(),
        actor,
        run_id,
        _event_cursor(0, "2"),
    )
    assert (await anext(resumed_stream)).startswith("id: 3\n")
    await resumed_stream.aclose()

    other_workspace_id, other_user_id = await seed_workspace(
        migrator_database,
        include_release=False,
    )
    async with runtime_database.session(workspace_id=other_workspace_id) as session:
        repository = RuntimeRepository(
            session,
            principal(other_workspace_id, other_user_id),
        )
        with pytest.raises(ResourceNotFound):
            await repository.require_run(run_id)
        with pytest.raises(ResourceNotFound):
            await repository.require_artifact(artifact_id)
        with pytest.raises(ResourceNotFound):
            await repository.list_events(run_id)

    async with builder_database.session(workspace_id=other_workspace_id) as session:
        builder_repository = BuilderRepository(
            session,
            principal(other_workspace_id, other_user_id),
        )
        with pytest.raises(BuilderResourceNotFound):
            await builder_repository.require_requirement(requirement_id)
        with pytest.raises(BuilderResourceNotFound):
            await builder_repository.require_build(build_id)
        with pytest.raises(BuilderResourceNotFound):
            await builder_repository.manifest_revisions(build_id)

    await builder_database.dispose()
    await runtime_database.dispose()
    await migrator_database.dispose()


class LocalWorker:
    def __init__(self) -> None:
        self.executors = create_executor_registry()

    async def invoke(self, envelope):
        output = await self.executors.require(
            executor_ref_for(envelope.capability.id, envelope.capability.version)
        )(envelope.input)
        return CapabilityResult(
            invocation_id=envelope.invocation_id,
            status=InvocationStatus.SUCCEEDED,
            output=output,
        )


class RecordingNotifier:
    def __init__(self) -> None:
        self.run_ids: list[UUID] = []

    async def notify(self, run_id: UUID, seq: int) -> None:
        self.run_ids.append(run_id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_runtime_runner_persists_graph_result_and_checkpoint() -> None:
    assert MIGRATOR_URL is not None
    assert RUNTIME_URL is not None
    migrator_database = Database(MIGRATOR_URL)
    runtime_database = Database(RUNTIME_URL)
    workspace_id, user_id = await seed_workspace(migrator_database)
    actor = principal(workspace_id, user_id)
    async with runtime_database.session(workspace_id=workspace_id) as session:
        repository = RuntimeRepository(session, actor)
        thread = await repository.create_thread(title="Runner integration")
        run, _, _ = await RuntimeService(repository).create_run(
            request=CreateRunRequest(
                thread_id=str(thread.id),
                solution_id="mronj.consultation",
                solution_version="1.0.0",
                entrypoint="consult_text",
                input={"message": "患者肺癌，使用贝伐珠单抗，拔牙后创口不愈。"},
            ),
            idempotency_key=f"runner-{uuid4()}",
        )
        run_id = run.id

    settings = Settings(
        _env_file=None,
        database_url=MIGRATOR_URL,
        runtime_database_url=RUNTIME_URL,
    )
    notifier = RecordingNotifier()
    async with AsyncPostgresSaver.from_conn_string(settings.runtime_checkpoint_url) as checkpointer:
        runner = RuntimeRunner(
            database=runtime_database,
            worker=LocalWorker(),
            checkpointer=checkpointer,
            notifier=notifier,
        )
        await runner.execute(workspace_id=workspace_id, run_id=run_id)
        checkpoint = await checkpointer.aget_tuple(
            {
                "configurable": {
                    "thread_id": f"{workspace_id}:{run_id}",
                }
            }
        )
        assert checkpoint is not None

    async with runtime_database.session(workspace_id=workspace_id) as session:
        repository = RuntimeRepository(session, actor)
        completed = await repository.require_run(run_id)
        assert completed.status == RunStatus.SUCCEEDED
        assert completed.result["schema_version"] == "mronj.result.v1"
        assert "message" not in completed.result
        events = await repository.list_events(run_id)
        assert events[0].event_type == "run.queued"
        assert events[-1].event_type == "run.succeeded"
        assert [event.seq for event in events] == list(range(1, len(events) + 1))
    assert notifier.run_ids
    await runtime_database.dispose()
    await migrator_database.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_runtime_pauses_for_independent_approval_and_resumes() -> None:
    assert MIGRATOR_URL is not None
    assert RUNTIME_URL is not None
    migrator_database = Database(MIGRATOR_URL)
    runtime_database = Database(RUNTIME_URL)
    workspace_id, user_id = await seed_workspace(migrator_database, include_release=False)
    reviewer_id = uuid4()
    version = f"1.3.{uuid4().int % 100000}"
    base_manifest = build_mronj_manifest(version=version)
    manifest = base_manifest.model_copy(
        update={
            "nodes": [
                node.model_copy(
                    update={"approval": ApprovalPolicy(required=True, role=Role.REVIEWER)}
                )
                if node.id == "risk_score"
                else node
                for node in base_manifest.nodes
            ]
        }
    )
    manifest_hash = content_sha256(manifest)
    solution_lock = SolutionLock(
        solution_id=manifest.id,
        solution_version=manifest.version,
        manifest_sha256=manifest_hash,
        runtime_version="1.0.0",
        capabilities=[
            LockedCapability(
                node_id=node.id,
                capability=node.capability,
                executor_ref=executor_ref_for(node.capability.id, node.capability.version),
            )
            for node in manifest.nodes
        ],
        resources=[
            *manifest.schema_refs,
            *manifest.prompt_refs,
            *manifest.policy_refs,
            *manifest.knowledge_refs,
            *manifest.model_profile_refs,
            *manifest.evaluation_refs,
        ],
        artifact_sha256="2" * 64,
    )
    async with migrator_database.session(workspace_id=workspace_id) as session:
        session.add(
            User(
                id=reviewer_id,
                issuer="integration",
                subject=str(reviewer_id),
                display_name="Independent Reviewer",
            )
        )
        await session.flush()
        session.add(
            Membership(
                workspace_id=workspace_id,
                user_id=reviewer_id,
                roles=[Role.REVIEWER],
            )
        )
        session.add(
            PublishedSolution(
                workspace_id=workspace_id,
                solution_id=manifest.id,
                version=manifest.version,
                manifest=manifest.model_dump(mode="json"),
                solution_lock=solution_lock.model_dump(mode="json"),
                artifact_id=uuid4(),
                artifact_sha256="2" * 64,
                clinical_approved=True,
                published_by=reviewer_id,
            )
        )
        for capability in builtin_manifests():
            await session.execute(
                insert(CapabilityRecord)
                .values(
                    workspace_id=None,
                    capability_id=capability.id,
                    version=capability.version,
                    status=capability.status,
                    visibility=capability.visibility,
                    manifest=capability.model_dump(mode="json"),
                    content_sha256=capability.content_sha256,
                )
                .on_conflict_do_nothing(
                    index_elements=[CapabilityRecord.capability_id, CapabilityRecord.version]
                )
            )
    actor = principal(workspace_id, user_id)
    async with runtime_database.session(workspace_id=workspace_id) as session:
        repository = RuntimeRepository(session, actor)
        thread = await repository.create_thread(title="Approval integration")
        run, _, _ = await RuntimeService(repository).create_run(
            request=CreateRunRequest(
                thread_id=str(thread.id),
                solution_id=manifest.id,
                solution_version=manifest.version,
                entrypoint="consult_text",
                input={"message": "患者使用地舒单抗，近期拔牙后创口不愈。"},
            ),
            idempotency_key=f"approval-{uuid4()}",
        )
        run_id = run.id

    settings = Settings(
        _env_file=None,
        database_url=MIGRATOR_URL,
        runtime_database_url=RUNTIME_URL,
    )
    notifier = RecordingNotifier()
    async with AsyncPostgresSaver.from_conn_string(settings.runtime_checkpoint_url) as checkpointer:
        runner = RuntimeRunner(
            database=runtime_database,
            worker=LocalWorker(),
            checkpointer=checkpointer,
            notifier=notifier,
        )
        await runner.execute(workspace_id=workspace_id, run_id=run_id)
        async with runtime_database.session(workspace_id=workspace_id) as session:
            repository = RuntimeRepository(session, actor)
            waiting = await repository.require_run(run_id)
            assert waiting.status == RunStatus.WAITING_APPROVAL
            approval = await session.scalar(select(Approval).where(Approval.run_id == run_id))
            assert approval is not None
            approval_id = approval.id

        reviewer = Principal(
            subject=str(reviewer_id),
            user_id=reviewer_id,
            workspace_id=workspace_id,
            roles=frozenset({Role.REVIEWER}),
        )
        async def approve() -> tuple[bool, list[str]]:
            async with runtime_database.session(workspace_id=workspace_id) as session:
                approval, resumed, events, changed = await RuntimeRepository(
                    session,
                    reviewer,
                ).resolve_approval(
                    run_id=run_id,
                    approval_id=approval_id,
                    resolution=ApprovalResolution(decision="approve", comment="approved"),
                )
                assert approval.status == "APPROVED"
                assert resumed.status == RunStatus.RUNNING
                return changed, [event.event_type for event in events]

        resolutions = await asyncio.gather(approve(), approve())
        assert sorted(changed for changed, _ in resolutions) == [False, True]
        assert sum(
            event_type == "approval.approved"
            for _, event_types in resolutions
            for event_type in event_types
        ) == 1

        await runner.execute(workspace_id=workspace_id, run_id=run_id)

    async with runtime_database.session(workspace_id=workspace_id) as session:
        completed = await RuntimeRepository(session, actor).require_run(run_id)
        assert completed.status == RunStatus.SUCCEEDED
        events = await RuntimeRepository(session, actor).list_events(run_id)
        assert "approval.requested" in [event.event_type for event in events]
        assert "approval.approved" in [event.event_type for event in events]
    await runtime_database.dispose()
    await migrator_database.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_worker_validates_persists_and_streams_result() -> None:
    if not WORKER_URL or not REDIS_URL:
        pytest.skip("worker database and Redis integration URLs are required")
    assert MIGRATOR_URL is not None
    assert RUNTIME_URL is not None
    migrator_database = Database(MIGRATOR_URL)
    runtime_database = Database(RUNTIME_URL)
    worker_database = Database(WORKER_URL)
    workspace_id, user_id = await seed_workspace(migrator_database)
    actor = principal(workspace_id, user_id)
    async with runtime_database.session(workspace_id=workspace_id) as session:
        repository = RuntimeRepository(session, actor)
        thread = await repository.create_thread(title="Worker integration")
        run, _, _ = await RuntimeService(repository).create_run(
            request=CreateRunRequest(
                thread_id=str(thread.id),
                solution_id="mronj.consultation",
                solution_version="1.0.0",
                entrypoint="consult_text",
                input={"message": "患者正在使用地舒单抗。"},
            ),
            idempotency_key=f"worker-{uuid4()}",
        )
        runner_repository = RunnerRepository(session, workspace_id)
        _, manifest, solution_lock = await runner_repository.start_run(run.id)
        started = await runner_repository.begin_step(
            run_id=run.id,
            node=next(node for node in manifest.nodes if node.id == "profile_extract"),
            state=run.input,
            solution_lock=solution_lock,
        )
        assert started.envelope is not None
        envelope = started.envelope

    redis = Redis.from_url(REDIS_URL, decode_responses=True)
    stream_length = await redis.xlen(CAPABILITY_RESULT_STREAM)
    settings = Settings(
        _env_file=None,
        worker_database_url=WORKER_URL,
        redis_url=REDIS_URL,
        minio_endpoint="http://minio:9000",
        minio_public_endpoint="http://localhost:19000",
    )
    observer = WorkerPersistence(
        database=worker_database,
        redis=redis,
        object_store=ArtifactObjectStore(settings),
    )
    manager = InvocationManager(observer=observer)
    queued = await manager.submit(envelope)
    assert queued.status is InvocationStatus.QUEUED
    result = await manager.wait(envelope.invocation_id)
    assert result.status is InvocationStatus.SUCCEEDED
    assert "patient_profile" in result.output
    assert await redis.xlen(CAPABILITY_RESULT_STREAM) >= stream_length + 3

    invalid = envelope.model_copy(update={"solution_lock_sha256": "f" * 64})
    with pytest.raises(PermissionError, match="differs from the persisted request"):
        await observer.validate(invalid)

    persisted = await observer.load(envelope.invocation_id, workspace_id)
    assert persisted is not None
    assert persisted.status is InvocationStatus.SUCCEEDED
    await redis.aclose()
    await worker_database.dispose()
    await runtime_database.dispose()
    await migrator_database.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_missing_artifact_object_is_a_structured_dependency_failure() -> None:
    if not WORKER_URL or not REDIS_URL or not MINIO_ENDPOINT:
        pytest.skip("worker database, Redis, and MinIO integration URLs are required")
    assert MIGRATOR_URL is not None
    assert RUNTIME_URL is not None
    migrator_database = Database(MIGRATOR_URL)
    runtime_database = Database(RUNTIME_URL)
    worker_database = Database(WORKER_URL)
    workspace_id, user_id = await seed_workspace(migrator_database)
    actor = principal(workspace_id, user_id)
    settings = Settings(
        _env_file=None,
        worker_database_url=WORKER_URL,
        redis_url=REDIS_URL,
        minio_endpoint=MINIO_ENDPOINT,
        minio_public_endpoint="http://localhost:19000",
    )
    object_store = ArtifactObjectStore(settings)
    artifact_id = uuid4()
    content = "患者使用地舒单抗，拔牙后创口不愈。".encode()
    digest = hashlib.sha256(content).hexdigest()
    object_key = f"workspaces/{workspace_id}/integration/{artifact_id}.txt"
    await asyncio.to_thread(
        object_store.upload,
        object_key,
        BytesIO(content),
        content_type="text/plain",
    )
    async with runtime_database.session(workspace_id=workspace_id) as session:
        repository = RuntimeRepository(session, actor)
        await repository.create_artifact(
            artifact_id=artifact_id,
            object_key=object_key,
            filename="record.txt",
            content_type="text/plain",
            size_bytes=len(content),
            sha256=digest,
            sensitivity="restricted",
        )
        thread = await repository.create_thread(title="Missing object integration")
        run, _, _ = await RuntimeService(repository).create_run(
            request=CreateRunRequest(
                thread_id=str(thread.id),
                solution_id="mronj.consultation",
                solution_version="1.0.0",
                entrypoint="consult_record",
                input={"message": "请评估这份病历。"},
                artifact_refs=[str(artifact_id)],
            ),
            idempotency_key=f"missing-artifact-{uuid4()}",
        )
        runner_repository = RunnerRepository(session, workspace_id)
        _, manifest, solution_lock = await runner_repository.start_run(run.id)
        started = await runner_repository.begin_step(
            run_id=run.id,
            node=next(node for node in manifest.nodes if node.id == "file_inspect"),
            state=run.input,
            solution_lock=solution_lock,
        )
        assert started.envelope is not None
        envelope = started.envelope

    await asyncio.to_thread(object_store.delete, object_key)
    redis = Redis.from_url(REDIS_URL, decode_responses=True)
    observer = WorkerPersistence(
        database=worker_database,
        redis=redis,
        object_store=object_store,
    )
    manager = InvocationManager(observer=observer)
    await manager.submit(envelope)
    result = await manager.wait(envelope.invocation_id)
    assert result.status is InvocationStatus.FAILED
    assert result.error is not None
    assert result.error.code == "external_dependency_error"
    assert result.retryable is True

    await redis.aclose()
    await worker_database.dispose()
    await runtime_database.dispose()
    await migrator_database.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_model_timeout_degrades_with_real_worker_persistence() -> None:
    if not WORKER_URL or not REDIS_URL:
        pytest.skip("worker database and Redis integration URLs are required")
    assert MIGRATOR_URL is not None
    assert RUNTIME_URL is not None
    migrator_database = Database(MIGRATOR_URL)
    runtime_database = Database(RUNTIME_URL)
    worker_database = Database(WORKER_URL)
    workspace_id, user_id = await seed_workspace(migrator_database)
    actor = principal(workspace_id, user_id)
    async with runtime_database.session(workspace_id=workspace_id) as session:
        repository = RuntimeRepository(session, actor)
        thread = await repository.create_thread(title="Model timeout integration")
        run, _, _ = await RuntimeService(repository).create_run(
            request=CreateRunRequest(
                thread_id=str(thread.id),
                solution_id="mronj.consultation",
                solution_version="1.0.0",
                entrypoint="consult_text",
                input={"message": "患者使用地舒单抗，拔牙后创口不愈。"},
            ),
            idempotency_key=f"model-timeout-{uuid4()}",
        )
        runner_repository = RunnerRepository(session, workspace_id)
        _, manifest, solution_lock = await runner_repository.start_run(run.id)
        state = dict(run.input)
        local_executors = create_executor_registry()
        for node_id in ("profile_extract", "profile_validate", "risk_score"):
            node = next(item for item in manifest.nodes if item.id == node_id)
            started = await runner_repository.begin_step(
                run_id=run.id,
                node=node,
                state=state,
                solution_lock=solution_lock,
            )
            assert started.envelope is not None
            output = await local_executors.require(
                executor_ref_for(node.capability.id, node.capability.version)
            )(state)
            state = await runner_repository.finish_step(
                CapabilityResult(
                    invocation_id=started.envelope.invocation_id,
                    status=InvocationStatus.SUCCEEDED,
                    output=output,
                )
            )
        consultation_node = next(
            item for item in manifest.nodes if item.id == "consultation_generate"
        )
        started = await runner_repository.begin_step(
            run_id=run.id,
            node=consultation_node,
            state=state,
            solution_lock=solution_lock,
        )
        assert started.envelope is not None
        envelope = started.envelope

    class StaticSecretResolver:
        async def resolve(self, reference: str) -> str:
            return "test-key"

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("model timed out", request=request)

    profile = ModelProfile(
        id="integration-timeout",
        version="1.0.0",
        base_url="https://model.test/v1",
        model="timeout-model",
        api_key_secret_ref="secret://integration/model",  # noqa: S106
        timeout_seconds=0.01,
        max_retries=0,
    )
    gateway = ModelGateway(
        StaticSecretResolver(),
        transport=httpx.MockTransport(timeout_handler),
    )
    redis = Redis.from_url(REDIS_URL, decode_responses=True)
    settings = Settings(
        _env_file=None,
        worker_database_url=WORKER_URL,
        redis_url=REDIS_URL,
        minio_endpoint="http://minio:9000",
        minio_public_endpoint="http://localhost:19000",
    )
    observer = WorkerPersistence(
        database=worker_database,
        redis=redis,
        object_store=ArtifactObjectStore(settings),
    )
    manager = InvocationManager(
        observer=observer,
        executors=create_executor_registry(
            model_gateway=gateway,
            model_profile=profile,
        ),
    )
    await manager.submit(envelope)
    result = await manager.wait(envelope.invocation_id)
    assert result.status is InvocationStatus.SUCCEEDED
    assert result.output["degraded"] is True
    assert result.output["generation_mode"] == "rules_fallback"
    assert result.output["model_fallback_reason"] == "model_request_failed"

    await redis.aclose()
    await worker_database.dispose()
    await runtime_database.dispose()
    await migrator_database.dispose()
