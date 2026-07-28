from __future__ import annotations

import asyncio
import io
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import Role, SolutionLock, canonical_json, content_sha256
from agent_contracts.enums import DataSensitivity
from agent_contracts.solutions import LockedCapability
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.db.models import (
    Artifact,
    CapabilityRecord,
    Membership,
    Organization,
    PublishedSolution,
    User,
    Workspace,
)
from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings
from builder_api.manifest_factory import build_mronj_manifest
from builtin_capabilities.catalog import builtin_manifests
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

ORGANIZATION_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:organization")
WORKSPACE_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:workspace")
DESIGNER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:designer")
REVIEWER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:reviewer")
MAINTAINER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:maintainer")
RELEASE_ARTIFACT_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:mronj:1.0.0")


async def seed() -> None:
    settings = get_settings()
    if settings.is_production:
        raise RuntimeError("development seed is disabled in production")
    manifest = build_mronj_manifest(profile_extract_version="1.0.0")
    capability_catalog = builtin_manifests()
    capabilities = {item.id: item for item in capability_catalog}
    capabilities["mronj.profile-extract"] = next(
        item
        for item in capability_catalog
        if item.id == "mronj.profile-extract" and item.version == "1.0.0"
    )
    solution_lock = SolutionLock(
        solution_id=manifest.id,
        solution_version=manifest.version,
        manifest_sha256=content_sha256(manifest),
        runtime_version="1.0.0",
        capabilities=[
            LockedCapability(
                node_id=node.id,
                capability=node.capability,
                executor_ref=capabilities[node.capability.id].executor_ref,
                image_digest=capabilities[node.capability.id].image_digest,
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
    )
    release_bytes = canonical_json(
        {
            "manifest": manifest.model_dump(mode="json"),
            "solution_lock": solution_lock.model_dump(mode="json"),
        }
    ).encode("utf-8")
    release_sha256 = content_sha256(
        {
            "manifest": manifest.model_dump(mode="json"),
            "solution_lock": solution_lock.model_dump(mode="json"),
        }
    )
    object_key = f"workspaces/{WORKSPACE_ID}/solutions/{manifest.id}/{manifest.version}.json"
    object_store = ArtifactObjectStore(settings)
    await asyncio.to_thread(
        object_store.upload,
        object_key,
        io.BytesIO(release_bytes),
        content_type="application/json",
    )

    database = Database(settings.database_url)
    try:
        async with database.session(workspace_id=WORKSPACE_ID) as session:
            await _upsert_identity_records(session)
            for capability in capability_catalog:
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
                    .on_conflict_do_update(
                        index_elements=[
                            CapabilityRecord.capability_id,
                            CapabilityRecord.version,
                        ],
                        set_={
                            "status": capability.status,
                            "visibility": capability.visibility,
                            "manifest": capability.model_dump(mode="json"),
                            "content_sha256": capability.content_sha256,
                        },
                    )
                )
            await session.execute(
                insert(Artifact)
                .values(
                    id=RELEASE_ARTIFACT_ID,
                    workspace_id=WORKSPACE_ID,
                    object_key=object_key,
                    filename=f"{manifest.id}-{manifest.version}.json",
                    content_type="application/json",
                    size_bytes=len(release_bytes),
                    sha256=release_sha256,
                    sensitivity=DataSensitivity.INTERNAL,
                    created_by=REVIEWER_ID,
                )
                .on_conflict_do_nothing(index_elements=[Artifact.id])
            )
            await session.execute(
                insert(PublishedSolution)
                .values(
                    workspace_id=WORKSPACE_ID,
                    solution_id=manifest.id,
                    version=manifest.version,
                    manifest=manifest.model_dump(mode="json"),
                    solution_lock=solution_lock.model_dump(mode="json"),
                    artifact_id=RELEASE_ARTIFACT_ID,
                    artifact_sha256=release_sha256,
                    clinical_approved=False,
                    published_by=REVIEWER_ID,
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        PublishedSolution.workspace_id,
                        PublishedSolution.solution_id,
                        PublishedSolution.version,
                    ]
                )
            )
    finally:
        await database.dispose()
    print(f"workspace_id={WORKSPACE_ID}")
    print("designer_subject=designer@example.test")
    print("reviewer_subject=reviewer@example.test")
    print("maintainer_subject=maintainer@example.test")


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
            index_elements=[Workspace.id],
            set_={"name": "Development Workspace"},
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
