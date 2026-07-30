from __future__ import annotations

import re
from typing import Any

from agent_contracts import (
    AgentDefinition,
    AgentDesignProposal,
    AgentEntrypoint,
    BusinessCapabilityNode,
    BusinessCapabilityTree,
    PendingDecision,
    RequirementContextRevision,
    RequirementFact,
    RequirementFactSource,
    RequirementFactStatus,
    ScenarioDesign,
    WorkflowDraft,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
)

from algorithm_core.v2_planning import GraphPlanner


class AgentDesignOrchestrator:
    """Build an Agent proposal by planning each confirmed business scenario separately."""

    def __init__(self, workflow_planner: GraphPlanner) -> None:
        self.workflow_planner = workflow_planner

    async def generate(
        self,
        *,
        proposal_id: str,
        workspace_id: str,
        context: RequirementContextRevision,
        permissions: frozenset[str],
    ) -> AgentDesignProposal:
        active = context.active_facts()
        objective = _text_fact(active, "agent.objective") or _text_fact(
            active, "goal.business_outcome"
        )
        name = _text_fact(active, "agent.name") or objective or "New Agent"
        agent = AgentDefinition(
            id=_slug(name) or f"agent-{context.session_id}",
            name=name,
            objective=objective or "Clarify the Agent objective",
            target_users=_string_list_fact(active, "agent.target_users"),
        )
        raw_scenarios = getattr(active.get("agent.scenarios"), "value", None)
        if not isinstance(raw_scenarios, list) or not raw_scenarios:
            return AgentDesignProposal(
                id=proposal_id,
                workspace_id=workspace_id,
                requirement_revision=context.revision,
                agent=agent,
                capability_tree=BusinessCapabilityTree(root_name=name),
                pending_decisions=[
                    PendingDecision(
                        id=f"{proposal_id}-clarify-scenarios",
                        fact_key="agent.scenarios",
                        question="请确认这个 Agent 需要覆盖哪些业务场景。",
                        graph_impact=1,
                        uncertainty=1,
                        risk=0.4,
                        user_cost=0.3,
                    )
                ],
                validation_errors=["agent.scenarios must be confirmed before planning"],
            )

        scenarios: list[ScenarioDesign] = []
        drafts: list[WorkflowDraft] = []
        entrypoints: list[AgentEntrypoint] = []
        tree_nodes: list[BusinessCapabilityNode] = []
        pending: list[PendingDecision] = []
        validation_errors: list[str] = []
        risk_decisions = []
        used_ids: set[str] = set()
        for index, item in enumerate(raw_scenarios, start=1):
            scenario_data = item if isinstance(item, dict) else {"name": str(item)}
            scenario_id = _unique_id(
                _slug(str(scenario_data.get("id") or scenario_data.get("name") or index))
                or f"scenario-{index}",
                used_ids,
            )
            used_ids.add(scenario_id)
            scenario_name = str(scenario_data.get("name") or scenario_id)
            scenario_objective = str(scenario_data.get("objective") or scenario_name)
            inputs = _string_list(scenario_data.get("inputs"))
            outputs = _string_list(scenario_data.get("outputs"))
            acceptance = _string_list(scenario_data.get("acceptance_criteria")) or [
                f"{scenario_name} produces its declared business result"
            ]
            scenario_context = _scenario_context(
                context,
                scenario_id=scenario_id,
                objective=scenario_objective,
                inputs=inputs,
                outputs=outputs,
                steps=scenario_data.get("steps"),
            )
            try:
                draft = await self.workflow_planner.plan(
                    session_id=f"{context.session_id}-{scenario_id}",
                    workspace_id=workspace_id,
                    context=scenario_context,
                    permissions=permissions,
                )
            except ValueError:
                review = await self.workflow_planner.preview(
                    workspace_id=workspace_id,
                    context=scenario_context,
                    permissions=permissions,
                )
                draft = _pending_draft(
                    session_id=context.session_id,
                    scenario_id=scenario_id,
                    name=scenario_name,
                    revision=context.revision,
                    inputs=inputs,
                    outputs=outputs,
                )
                if review.pending_decision is not None:
                    pending.append(review.pending_decision)
                validation_errors.append(f"scenario {scenario_id} has no executable composition")
            drafts.append(draft)
            risk_decisions.extend(draft.risk_decisions)
            scenarios.append(
                ScenarioDesign(
                    id=scenario_id,
                    name=scenario_name,
                    objective=scenario_objective,
                    input_schema=_object_schema(inputs),
                    output_schema=_object_schema(outputs),
                    acceptance_criteria=acceptance,
                    workflow_draft_ids=[draft.id],
                )
            )
            graph_entrypoint = draft.graph.entrypoints[0]
            entrypoints.append(
                AgentEntrypoint(
                    id=scenario_id,
                    scenario_id=scenario_id,
                    workflow_draft_id=draft.id,
                    workflow_entrypoint_id=graph_entrypoint.id,
                    input_schema=graph_entrypoint.input_schema,
                    output_schema=graph_entrypoint.output_schema,
                )
            )
            tree_nodes.append(
                BusinessCapabilityNode(
                    id=scenario_id,
                    name=scenario_name,
                    description=scenario_objective,
                    scenario_ids=[scenario_id],
                    atomic_capability_refs=[item.id for item in draft.capability_refs],
                )
            )
        return AgentDesignProposal(
            id=proposal_id,
            workspace_id=workspace_id,
            requirement_revision=context.revision,
            agent=agent,
            capability_tree=BusinessCapabilityTree(root_name=name, nodes=tree_nodes),
            scenarios=scenarios,
            workflow_drafts=drafts,
            entrypoints=entrypoints,
            pending_decisions=_deduplicate_pending(pending),
            risk_decisions=risk_decisions,
            validation_errors=validation_errors,
        )


