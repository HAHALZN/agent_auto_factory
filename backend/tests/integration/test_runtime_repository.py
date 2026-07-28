from __future__ import annotations

import asyncio
import os
from uuid import UUID, uuid4

import pytest
from agent_contracts import (
    RequirementSpec,
    Role,
    RunStatus,
    SolutionLock,
    content_sha256,
)
from agent_contracts.solutions import LockedCapability
from agent_sdk.auth import Principal
from agent_sdk.db.models import (
    CapabilityRecord,
    Membership,
    Organization,
    PublishedSolution,
    User,
    Workspace,
)
from agent_sdk.db.session import Database
from builder_api.errors import ResourceNotFound as BuilderResourceNotFound
from tests.generic_manifest import build_generic_manifest
from builder_api.repository import BuilderRepository
from builtin_capabilities.catalog import builtin_manifests
from runtime_api.errors import Conflict, ResourceNotFound
from runtime_api.repository import RuntimeRepository
from sqlalchemy.dialects.postgresql import insert

MIGRATOR_URL = os.environ.get("TEST_DATABASE_URL")
RUNTIME_URL = os.environ.get("TEST_RUNTIME_DATABASE_URL")
BUILDER_URL = os.environ.get("TEST_BUILDER_DATABASE_URL")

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
            manifest = build_generic_manifest()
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
                business_goal="Generate structured output",
                audience_roles=["operator"],
                input_schema={"type": "object"},
                output_schema={"type": "object"},
            )
        )
        build = await builder_repository.create_build(
            requirement=requirement,
            requirement_version=1,
        )
        await builder_repository.add_manifest_revision(build, build_generic_manifest())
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
        thread = await repository.create_thread(title="Generic generation case")
        run, created = await repository.create_run(
            thread=thread,
            solution_id="generic.structured-generation",
            solution_version="1.0.0",
            entrypoint="generate",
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
            solution_id="generic.structured-generation",
            solution_version="1.0.0",
            entrypoint="generate",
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
                solution_id="generic.structured-generation",
                solution_version="1.0.0",
                entrypoint="generate",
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
