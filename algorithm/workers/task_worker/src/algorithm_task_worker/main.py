import asyncio

from algorithm_api.database import AlgorithmDatabase
from algorithm_api.settings import get_algorithm_settings
from redis.asyncio import Redis

from algorithm_task_worker.worker import AlgorithmTaskWorker


async def run() -> None:
    settings = get_algorithm_settings()
    database = AlgorithmDatabase(settings.algorithm_database_url)
    redis = Redis.from_url(settings.algorithm_redis_url, decode_responses=True)
    try:
        await AlgorithmTaskWorker(
            database=database,
            redis=redis,
            settings=settings,
        ).run_forever()
    finally:
        await redis.aclose()
        await database.dispose()


if __name__ == "__main__":
    asyncio.run(run())