def _scenario_context(
    base: RequirementContextRevision,
    *,
    scenario_id: str,
    objective: str,
    inputs: list[str],
    outputs: list[str],
    steps: object,
) -> RequirementContextRevision:
    facts = [
        fact
        for fact in base.facts
        if not fact.key.startswith(("goal.", "input.", "output."))
    ]
    source = RequirementFactSource(type="model", reference_id=f"scenario:{scenario_id}")
    facts.append(
        _fact(
            key="goal.business_outcome",
            value=objective,
            value_type="string",
            source=source,
            revision=base.revision,
            suffix=scenario_id,
        )
    )
    if isinstance(steps, list) and steps:
        facts.append(
            _fact(
                key="goal.steps",
                value=steps,
                value_type=(
                    "object"
                    if any(isinstance(item, dict) for item in steps)
                    else "string_list"
                ),
                source=source,
                revision=base.revision,
                suffix=scenario_id,
            )
        )
    facts.append(
        _fact(
            key="output.fields",
            value=outputs,
            value_type="string_list",
            source=source,
            revision=base.revision,
            suffix=scenario_id,
        )
    )
    for field in inputs:
        facts.append(
            _fact(
                key=f"input.{field}",
                value=f"scenario input: {field}",
                value_type="string",
                source=source,
                revision=base.revision,
                suffix=scenario_id,
            )
        )
    return base.model_copy(update={"facts": facts})


def _fact(
    *,
    key: str,
    value: object,
    value_type: str,
    source: RequirementFactSource,
    revision: int,
    suffix: str,
) -> RequirementFact:
    return RequirementFact.model_validate(
        {
            "id": f"scenario:{suffix}:{key}",
            "key": key,
            "namespace": key.split(".", 1)[0],
            "value": value,
            "value_type": value_type,
            "status": RequirementFactStatus.CONFIRMED,
            "source": source,
            "revision": revision,
        }
    )


def _pending_draft(
    *,
    session_id: str,
    scenario_id: str,
    name: str,
    revision: int,
    inputs: list[str],
    outputs: list[str],
) -> WorkflowDraft:
    graph = WorkflowGraph(
        id=f"{scenario_id}.pending",
        revision=revision,
        name=f"{name} (pending)",
        entrypoints=[
            WorkflowEntrypoint(
                id="default",
                start_node="start",
                input_schema=_object_schema(inputs),
                output_schema=_object_schema(outputs),
            )
        ],
        nodes=[
            WorkflowNode(id="start", kind=WorkflowNodeKind.START),
            WorkflowNode(id="end", kind=WorkflowNodeKind.END),
        ],
        edges=[WorkflowEdge(id="pending", source="start", target="end")],
        metadata={"planning_status": "pending_decision", "scenario_id": scenario_id},
    )
    return WorkflowDraft(
        id=f"draft-{session_id}-{scenario_id}-{revision}",
        session_id=session_id,
        graph=graph,
        validation_errors=["workflow planning is pending a required decision"],
    )


def _object_schema(fields: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {field: {} for field in fields},
        "required": fields,
    }


def _text_fact(active: dict[str, RequirementFact], key: str) -> str:
    fact = active.get(key)
    return str(fact.value).strip() if fact is not None else ""


def _string_list_fact(active: dict[str, RequirementFact], key: str) -> list[str]:
    fact = active.get(key)
    return _string_list(fact.value if fact is not None else None)


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:80]


def _unique_id(candidate: str, used: set[str]) -> str:
    current = candidate
    index = 2
    while current in used:
        current = f"{candidate}-{index}"
        index += 1
    return current


def _deduplicate_pending(items: list[PendingDecision]) -> list[PendingDecision]:
    return list({item.id: item for item in items}.values())
