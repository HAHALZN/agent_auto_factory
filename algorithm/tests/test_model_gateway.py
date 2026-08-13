from __future__ import annotations

import json

import httpx
import pytest
from agent_contracts import AUTHORING_INTENT_JSON_SCHEMA
from model_gateway import ModelGateway, ModelGatewayError, ModelProfile


class StaticSecretResolver:
    async def resolve(self, reference: str) -> str:
        assert reference == "secret://llm/default"
        return "test-key"


def profile() -> ModelProfile:
    return ModelProfile(
        id="default",
        version="1.0.0",
        base_url="https://model.test/v1",
        model="structured-model",
        api_key_secret_ref="secret://llm/default",  # noqa: S106 - reference, not a secret
    )


@pytest.mark.asyncio
async def test_structured_model_response_records_usage() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["response_format"]["type"] == "json_schema"
        return httpx.Response(
            200,
            json={
                "model": "structured-model-2026",
                "choices": [{"message": {"content": '{"answer":"ok"}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            },
        )

    gateway = ModelGateway(StaticSecretResolver(), transport=httpx.MockTransport(handler))
    response = await gateway.structured_generate(
        profile=profile(),
        messages=[{"role": "user", "content": "return json"}],
        output_schema={"type": "object", "properties": {"answer": {"type": "string"}}},
    )
    assert response.output == {"answer": "ok"}
    assert response.usage.total_tokens == 12


@pytest.mark.asyncio
async def test_structured_model_can_reuse_an_injected_http_client() -> None:
    calls = 0

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"answer":"ok"}'}}]},
        )

    async with httpx.AsyncClient(
        base_url="https://model.test/v1",
        transport=httpx.MockTransport(handler),
    ) as client:
        gateway = ModelGateway(StaticSecretResolver(), client=client)
        for _ in range(2):
            response = await gateway.structured_generate(
                profile=profile(),
                messages=[{"role": "user", "content": "return json"}],
                output_schema={"type": "object", "properties": {"answer": {"type": "string"}}},
            )
            assert response.output == {"answer": "ok"}

    assert calls == 2


@pytest.mark.asyncio
async def test_embedding_response_preserves_input_order() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/embeddings"
        body = json.loads(request.content)
        assert body == {"model": "structured-model", "input": ["first", "second"]}
        return httpx.Response(
            200,
            json={
                "model": "embedding-model-2026",
                "data": [
                    {"index": 1, "embedding": [0, 1]},
                    {"index": 0, "embedding": [1, 0]},
                ],
                "usage": {"prompt_tokens": 3, "total_tokens": 3},
            },
        )

    gateway = ModelGateway(StaticSecretResolver(), transport=httpx.MockTransport(handler))
    response = await gateway.embed(profile=profile(), texts=["first", "second"])

    assert response.embeddings == [[1.0, 0.0], [0.0, 1.0]]
    assert response.usage.total_tokens == 3


@pytest.mark.asyncio
async def test_invalid_model_json_is_structured_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "not-json"}}]})

    gateway = ModelGateway(StaticSecretResolver(), transport=httpx.MockTransport(handler))
    with pytest.raises(ModelGatewayError, match="invalid structured output"):
        await gateway.structured_generate(
            profile=profile(),
            messages=[{"role": "user", "content": "return json"}],
            output_schema={"type": "object"},
        )


@pytest.mark.asyncio
async def test_responses_api_uses_text_format_and_output_items() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/responses"
        body = json.loads(request.content)
        assert body["text"]["format"]["type"] == "json_schema"
        schema = body["text"]["format"]["schema"]
        assert schema["required"] == ["answer", "metadata"]
        assert schema["additionalProperties"] is False
        assert schema["properties"]["metadata"]["required"] == ["source"]
        assert schema["properties"]["metadata"]["additionalProperties"] is False
        assert "default" not in schema["properties"]["metadata"]["properties"]["source"]
        assert body["input"][0]["content"][0]["type"] == "input_text"
        return httpx.Response(
            200,
            json={
                "model": "structured-model-2026",
                "output": [
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": '{"answer":"ok"}'}],
                    }
                ],
                "usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
            },
        )

    gateway = ModelGateway(StaticSecretResolver(), transport=httpx.MockTransport(handler))
    response = await gateway.structured_generate(
        profile=profile().model_copy(update={"api_style": "responses"}),
        messages=[{"role": "user", "content": "return json"}],
        output_schema={
            "type": "object",
            "properties": {
                "answer": {"type": "string"},
                "metadata": {
                    "type": "object",
                    "properties": {"source": {"type": "string", "default": "model"}},
                },
            },
        },
    )
    assert response.output == {"answer": "ok"}
    assert response.usage.total_tokens == 12


