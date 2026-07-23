from __future__ import annotations

import os
import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Protocol

from agent_contracts import SecretRef
from pydantic import SecretStr

from agent_sdk.settings import Settings


class SecretResolutionError(PermissionError):
    pass


class SecretProvider(Protocol):
    def resolve(self, reference: SecretRef) -> SecretStr: ...


class DisabledSecretProvider:
    def resolve(self, reference: SecretRef) -> SecretStr:
        raise SecretResolutionError(
            f"SecretProvider is disabled; cannot resolve {reference.provider}:{reference.name}"
        )


class EnvironmentSecretProvider:
    def __init__(self, *, prefix: str) -> None:
        self.prefix = prefix

    def resolve(self, reference: SecretRef) -> SecretStr:
        if reference.provider != "environment":
            raise SecretResolutionError(f"unsupported secret provider: {reference.provider}")
        normalized = re.sub(r"[^A-Za-z0-9]", "_", reference.name).upper()
        variable = f"{self.prefix}{normalized}"
        value = os.environ.get(variable)
        if value is None:
            raise SecretResolutionError(f"required secret is unavailable: {reference.name}")
        return SecretStr(value)


def create_secret_provider(settings: Settings) -> SecretProvider:
    if settings.secret_provider == "environment":  # noqa: S105
        return EnvironmentSecretProvider(prefix=settings.secret_environment_prefix)
    return DisabledSecretProvider()


_ACTIVE_SECRETS: ContextVar[Mapping[str, SecretStr] | None] = ContextVar(
    "agent_factory_active_secrets",
    default=None,
)


@contextmanager
def bind_secrets(values: Mapping[str, SecretStr]) -> Iterator[None]:
    token = _ACTIVE_SECRETS.set(values)
    try:
        yield
    finally:
        _ACTIVE_SECRETS.reset(token)


def require_secret(name: str) -> SecretStr:
    values = _ACTIVE_SECRETS.get() or {}
    try:
        return values[name]
    except KeyError as exc:
        raise SecretResolutionError(f"secret is not bound to this invocation: {name}") from exc
