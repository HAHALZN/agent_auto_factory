from __future__ import annotations

import pytest
from agent_contracts import SecretRef
from agent_sdk.secrets import (
    EnvironmentSecretProvider,
    SecretResolutionError,
    bind_secrets,
    require_secret,
)


def test_environment_secret_provider_binds_without_serializing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEST_SECRET_MODEL_API_KEY", "sensitive-value")
    provider = EnvironmentSecretProvider(prefix="TEST_SECRET_")
    secret = provider.resolve(SecretRef(provider="environment", name="model-api-key"))
    assert str(secret) == "**********"
    with bind_secrets({"model-api-key": secret}):
        assert require_secret("model-api-key").get_secret_value() == "sensitive-value"
    with pytest.raises(SecretResolutionError, match="not bound"):
        require_secret("model-api-key")


def test_environment_provider_rejects_unknown_provider() -> None:
    provider = EnvironmentSecretProvider(prefix="TEST_SECRET_")
    with pytest.raises(SecretResolutionError, match="unsupported"):
        provider.resolve(SecretRef(provider="vault", name="model-api-key"))
