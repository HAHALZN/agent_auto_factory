"""Deterministic non-production identities, V5 demo release, and Registry seed."""

from __future__ import annotations

import asyncio
import io
from dataclasses import dataclass
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    ConfirmWorkflowBuildCandidateRequest,
    PublishWorkflowReleaseRequest,
    Role,
)
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.db.models import Membership, Organization, User, Workspace
from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings
from algorithm_api.database import AlgorithmDatabase
from algorithm_api.settings import get_algorithm_settings
from algorithm_api.v5_authoring_repository import V5AuthoringRepository
from control_api.v5_release_compiler import build_v5_release_package
from control_api.v5_release_repository import V5ReleaseRepository
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.scripts.seed_v5_builtin_registry import seed_builtin_registry
from backend.scripts.v5_demo import (
    DEMO_CREATED_AT,
    DEMO_RELEASE_VERSION,
    DESIGNER_ID,
    MAINTAINER_ID,
    ORGANIZATION_ID,
    REVIEWER_ID,
    WORKSPACE_ID,
    demo_build_request,
    demo_workflow_revision,
)


@dataclass(frozen=True, slots=True)
class DevelopmentSeedResult:
    workflow_revision_id: UUID
    workflow_revision_hash: str
    build_candidate_id: UUID
    build_candidate_hash: str
    release_id: UUID
    release_hash: str
    snapshot_id: UUID
    snapshot_hash: str


async def seed() -> DevelopmentSeedResult:
    settings = get_settings()
    if settings.is_production:
        raise RuntimeError("development seed is disabled in production")
    algorithm_settings = get_algorithm_settings()
    control_database = Database(settings.control_database_url)
    algorithm_database = AlgorithmDatabase(algorithm_settings.algorithm_database_url)
    try:
        async with control_database.session(workspace_id=WORKSPACE_ID) as session:
            await _upsert_identity_records(session)
        revision = demo_workflow_revision()
        async with algorithm_database.session(workspace_id=WORKSPACE_ID) as session:
            revision = await V5AuthoringRepository(
                session, workspace_id=WORKSPACE_ID
            ).create_initial_revision(revision)
        async with control_database.session(workspace_id=WORKSPACE_ID) as session:
            repository = V5ReleaseRepository(session, workspace_id=WORKSPACE_ID)
            candidate = await repository.create_candidate(
                revision,
                demo_build_request(revision),
                actor_id=DESIGNER_ID,
            )
            candidate = await repository.confirm(
                candidate.id,
                ConfirmWorkflowBuildCandidateRequest(
                    candidate_id=candidate.id,
                    candidate_content_hash=candidate.content_hash,
                    workflow_revision_id=revision.id,
                    workflow_revision_hash=revision.content_hash,
                ),
                actor_id=DESIGNER_ID,
                confirmed_at=DEMO_CREATED_AT,
            )
            publish_request = PublishWorkflowReleaseRequest(
                workflow_revision_id=revision.id,
                workflow_revision_hash=revision.content_hash,
                build_candidate_id=candidate.id,
                build_candidate_hash=candidate.content_hash,
                requested_version=DEMO_RELEASE_VERSION,
                idempotency_key="seed:v5-human-first-demo:release:1",
            )
            compiled = await repository.compile(
                revision,
                candidate.id,
                publish_request,
                actor_id=DESIGNER_ID,
                published_at=DEMO_CREATED_AT,
            )
            if compiled.job.result_release_id is None:
                raise RuntimeError("deterministic V5 demo compile returned no Release")
            release = await repository.release(compiled.job.result_release_id)
            snapshot = await repository.snapshot(UUID(release.snapshot_ref.id))

        package = compiled.package or build_v5_release_package(
            revision,
            candidate,
            publish_request,
            compiler_version=release.compiler_version,
            published_by=DESIGNER_ID,
            published_at=DEMO_CREATED_AT,
        )
        if package.release.package_sha256 != release.package_sha256:
            raise RuntimeError("deterministic V5 demo package hash drifted")
        ArtifactObjectStore(settings).upload(
            release.object_key,
            io.BytesIO(package.content),
            content_type="application/zip",
        )
    finally:
        await algorithm_database.dispose()
        await control_database.dispose()
    await seed_builtin_registry(workspace_id=WORKSPACE_ID, actor_id=MAINTAINER_ID)
    result = DevelopmentSeedResult(
        workflow_revision_id=revision.id,
        workflow_revision_hash=revision.content_hash,
        build_candidate_id=candidate.id,
        build_candidate_hash=candidate.content_hash,
        release_id=release.id,
        release_hash=release.manifest_hash,
        snapshot_id=UUID(snapshot.id),
        snapshot_hash=snapshot.content_sha256,
    )
    print(f"workspace_id={WORKSPACE_ID}")
    print("designer_subject=designer@example.test")
    print("reviewer_subject=reviewer@example.test")
    print("maintainer_subject=maintainer@example.test")
    print(f"workflow_revision_id={result.workflow_revision_id}")
    print(f"workflow_revision_hash={result.workflow_revision_hash}")
    print(f"build_candidate_id={result.build_candidate_id}")
    print(f"build_candidate_hash={result.build_candidate_hash}")
    print(f"release_id={result.release_id}")
    print(f"release_hash={result.release_hash}")
    print(f"snapshot_id={result.snapshot_id}")
    print(f"snapshot_hash={result.snapshot_hash}")
    print("registry_bundle=builtin.capabilities@1")
    return result


async def _upsert_identity_records(session: AsyncSession) -> None:
    await session.execute(
        insert(Organization)
        .values(id=ORGANIZATION_ID, name="Agent Auto Factory Development")
        .on_conflict_do_update(
            index_elements=[Organization.id],
            set_={"name": "Agent Auto Factory Development"},
        )
    )
    await session.execute(
        insert(Workspace)
        .values(
            id=WORKSPACE_ID,
            organization_id=ORGANIZATION_ID,
            name="Development Workspace",
            slug="development",
        )
        .on_conflict_do_update(
            index_elements=[Workspace.id], set_={"name": "Development Workspace"}
        )
    )
    for user_id, subject, display_name, roles in (
        (
            DESIGNER_ID,
            "designer@example.test",
            "Development Designer",
            [Role.BUSINESS_DESIGNER, Role.OPERATOR],
        ),
        (
            REVIEWER_ID,
            "reviewer@example.test",
            "Development Reviewer",
            [Role.REVIEWER, Role.VIEWER],
        ),
        (
            MAINTAINER_ID,
            "maintainer@example.test",
            "Development Capability Maintainer",
            [Role.CAPABILITY_MAINTAINER, Role.VIEWER],
        ),
    ):
        await session.execute(
            insert(User)
            .values(
                id=user_id,
                issuer="agent-auto-factory-local",
                subject=subject,
                display_name=display_name,
                email=subject,
            )
            .on_conflict_do_update(
                index_elements=[User.issuer, User.subject],
                set_={"display_name": display_name, "email": subject},
            )
        )
        await session.execute(
            insert(Membership)
            .values(
                id=_membership_id(user_id),
                workspace_id=WORKSPACE_ID,
                user_id=user_id,
                roles=roles,
            )
            .on_conflict_do_update(
                index_elements=[Membership.workspace_id, Membership.user_id],
                set_={"roles": roles},
            )
        )


def _membership_id(user_id: UUID) -> UUID:
    return uuid5(NAMESPACE_URL, f"agent-auto-factory:development:membership:{user_id}")


if __name__ == "__main__":
    asyncio.run(seed())
