from __future__ import annotations

import asyncio
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import Role
from agent_sdk.db.models import (
    CapabilityRecord,
    Membership,
    Organization,
    User,
    Workspace,
)
from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings
from builtin_capabilities.catalog import builtin_manifests
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

ORGANIZATION_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:organization")
WORKSPACE_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:workspace")
DESIGNER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:designer")
REVIEWER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:reviewer")
MAINTAINER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:maintainer")
async def seed() -> None:
    settings = get_settings()
    if settings.is_production:
        raise RuntimeError("development seed is disabled in production")
    capability_catalog = builtin_manifests()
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
