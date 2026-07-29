from __future__ import annotations

import json
import re
from collections.abc import Sequence
from itertools import pairwise
from typing import Literal, Protocol

from agent_contracts import (
    AdaptivePlanningPolicy,
    CapabilityKind,
    CapabilityManifest,
    CapabilityRef,
    DynamicAgentConfig,
    GraphCommand,
    RequirementSpec,
    SolutionManifest,
    WorkflowIntent,
    content_sha256,
)
from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.common import ApprovalPolicy
from agent_contracts.solutions import (
    ManifestEdge,
    ManifestEntrypoint,
    ManifestNode,
)
from model_gateway import ModelGateway, ModelProfile
from pydantic import Field

from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.editing import GRAPH_COMMANDS
from algorithm_core.errors import CapabilityGapError
from algorithm_core.paper_solution import (
    build_section_paper_manifest,
    build_standard_paper_manifest,
    paper_scope_excludes_knowledge,
)
from algorithm_core.validation import AlgorithmManifestValidator


class GraphPlanNode(StrictModel):
    id: str
    capability_id: str
    capability_version: str
    config: JsonObject = Field(default_factory=dict)


class GraphPlanDraft(StrictModel):
    id: str
    name: str
    description: str = ""
    nodes: list[GraphPlanNode] = Field(min_length=1, max_length=30)
    edges: list[ManifestEdge] = Field(default_factory=list)
    start_nodes: list[str] = Field(min_length=1)


class GraphCommandEnvelope(StrictModel):
    commands: list[GraphCommand]


class DeletePreference(StrictModel):
    preferred_strategy: Literal[
        "BYPASS",
        "REPLACE",
        "CASCADE_REMOVE",
        "RELAX_OUTPUT",
    ] | None = None
    preserve_outputs: list[str] = Field(default_factory=list)
    allow_output_relaxation: bool = False
    remove_related_nodes: bool = True
    rationale: str = ""


class CandidateRanking(StrictModel):
    ordered_candidate_ids: list[str] = Field(min_length=1, max_length=5)
    reasons: dict[str, str] = Field(default_factory=dict)


class PlanningModel(Protocol):
    async def normalize(self, requirement: RequirementSpec) -> WorkflowIntent: ...

    async def plan(
        self,
        intent: WorkflowIntent,
        candidates: Sequence[CapabilityManifest],
        validation_errors: list[str] | None = None,
    ) -> GraphPlanDraft: ...

    async def edit(
        self,
        manifest: SolutionManifest,
        instruction: str,
        selected_node_ids: list[str],
        candidates: Sequence[CapabilityManifest],
        validation_errors: list[str] | None = None,
    ) -> list[GraphCommand]: ...


