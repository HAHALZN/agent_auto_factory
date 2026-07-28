from __future__ import annotations

from typing import Any

import httpx
import pytest
from agent_contracts import CapabilityResult
from agent_contracts.enums import InvocationStatus
from agent_sdk.settings import Settings
from redis.exceptions import ConnectionError
from runtime_api.worker_client import WorkerClient

from backend.tests.unit.test_capability_worker import envelope


class UnavailableRedis:
    async def xrevrange(self, *_: object, **__: object) -> list[object]:
        raise ConnectionError("redis unavailable")

    async def xread(self, *_: object, **__: object) -> list[object]:
        raise ConnectionError("redis unavailable")


class PersistedResultClient:
    def __init__(self, invocation_id: str) -> None:
        self.invocation_id = invocation_id

    async def post(self, path: str, **_: Any) -> httpx.Response:
        result = CapabilityResult(
            invocation_id=self.invocation_id,
            status=InvocationStatus.QUEUED,
        )
        return httpx.Response(202, json=result.model_dump(mode="json"), request=_request(path))

    async def get(self, path: str, **_: Any) -> httpx.Response:
        result = CapabilityResult(
            invocation_id=self.invocation_id,
            status=InvocationStatus.SUCCEEDED,
            output={"persisted": True},
        )
        return httpx.Response(200, json=result.model_dump(mode="json"), request=_request(path))


@pytest.mark.asyncio
async def test_worker_client_falls_back_to_persisted_result_without_redis() -> None:
    request = envelope(
        "evaluation.schema-validity",
        {"candidate": {"answer": "ok"}, "schema": {"type": "object"}},
    )
    client = WorkerClient(
        Settings(
            _env_file=None,
            jwt_signing_key="a-development-signing-key-with-32-bytes",
        ),
        PersistedResultClient(request.invocation_id),  # type: ignore[arg-type]
        UnavailableRedis(),  # type: ignore[arg-type]
    )

    result = await client.invoke(request)

    assert result.status is InvocationStatus.SUCCEEDED
    assert result.output == {"persisted": True}


def _request(path: str) -> httpx.Request:
    return httpx.Request("GET", f"http://worker.test{path}")
