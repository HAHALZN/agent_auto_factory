from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import UTC, datetime
from time import monotonic
from typing import Protocol
from uuid import UUID

from agent_contracts import CapabilityResult, InvocationEnvelope
from agent_contracts.base import JsonObject
from agent_contracts.capabilities import CapabilityStatus
from agent_contracts.common import ErrorDetail
from agent_contracts.enums import InvocationStatus
from agent_sdk.secrets import bind_secrets
from capability_registry import CapabilityRegistry
from model_gateway import ModelGatewayError
from pydantic import SecretStr

from builtin_capabilities.catalog import builtin_manifests
from builtin_capabilities.executors import Executor, ExecutorRegistry, create_executor_registry
from capability_worker.errors import ExternalDependencyError


class InvocationNotFound(KeyError):
    pass


class InvocationObserver(Protocol):
    async def validate(self, envelope: InvocationEnvelope) -> None: ...

    async def hydrate_input(self, envelope: InvocationEnvelope) -> JsonObject: ...

    async def publish(
        self,
        envelope: InvocationEnvelope,
        result: CapabilityResult,
    ) -> None: ...

    async def load(
        self,
        invocation_id: str,
        workspace_id: UUID | None,
    ) -> CapabilityResult | None: ...

    async def load_envelope(
        self,
        invocation_id: str,
        workspace_id: UUID,
    ) -> InvocationEnvelope | None: ...

    async def resolve_secrets(
        self,
        envelope: InvocationEnvelope,
    ) -> dict[str, SecretStr]: ...

    async def heartbeat(self, envelope: InvocationEnvelope) -> None: ...


class NoopInvocationObserver:
    async def validate(self, envelope: InvocationEnvelope) -> None:
        return None

    async def hydrate_input(self, envelope: InvocationEnvelope) -> JsonObject:
        return envelope.input

    async def publish(
        self,
        envelope: InvocationEnvelope,
        result: CapabilityResult,
    ) -> None:
        return None

    async def load(
        self,
        invocation_id: str,
        workspace_id: UUID | None,
    ) -> CapabilityResult | None:
        return None

    async def load_envelope(
        self,
        invocation_id: str,
        workspace_id: UUID,
    ) -> InvocationEnvelope | None:
        return None

    async def resolve_secrets(
        self,
        envelope: InvocationEnvelope,
    ) -> dict[str, SecretStr]:
        return {}

    async def heartbeat(self, envelope: InvocationEnvelope) -> None:
        return None


