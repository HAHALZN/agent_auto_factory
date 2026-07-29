from __future__ import annotations

import asyncio
from uuid import UUID

from agent_contracts import (
    BlueprintBlockStatus,
    CapabilityManifest,
    ConstructionPhase,
    ConstructionState,
    RequirementSpec,
    SolutionManifest,
    content_sha256,
)
from agent_sdk.db.models import (
    BlockSubgraphRevisionRecord,
    BlueprintRevisionRecord,
    Build,
    CapabilityRecord,
    EditProposalRecord,
    ManifestRevisionRecord,
    RequirementVersionRecord,
)
from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings
from algorithm_core import CapabilityCatalog
from algorithm_core.construction import migrate_manifest_design
from builtin_capabilities.catalog import builtin_manifests
from sqlalchemy import select, text


async def backfill() -> None:
    settings = get_settings()
    database = Database(settings.builder_database_url)
    builtin_catalog = builtin_manifests()
    migrated = 0
    needs_review_count = 0
    try:
        async with database.engine.connect() as connection:
            rows = (
                await connection.execute(
                    text(
                        "SELECT id, workspace_id FROM builder.builds "
                        "WHERE current_manifest_revision IS NOT NULL "
                        "AND current_blueprint_revision IS NULL ORDER BY id"
                    )
                )
            ).all()
        for build_id_raw, workspace_id_raw in rows:
            build_id = UUID(str(build_id_raw))
            workspace_id = UUID(str(workspace_id_raw))
            async with database.session(workspace_id=workspace_id) as session:
                build = await session.scalar(
                    select(Build).where(Build.id == build_id).with_for_update()
                )
                if build is None or build.current_blueprint_revision is not None:
                    continue
                manifest_record = await session.scalar(
                    select(ManifestRevisionRecord).where(
                        ManifestRevisionRecord.build_id == build.id,
                        ManifestRevisionRecord.revision == build.current_manifest_revision,
                    )
                )
                requirement_record = await session.scalar(
                    select(RequirementVersionRecord).where(
                        RequirementVersionRecord.requirement_id == build.requirement_id,
                        RequirementVersionRecord.version == build.requirement_version,
                    )
                )
                if manifest_record is None or requirement_record is None:
                    raise RuntimeError(f"build {build.id} has an incomplete design baseline")
                manifest = SolutionManifest.model_validate(manifest_record.manifest)
                requirement = RequirementSpec.model_validate(requirement_record.spec)
                workspace_capabilities = [
                    CapabilityManifest.model_validate(record.manifest)
                    for record in (
                        await session.scalars(
                            select(CapabilityRecord).where(
                                CapabilityRecord.workspace_id == workspace_id
                            )
                        )
                    ).all()
                ]
                catalog = CapabilityCatalog([*builtin_catalog, *workspace_capabilities])
                blueprint, drafts, needs_review = migrate_manifest_design(
                    manifest=manifest,
                    requirement=requirement,
                    catalog=catalog,
                )
                session.add(
                    BlueprintRevisionRecord(
                        workspace_id=workspace_id,
                        build_id=build.id,
                        revision=1,
                        blueprint=blueprint.model_dump(mode="json"),
                        content_sha256=content_sha256(blueprint),
                        created_by=manifest_record.created_by,
                    )
                )
                status_by_block = {block.id: block.status for block in blueprint.blocks}
                for draft in drafts:
                    session.add(
                        BlockSubgraphRevisionRecord(
                            workspace_id=workspace_id,
                            build_id=build.id,
                            block_id=draft.block_id,
                            revision=1,
                            subgraph=draft.model_dump(mode="json"),
                            content_sha256=content_sha256(draft),
                            status=status_by_block.get(
                                draft.block_id,
                                BlueprintBlockStatus.AFFECTED,
                            ).value,
                            created_by=manifest_record.created_by,
                        )
                    )
                build.current_blueprint_revision = 1
                build.construction_state = ConstructionState(
                    phase=(
                        ConstructionPhase.NEEDS_REVIEW
                        if needs_review
                        else ConstructionPhase.MANIFEST_COMPILED
                    ),
                    blueprint_revision=1,
                ).model_dump(mode="json")
                pending_proposals = (
                    await session.scalars(
                        select(EditProposalRecord).where(
                            EditProposalRecord.build_id == build.id,
                            EditProposalRecord.applied_revision.is_(None),
                        )
                    )
                ).all()
                for proposal in pending_proposals:
                    proposal.validation = {
                        **proposal.validation,
                        "stale": True,
                        "stale_reason": "blueprint_backfill",
                    }
                migrated += 1
                needs_review_count += int(needs_review)
    finally:
        await database.dispose()
    print(f"migrated_builds={migrated}")
    print(f"needs_review_builds={needs_review_count}")


if __name__ == "__main__":
    asyncio.run(backfill())
