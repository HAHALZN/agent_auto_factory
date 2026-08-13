from __future__ import annotations

import asyncio
from typing import Protocol

from agent_contracts import (
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
)
from agent_sdk.registry import DeployedProviderExecutorRegistry


class InvocationDelivery(Protocol):
    async def reserve(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult | None: ...

    async def finalize(
        self,
        request: LockedProviderExecutionRequest,
        result: LockedProviderExecutionResult,
    ) -> None: ...

    async def abort(self, request: LockedProviderExecutionRequest) -> None: ...


class LockedExecutionService:
    def __init__(
        self,
        executors: DeployedProviderExecutorRegistry,
        deliveries: InvocationDelivery,
    ) -> None:
        self.executors = executors
        self.deliveries = deliveries

    async def execute(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult:
        replay = await self.deliveries.reserve(request)
        if replay is not None:
            return replay
        try:
            executor = self.executors.require(request)
            result = await executor.execute(request)
            if (
                result.invocation_id != request.invocation_id
                or result.idempotency_key != request.idempotency_key
            ):
                raise ValueError("locked Executor returned a mismatched Invocation result")
            await self.deliveries.finalize(request, result)
            return result
        except BaseException:
            await self.deliveries.abort(request)
            raise


class MemoryInvocationDelivery:
    def __init__(self) -> None:
        self._requests: dict[str, str] = {}
        self._results: dict[str, LockedProviderExecutionResult] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def reserve(
        self, request: LockedProviderExecutionRequest
    ) -> LockedProviderExecutionResult | None:
        lock = self._locks.setdefault(request.idempotency_key, asyncio.Lock())
        await lock.acquire()
        existing_hash = self._requests.get(request.idempotency_key)
        if existing_hash is not None and existing_hash != request.request_sha256:
            lock.release()
            raise ValueError("IDEMPOTENCY_CONFLICT")
        self._requests[request.idempotency_key] = request.request_sha256
        result = self._results.get(request.idempotency_key)
        if result is not None:
            lock.release()
        return result

    async def finalize(
        self,
        request: LockedProviderExecutionRequest,
        result: LockedProviderExecutionResult,
    ) -> None:
        self._results[request.idempotency_key] = result
        lock = self._locks[request.idempotency_key]
        if lock.locked():
            lock.release()

    async def abort(self, request: LockedProviderExecutionRequest) -> None:
        lock = self._locks[request.idempotency_key]
        if lock.locked():
            lock.release()
