"""Package-scoped implementation bindings for the builtin capability bundle."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

Binding = Callable[..., Awaitable[Any]]
_BINDINGS: dict[str, Binding] = {}


def capability_binding(capability_id: str) -> Callable[[Binding], Binding]:
    """Declare the one immutable implementation binding for a capability."""

    def decorate(function: Binding) -> Binding:
        if capability_id in _BINDINGS:
            raise ValueError(f"duplicate builtin capability binding: {capability_id}")
        _BINDINGS[capability_id] = function
        return function

    return decorate


def bindings() -> dict[str, Binding]:
    return dict(_BINDINGS)
