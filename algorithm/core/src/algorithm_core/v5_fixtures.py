"""Deterministic P2 Workflow fixtures shared with V5 compiler/runtime plans."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from agent_contracts import (
    AcceptanceCriterion,
    ActionContract,
    ActionDefinition,
    EndNodeV5,
    GoalDefinition,
    HumanGateNodeV5,
    ResourceRefV5,
    StageDefinition,
    StageFlowEdge,
    StageFlowSpec,
    StageNodeV5,
    StartNodeV5,
    WorkflowControlV5,
    WorkflowEdgeV5,
    WorkflowEntrypointV5,
    WorkflowGraphV5,
)
from agent_contracts.base import JsonObject, canonical_json, content_sha256

PROJECT_ROOT = Path(__file__).resolve().parents[4]
P2_ROOT = PROJECT_ROOT / "tests/fixtures/top_down_v5/p2"
VALIDATOR = ResourceRefV5(
    id="validator.json-schema", version=1, content_sha256="a" * 64
)
ACCEPTANCE = AcceptanceCriterion(
    id="schema_valid",
    description="Output matches the declared JSON Schema",
    validator_ref=VALIDATOR,
)


def object_schema(*required: str) -> JsonObject:
    return {
        "type": "object",
        "properties": {name: {"type": "string"} for name in required},
        "required": list(required),
        "additionalProperties": False,
    }


def action(action_id: str, input_name: str, output_name: str) -> ActionDefinition:
    return ActionDefinition(
        id=action_id,
        contract=ActionContract(
            id=action_id,
            version=1,
            name=action_id.replace("_", " ").title(),
            objective=f"Produce an accepted {output_name.replace('_', ' ')}",
            input_schema=object_schema(input_name),
            standard_output_schema=object_schema(output_name),
            acceptance=[ACCEPTANCE],
            failure_semantics=["Return the work to the responsible Human for revision"],
            data_classification="INTERNAL",
        ),
        source_message_ids=["fixture-message"],
    )


def stage(
    stage_id: str,
    input_name: str,
    output_name: str,
    actions: list[ActionDefinition],
    edges: list[StageFlowEdge] | None = None,
) -> StageNodeV5:
    edges = edges or []
    incoming = {edge.target_action_id for edge in edges}
    outgoing = {edge.source_action_id for edge in edges}
    definition = StageDefinition(
        id=stage_id,
        name=stage_id.removeprefix("stage_").replace("_", " ").title(),
        objective=f"Complete {stage_id.removeprefix('stage_').replace('_', ' ')}",
        input_schema=object_schema(input_name),
        output_schema=object_schema(output_name),
        acceptance=[ACCEPTANCE],
        flow=StageFlowSpec(
            actions=actions,
            edges=edges,
            entry_action_ids=[item.id for item in actions if item.id not in incoming],
            completion_action_ids=[item.id for item in actions if item.id not in outgoing],
        ),
        handoff={"mode": "schema_bound"},
        failure_policy={"mode": "human_revision"},
        source_message_ids=["fixture-message"],
    )
    return StageNodeV5(id=stage_id, stage=definition)


def graph(
    workflow_id: str,
    input_name: str,
    output_name: str,
    nodes: list[StageNodeV5 | HumanGateNodeV5],
    edges: list[WorkflowEdgeV5],
) -> WorkflowGraphV5:
    return WorkflowGraphV5(
        id=workflow_id,
        revision=1,
        name=workflow_id.replace("_", " ").title(),
        goal=GoalDefinition(
            outcome=f"Complete {workflow_id.replace('_', ' ')}",
            success_measures=["Every Stage and Action output is accepted"],
        ),
        business_maturity="DEFINED",
        entrypoints=[
            WorkflowEntrypointV5(
                id="default",
                start_node="start",
                input_schema=object_schema(input_name),
                output_schema=object_schema(output_name),
            )
        ],
        nodes=[StartNodeV5(id="start"), *nodes, EndNodeV5(id="end")],
        edges=edges,
        metadata={"fixture_plan": "P2", "catalog_used_for_topology": False},
    )


def p2_graphs() -> dict[str, WorkflowGraphV5]:
    fulfill = stage(
        "stage_fulfill",
        "request",
        "completed_request",
        [action("default_action", "request", "completed_request")],
    )
    research = stage(
        "stage_research",
        "query",
        "draft",
        [
            action("collect_sources", "query", "sources"),
            action("synthesize_findings", "sources", "draft"),
        ],
        [
            StageFlowEdge(
                id="collect_synthesize",
                source_action_id="collect_sources",
                target_action_id="synthesize_findings",
            )
        ],
    )
    review = stage(
        "stage_review",
        "draft",
        "approved_report",
        [action("default_action", "draft", "approved_report")],
    )
    prepare = stage(
        "stage_prepare",
        "request",
        "release_candidate",
        [action("default_action", "request", "release_candidate")],
    )
    publish = stage(
        "stage_publish",
        "release_candidate",
        "publication_receipt",
        [action("default_action", "release_candidate", "publication_receipt")],
    )
    gate = HumanGateNodeV5(
        id="gate_approve_release",
        title="Approve release",
        instructions="Choose approve or reject after reviewing the release candidate",
        decision_schema={
            "type": "string",
            "enum": ["approve", "reject"],
        },
        routes=["approve", "reject"],
    )
    invalid = stage(
        "stage_publish",
        "request",
        "receipt",
        [action("default_action", "approved_report", "receipt")],
    )
    return {
        "single-action-human-workflow.v5.json": graph(
            "single_action_human",
            "request",
            "completed_request",
            [fulfill],
            [
                WorkflowEdgeV5(id="start_fulfill", source="start", target=fulfill.id),
                WorkflowEdgeV5(id="fulfill_end", source=fulfill.id, target="end"),
            ],
        ),
        "multi-action-human-workflow.v5.json": graph(
            "multi_action_human",
            "query",
            "approved_report",
            [research, review],
            [
                WorkflowEdgeV5(id="start_research", source="start", target=research.id),
                WorkflowEdgeV5(id="research_review", source=research.id, target=review.id),
                WorkflowEdgeV5(id="review_end", source=review.id, target="end"),
            ],
        ),
        "human-gate-workflow.v5.json": graph(
            "human_gate_workflow",
            "request",
            "publication_receipt",
            [prepare, gate, publish],
            [
                WorkflowEdgeV5(id="start_prepare", source="start", target=prepare.id),
                WorkflowEdgeV5(id="prepare_gate", source=prepare.id, target=gate.id),
                WorkflowEdgeV5(
                    id="gate_publish",
                    source=gate.id,
                    target=publish.id,
                    control=WorkflowControlV5(type="HUMAN_DECISION", route="approve"),
                ),
                WorkflowEdgeV5(
                    id="gate_reject",
                    source=gate.id,
                    target="end",
                    control=WorkflowControlV5(type="HUMAN_DECISION", route="reject"),
                ),
                WorkflowEdgeV5(id="publish_end", source=publish.id, target="end"),
            ],
        ),
        "invalid-dataflow-workflow.v5.json": graph(
            "invalid_dataflow",
            "request",
            "receipt",
            [invalid],
            [
                WorkflowEdgeV5(id="start_publish", source="start", target=invalid.id),
                WorkflowEdgeV5(id="publish_end", source=invalid.id, target="end"),
            ],
        ),
    }


def write_p2_fixtures(*, foundation_commit: str | None = None) -> None:
    P2_ROOT.mkdir(parents=True, exist_ok=True)
    graphs = p2_graphs()
    entries: list[dict[str, str]] = []
    for filename, workflow in sorted(graphs.items()):
        payload = workflow.model_dump(mode="json")
        (P2_ROOT / filename).write_text(canonical_json(payload) + "\n", encoding="utf-8")
        entries.append(
            {
                "path": filename,
                "schema_id": workflow.schema_version,
                "content_sha256": content_sha256(payload),
            }
        )
    git = shutil.which("git")
    if foundation_commit is None and git is None:
        raise RuntimeError("git is required to derive the Foundation commit")
    commit = foundation_commit or subprocess.run(  # noqa: S603
        [git or "", "rev-parse", "HEAD"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    manifest = {
        "schema_version": "p2.fixture-manifest.v5",
        "foundation_commit": commit,
        "generated_by_plan": "P2",
        "files": entries,
    }
    (P2_ROOT / "manifest.json").write_text(
        json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
