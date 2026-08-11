from __future__ import annotations

from functools import lru_cache
from typing import Literal
from urllib.parse import quote, urlsplit, urlunsplit

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    database_url: str = "postgresql+asyncpg://agent_factory_migrator:change-me-migrator@localhost:5432/agent_factory"
    control_database_url: str = (
        "postgresql+asyncpg://control_service:change-me-control@localhost:5432/agent_factory"
    )
    runtime_database_url: str = (
        "postgresql+asyncpg://runtime_service:change-me-runtime@localhost:5432/agent_factory"
    )
    worker_database_url: str = (
        "postgresql+asyncpg://worker_service:change-me-worker@localhost:5432/agent_factory"
    )
    algorithm_service_base_url: str = "http://localhost:18004"
    algorithm_service_audience: str = "algorithm-api"
    runtime_service_base_url: str = "http://localhost:18002"
    runtime_service_audience: str = "runtime-api"
    business_service_name: str = "control-api"
    algorithm_service_name: str = "algorithm-api"
    service_jwt_private_key: SecretStr = SecretStr("")
    algorithm_jwt_public_key: str = ""
    service_jwt_public_key: str = ""
    service_jwt_development_secret: SecretStr = SecretStr(
        "change-me-development-service-signing-key-at-least-32-bytes"
    )
    service_jwt_ttl_seconds: int = Field(default=60, ge=10, le=300)
    redis_url: str = "redis://localhost:6379/0"
    minio_endpoint: str = "http://localhost:9000"
    minio_public_endpoint: str = "http://localhost:19000"
    minio_access_key: str = "agent-factory"
    minio_secret_key: SecretStr = SecretStr("change-me-minio")
    minio_bucket: str = "agent-factory"
    capability_worker_base_url: str = "http://localhost:18003"
    agent_runtime_base_url: str = "http://localhost:18005"
    auth_mode: Literal["local", "oidc"] = "local"
    jwt_issuer: str = "agent-auto-factory-local"
    jwt_audience: str = "agent-auto-factory"
    jwt_signing_key: SecretStr = SecretStr("change-me-development-signing-key-at-least-32-bytes")
    internal_jwt_audience: str = "capability-worker"
    internal_jwt_ttl_seconds: int = Field(default=60, ge=1, le=60)
    oidc_issuer_url: str = ""
    oidc_client_id: str = ""
    oidc_redirect_uri: str = "http://127.0.0.1:17700/api/v2/auth/oidc/callback"
    console_url: str = "http://127.0.0.1:17700"
    llm_base_url: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = ""
    llm_timeout_seconds: int = Field(default=120, gt=0)
    secret_provider: Literal["disabled", "environment"] = "disabled"  # noqa: S105
    secret_environment_prefix: str = "AGENT_FACTORY_SECRET_"  # noqa: S105
    agent_lifecycle_enabled: bool = True

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def service_jwt_algorithm(self) -> str:
        return "RS256" if self.service_jwt_private_key.get_secret_value().strip() else "HS256"

    @property
    def runtime_checkpoint_url(self) -> str:
        return _psycopg_url(self.runtime_database_url, schema="runtime")

    @property
    def migrator_checkpoint_url(self) -> str:
        return _psycopg_url(self.database_url, schema="runtime")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def _psycopg_url(url: str, *, schema: str) -> str:
    normalized = url.replace("postgresql+asyncpg://", "postgresql://", 1)
    parts = urlsplit(normalized)
    option = quote(f"-csearch_path={schema}")
    query = f"{parts.query}&options={option}" if parts.query else f"options={option}"
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))
