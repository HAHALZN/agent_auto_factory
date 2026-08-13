"""Exact Snapshot-locked Provider client with persist-before-call replay safety."""

from __future__ import annotations

import asyncio
from typing import Protocol

import httpx
from agent_contracts import LockedProviderExecutionRequest, LockedProviderExecutionResult


class LockedProviderTransport(Protocol):
    async def send(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult: ...


class RuntimeInvocationStore(Protocol):
    async def reserve(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult | None: ...

    async def finalize(
        self,
        request: LockedProviderExecutionRequest,
        result: LockedProviderExecutionResult,
    ) -> None: ...

    async def abort(self, request: LockedProviderExecutionRequest) -> None: ...


class V5ProviderClient:
    def __init__(
        self,
        transport: LockedProviderTransport,
        store: RuntimeInvocationStore,
    ) -> None:
        self.transport = transport
        self.store = store
        self._locks: dict[str, asyncio.Lock] = {}

    async def invoke(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult:
        lock = self._locks.setdefault(str(request.invocation_id), asyncio.Lock())
        async with lock:
            replay = await self.store.reserve(request)
            if replay is not None:
                return replay
            try:
                result = await self.transport.send(request)
                if (
                    result.invocation_id != request.invocation_id
                    or result.idempotency_key != request.idempotency_key
                ):
                    raise ValueError("locked Worker returned a mismatched Invocation result")
                await self.store.finalize(request, result)
                return result
            except BaseException:
                await self.store.abort(request)
                raise


class HttpLockedProviderTransport:
    def __init__(
        self,
        *,
        base_url: str,
        bearer_token: str,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.bearer_token = bearer_token
        self.timeout = httpx.Timeout(timeout_seconds, connect=min(3.0, timeout_seconds))

    async def send(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/internal/v5/invocations",
                headers={"Authorization": f"Bearer {self.bearer_token}"},
                json=request.model_dump(mode="json"),
            )
        response.raise_for_status()
        return LockedProviderExecutionResult.model_validate(response.json())


class MemoryRuntimeInvocationStore:
    def __init__(self) -> None:
        self.requests: dict[str, str] = {}
        self.results: dict[str, LockedProviderExecutionResult] = {}
        self.operations: list[tuple[str, str]] = []

    async def reserve(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult | None:
        key = str(request.invocation_id)
        existing = self.requests.get(key)
        if existing is not None and existing != request.request_sha256:
            raise ValueError("IDEMPOTENCY_CONFLICT")
        self.requests[key] = request.request_sha256
        self.operations.append(("reserve", key))
        return self.results.get(key)

    async def finalize(
        self,
        request: LockedProviderExecutionRequest,
        result: LockedProviderExecutionResult,
    ) -> None:
        key = str(request.invocation_id)
        existing = self.results.get(key)
        if existing is not None and existing != result:
            raise ValueError("IDEMPOTENCY_CONFLICT")
        self.results[key] = result
        self.operations.append(("finalize", key))

    async def abort(self, request: LockedProviderExecutionRequest) -> None:
        self.operations.append(("abort", str(request.invocation_id)))