class StructuredPlanningModel:
    def __init__(self, gateway: ModelGateway, profile: ModelProfile) -> None:
        self.gateway = gateway
        self.profile = profile

    async def normalize(self, requirement: RequirementSpec) -> WorkflowIntent:
        response = await self.gateway.structured_generate(
            profile=self.profile,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Convert the business requirement into a workflow intent. "
                        "Do not invent integrations or capabilities."
                    ),
                },
                {"role": "user", "content": requirement.model_dump_json()},
            ],
            output_schema=WorkflowIntent.model_json_schema(),
        )
        return WorkflowIntent.model_validate(response.output)

    async def plan(
        self,
        intent: WorkflowIntent,
        candidates: Sequence[CapabilityManifest],
        validation_errors: list[str] | None = None,
    ) -> GraphPlanDraft:
        response = await self.gateway.structured_generate(
            profile=self.profile,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Build a directed workflow using only capability id/version pairs "
                        "from the supplied catalog. The outer graph must be acyclic. "
                        "Use at most 30 nodes."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "intent": intent.model_dump(mode="json"),
                            "capabilities": [_compact_capability(item) for item in candidates],
                            "condition_operators": [
                                "exists",
                                "eq",
                                "in",
                                "gt",
                                "gte",
                                "lt",
                                "lte",
                                "and",
                                "or",
                                "not",
                                "always",
                            ],
                            "previous_validation_errors": validation_errors or [],
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            output_schema=GraphPlanDraft.model_json_schema(),
        )
        return GraphPlanDraft.model_validate(response.output)

    async def edit(
        self,
        manifest: SolutionManifest,
        instruction: str,
        selected_node_ids: list[str],
        candidates: Sequence[CapabilityManifest],
        validation_errors: list[str] | None = None,
    ) -> list[GraphCommand]:
        response = await self.gateway.structured_generate(
            profile=self.profile,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Return graph commands only. Reference existing nodes by id and use "
                        "only supplied capabilities. Respect the selected-node edit scope."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "instruction": instruction,
                            "selected_node_ids": selected_node_ids,
                            "manifest": manifest.model_dump(mode="json"),
                            "capabilities": [_compact_capability(item) for item in candidates],
                            "previous_validation_errors": validation_errors or [],
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            output_schema=GraphCommandEnvelope.model_json_schema(),
        )
        return GRAPH_COMMANDS.validate_python(response.output.get("commands", []))

    async def classify_delete_preference(
        self,
        *,
        instruction: str,
        selected_nodes: list[JsonObject],
        impact: JsonObject,
    ) -> DeletePreference:
        response = await self.gateway.structured_generate(
            profile=self.profile,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Classify the business preference for a workflow node deletion. "
                        "Do not generate graph commands. Preserve required business outputs "
                        "unless the user explicitly accepts a reduced output scope."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "instruction": instruction,
                            "selected_nodes": selected_nodes,
                            "deterministic_impact": impact,
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            output_schema=DeletePreference.model_json_schema(),
        )
        return DeletePreference.model_validate(response.output)

    async def rerank_candidates(
        self,
        *,
        goal: str,
        candidates: list[JsonObject],
    ) -> CandidateRanking:
        """Rerank a closed candidate set without granting topology authority to the model."""

        response = await self.gateway.structured_generate(
            profile=self.profile,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Reorder only the supplied candidate IDs for the stated business goal. "
                        "Return every candidate ID exactly once. Do not invent capabilities or "
                        "workflow topology."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {"goal": goal, "candidates": candidates},
                        ensure_ascii=False,
                    ),
                },
            ],
            output_schema=CandidateRanking.model_json_schema(),
        )
        return CandidateRanking.model_validate(response.output)


