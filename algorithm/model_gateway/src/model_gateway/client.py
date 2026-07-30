from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from time import monotonic
from typing import Protocol

import httpx
from agent_contracts.base import JsonObject
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as JsonSchemaValidationError
from pydantic import TypeAdapter, ValidationError

from model_gateway.profiles import ModelProfile


class ModelGatewayError(RuntimeError):
    pass


class SecretResolver(Protocol):
    async def resolve(self, reference: str) -> str: ...


@dataclass(frozen=True)
class ModelUsage:
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_seconds: float


@dataclass(frozen=True)
class StructuredModelResponse:
    output: JsonObject
    usage: ModelUsage
    model: str


@dataclass(frozen=True)
class EmbeddingModelResponse:
    embeddings: list[list[float]]
    usage: ModelUsage
    model: str


class ModelGateway:
    def __init__(
        self,
        secret_resolver: SecretResolver,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if transport is not None and client is not None:
            raise ValueError("transport and client cannot be configured together")
        self.secret_resolver = secret_resolver
        self.transport = transport
        self.client = client

    @asynccontextmanager
    async def _request_client(self, profile: ModelProfile) -> AsyncIterator[httpx.AsyncClient]:
        """Use an injected lifecycle client when one is available.

        Short-lived callers retain the existing behaviour. API services can inject a
        client created during application startup, which preserves HTTP keep-alive
        connections across model calls without giving the gateway ownership of its
        lifecycle.
        """

        if self.client is not None:
            yield self.client
            return
        async with httpx.AsyncClient(
            base_url=profile.base_url.rstrip("/"),
            timeout=profile.timeout_seconds,
            transport=self.transport,
        ) as client:
            yield client

    async def structured_generate(
        self,
        *,
        profile: ModelProfile,
        messages: list[dict[str, str]],
        output_schema: JsonObject,
    ) -> StructuredModelResponse:
        api_key = await self.secret_resolver.resolve(profile.api_key_secret_ref)
        endpoint, payload = _structured_request(profile, messages, output_schema)
        started = monotonic()
        body: object | None = None
        for attempt in range(profile.max_retries + 1):
            try:
                async with self._request_client(profile) as client:
                    response = await client.post(
                        endpoint,
                        headers={"Authorization": f"Bearer {api_key}"},
                        json=payload,
                        timeout=profile.timeout_seconds,
                    )
                    response.raise_for_status()
                    body = response.json()
                break
            except (httpx.HTTPError, ValueError) as exc:
                if attempt >= profile.max_retries:
                    raise ModelGatewayError("model request failed") from exc
                await asyncio.sleep(min(0.25 * (2**attempt), 2.0))
        if not isinstance(body, dict):
            raise ModelGatewayError("model returned an invalid response envelope")

        try:
            content = _structured_content(body, profile.api_style)
            output = json.loads(content) if isinstance(content, str) else content
            output = TypeAdapter(JsonObject).validate_python(output)
            Draft202012Validator(output_schema).validate(output)
        except (
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
            ValidationError,
            JsonSchemaValidationError,
        ) as exc:
            raise ModelGatewayError("model returned invalid structured output") from exc
        usage = body.get("usage") or {}
        return StructuredModelResponse(
            output=output,
            usage=ModelUsage(
                prompt_tokens=int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
                completion_tokens=int(
                    usage.get("completion_tokens") or usage.get("output_tokens") or 0
                ),
                total_tokens=int(usage.get("total_tokens") or 0),
                latency_seconds=monotonic() - started,
            ),
            model=str(body.get("model") or profile.model),
        )

    async def embed(
        self,
        *,
        profile: ModelProfile,
        texts: list[str],
    ) -> EmbeddingModelResponse:
        if not texts:
            return EmbeddingModelResponse(
                embeddings=[],
                usage=ModelUsage(0, 0, 0, 0),
                model=profile.model,
            )
        api_key = await self.secret_resolver.resolve(profile.api_key_secret_ref)
        started = monotonic()
        body: object | None = None
        for attempt in range(profile.max_retries + 1):
            try:
                async with self._request_client(profile) as client:
                    response = await client.post(
                        "/embeddings",
                        headers={"Authorization": f"Bearer {api_key}"},
                        json={"model": profile.model, "input": texts},
                        timeout=profile.timeout_seconds,
                    )
                    response.raise_for_status()
                    body = response.json()
                break
            except (httpx.HTTPError, ValueError) as exc:
                if attempt >= profile.max_retries:
                    raise ModelGatewayError("embedding request failed") from exc
                await asyncio.sleep(min(0.25 * (2**attempt), 2.0))
        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            raise ModelGatewayError("embedding model returned an invalid response envelope")
        try:
            ordered = sorted(body["data"], key=lambda item: int(item["index"]))
            embeddings = [
                [float(value) for value in item["embedding"]]
                for item in ordered
            ]
        except (KeyError, TypeError, ValueError) as exc:
            raise ModelGatewayError("embedding model returned invalid vectors") from exc
        if len(embeddings) != len(texts) or any(not vector for vector in embeddings):
            raise ModelGatewayError("embedding model returned an unexpected vector count")
        dimensions = {len(vector) for vector in embeddings}
        if len(dimensions) != 1:
            raise ModelGatewayError("embedding model returned inconsistent vector dimensions")
        usage = body.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        total_tokens = int(usage.get("total_tokens") or prompt_tokens)
        return EmbeddingModelResponse(
            embeddings=embeddings,
            usage=ModelUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=0,
                total_tokens=total_tokens,
                latency_seconds=monotonic() - started,
            ),
            model=str(body.get("model") or profile.model),
        )

    async def stream_text(
        self,
        *,
        profile: ModelProfile,
        messages: list[dict[str, str]],
    ) -> AsyncIterator[str]:
        """Yield provider text deltas without manufacturing a token stream locally."""

        api_key = await self.secret_resolver.resolve(profile.api_key_secret_ref)
        endpoint, payload = _text_stream_request(profile, messages)
        try:
            async with self._request_client(profile) as client:
                async with client.stream(
                    "POST",
                    endpoint,
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                    timeout=profile.timeout_seconds,
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        delta = _stream_delta(line, profile.api_style)
                        if delta:
                            yield delta
        except (httpx.HTTPError, ValueError) as exc:
            raise ModelGatewayError("model text stream failed") from exc


def _structured_request(
    profile: ModelProfile,
    messages: list[dict[str, str]],
    output_schema: JsonObject,
) -> tuple[str, JsonObject]:
    schema = (
        _responses_json_schema(output_schema)
        if profile.api_style == "responses"
        else output_schema
    )
    format_spec: JsonObject = {
        "type": "json_schema",
        "name": "structured_output",
        "strict": True,
        "schema": schema,
    }
    if profile.api_style == "responses":
        return (
            "/responses",
            {
                "model": profile.model,
                "input": [
                    {
                        "role": message["role"],
                        "content": [
                            {"type": "input_text", "text": message["content"]}
                        ],
                    }
                    for message in messages
                ],
                "text": {"format": format_spec},
            },
        )
    return (
        "/chat/completions",
        {
            "model": profile.model,
            "messages": messages,
            "response_format": {"type": "json_schema", "json_schema": format_spec},
        },
    )


def _text_stream_request(
    profile: ModelProfile,
    messages: list[dict[str, str]],
) -> tuple[str, JsonObject]:
    if profile.api_style == "responses":
        return (
            "/responses",
            {
                "model": profile.model,
                "stream": True,
                "input": [
                    {
                        "role": message["role"],
                        "content": [{"type": "input_text", "text": message["content"]}],
                    }
                    for message in messages
                ],
            },
        )
    return (
        "/chat/completions",
        {"model": profile.model, "messages": messages, "stream": True},
    )


def _stream_delta(line: str, api_style: str) -> str | None:
    if not line.startswith("data:"):
        return None
    data = line.removeprefix("data:").strip()
    if not data or data == "[DONE]":
        return None
    try:
        payload = json.loads(data)
    except json.JSONDecodeError as exc:
        raise ModelGatewayError("model returned an invalid stream event") from exc
    if not isinstance(payload, dict):
        return None
    if api_style == "responses":
        if payload.get("type") != "response.output_text.delta":
            return None
        delta = payload.get("delta")
        return delta if isinstance(delta, str) else None
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return None
    delta = choices[0].get("delta")
    if not isinstance(delta, dict):
        return None
    content = delta.get("content")
    return content if isinstance(content, str) else None


def _responses_json_schema(schema: JsonObject) -> JsonObject:
    """Normalize JSON Schema to the strict subset expected by Responses."""

    def normalize(value: object) -> object:
        if isinstance(value, list):
            return [normalize(item) for item in value]
        if not isinstance(value, dict):
            return value
        normalized = {
            str(key): normalize(item)
            for key, item in value.items()
            if key != "default"
        }
        properties = normalized.get("properties")
        if normalized.get("type") == "object" and isinstance(properties, dict):
            normalized["additionalProperties"] = False
            normalized["required"] = list(properties)
        return normalized

    result = normalize(schema)
    if not isinstance(result, dict):
        raise TypeError("structured output schema must be an object")
    return result


def _structured_content(body: dict[object, object], api_style: str) -> object:
    if api_style != "responses":
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise KeyError("Chat Completions output contains no choice")
        message = choices[0].get("message")
        if not isinstance(message, dict):
            raise KeyError("Chat Completions choice contains no message")
        return message["content"]
    output = body.get("output")
    if not isinstance(output, list):
        raise KeyError("Responses output contains no messages")
    for item in output:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if isinstance(content, dict) and content.get("type") == "output_text":
                return content.get("text")
    raise KeyError("Responses output contains no output_text item")
