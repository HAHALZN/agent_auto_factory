from __future__ import annotations

import asyncio
import json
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


class ModelGateway:
    def __init__(
        self,
        secret_resolver: SecretResolver,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.secret_resolver = secret_resolver
        self.transport = transport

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
                async with httpx.AsyncClient(
                    base_url=profile.base_url.rstrip("/"),
                    timeout=profile.timeout_seconds,
                    transport=self.transport,
                ) as client:
                    response = await client.post(
                        endpoint,
                        headers={"Authorization": f"Bearer {api_key}"},
                        json=payload,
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
        return body["choices"][0]["message"]["content"]  # type: ignore[index]
    for item in body["output"]:  # type: ignore[index]
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if isinstance(content, dict) and content.get("type") == "output_text":
                return content.get("text")
    raise KeyError("Responses output contains no output_text item")
