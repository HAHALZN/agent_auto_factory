from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Any, cast

from prefect import flow


async def deploy() -> None:
    deployments = [
        (
            "backend/services/builder_api/src/builder_api/flows.py:build_plan_flow",
            "default",
        ),
        (
            "backend/services/builder_api/src/builder_api/flows.py:build_evaluation_flow",
            "default",
        ),
    ]
    for entrypoint, name in deployments:
        deployed_flow = await cast(
            Awaitable[Any],
            flow.from_source(source="/app", entrypoint=entrypoint),
        )
        deployment = await deployed_flow.to_deployment(
            name=name,
            work_pool_name="agent-factory",
        )
        await deployment.apply()


if __name__ == "__main__":
    asyncio.run(deploy())
