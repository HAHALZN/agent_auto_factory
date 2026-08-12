"""Maintenance-window upgrade from package runtimes to locked providers.

The operation is intentionally destructive for releases: old worker code may
not execute them after capability snapshots are rewritten, so they are marked
incompatible and must be recompiled/released from their V4 draft.
"""

from __future__ import annotations

import asyncio
import os

from agent_contracts import CapabilityPackageSpec
from agent_sdk.settings import Settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


async def upgrade() -> None:
    settings = Settings()
    if settings.app_env == "production":
        raise RuntimeError(
            "provider execution upgrade requires an operator-approved production runbook"
        )
    if os.environ.get("MAINTENANCE_WINDOW") != "1":
        raise RuntimeError("provider execution upgrade requires MAINTENANCE_WINDOW=1")
    engine = create_async_engine(settings.database_url)
    try:
        async with engine.begin() as connection:
            active = await connection.scalar(
                text(
                    "SELECT count(*) FROM runtime.workflow_runs "
                    "WHERE status IN ('QUEUED', 'RUNNING', 'WAITING_EXTERNAL')"
                )
            )
            if active:
                raise RuntimeError("provider execution upgrade refuses active workflow runs")
            rows = await connection.execute(
                text("SELECT id, package FROM control.capability_packages FOR UPDATE")
            )
            for package_id, payload in rows:
                package = CapabilityPackageSpec.model_validate(payload)
                await connection.execute(
                    text("UPDATE control.capability_packages SET package=:package WHERE id=:id"),
                    {"id": package_id, "package": package.model_dump(mode="json")},
                )
            # Releases are immutable snapshots.  The compiler creates a new
            # revision/release after this command; old workers never execute it.
            await connection.execute(
                text(
                    "UPDATE control.workflow_releases SET status='INCOMPATIBLE' "
                    "WHERE status='PUBLISHED'"
                )
            )
    finally:
        await engine.dispose()


def main() -> None:
    asyncio.run(upgrade())


if __name__ == "__main__":
    main()