class WorkflowPlanner:
    def __init__(
        self,
        catalog: CapabilityCatalog,
        *,
        model: PlanningModel | None = None,
        runtime_version: str = "1.0.0",
    ) -> None:
        self.catalog = catalog
        self.model = model
        self.runtime_version = runtime_version

    async def build(
        self,
        requirement: RequirementSpec,
        *,
        solution_version: str,
        workspace_id: str | None = None,
    ) -> tuple[SolutionManifest, WorkflowIntent]:
        deterministic_intent = _normalize_without_model(requirement)
        if _is_paper_requirement(requirement, deterministic_intent):
            scope_text = " ".join(
                [
                    requirement.business_goal,
                    *requirement.business_rules,
                    *deterministic_intent.constraints,
                ]
            )
            builder = (
                build_section_paper_manifest
                if paper_scope_excludes_knowledge(scope_text)
                else build_standard_paper_manifest
            )
            manifest = builder(self.catalog, solution_version=solution_version)
            AlgorithmManifestValidator(self.catalog).validate(
                manifest,
                required_outputs=["result"],
            )
            return manifest, deterministic_intent
        intent = (
            await self.model.normalize(requirement)
            if self.model is not None
            else deterministic_intent
        )
        candidates = self.catalog.retrieve(
            query=" ".join(
                [
                    intent.goal,
                    *intent.mandatory_steps,
                ]
            ),
            workspace_id=workspace_id,
            runtime_version=self.runtime_version,
            required_outputs=frozenset(intent.required_outputs),
        )
        if self.model is not None:
            validation_errors: list[str] | None = None
            for attempt in range(3):
                draft = await self.model.plan(intent, candidates, validation_errors)
                try:
                    manifest = self._assemble(
                        draft,
                        requirement=requirement,
                        solution_version=solution_version,
                    )
                    AlgorithmManifestValidator(self.catalog).validate(
                        manifest,
                        required_outputs=_required_fields(requirement.output_schema),
                    )
                    break
                except (ValueError, KeyError) as exc:
                    if attempt >= 2:
                        raise
                    validation_errors = [str(exc)]
            else:
                raise ValueError("workflow plan could not be repaired")
        else:
            manifest = self._deterministic_plan(
                requirement,
                intent,
                candidates,
                solution_version=solution_version,
            )
            AlgorithmManifestValidator(self.catalog).validate(
                manifest,
                required_outputs=_required_fields(requirement.output_schema),
            )
        return manifest, intent

    def _assemble(
        self,
        draft: GraphPlanDraft,
        *,
        requirement: RequirementSpec,
        solution_version: str,
    ) -> SolutionManifest:
        nodes: list[ManifestNode] = []
        known_ids: set[str] = set()
        for item in draft.nodes:
            node_id = _unique_node_id(item.id or item.capability_id, known_ids)
            capability = self.catalog.require(item.capability_id, item.capability_version)
            config = dict(item.config)
            if capability.id == "control.dynamic-agent":
                DynamicAgentConfig.model_validate(config)
            nodes.append(_manifest_node(node_id, capability, config=config))
        known = {node.id for node in nodes}
        if set(draft.start_nodes) - known:
            raise ValueError("planner returned an unknown start node")
        if any(edge.source not in known or edge.target not in known for edge in draft.edges):
            raise ValueError("planner returned an edge with an unknown node")
        return SolutionManifest(
            id=_slug(draft.id),
            version=solution_version,
            name=draft.name,
            description=draft.description,
            entrypoints=[_entrypoint(requirement, draft.start_nodes)],
            nodes=nodes,
            edges=draft.edges,
        )

    def _deterministic_plan(
        self,
        requirement: RequirementSpec,
        intent: WorkflowIntent,
        candidates: Sequence[CapabilityManifest],
        *,
        solution_version: str,
    ) -> SolutionManifest:
        if intent.needs_dynamic_planning:
            allowed = [
                _ref(item)
                for item in candidates
                if _eligible_dynamic_capability(item)
            ]
            allowed = allowed[:8]
            if not allowed:
                raise CapabilityGapError(
                    required_input=intent.required_inputs,
                    expected_output=intent.required_outputs,
                    description="no eligible capabilities are available for dynamic planning",
                )
            control = self.catalog.require("control.dynamic-agent", "1.0.0")
            config = DynamicAgentConfig(
                goal=intent.goal,
                allowed_capabilities=allowed,
                completion_schema=requirement.output_schema,
                planning_policy=AdaptivePlanningPolicy(
                    locked_capabilities=allowed,
                    preferred_capabilities=allowed[:3],
                    stop_conditions=["completion_schema_satisfied"],
                ),
            )
            node = _manifest_node(
                "dynamic_agent",
                control,
                config=config.model_dump(mode="json"),
            )
            return SolutionManifest(
                id=_slug(intent.goal),
                version=solution_version,
                name=intent.goal[:200],
                description="Dynamically planned workflow",
                entrypoints=[_entrypoint(requirement, [node.id])],
                nodes=[node],
                edges=[],
            )

        available = set(intent.required_inputs)
        target = set(intent.required_outputs)
        remaining = [
            item
            for item in candidates
            if item.kind is not CapabilityKind.EVALUATOR and item.id != "control.dynamic-agent"
        ]
        selected: list[CapabilityManifest] = []
        while not target.issubset(available):
            eligible = [
                item
                for item in remaining
                if set(item.requires).issubset(available) and set(item.provides) - available
            ]
            if not eligible:
                raise CapabilityGapError(
                    required_input=sorted(available),
                    expected_output=sorted(target - available),
                    description=(
                        "registered capabilities cannot produce all required workflow outputs"
                    ),
                )
            eligible.sort(
                key=lambda item: (
                    -len(set(item.provides) & (target - available)),
                    -len(set(item.provides) - available),
                    item.id,
                )
            )
            chosen = eligible[0]
            selected.append(chosen)
            available.update(chosen.provides)
            remaining.remove(chosen)
        if not selected:
            raise CapabilityGapError(
                required_input=sorted(available),
                expected_output=sorted(target),
                description="the requirement does not need any registered capability",
            )
        used: set[str] = set()
        nodes = [_manifest_node(_unique_node_id(item.id, used), item) for item in selected]
        edges = [
            ManifestEdge(source=source.id, target=target_node.id)
            for source, target_node in pairwise(nodes)
        ]
        return SolutionManifest(
            id=_slug(intent.goal),
            version=solution_version,
            name=intent.goal[:200],
            description="Workflow generated from registered atomic capabilities",
            entrypoints=[_entrypoint(requirement, [nodes[0].id])],
            nodes=nodes,
            edges=edges,
        )


