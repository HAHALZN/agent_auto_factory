from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AlgorithmSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    algorithm_database_url: str = (
        "postgresql+asyncpg://algorithm_service:change-me-algorithm"
        "@localhost:5432/agent_factory_algorithm"
    )
    algorithm_redis_url: str = "redis://localhost:6380/0"
    business_callback_url: str = "http://localhost:18005/internal/v1/callbacks/algorithm-tasks"
    jwt_issuer: str = "agent-auto-factory-local"
    algorithm_service_audience: str = "algorithm-api"
    business_callback_audience: str = "business-task-callback"
    business_service_name: str = "task-api"
    business_jwt_public_key: str = ""
    service_jwt_private_key: SecretStr = SecretStr("")
    service_jwt_development_secret: SecretStr = SecretStr(
        "change-me-development-service-signing-key-at-least-32-bytes"
    )
    service_jwt_ttl_seconds: int = Field(default=60, ge=10, le=300)
    algorithm_dispatch_interval_seconds: float = Field(default=1.0, gt=0, le=60)
    worker_lease_seconds: int = Field(default=30, ge=10, le=300)
    worker_heartbeat_seconds: int = Field(default=10, ge=1, le=60)
    worker_block_milliseconds: int = Field(default=5000, ge=100, le=60000)
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_timeout_seconds: int = Field(default=120, gt=0, le=600)
    artifact_s3_endpoint: str = "http://localhost:9000"
    artifact_s3_bucket: str = "agent-factory"
    artifact_s3_access_key: str = "minio"
    artifact_s3_secret_key: SecretStr = SecretStr("minio123")
    artifact_store_backend: Literal["memory", "s3"] = "memory"

    @property
    def requirement_agent_checkpoint_url(self) -> str:
        return self.algorithm_database_url.replace("postgresql+asyncpg://", "postgresql://", 1)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache(maxsize=1)
def get_algorithm_settings() -> AlgorithmSettings:
    return AlgorithmSettings()
