from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Iterable
from http.cookies import SimpleCookie
from typing import Any

import jwt
from redis.asyncio import Redis
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class RedisIdempotencyMiddleware:
    """Atomically reserve and replay authenticated mutation responses.

    Redis is a coordination layer here; domain state remains in PostgreSQL. A
    completed response is retained for 24 hours so client retries cannot create
    duplicate versioned resources after a lost HTTP response.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        redis: Redis,
        service: str,
        excluded_paths: Iterable[str] = (),
        ttl_seconds: int = 86_400,
    ) -> None:
        self.app = app
        self.redis = redis
        self.service = service
        self.excluded_paths = frozenset(excluded_paths)
        self.ttl_seconds = ttl_seconds

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self._is_guarded(scope):
            await self.app(scope, receive, send)
            return
        headers = _headers(scope)
        idempotency_key = headers.get("idempotency-key")
        if not idempotency_key or len(idempotency_key) > 255:
            await _json_error(
                scope,
                receive,
                send,
                400,
                "a valid Idempotency-Key header is required for mutations",
            )
            return
        body, replay_receive = await _buffer_body(receive)
        request_hash = hashlib.sha256(
            b"\x00".join(
                [
                    str(scope["method"]).encode(),
                    str(scope["path"]).encode(),
                    bytes(scope.get("query_string", b"")),
                    body,
                ]
            )
        ).hexdigest()
        actor = _actor_identity(headers)
        cache_key = (
            "agent-factory:idempotency:"
            + hashlib.sha256(
                f"{self.service}\0{actor}\0{scope['method']}\0{scope['path']}\0{idempotency_key}".encode()
            ).hexdigest()
        )
        processing = json.dumps(
            {"state": "processing", "request_hash": request_hash},
            separators=(",", ":"),
        )
        reserved = await self.redis.set(
            cache_key,
            processing,
            ex=self.ttl_seconds,
            nx=True,
        )
        if not reserved:
            existing_raw = await self.redis.get(cache_key)
            existing = json.loads(existing_raw) if existing_raw else None
            if not isinstance(existing, dict) or existing.get("request_hash") != request_hash:
                await _json_error(
                    scope,
                    replay_receive,
                    send,
                    409,
                    "Idempotency-Key was already used for a different request",
                )
                return
            if existing.get("state") == "completed":
                await _send_cached(existing, send)
                return
            await _json_error(
                scope,
                replay_receive,
                send,
                409,
                "an identical request with this Idempotency-Key is still processing",
                extra_headers=[(b"retry-after", b"1")],
            )
            return

        messages: list[Message] = []

        async def capture(message: Message) -> None:
            messages.append(message)

        try:
            await self.app(scope, replay_receive, capture)
        except BaseException:
            await self.redis.delete(cache_key)
            raise
        status_code, response_headers, response_body = _captured_response(messages)
        if status_code >= 500:
            await self.redis.delete(cache_key)
        else:
            completed = json.dumps(
                {
                    "state": "completed",
                    "request_hash": request_hash,
                    "status_code": status_code,
                    "headers": [
                        [base64.b64encode(name).decode(), base64.b64encode(value).decode()]
                        for name, value in response_headers
                        if name.lower() not in {b"date", b"server", b"transfer-encoding"}
                    ],
                    "body": base64.b64encode(response_body).decode(),
                },
                separators=(",", ":"),
            )
            await self.redis.set(cache_key, completed, ex=self.ttl_seconds)
        for message in messages:
            await send(message)

    def _is_guarded(self, scope: Scope) -> bool:
        return (
            scope["type"] == "http"
            and scope.get("method") in {"POST", "PUT", "PATCH", "DELETE"}
            and scope.get("path") not in self.excluded_paths
        )


def _headers(scope: Scope) -> dict[str, str]:
    return {
        name.decode("latin-1").lower(): value.decode("latin-1")
        for name, value in scope.get("headers", [])
    }


def _actor_identity(headers: dict[str, str]) -> str:
    authorization = headers.get("authorization", "")
    token = authorization.removeprefix("Bearer ") if authorization.startswith("Bearer ") else ""
    if not token and "cookie" in headers:
        cookie = SimpleCookie()
        cookie.load(headers["cookie"])
        morsel = cookie.get("agent_factory_session")
        token = morsel.value if morsel else ""
    try:
        claims = jwt.decode(token, options={"verify_signature": False}) if token else {}
    except jwt.PyJWTError:
        claims = {}
    workspace = headers.get("x-workspace-id") or claims.get("active_workspace_id") or "unknown"
    subject = claims.get("sub") or "anonymous"
    issuer = claims.get("iss") or "unknown"
    return f"{issuer}:{subject}:{workspace}"


async def _buffer_body(receive: Receive) -> tuple[bytes, Receive]:
    chunks: list[bytes] = []
    while True:
        message = await receive()
        if message["type"] != "http.request":
            continue
        chunks.append(message.get("body", b""))
        if not message.get("more_body", False):
            break
    body = b"".join(chunks)
    delivered = False

    async def replay() -> Message:
        nonlocal delivered
        if delivered:
            return {"type": "http.request", "body": b"", "more_body": False}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    return body, replay


def _captured_response(messages: list[Message]) -> tuple[int, list[tuple[bytes, bytes]], bytes]:
    start = next(message for message in messages if message["type"] == "http.response.start")
    body = b"".join(
        message.get("body", b"") for message in messages if message["type"] == "http.response.body"
    )
    return int(start["status"]), list(start.get("headers", [])), body


async def _send_cached(cached: dict[str, Any], send: Send) -> None:
    headers = [
        (base64.b64decode(name), base64.b64decode(value)) for name, value in cached["headers"]
    ]
    headers.append((b"idempotency-replayed", b"true"))
    await send(
        {
            "type": "http.response.start",
            "status": int(cached["status_code"]),
            "headers": headers,
        }
    )
    await send(
        {
            "type": "http.response.body",
            "body": base64.b64decode(cached["body"]),
            "more_body": False,
        }
    )


async def _json_error(
    scope: Scope,
    receive: Receive,
    send: Send,
    status_code: int,
    detail: str,
    *,
    extra_headers: list[tuple[bytes, bytes]] | None = None,
) -> None:
    response = JSONResponse(
        {"detail": detail},
        status_code=status_code,
        headers={
            name.decode("latin-1"): value.decode("latin-1") for name, value in (extra_headers or [])
        },
    )
    await response(scope, receive, send)