def _normalize_without_model(requirement: RequirementSpec) -> WorkflowIntent:
    goal = requirement.business_goal
    dynamic_markers = ("动态", "自主", "根据情况", "灵活选择", "dynamic", "adaptive")
    return WorkflowIntent(
        goal=goal,
        required_inputs=_required_fields(requirement.input_schema),
        required_outputs=_required_fields(requirement.output_schema),
        mandatory_steps=list(requirement.business_rules),
        branch_rules=[
            rule
            for rule in requirement.business_rules
            if any(marker in rule for marker in ("如果", "当", "when", "if"))
        ],
        approval_rules=list(requirement.approval_requirements),
        constraints=[
            *requirement.business_rules,
            *[item.description for item in requirement.acceptance_criteria],
        ],
        needs_dynamic_planning=any(marker in goal.lower() for marker in dynamic_markers),
    )


def _required_fields(schema: JsonObject) -> list[str]:
    return [str(item) for item in schema.get("required", [])]


def _manifest_node(
    node_id: str,
    capability: CapabilityManifest,
    *,
    config: JsonObject | None = None,
) -> ManifestNode:
    allowed: list[CapabilityRef] | None = [] if capability.kind is CapabilityKind.AGENT else None
    if capability.id == "control.dynamic-agent":
        parsed = DynamicAgentConfig.model_validate(config or {})
        allowed = parsed.allowed_capabilities
    return ManifestNode(
        id=node_id,
        capability=_ref(capability),
        config=config or {},
        timeout_seconds=capability.timeout_seconds,
        retry=capability.retry,
        approval=ApprovalPolicy(
            required=capability.side_effects.requires_approval,
            role="Reviewer",
        ),
        allowed_capabilities=allowed,
    )


def _ref(capability: CapabilityManifest) -> CapabilityRef:
    return CapabilityRef(
        id=capability.id,
        version=capability.version,
        content_sha256=capability.content_sha256,
    )


def _entrypoint(
    requirement: RequirementSpec,
    start_nodes: list[str],
) -> ManifestEntrypoint:
    return ManifestEntrypoint(
        name="main",
        input_schema_ref="inline://requirement/input",
        output_schema_ref="inline://requirement/output",
        start_nodes=start_nodes,
    )


def _slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9._-]+", "-", value.lower()).strip("-")
    if not normalized:
        normalized = f"agent-{content_sha256({'goal': value})[:12]}"
    return normalized[:100]


def _unique_node_id(value: str, used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9_-]+", "_", value.lower()).strip("_")
    if not base or not base[0].isalpha():
        base = f"node_{base or 'step'}"
    candidate = base
    suffix = 2
    while candidate in used:
        candidate = f"{base}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def _compact_capability(item: CapabilityManifest) -> JsonObject:
    return {
        "id": item.id,
        "version": item.version,
        "display_name": item.display_name,
        "description": item.description,
        "tags": item.tags,
        "business_examples": item.business_examples,
        "requires": item.requires,
        "provides": item.provides,
        "side_effects": item.side_effects.model_dump(mode="json"),
    }


def _eligible_dynamic_capability(capability: CapabilityManifest) -> bool:
    return (
        capability.kind is not CapabilityKind.EVALUATOR
        and capability.id
        not in {
            "control.dynamic-agent",
            "paper.normalize",
            "paper.structure-parse",
            "paper.export",
        }
        and capability.execution_profile.scheduling != "background"
    )


def _is_paper_requirement(
    requirement: RequirementSpec,
    intent: WorkflowIntent,
) -> bool:
    text = " ".join(
        [
            requirement.business_goal,
            intent.goal,
            *intent.mandatory_steps,
            *_required_fields(requirement.input_schema),
            *_required_fields(requirement.output_schema),
        ]
    ).lower()
    return any(
        marker in text
        for marker in (
            "paper",
            "论文",
            "文献",
            "structured_paper_analysis",
            "paper_source",
        )
    )
