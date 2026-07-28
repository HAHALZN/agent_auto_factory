from __future__ import annotations

import asyncio

import pytest
from agent_contracts import SolutionManifest
from agent_contracts.solutions import (
    ConditionExpression,
    ConditionOperator,
    ManifestEdge,
    ManifestEntrypoint,
    ManifestNode,
)
from builtin_capabilities.catalog import builtin_manifests
from builtin_capabilities.executors import create_executor_registry
from runtime_api.graph import RuntimeGraphCompiler, evaluate_condition
from tests.generic_manifest import build_generic_manifest, generic_input


def local_invoker():
    executors = create_executor_registry()

    async def invoke(node, state):
        executor_ref = next(
            capability.executor_ref
            for capability in builtin_manifests()
            if capability.id == node.capability.id and capability.version == node.capability.version
        )
        return await executors.require(executor_ref)(state)

    return invoke


@pytest.mark.asyncio
async def test_generic_entrypoint_compiles_and_runs() -> None:
    graph = RuntimeGraphCompiler().compile(
        manifest=build_generic_manifest(),
        entrypoint="generate",
        invoker=local_invoker(),
    )
    result = await graph.ainvoke(generic_input())
    assert result["structured_output"] == {"answer": "ok"}


@pytest.mark.asyncio
async def test_parallel_branches_merge_before_join() -> None:
    capability = build_generic_manifest().nodes[0].capability
    manifest = SolutionManifest(
        id="parallel-test",
        version="1.0.0",
        name="Parallel test",
        entrypoints=[
            ManifestEntrypoint(
                name="main",
                input_schema_ref="inline://parallel/input",
                output_schema_ref="inline://parallel/output",
                start_nodes=["start"],
            )
        ],
        nodes=[
            ManifestNode(id=node_id, capability=capability, allowed_capabilities=[])
            for node_id in ("start", "left", "right", "join")
        ],
        edges=[
            ManifestEdge(source="start", target="left"),
            ManifestEdge(source="start", target="right"),
            ManifestEdge(source="left", target="join"),
            ManifestEdge(source="right", target="join"),
        ],
    )
    active = 0
    max_active = 0

    async def invoke(node, state):
        nonlocal active, max_active
        if node.id in {"left", "right"}:
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0)
            active -= 1
            return {**state, node.id: True, "warnings": [node.id]}
        if node.id == "join":
            assert state["left"] is True and state["right"] is True
            return {**state, "joined": True}
        return {**state, "started": True}

    result = await RuntimeGraphCompiler().compile(
        manifest=manifest,
        entrypoint="main",
        invoker=invoke,
    ).ainvoke({})

    assert result["joined"] is True
    assert set(result["warnings"]) == {"left", "right"}
    assert max_active == 2


@pytest.mark.asyncio
async def test_conditional_edges_read_unwrapped_business_state() -> None:
    capability = build_generic_manifest().nodes[0].capability
    manifest = SolutionManifest(
        id="conditional-test",
        version="1.0.0",
        name="Conditional test",
        entrypoints=[
            ManifestEntrypoint(
                name="main",
                input_schema_ref="inline://conditional/input",
                output_schema_ref="inline://conditional/output",
                start_nodes=["start"],
            )
        ],
        nodes=[
            ManifestNode(id=node_id, capability=capability, allowed_capabilities=[])
            for node_id in ("start", "selected", "fallback")
        ],
        edges=[
            ManifestEdge(
                source="start",
                target="selected",
                condition=ConditionExpression(
                    operator=ConditionOperator.EQ,
                    path="route",
                    value="selected",
                ),
            ),
            ManifestEdge(
                source="start",
                target="fallback",
                condition=ConditionExpression(operator=ConditionOperator.ALWAYS),
            ),
        ],
    )

    async def invoke(node, state):
        return {**state, "visited": node.id}

    result = await RuntimeGraphCompiler().compile(
        manifest=manifest,
        entrypoint="main",
        invoker=invoke,
    ).ainvoke({"route": "selected"})

    assert result["visited"] == "selected"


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
    manifest = build_generic_manifest()
    compiler = RuntimeGraphCompiler()
    compiled = compiler.compile(
        manifest=manifest,
        entrypoint="generate",
        invoker=local_invoker(),
    )
    projection = compiler.review_dag(
        manifest=manifest,
        entrypoint="generate",
    )
    langgraph_nodes = {
        node.id for node in compiled.get_graph().nodes.values() if not node.id.startswith("__")
    }

    assert projection["nodes"] == [node.model_dump(mode="json") for node in manifest.nodes]
    assert projection["edges"] == [edge.model_dump(mode="json") for edge in manifest.edges]
    assert langgraph_nodes == {node.id for node in manifest.nodes}
