from __future__ import annotations

from typing import Any

import httpx
import pytest
from agent_sdk.idempotency import RedisIdempotencyMiddleware


class MemoryRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def set(
        self,
        key: str,
        value: str,
        *,
        ex: int,
        nx: bool = False,
    ) -> bool:
        del ex
        if nx and key in self.values:
            return False
        self.values[key] = value
        return True

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def delete(self, key: str) -> None:
        self.values.pop(key, None)


@pytest.mark.asyncio
async def test_mutation_response_is_atomically_replayed() -> None:
    calls = 0

    async def application(scope: Any, receive: Any, send: Any) -> None:
        nonlocal calls
        calls += 1
        await receive()
        await send(
            {
                "type": "http.response.start",
                "status": 201,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": b'{"id":"created-once"}',
                "more_body": False,
            }
        )

    middleware = RedisIdempotencyMiddleware(
        application,
        redis=MemoryRedis(),  # type: ignore[arg-type]
        service="test",
    )
    transport = httpx.ASGITransport(app=middleware)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = {"Idempotency-Key": "request-1"}
        first = await client.post("/resources", json={"name": "same"}, headers=headers)
        replay = await client.post("/resources", json={"name": "same"}, headers=headers)
        conflict = await client.post("/resources", json={"name": "different"}, headers=headers)
        missing = await client.post("/resources", json={"name": "missing-key"})

    assert first.status_code == 201
    assert replay.status_code == 201
    assert replay.headers["idempotency-replayed"] == "true"
    assert replay.json() == first.json()
    assert conflict.status_code == 409
    assert missing.status_code == 400
    assert calls == 1


@pytest.mark.asyncio
async def test_excluded_stream_endpoint_does_not_require_an_idempotency_key() -> None:
    async def application(scope: Any, receive: Any, send: Any) -> None:
        await receive()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"stream", "more_body": False})

    middleware = RedisIdempotencyMiddleware(
        application,
        redis=MemoryRedis(),  # type: ignore[arg-type]
        service="test",
        excluded_paths={"/conversation/stream"},
    )
    transport = httpx.ASGITransport(app=middleware)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/conversation/stream", json={"message": "hello"})

    assert response.status_code == 200
    assert response.content == b"stream"
