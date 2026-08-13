"""Catalog-independent, Stage-first V5 workflow authoring."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from agent_contracts import (
    AcceptanceCriterion,
    ActionContract,
    ActionDefinition,
    EndNodeV5,
    GoalDefinition,
    JoinNodeV5,
    StageDefinition,
    StageFlowEdge,
    StageFlowSpec,
    StageNodeV5,
    StartNodeV5,
    WorkflowEdgeV5,
    WorkflowEntrypointV5,
    WorkflowGraphV5,
    WorkflowNodeV5,
)
from agent_contracts.base import JsonObject


@dataclass(frozen=True)
class BusinessStepIntent:
    key: str
    name: str
    objective: str
    depends_on: tuple[str, ...]
    input_schema: JsonObject
    output_schema: JsonObject
    acceptance: tuple[AcceptanceCriterion, ...]


class StageFirstAuthoringService:
    def propose(
        self,
        *,
        workflow_id: str,
        name: str,
        goal: GoalDefinition | str,
        steps: Sequence[BusinessStepIntent],
        source_message_ids: Sequence[str],
    ) -> WorkflowGraphV5:
        if not steps:
            raise ValueError("at least one business step is required")
        keys = [step.key for step in steps]
        duplicate = next((key for key in keys if keys.count(key) > 1), None)
        if duplicate is not None:
            raise ValueError(f"duplicate business step key: {duplicate}")
        known = set(keys)
        for step in steps:
            for dependency in step.depends_on:
                if dependency not in known:
                    raise ValueError(f"unknown dependency {dependency} for stage {step.key}")
                if dependency == step.key:
                    raise ValueError(f"stage {step.key} cannot depend on itself")
        messages = sorted(set(source_message_ids))
        if not messages:
            raise ValueError("source_message_ids must not be empty")
        stage_ids = {
            step.key: f"stage_{index}_{_slug(step.key)}"
            for index, step in enumerate(steps, start=1)
        }
        stages = [
            _stage(step, stage_id=stage_ids[step.key], source_message_ids=messages)
            for step in steps
        ]
        nodes: list[WorkflowNodeV5] = [StartNodeV5(id="start")]
        for step, stage in zip(steps, stages, strict=True):
            if len(step.depends_on) > 1:
                nodes.append(JoinNodeV5(id=f"join_{_slug(step.key)}"))
            nodes.append(StageNodeV5(id=stage.id, stage=stage))
        nodes.append(EndNodeV5(id="end"))
        edges = _workflow_edges(steps, stage_ids)
        normalized_goal = (
            goal
            if isinstance(goal, GoalDefinition)
            else GoalDefinition(outcome=goal, success_measures=["Workflow output is accepted"])
        )
        root_steps = [step for step in steps if not step.depends_on]
        dependency_keys = {dependency for step in steps for dependency in step.depends_on}
        terminal_steps = [step for step in steps if step.key not in dependency_keys]
        return WorkflowGraphV5(
            id=_slug(workflow_id),
            revision=1,
            name=name,
            goal=normalized_goal,
            business_maturity="DEFINED",
            entrypoints=[
                WorkflowEntrypointV5(
                    id="default",
                    start_node="start",
                    input_schema=_merge_object_schemas(
                        [step.input_schema for step in root_steps]
                    ),
                    output_schema=_merge_object_schemas(
                        [step.output_schema for step in terminal_steps]
                    ),
                )
            ],
            nodes=nodes,
            edges=edges,
            metadata={
                "planning_strategy": "stage_first",
                "catalog_used_for_topology": False,
            },
        )


def refine_action_contract(
    stage: StageDefinition,
    *,
    actions: Sequence[ActionDefinition],
    edges: Sequence[StageFlowEdge],
    entry_action_ids: Sequence[str] | None = None,
    completion_action_ids: Sequence[str] | None = None,
) -> StageDefinition:
    if not actions:
        raise ValueError("a StageFlow requires at least one Action")
    incoming = {edge.target_action_id for edge in edges}
    outgoing = {edge.source_action_id for edge in edges}
    entries = list(
        entry_action_ids or [action.id for action in actions if action.id not in incoming]
    )
    completions = list(
        completion_action_ids or [action.id for action in actions if action.id not in outgoing]
    )
    flow = StageFlowSpec(
        actions=list(actions),
        edges=list(edges),
        entry_action_ids=entries,
        completion_action_ids=completions,
    )
    return stage.model_copy(update={"flow": flow})


def _stage(
    step: BusinessStepIntent, *, stage_id: str, source_message_ids: list[str]
) -> StageDefinition:
    action = ActionDefinition(
        id="default_action",
        contract=ActionContract(
            id="default_action",
            version=1,
            name=step.name,
            objective=step.objective,
            input_schema=step.input_schema,
            standard_output_schema=step.output_schema,
            acceptance=list(step.acceptance),
            failure_semantics=["Return to the assigned operator for revision"],
            data_classification="INTERNAL",
        ),
        source_message_ids=source_message_ids,
    )
    return StageDefinition(
        id=stage_id,
        name=step.name,
        objective=step.objective,
        input_schema=step.input_schema,
        output_schema=step.output_schema,
        acceptance=list(step.acceptance),
        flow=StageFlowSpec(
            actions=[action],
            entry_action_ids=[action.id],
            completion_action_ids=[action.id],
        ),
        source_message_ids=source_message_ids,
    )


def _workflow_edges(
    steps: Sequence[BusinessStepIntent], stage_ids: dict[str, str]
) -> list[WorkflowEdgeV5]:
    dependents = {dependency for step in steps for dependency in step.depends_on}
    edges: list[WorkflowEdgeV5] = []
    for step in steps:
        target = stage_ids[step.key]
        if not step.depends_on:
            edges.append(WorkflowEdgeV5(id=f"start_{target}", source="start", target=target))
        elif len(step.depends_on) == 1:
            source = stage_ids[step.depends_on[0]]
            edges.append(WorkflowEdgeV5(id=f"{source}_{target}", source=source, target=target))
        else:
            join = f"join_{_slug(step.key)}"
            for dependency in sorted(step.depends_on):
                source = stage_ids[dependency]
                edges.append(WorkflowEdgeV5(id=f"{source}_{join}", source=source, target=join))
            edges.append(WorkflowEdgeV5(id=f"{join}_{target}", source=join, target=target))
    for step in steps:
        if step.key not in dependents:
            source = stage_ids[step.key]
            edges.append(WorkflowEdgeV5(id=f"{source}_end", source=source, target="end"))
    return sorted(edges, key=lambda edge: edge.id)


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9_]+", "_", value.casefold()).strip("_")
    if not slug:
        raise ValueError("identifier must contain at least one lowercase letter or digit")
    if slug[0].isdigit():
        slug = f"workflow_{slug}"
    return slug


def _merge_object_schemas(schemas: Sequence[JsonObject]) -> JsonObject:
    properties: dict[str, object] = {}
    required: set[str] = set()
    for schema in schemas:
        raw_properties = schema.get("properties", {})
        if isinstance(raw_properties, dict):
            for key, value in raw_properties.items():
                if key in properties and properties[key] != value:
                    raise ValueError(f"incompatible schema property: {key}")
                properties[str(key)] = value
        raw_required = schema.get("required", [])
        if isinstance(raw_required, list):
            required.update(str(item) for item in raw_required)
    return {
        "type": "object",
        "properties": dict(sorted(properties.items())),
        "required": sorted(required),
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["build-fixture-manifest"])
    parser.add_argument("--foundation-commit")
    args = parser.parse_args()
    if args.command == "build-fixture-manifest":
        from algorithm_core.v5_fixtures import write_p2_fixtures

        write_p2_fixtures(foundation_commit=args.foundation_commit)
