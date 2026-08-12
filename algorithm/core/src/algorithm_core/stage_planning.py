from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from agent_contracts import (
    BusinessStageNodeV4,
    BusinessStageSpec,
    EndNodeV4,
    HumanTaskTemplate,
    JoinNodeV4,
    RequirementContextRevision,
    RequirementFact,
    StageAcceptancePolicy,
    StageExecutionPolicy,
    StageProposal,
    StartNodeV4,
    WorkflowEdgeV4,
    WorkflowEntrypointV4,
    WorkflowGraphV4,
)
from agent_contracts.base import JsonObject


@dataclass(frozen=True)
class BusinessStep:
    business_key: str
    description: str
    depends_on: tuple[str, ...]
    required_outputs: frozenset[str]


class StageFirstPlanner:
    """Turn requirement business steps into proposals without consulting the Catalog."""

    def propose(self, context: RequirementContextRevision) -> list[StageProposal]:
        active = context.active_facts()
        goal_fact = active.get("goal.business_outcome")
        goal = str(goal_fact.value) if goal_fact is not None else ""
        raw_steps = active.get("goal.steps")
        steps = self._business_steps(raw_steps.value if raw_steps else None, goal, active)
        source_ids = sorted(
            {
                fact.source.message_id
                for fact in active.values()
                if fact.source.message_id is not None
            }
            | {
                evidence.source_id
                for evidence in context.evidence
                if evidence.source_type == "message"
            }
        ) or [f"requirement-revision-{context.revision}"]
        entry_fields = sorted(key.split(".", 1)[1] for key in active if key.startswith("input."))
        proposals: list[StageProposal] = []
        for index, step in enumerate(steps):
            outputs = sorted(step.required_outputs)
            if not outputs and index < len(steps) - 1:
                outputs = [f"{_slug(step.business_key)}_result"]
            proposals.append(
                StageProposal(
                    business_key=step.business_key,
                    name=step.description[:300],
                    objective=step.description,
                    depends_on=list(step.depends_on),
                    input_fields=entry_fields if not step.depends_on else [],
                    output_fields=outputs,
                    source_message_ids=source_ids,
                )
            )
        return proposals

    @staticmethod
    def _business_steps(
        value: object,
        goal: str,
        active: Mapping[str, RequirementFact],
    ) -> list[BusinessStep]:
        final_outputs = frozenset(
            str(item) for item in (getattr(active.get("output.fields"), "value", None) or [])
        )
        if not isinstance(value, list) or not value:
            if not goal:
                raise ValueError("goal.business_outcome is required before stage planning")
            return [BusinessStep("business-step-1", goal, (), final_outputs)]
        result: list[BusinessStep] = []
        previous_key: str | None = None
        for index, item in enumerate(value, start=1):
            if isinstance(item, dict):
                key = str(item.get("id") or f"business-step-{index}")
                description = str(item.get("description") or key).strip()
                raw_dependencies = item.get("depends_on") or []
                dependencies = tuple(str(dep) for dep in raw_dependencies)
                raw_outputs = item.get("required_outputs") or []
                outputs = frozenset(str(field) for field in raw_outputs)
            else:
                key = f"business-step-{index}"
                description = str(item).strip()
                dependencies = (previous_key,) if previous_key else ()
                outputs = frozenset()
            if not outputs and index == len(value):
                outputs = final_outputs
            result.append(BusinessStep(key, description, dependencies, outputs))
            previous_key = key
        return result


