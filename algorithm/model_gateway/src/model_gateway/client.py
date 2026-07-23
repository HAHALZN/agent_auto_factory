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
        payload = {
            "model": profile.model,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "structured_output",
                    "strict": True,
                    "schema": output_schema,
                },
            },
        }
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
                        "/chat/completions",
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
            content = body["choices"][0]["message"]["content"]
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
                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=int(usage.get("completion_tokens") or 0),
                total_tokens=int(usage.get("total_tokens") or 0),
                latency_seconds=monotonic() - started,
            ),
            model=str(body.get("model") or profile.model),
        )
