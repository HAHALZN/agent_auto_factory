from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import UUID

import httpx
from agent_contracts import CapabilityResult, InvocationEnvelope
from agent_contracts.enums import InvocationStatus
from agent_sdk.auth import issue_internal_token
from agent_sdk.settings import Settings
from redis.asyncio import Redis
from redis.exceptions import RedisError

CAPABILITY_RESULT_STREAM = "agent-factory:capability-results"


class WorkerClient:
    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient,
        redis: Redis,
    ) -> None:
        self.settings = settings
        self.client = client
        self.redis = redis

    async def invoke(self, envelope: InvocationEnvelope) -> CapabilityResult:
        try:
            latest = await self.redis.xrevrange(CAPABILITY_RESULT_STREAM, count=1)
        except RedisError:
            latest = []
        cursor = latest[0][0] if latest else "0-0"
        response = await self.client.post(
            "/internal/v1/invocations",
            json=envelope.model_dump(mode="json"),
            headers=self._headers(envelope),
        )
        response.raise_for_status()
        result = CapabilityResult.model_validate(response.json())
        while result.status in {InvocationStatus.QUEUED, InvocationStatus.RUNNING}:
            if datetime.now(UTC) >= envelope.deadline:
                raise TimeoutError("worker invocation deadline expired")
            try:
                messages = await self.redis.xread(
                    {CAPABILITY_RESULT_STREAM: cursor},
                    count=20,
                    block=1000,
                )
            except RedisError:
                messages = []
                await asyncio.sleep(0.25)
            for _, entries in messages:
                for message_id, fields in entries:
                    cursor = message_id
                    if fields.get("invocation_id") != envelope.invocation_id:
                        continue
                    result = CapabilityResult.model_validate_json(fields["result"])
            if result.status in {InvocationStatus.QUEUED, InvocationStatus.RUNNING}:
                result = await self._read_persisted(envelope)
        return result

    async def _read_persisted(self, envelope: InvocationEnvelope) -> CapabilityResult:
        response = await self.client.get(
            f"/internal/v1/invocations/{envelope.invocation_id}",
            headers=self._headers(envelope),
        )
        response.raise_for_status()
        return CapabilityResult.model_validate(response.json())

    def _headers(self, envelope: InvocationEnvelope) -> dict[str, str]:
        token = issue_internal_token(
            subject="runtime-runner",
            workspace_id=UUID(envelope.workspace_id),
            settings=self.settings,
            invocation_id=UUID(envelope.invocation_id),
        )
        return {"Authorization": f"Bearer {token}"}
