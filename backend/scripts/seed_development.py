from __future__ import annotations

import asyncio
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    CapabilityPackageSpec,
    CapabilityPackageStatus,
    CapabilityPlanningSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    RequirementFieldSpec,
    Role,
    content_sha256,
)
from agent_sdk.db.models import (
    CapabilityPackageRecord,
    Membership,
    Organization,
    User,
    Workspace,
)
from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings
from builtin_capabilities.authoring import BuiltinCapabilityDefinition
from builtin_capabilities.catalog import builtin_definitions
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

ORGANIZATION_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:organization")
WORKSPACE_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:workspace")
DESIGNER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:designer")
REVIEWER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:reviewer")
MAINTAINER_ID = uuid5(NAMESPACE_URL, "agent-auto-factory:development:maintainer")


def _package_capability(manifest: BuiltinCapabilityDefinition) -> CapabilitySpec:
    side_effect = {
        "none": "none",
        "read": "read",
        "write": "write",
        "external": "notify" if "notification" in manifest.tags else "external_read",
    }[manifest.side_effects.mode]
    localized_intents = [
        value
        for localized in manifest.i18n.values()
        for value in (
            localized.display_name,
            localized.description,
            *localized.business_examples,
        )
        if value
    ]
    return CapabilitySpec(
        id=manifest.id,
        version=manifest.version,
        status=manifest.status.value.lower(),
        input_schema=manifest.input_schema,
        output_schema=manifest.output_schema,
        requires=manifest.requires,
        provides=manifest.provides,
        planning=CapabilityPlanningSpec(
            domains=manifest.tags,
            intents=[
                manifest.display_name,
                manifest.description,
                *manifest.business_examples,
                *localized_intents,
            ],
            stage=manifest.tags[0] if manifest.tags else None,
            requirement_contract=[
                RequirementFieldSpec(
                    key=f"input.{field}",
                    value_type="string",
                    prompt=f"Please provide {field}.",
                )
                for field in manifest.requires
            ],
        ),
        risk=CapabilityRiskProfile(
            side_effect=side_effect,
            required_permissions=manifest.permissions,
            approval_required=manifest.side_effects.requires_approval,
            estimated_latency_seconds=manifest.execution_profile.p95_seconds,
            failure_impact="high" if side_effect in {"write", "notify"} else "low",
        ),
        package_id="builtin.capabilities",
        runtime_entrypoint=manifest.executor_ref,
        content_sha256=manifest.content_sha256,
        display={
            "en": {
                "display_name": manifest.display_name or manifest.id,
                "description": manifest.description,
            },
            **{
                locale: value.model_dump(mode="json")
                for locale, value in manifest.i18n.items()
            },
        },
    )


async def seed() -> None:
    settings = get_settings()
    if settings.is_production:
        raise RuntimeError("development seed is disabled in production")
    capability_catalog = builtin_definitions()
    database = Database(settings.database_url)
    try:
        async with database.session(workspace_id=WORKSPACE_ID) as session:
            await _upsert_identity_records(session)
            package_capabilities = [
                _package_capability(capability) for capability in capability_catalog
            ]
            package_hash = content_sha256(
                {
                    "runtime_kind": "function",
                    "artifact_ref": "builtin://registry",
                    "capabilities": [
                        item.model_dump(mode="json") for item in package_capabilities
                    ],
                }
            )
            package = CapabilityPackageSpec(
                id="builtin.capabilities",
                version="1.0.0",
                status=CapabilityPackageStatus.STABLE,
                runtime_kind="function",
                artifact_ref="builtin://registry",
                content_sha256=package_hash,
                capabilities=package_capabilities,
            )
            await session.execute(
                insert(CapabilityPackageRecord)
                .values(
                    workspace_id=WORKSPACE_ID,
                    package_id=package.id,
                    version=package.version,
                    status=package.status.value,
                    package=package.model_dump(mode="json"),
                    content_sha256=package.content_sha256,
                    registered_by=MAINTAINER_ID,
                )
                .on_conflict_do_update(
                    index_elements=[
                        CapabilityPackageRecord.workspace_id,
                        CapabilityPackageRecord.package_id,
                        CapabilityPackageRecord.version,
                    ],
                    set_={
                        "status": package.status.value,
                        "package": package.model_dump(mode="json"),
                        "content_sha256": package.content_sha256,
                        "registered_by": MAINTAINER_ID,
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