@pytest.mark.asyncio
async def test_structured_generate_validates_authoring_intent_schema() -> None:
    intent = {
        "workflow_name": "literature_review",
        "goal": {"outcome": "review", "success_measures": ["ok"], "constraints": []},
        "steps": [
            {
                "key": "acquire_sources",
                "name": "Acquire",
                "objective": "Fetch sources",
                "depends_on": [],
                "input_fields": [
                    {"name": "q", "type": "string", "required": True, "description": None}
                ],
                "output_fields": [
                    {"name": "s", "type": "array", "required": True, "description": None}
                ],
                "acceptance": ["sources fetched"],
            }
        ],
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/responses"
        body = json.loads(request.content)
        schema = body["text"]["format"]["schema"]
        assert schema["additionalProperties"] is False
        assert "workflow_name" in schema["properties"]
        return httpx.Response(
            200,
            json={
                "model": "deepseek-v4-pro",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": json.dumps(intent)}
                        ],
                    }
                ],
                "usage": {"input_tokens": 5, "output_tokens": 3, "total_tokens": 8},
            },
        )

    gateway = ModelGateway(StaticSecretResolver(), transport=httpx.MockTransport(handler))
    response = await gateway.structured_generate(
        profile=profile().model_copy(update={"api_style": "responses"}),
        messages=[{"role": "user", "content": "build a review workflow"}],
        output_schema=AUTHORING_INTENT_JSON_SCHEMA,
    )
    assert response.output["steps"][0]["key"] == "acquire_sources"
    assert response.usage.total_tokens == 8


@pytest.mark.asyncio
async def test_structured_generate_rejects_authoring_intent_violating_schema() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "deepseek-v4-pro",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": json.dumps({"workflow_name": "missing everything else"}),
                            }
                        ],
                    }
                ],
                "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
            },
        )

    gateway = ModelGateway(StaticSecretResolver(), transport=httpx.MockTransport(handler))
    with pytest.raises(ModelGatewayError, match="invalid structured output"):
        await gateway.structured_generate(
            profile=profile().model_copy(update={"api_style": "responses"}),
            messages=[{"role": "user", "content": "build a review workflow"}],
            output_schema=AUTHORING_INTENT_JSON_SCHEMA,
        )


@pytest.mark.asyncio
async def test_text_stream_yields_provider_deltas_without_local_chunking() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        body = json.loads(request.content)
        assert body["stream"] is True
        return httpx.Response(
            200,
            content=(
                'data: {"choices":[{"delta":{"content":"你好"}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"世界"}}]}\n\n'
                "data: [DONE]\n\n"
            ).encode(),
            headers={"content-type": "text/event-stream"},
        )

    gateway = ModelGateway(StaticSecretResolver(), transport=httpx.MockTransport(handler))
    chunks = [
        chunk
        async for chunk in gateway.stream_text(
            profile=profile(),
            messages=[{"role": "user", "content": "say hello"}],
        )
    ]

    assert chunks == ["你好", "世界"]


@pytest.mark.asyncio
async def test_text_stream_reads_responses_api_deltas() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/responses"
        body = json.loads(request.content)
        assert body["stream"] is True
        return httpx.Response(
            200,
            content=(
                'data: {"type":"response.output_text.delta","delta":"流"}\n\n'
                'data: {"type":"response.output_text.delta","delta":"式"}\n\n'
            ).encode(),
            headers={"content-type": "text/event-stream"},
        )

    gateway = ModelGateway(StaticSecretResolver(), transport=httpx.MockTransport(handler))
    chunks = [
        chunk
        async for chunk in gateway.stream_text(
            profile=profile().model_copy(update={"api_style": "responses"}),
            messages=[{"role": "user", "content": "say stream"}],
        )
    ]

    assert chunks == ["流", "式"]