class StageGraphCompiler:
    """Assign stable technical IDs and compile Hybrid Stage proposals deterministically."""

    def compile(
        self,
        *,
        graph_id: str,
        name: str,
        requirement_revision: int,
        proposals: list[StageProposal],
    ) -> WorkflowGraphV4:
        if not proposals:
            raise ValueError("at least one StageProposal is required")
        node_id_by_key: dict[str, str] = {}
        used = {"start", "end"}
        for index, proposal in enumerate(proposals, start=1):
            base = f"stage_{index}_{_slug(proposal.business_key)}"
            node_id = base
            suffix = 2
            while node_id in used:
                node_id = f"{base}_{suffix}"
                suffix += 1
            used.add(node_id)
            node_id_by_key[proposal.business_key] = node_id

        all_entry_fields = {field for proposal in proposals for field in proposal.input_fields}
        entry_schema = _object_schema(all_entry_fields, all_entry_fields)
        nodes: list[Any] = [StartNodeV4(id="start", output_schema=entry_schema)]
        for proposal in proposals:
            node_id = node_id_by_key[proposal.business_key]
            output_schema = _object_schema(set(proposal.output_fields), set(proposal.output_fields))
            stage = BusinessStageSpec(
                id=node_id,
                name=proposal.name,
                objective=proposal.objective,
                input_schema=_object_schema(set(proposal.input_fields), set(proposal.input_fields)),
                output_schema=output_schema,
                acceptance_policy=StageAcceptancePolicy(),
                execution_policy=StageExecutionPolicy(),
                human_task_template=HumanTaskTemplate(
                    title=proposal.name,
                    instructions=proposal.objective,
                ),
                source_message_ids=proposal.source_message_ids,
                requirement_revision=requirement_revision,
            )
            nodes.append(
                BusinessStageNodeV4(
                    id=node_id,
                    stage=stage,
                    metadata={
                        "business_key": proposal.business_key,
                        "provider_resolution": "direct_then_constrained_agent_then_human",
                    },
                )
            )

        edges: list[WorkflowEdgeV4] = []

        def connect(source: str, target: str) -> None:
            edges.append(WorkflowEdgeV4(id=f"edge_{len(edges) + 1}", source=source, target=target))

        consumed: set[str] = set()
        for index, proposal in enumerate(proposals, start=1):
            target = node_id_by_key[proposal.business_key]
            dependencies = list(proposal.depends_on)
            unknown = sorted(set(dependencies) - node_id_by_key.keys())
            if unknown:
                raise ValueError(
                    f"StageProposal {proposal.business_key} has unknown dependencies: "
                    f"{', '.join(unknown)}"
                )
            if not dependencies:
                connect("start", target)
            elif len(dependencies) == 1:
                source = node_id_by_key[dependencies[0]]
                consumed.add(source)
                connect(source, target)
            else:
                join_id = f"join_{index}"
                nodes.append(JoinNodeV4(id=join_id))
                for dependency in dependencies:
                    source = node_id_by_key[dependency]
                    consumed.add(source)
                    connect(source, join_id)
                connect(join_id, target)

        nodes.append(EndNodeV4(id="end"))
        for stage_id in sorted(set(node_id_by_key.values()) - consumed):
            connect(stage_id, "end")
        final_outputs = {field for proposal in proposals for field in proposal.output_fields}
        return WorkflowGraphV4(
            id=_slug(graph_id) or "agent-workflow",
            revision=1,
            name=name[:300],
            entrypoints=[
                WorkflowEntrypointV4(
                    id="default",
                    start_node="start",
                    input_schema=entry_schema,
                    output_schema=_object_schema(final_outputs, final_outputs),
                    input_ui_schema=_input_ui_schema(entry_schema),
                )
            ],
            nodes=nodes,
            edges=edges,
            metadata={
                "requirement_revision": requirement_revision,
                "planning_strategy": "stage_first",
                "provider_catalog_used_for_topology": False,
            },
        )


def _object_schema(properties: set[str], required: set[str]) -> JsonObject:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {field: {} for field in sorted(properties)},
        "required": sorted(required),
        "additionalProperties": True,
    }


def _input_ui_schema(schema: JsonObject) -> JsonObject:
    """Portable UI hints; clients still validate against input_schema."""
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return {"version": 1, "fields": []}
    fields: list[JsonObject] = []
    for name, definition in sorted(properties.items()):
        metadata = definition if isinstance(definition, dict) else {}
        fields.append(
            {
                "key": name,
                "control": "file_upload" if metadata.get("format") == "binary" else "free_text",
                "label": metadata.get("title") or name,
                "dynamic_options": metadata.get("x-dynamic-options"),
            }
        )
    return {"version": 1, "fields": fields}


def _slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9_-]+", "-", value.casefold()).strip("-_")
    if not normalized or not normalized[0].isalpha():
        normalized = f"stage-{normalized}".rstrip("-")
    return normalized[:120]
