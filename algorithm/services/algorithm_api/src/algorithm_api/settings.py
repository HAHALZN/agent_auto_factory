from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AlgorithmSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    algorithm_database_url: str = (
        "postgresql+asyncpg://algorithm_service:change-me-algorithm"
        "@localhost:5432/agent_factory_algorithm"
    )
    jwt_issuer: str = "agent-auto-factory-local"
    algorithm_service_audience: str = "algorithm-api"
    control_service_name: str = "control-api"
    business_jwt_public_key: str = ""
    service_jwt_development_secret: SecretStr = SecretStr(
        "change-me-development-service-signing-key-at-least-32-bytes"
    )
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_timeout_seconds: int = Field(default=120, gt=0, le=600)
    llm_api_style: Literal["chat_completions", "responses"] = "responses"
    agent_lifecycle_enabled: bool = True
    embedding_base_url: str = ""
    embedding_model: str = ""
    embedding_api_key: SecretStr = SecretStr("")
    embedding_dimensions: int = Field(default=1536, ge=1536, le=1536)
    embedding_minimum_score: float = Field(default=0.62, ge=0, le=1)
    embedding_minimum_margin: float = Field(default=0.05, ge=0, le=1)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache(maxsize=1)
def get_algorithm_settings() -> AlgorithmSettings:
    return AlgorithmSettings()