class InvocationManager:
    def __init__(
        self,
        *,
        executors: ExecutorRegistry | None = None,
        registry: CapabilityRegistry | None = None,
        observer: InvocationObserver | None = None,
    ) -> None:
        self.executors = executors or create_executor_registry()
        self.registry = registry or CapabilityRegistry(builtin_manifests())
        self.observer = observer or NoopInvocationObserver()
        self._results: dict[str, CapabilityResult] = {}
        self._envelopes: dict[str, InvocationEnvelope] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._lock = asyncio.Lock()

    async def submit(self, envelope: InvocationEnvelope) -> CapabilityResult:
        async with self._lock:
            existing = self._results.get(envelope.invocation_id)
            if existing is not None:
                return existing
            persisted = await self.observer.load(
                envelope.invocation_id,
                UUID(envelope.workspace_id),
            )
            if persisted is not None and persisted.status in {
                InvocationStatus.SUCCEEDED,
                InvocationStatus.FAILED,
                InvocationStatus.TIMED_OUT,
                InvocationStatus.CANCELLED,
            }:
                self._results[envelope.invocation_id] = persisted
                return persisted
            await self.observer.validate(envelope)
            self._envelopes[envelope.invocation_id] = envelope
            queued = CapabilityResult(
                invocation_id=envelope.invocation_id,
                status=InvocationStatus.QUEUED,
            )
            self._results[envelope.invocation_id] = queued
            await self.observer.publish(envelope, queued)
            self._tasks[envelope.invocation_id] = asyncio.create_task(self._execute(envelope))
            return queued

    async def get(
        self,
        invocation_id: str,
        *,
        workspace_id: UUID | None = None,
    ) -> CapabilityResult:
        result = self._results.get(invocation_id)
        if result is not None:
            return result
        persisted = await self.observer.load(invocation_id, workspace_id)
        if persisted is None:
            raise InvocationNotFound(invocation_id)
        self._results[invocation_id] = persisted
        return persisted

    async def cancel(
        self,
        invocation_id: str,
        *,
        workspace_id: UUID | None = None,
    ) -> CapabilityResult:
        async with self._lock:
            task = self._tasks.get(invocation_id)
            envelope = self._envelopes.get(invocation_id)
            if envelope is None and workspace_id is not None:
                envelope = await self.observer.load_envelope(invocation_id, workspace_id)
            if envelope is None:
                raise InvocationNotFound(invocation_id)
            if task is not None and not task.done():
                task.cancel()
            result = CapabilityResult(
                invocation_id=invocation_id,
                status=InvocationStatus.CANCELLED,
            )
            self._results[invocation_id] = result
            await self.observer.publish(envelope, result)
            return result

    async def wait(self, invocation_id: str) -> CapabilityResult:
        task = self._tasks.get(invocation_id)
        if task is not None:
            try:
                await task
            except asyncio.CancelledError:
                pass
        return await self.get(invocation_id)

    async def _execute(self, envelope: InvocationEnvelope) -> None:
        started = monotonic()
        running = CapabilityResult(
            invocation_id=envelope.invocation_id,
            status=InvocationStatus.RUNNING,
        )
        self._results[envelope.invocation_id] = running
        await self.observer.publish(envelope, running)
        heartbeat_task = asyncio.create_task(self._heartbeat(envelope))
        try:
            if envelope.deadline <= datetime.now(UTC):
                raise TimeoutError("invocation deadline has expired")
            manifest = self.registry.require(envelope.capability.id, envelope.capability.version)
            if manifest.status not in {CapabilityStatus.VERIFIED, CapabilityStatus.STABLE}:
                raise PermissionError("capability is not published for execution")
            if envelope.capability.content_sha256 and (
                envelope.capability.content_sha256 != manifest.content_sha256
            ):
                raise PermissionError("capability content hash mismatch")
            if not set(manifest.permissions).issubset(envelope.permissions):
                raise PermissionError("invocation permissions do not satisfy capability")
            executor = self.executors.require(manifest.executor_ref)
            invocation_input = await self.observer.hydrate_input(envelope)
            secrets = await self.observer.resolve_secrets(envelope)
            with bind_secrets(secrets):
                output, attempts = await self._invoke_with_retry(
                    envelope=envelope,
                    executor=executor,
                    invocation_input=invocation_input,
                    timeout_seconds=manifest.timeout_seconds,
                    max_attempts=manifest.retry.max_attempts,
                    initial_backoff=manifest.retry.initial_backoff_seconds,
                    max_backoff=manifest.retry.max_backoff_seconds,
                    exponential=manifest.retry.strategy == "exponential",
                )
            await self._save_result(
                envelope,
                CapabilityResult(
                    invocation_id=envelope.invocation_id,
                    status=InvocationStatus.SUCCEEDED,
                    output=output,
                    metrics={
                        "latency_seconds": monotonic() - started,
                        "attempts": float(attempts),
                    },
                ),
            )
        except asyncio.CancelledError:
            await self._save_result(
                envelope,
                CapabilityResult(
                    invocation_id=envelope.invocation_id,
                    status=InvocationStatus.CANCELLED,
                ),
            )
            raise
        except TimeoutError as exc:
            await self._save_result(
                envelope,
                _failure(
                    envelope.invocation_id,
                    status=InvocationStatus.TIMED_OUT,
                    code="invocation_timeout",
                    message=str(exc),
                    retryable=True,
                ),
            )
        except PermissionError as exc:
            await self._save_result(
                envelope,
                _failure(
                    envelope.invocation_id,
                    status=InvocationStatus.FAILED,
                    code="permission_denied",
                    message=str(exc),
                    retryable=False,
                ),
            )
        except ExternalDependencyError as exc:
            await self._save_result(
                envelope,
                _failure(
                    envelope.invocation_id,
                    status=InvocationStatus.FAILED,
                    code="external_dependency_error",
                    message=str(exc),
                    retryable=True,
                ),
            )
        except ModelGatewayError as exc:
            await self._save_result(
                envelope,
                _failure(
                    envelope.invocation_id,
                    status=InvocationStatus.FAILED,
                    code="model_error",
                    message=str(exc),
                    retryable=True,
                ),
            )
        except Exception as exc:
            await self._save_result(
                envelope,
                _failure(
                    envelope.invocation_id,
                    status=InvocationStatus.FAILED,
                    code="capability_error",
                    message=str(exc),
                    retryable=False,
                ),
            )
        finally:
            heartbeat_task.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat_task

    async def _heartbeat(self, envelope: InvocationEnvelope) -> None:
        while True:
            await self.observer.heartbeat(envelope)
            await asyncio.sleep(5)

    async def _invoke_with_retry(
        self,
        *,
        envelope: InvocationEnvelope,
        executor: Executor,
        invocation_input: JsonObject,
        timeout_seconds: int,
        max_attempts: int,
        initial_backoff: float,
        max_backoff: float,
        exponential: bool,
    ) -> tuple[JsonObject, int]:
        attempt = 0
        while attempt < max_attempts:
            attempt += 1
            remaining = (envelope.deadline - datetime.now(UTC)).total_seconds()
            if remaining <= 0:
                raise TimeoutError("invocation deadline has expired")
            try:
                output = await asyncio.wait_for(
                    executor(invocation_input),
                    timeout=min(timeout_seconds, max(remaining, 0.001)),
                )
                return output, attempt
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if attempt >= max_attempts:
                    raise
                multiplier = 2 ** (attempt - 1) if exponential else 1
                delay = min(initial_backoff * multiplier, max_backoff)
                if delay >= (envelope.deadline - datetime.now(UTC)).total_seconds():
                    raise TimeoutError(
                        "invocation deadline expired during retry backoff"
                    ) from exc
                await asyncio.sleep(delay)
        raise RuntimeError("capability retry loop ended without a result")

    async def _save_result(
        self,
        envelope: InvocationEnvelope,
        result: CapabilityResult,
    ) -> None:
        self._results[envelope.invocation_id] = result
        await self.observer.publish(envelope, result)


def _failure(
    invocation_id: str,
    *,
    status: InvocationStatus,
    code: str,
    message: str,
    retryable: bool,
) -> CapabilityResult:
    return CapabilityResult(
        invocation_id=invocation_id,
        status=status,
        error=ErrorDetail(type="CapabilityExecutionError", code=code, message=message),
        retryable=retryable,
    )
