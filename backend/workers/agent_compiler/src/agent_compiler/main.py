from __future__ import annotations

import asyncio
from uuid import uuid4

from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings

from agent_compiler.processor import AgentCompileProcessor
from agent_compiler.queue import AgentCompileQueue


async def run() -> None:
    settings = get_settings()
    database = Database(settings.worker_database_url)
    queue = AgentCompileQueue(database, worker_id=f"agent-compiler:{uuid4()}")
    processor = AgentCompileProcessor(database, ArtifactObjectStore(settings))
    try:
        while True:
            job = await queue.claim()
            if job is None:
                await asyncio.sleep(0.5)
                continue
            try:
                await processor.process(job)
            except asyncio.CancelledError:
                await queue.release_lease(job.id)
                raise
            except Exception as exc:
                await queue.fail(job.id, detail=str(exc), attempts=job.attempts)
    finally:
        await database.dispose()


if __name__ == "__main__":
    asyncio.run(run())
