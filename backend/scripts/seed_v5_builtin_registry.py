"""Seed the independent V5 Registry with deployed Executors and 32 builtins."""

from __future__ import annotations

import argparse
import asyncio
from typing import Any, cast
from uuid import UUID

from agent_contracts import RegistryImportRequest, RegistryStatusTransitionRequest
from agent_contracts.v5_build import RegistryResourceType
from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings
from builtin_capabilities.bundle import load_bundle
from builtin_capabilities.runtime_adapters import create_executor_registry
from capability_worker.v5_worker.executor_registry import builtin_provider_executors
from control_api.v5_registry import V5RegistryRepository


async def seed_builtin_registry(*, workspace_id: UUID, actor_id: UUID) -> None:
    settings = get_settings()
    database = Database(settings.control_database_url)
    bundle = load_bundle()
    try:
        async with database.session(workspace_id=workspace_id) as session:
            repository = V5RegistryRepository(session, workspace_id=workspace_id)
            for executor in builtin_provider_executors(create_executor_registry()):
                view = await repository.create("EXECUTOR", executor, actor_id=actor_id)
                for expected, target in (
                    ("DRAFT", "TESTED"),
                    ("TESTED", "APPROVED"),
                    ("APPROVED", "ACTIVE"),
                ):
                    if str(cast(Any, view).status) == target:
                        continue
                    if str(cast(Any, view).status) != expected:
                        break
                    view = await repository.transition(
                        "EXECUTOR",
                        executor.id,
                        executor.version,
                        RegistryStatusTransitionRequest(
                            expected_status=expected,
                            target_status=target,
                            reason="builtin deployment seed",
                            source_event_id=(
                                f"seed:{bundle.bundle_hash}:executor:"
                                f"{executor.id}:{executor.version}:{target}"
                            ),
                        ),
                        actor_id=actor_id,
                    )
            await repository.import_bundle(
                RegistryImportRequest(
                    bundle_id=bundle.bundle_id,
                    bundle_version=bundle.bundle_version,
                    bundle_hash=bundle.bundle_hash,
                    idempotency_key=(
                        f"seed:{bundle.bundle_id}:{bundle.bundle_version}:"
                        f"{bundle.bundle_hash}"
                    ),
                    capabilities=list(bundle.capabilities),
                    providers=list(bundle.providers),
                    bindings=list(bundle.bindings),
                ),
                actor_id=actor_id,
            )
            for kind, resources, transitions in (
                (
                    "CAPABILITY",
                    bundle.capabilities,
                    (("DRAFT", "REVIEWED"), ("REVIEWED", "VERIFIED")),
                ),
                (
                    "BINDING",
                    bundle.bindings,
                    (("DRAFT", "REVIEWED"), ("REVIEWED", "VERIFIED")),
                ),
                (
                    "PROVIDER",
                    bundle.providers,
                    (
                        ("DRAFT", "TESTED"),
                        ("TESTED", "APPROVED"),
                        ("APPROVED", "ACTIVE"),
                    ),
                ),
            ):
                for resource in resources:
                    view = await repository.version(
                        cast(RegistryResourceType, kind),
                        resource.id,
                        resource.version,
                    )
                    for expected, target in transitions:
                        if str(cast(Any, view).status) == target:
                            continue
                        if str(cast(Any, view).status) != expected:
                            break
                        view = await repository.transition(
                            cast(RegistryResourceType, kind),
                            resource.id,
                            resource.version,
                            RegistryStatusTransitionRequest(
                                expected_status=expected,
                                target_status=target,
                                reason="builtin Registry seed",
                                source_event_id=(
                                    f"seed:{bundle.bundle_hash}:{kind}:"
                                    f"{resource.id}:{resource.version}:{target}"
                                ),
                            ),
                            actor_id=actor_id,
                        )
    finally:
        await database.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace-id", type=UUID, required=True)
    parser.add_argument("--actor-id", type=UUID, required=True)
    arguments = parser.parse_args()
    asyncio.run(
        seed_builtin_registry(
            workspace_id=arguments.workspace_id,
            actor_id=arguments.actor_id,
        )
    )


if __name__ == "__main__":
    main()
