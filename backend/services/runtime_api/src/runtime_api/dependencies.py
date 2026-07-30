from __future__ import annotations

from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings
from redis.asyncio import Redis

settings = get_settings()
database = Database(settings.runtime_database_url)
redis = Redis.from_url(settings.redis_url, decode_responses=True)
