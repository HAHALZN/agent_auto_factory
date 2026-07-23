from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
from datetime import UTC, datetime
from uuid import UUID

from agent_contracts import (
    CapabilityManifest,
    CapabilityResult,
    CapabilityStatus,
    InvocationEnvelope,
    SolutionLock,
    content_sha256,
)
from agent_contracts.base import JsonObject
from agent_contracts.common import ErrorDetail
from agent_contracts.enums import InvocationStatus
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.db.models import Artifact, CapabilityRecord, Invocation, PublishedSolution
from agent_sdk.db.session import Database
from agent_sdk.secrets import DisabledSecretProvider, SecretProvider
from pydantic import SecretStr
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select

from capability_worker.errors import ExternalDependencyError

CAPABILITY_RESULT_STREAM = "agent-factory:capability-results"
LOGGER = logging.getLogger(__name__)


class WorkerPersistence:
    def __init__(
        self,
        *,
        database: Database,
        redis: Redis,
        object_store: ArtifactObjectStore,
        secret_provider: SecretProvider | None = None,
    ) -> None:
        self.database = database
        self.redis = redis
        self.object_store = object_store
        self.secret_provider = secret_provider or DisabledSecretProvider()

    async def validate(self, envelope: InvocationEnvelope) -> None:
        workspace_id = UUID(envelope.workspace_id)
        async with self.database.session(workspace_id=workspace_id) as session:
            invocation = await session.scalar(
                select(Invocation).where(Invocation.id == UUID(envelope.invocation_id))
            )
            if invocation is None:
                raise PermissionError("invocation was not created by Runtime")
            persisted = InvocationEnvelope.model_validate(invocation.envelope)
            if persisted != envelope:
                raise PermissionError("invocation envelope differs from the persisted request")
            release = await session.scalar(
                select(PublishedSolution).where(
                    PublishedSolution.solution_id == envelope.solution_id,
                    PublishedSolution.version == envelope.solution_version,
                )
            )
            if release is None:
                raise PermissionError("published solution is unavailable")
            solution_lock = SolutionLock.model_validate(release.solution_lock)
            if content_sha256(solution_lock) != envelope.solution_lock_sha256:
                raise PermissionError("solution lock hash mismatch")
            locked = next(
                (
                    item
                    for item in solution_lock.capabilities
                    if item.capability == envelope.capability
                ),
                None,
            )
            if locked is None:
                raise PermissionError("capability is not pinned by the solution lock")
            capability_record = await session.scalar(
                select(CapabilityRecord).where(
                    CapabilityRecord.capability_id == envelope.capability.id,
                    CapabilityRecord.version == envelope.capability.version,
                )
            )
            if capability_record is None:
                raise PermissionError("capability is unavailable in Registry")
            capability = CapabilityManifest.model_validate(capability_record.manifest)
            if capability.status not in {
                CapabilityStatus.VERIFIED,
                CapabilityStatus.STABLE,
            }:
                raise PermissionError("capability is not published for execution")
            if locked.executor_ref != capability.executor_ref:
                raise PermissionError("capability executor differs from the solution lock")
            if locked.image_digest != capability.image_digest:
                raise PermissionError("capability image digest differs from the solution lock")
            if capability.content_sha256 != envelope.capability.content_sha256:
                raise PermissionError("capability content hash mismatch")
            if not set(capability.permissions).issubset(envelope.permissions):
                raise PermissionError("invocation permission set is insufficient")
            declared = set(capability.secret_refs)
            supplied = {reference.name for reference in envelope.secret_refs}
            if supplied != declared:
                raise PermissionError("invocation secret references do not match the capability")
            for reference in envelope.secret_refs:
                self.secret_provider.resolve(reference)

    async def resolve_secrets(self, envelope: InvocationEnvelope) -> dict[str, SecretStr]:
        return {
            reference.name: self.secret_provider.resolve(reference)
            for reference in envelope.secret_refs
        }

    async def heartbeat(self, envelope: InvocationEnvelope) -> None:
        try:
            await self.redis.set(
                f"agent-factory:invocation-heartbeat:{envelope.invocation_id}",
                datetime.now(UTC).isoformat(),
                ex=15,
            )
        except RedisError:
            LOGGER.warning(
                "invocation %s heartbeat is unavailable",
                envelope.invocation_id,
            )

    async def hydrate_input(self, envelope: InvocationEnvelope) -> JsonObject:
        if not envelope.artifact_refs:
            return envelope.input
        if len(envelope.artifact_refs) != 1:
            raise ValueError("v1 file capabilities accept exactly one artifact")
        expected = envelope.artifact_refs[0]
        workspace_id = UUID(envelope.workspace_id)
        async with self.database.session(workspace_id=workspace_id) as session:
            artifact = await session.scalar(
                select(Artifact).where(Artifact.id == UUID(expected.artifact_id))
            )
            if artifact is None:
                raise PermissionError("artifact is unavailable in this workspace")
            if (
                artifact.sha256 != expected.sha256
                or artifact.size_bytes != expected.size_bytes
                or artifact.filename != expected.filename
            ):
                raise PermissionError("artifact metadata does not match invocation")
            object_key = artifact.object_key
            filename = artifact.filename
            content_type = artifact.content_type
        try:
            content = await asyncio.to_thread(self.object_store.download, object_key)
        except Exception as exc:
            raise ExternalDependencyError("artifact object is unavailable") from exc
        if hashlib.sha256(content).hexdigest() != expected.sha256:
            raise ValueError("artifact object hash does not match metadata")
        state = dict(envelope.input)
        state["artifact_payload"] = {
            "filename": filename,
            "content_type": content_type,
            "content_base64": base64.b64encode(content).decode("ascii"),
        }
        return state

    async def publish(
        self,
        envelope: InvocationEnvelope,
        result: CapabilityResult,
    ) -> None:
        workspace_id = UUID(envelope.workspace_id)
        async with self.database.session(workspace_id=workspace_id) as session:
            invocation = await session.scalar(
                select(Invocation)
                .where(Invocation.id == UUID(envelope.invocation_id))
                .with_for_update()
            )
            if invocation is None:
                raise PermissionError("invocation disappeared before result persistence")
            invocation.status = result.status
            invocation.result = (
                result.output if result.status is InvocationStatus.SUCCEEDED else None
            )
            invocation.error = result.error.model_dump(mode="json") if result.error else None
        try:
            await self.redis.xadd(
                CAPABILITY_RESULT_STREAM,
                {
                    "workspace_id": envelope.workspace_id,
                    "run_id": envelope.run_id,
                    "invocation_id": envelope.invocation_id,
                    "status": result.status,
                    "result": result.model_dump_json(),
                },
            )
        except RedisError:
            LOGGER.warning(
                "invocation %s result was persisted without Redis notification",
                envelope.invocation_id,
            )

    async def load(
        self,
        invocation_id: str,
        workspace_id: UUID | None,
    ) -> CapabilityResult | None:
        if workspace_id is None:
            return None
        async with self.database.session(workspace_id=workspace_id) as session:
            invocation = await session.scalar(
                select(Invocation).where(Invocation.id == UUID(invocation_id))
            )
            if invocation is None:
                return None
            error = ErrorDetail.model_validate(invocation.error) if invocation.error else None
            return CapabilityResult(
                invocation_id=invocation_id,
                status=InvocationStatus(invocation.status),
                output=invocation.result or {},
                error=error,
            )

    async def load_envelope(
        self,
        invocation_id: str,
        workspace_id: UUID,
    ) -> InvocationEnvelope | None:
        async with self.database.session(workspace_id=workspace_id) as session:
            invocation = await session.scalar(
                select(Invocation).where(Invocation.id == UUID(invocation_id))
            )
            if invocation is None:
                return None
            return InvocationEnvelope.model_validate(invocation.envelope)
