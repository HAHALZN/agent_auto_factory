from __future__ import annotations

import json

import httpx
import pytest
from builtin_capabilities.executors import create_executor_registry
from builtin_capabilities.mronj.pipeline import run_text_consultation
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


def consultation_payload() -> dict[str, object]:
    return {
        "summary": "模型生成的会诊摘要",
        "risk_interpretation": "确定性评分保持不变。",
        "oral_management": ["完善影像检查。"],
        "oncology_questions": ["确认当前抗肿瘤用药。"],
        "referral_recommendation": "建议多学科会诊。",
        "patient_education": ["出现骨暴露应尽快复诊。"],
        "confidence_notes": "基于已提供信息。",
    }


def consultation_state() -> dict[str, object]:
    baseline = run_text_consultation(message="患者使用地舒单抗，拔牙后创口不愈。")
    return {
        "risk_assessment": baseline.risk_assessment.model_dump(mode="json"),
        "provenance": baseline.provenance.model_dump(mode="json"),
    }


@pytest.mark.asyncio
async def test_mronj_executor_uses_versioned_model_profile_when_available() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "structured-model-2026",
                "choices": [
                    {"message": {"content": json.dumps(consultation_payload(), ensure_ascii=False)}}
                ],
                "usage": {"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50},
            },
        )

    gateway = ModelGateway(StaticSecretResolver(), transport=httpx.MockTransport(handler))
    executor = create_executor_registry(
        model_gateway=gateway,
        model_profile=profile(),
    ).require("mronj.consultation-generate")
    output = await executor(consultation_state())

    assert output["degraded"] is False
    assert output["generation_mode"] == "model"
    assert output["provenance"]["model_profile"] == "default@1.0.0"
    assert output["provenance"]["metadata"]["model_usage"]["total_tokens"] == 50


@pytest.mark.asyncio
async def test_mronj_executor_degrades_when_model_times_out() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("model timed out", request=request)

    timeout_profile = profile().model_copy(update={"max_retries": 0, "timeout_seconds": 0.01})
    gateway = ModelGateway(StaticSecretResolver(), transport=httpx.MockTransport(handler))
    executor = create_executor_registry(
        model_gateway=gateway,
        model_profile=timeout_profile,
    ).require("mronj.consultation-generate")
    output = await executor(consultation_state())

    assert output["degraded"] is True
    assert output["generation_mode"] == "rules_fallback"
    assert output["model_fallback_reason"] == "model_request_failed"
