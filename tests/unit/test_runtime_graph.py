from __future__ import annotations

import base64

import pytest
from agent_contracts.solutions import ConditionExpression, ConditionOperator
from builder_api.manifest_factory import build_mronj_manifest
from runtime_api.graph import RuntimeGraphCompiler, evaluate_condition

from builtin_capabilities.catalog import builtin_manifests
from builtin_capabilities.executors import create_executor_registry


def local_invoker():
    executors = create_executor_registry()

    async def invoke(node, state):
        executor_ref = next(
            capability.executor_ref
            for capability in builtin_manifests()
            if capability.id == node.capability.id
            and capability.version == node.capability.version
        )
        return await executors.require(executor_ref)(state)

    return invoke


def initial_state(message: str) -> dict:
    return {
        "message": message,
        "provenance": {
            "manifest_sha256": "0" * 64,
            "solution_version": "1.0.0",
            "ruleset_version": "1.0.0",
        },
    }


@pytest.mark.asyncio
async def test_text_entrypoint_compiles_and_runs() -> None:
    graph = RuntimeGraphCompiler().compile(
        manifest=build_mronj_manifest(),
        entrypoint="consult_text",
        invoker=local_invoker(),
    )
    result = await graph.ainvoke(initial_state("患者肺癌，使用贝伐珠单抗，近期拔牙后创口不愈。"))
    assert result["result"]["schema_version"] == "mronj.result.v1"
    assert result["result"]["degraded"] is True


@pytest.mark.asyncio
async def test_record_entrypoint_uses_same_manifest() -> None:
    graph = RuntimeGraphCompiler().compile(
        manifest=build_mronj_manifest(),
        entrypoint="consult_record",
        invoker=local_invoker(),
    )
    state = initial_state("请评估这份病历。")
    state["artifact_payload"] = {
        "filename": "record.txt",
        "content_type": "text/plain",
        "content_base64": base64.b64encode(
            "乳腺癌患者使用地舒单抗12个月，拔牙后颌骨暴露。".encode()
        ).decode(),
    }
    state["artifact_ref"] = {
        "artifact_id": "artifact-1",
        "filename": "record.txt",
        "content_type": "text/plain",
        "sha256": "1" * 64,
        "size_bytes": 64,
        "sensitivity": "restricted",
    }
    result = await graph.ainvoke(state)
    assert result["file_profile"]["supported"] is True
    assert result["result"]["risk_assessment"]["overall_risk_level"] == "very_high"
    assert result["result"]["patient_profile"]["source"] == "medical_record"
    assert result["result"]["record_source"]["artifact_id"] == "artifact-1"


def test_condition_ast_is_bounded_and_deterministic() -> None:
    condition = ConditionExpression(
        operator=ConditionOperator.AND,
        operands=[
            ConditionExpression(operator=ConditionOperator.EXISTS, path="risk.level"),
            ConditionExpression(operator=ConditionOperator.IN, path="risk.level", value=["high"]),
        ],
    )
    assert evaluate_condition(condition, {"risk": {"level": "high"}}) is True
    assert evaluate_condition(condition, {"risk": {"level": "low"}}) is False


def test_compiled_graph_review_projection_preserves_versions_edges_and_policies() -> None:
    manifest = build_mronj_manifest()
    compiler = RuntimeGraphCompiler()
    compiled = compiler.compile(
        manifest=manifest,
        entrypoint="consult_record",
        invoker=local_invoker(),
    )
    projection = compiler.review_dag(
        manifest=manifest,
        entrypoint="consult_record",
    )
    langgraph_nodes = {
        node.id for node in compiled.get_graph().nodes.values() if not node.id.startswith("__")
    }

    assert projection["nodes"] == [
        node.model_dump(mode="json") for node in manifest.nodes
    ]
    assert projection["edges"] == [
        edge.model_dump(mode="json") for edge in manifest.edges
    ]
    assert langgraph_nodes == {node.id for node in manifest.nodes}
