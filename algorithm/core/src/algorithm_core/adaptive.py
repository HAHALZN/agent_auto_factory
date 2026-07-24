from __future__ import annotations

import asyncio
import json
from collections import Counter
from dataclasses import dataclass
from time import monotonic
from typing import Protocol, cast

from agent_contracts import (
    AdaptivePlanningPolicy,
    AdaptivePlanSpecV2,
    CapabilityManifest,
    DynamicAgentConfig,
    PlannerDecision,
    content_sha256,
)
from agent_contracts.base import JsonObject
from agent_contracts.solutions import (
    AdaptivePlanStep,
    FinishDecision,
    InvokeDecision,
    ManifestNode,
    PlannerAudit,
)
from builtin_capabilities.executors import ExecutorRegistry
from builtin_capabilities.runtime import (
    CapabilityExecutionContext,
    CapabilityExecutionResult,
)
from jsonschema import Draft202012Validator
from model_gateway import ModelGateway, ModelProfile
from pydantic import TypeAdapter

from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.errors import ApprovalRequired, DynamicAgentLimitError

PLANNER_DECISION: TypeAdapter[PlannerDecision] = TypeAdapter(PlannerDecision)


@dataclass(frozen=True)
class DecisionResult:
    decision: PlannerDecision
    token_count: int = 0


class DecisionProvider(Protocol):
    async def decide(
        self,
        *,
        goal: str,
        state: JsonObject,
        eligible: list[CapabilityManifest],
        completion_schema: JsonObject,
        history: list[JsonObject],
    ) -> DecisionResult: ...


class HeuristicDecisionProvider:
    async def decide(
        self,
        *,
        goal: str,
        state: JsonObject,
        eligible: list[CapabilityManifest],
        completion_schema: JsonObject,
        history: list[JsonObject],
    ) -> DecisionResult:
        del goal, history
        if _completion_satisfied(state, completion_schema):
            return DecisionResult(FinishDecision(reason="completion schema is satisfied"))
        required = set(completion_schema.get("required") or [])
        missing = required - set(state)
        ranked = sorted(
            eligible,
            key=lambda item: (
                -len(set(item.provides) & missing),
                -len(set(item.provides) - set(state)),
                item.id,
            ),
        )
        if not ranked:
            raise DynamicAgentLimitError(
                "NO_ELIGIBLE_CAPABILITY",
                "no eligible capability can continue the dynamic workflow",
            )
        chosen = ranked[0]
        return DecisionResult(
            InvokeDecision(
                capability={
                    "id": chosen.id,
                    "version": chosen.version,
                    "content_sha256": chosen.content_sha256,
                },
                reason="selected the highest-ranked eligible capability",
            )
        )


class ModelDecisionProvider:
    def __init__(self, gateway: ModelGateway, profile: ModelProfile) -> None:
        self.gateway = gateway
        self.profile = profile

    async def decide(
        self,
        *,
        goal: str,
        state: JsonObject,
        eligible: list[CapabilityManifest],
        completion_schema: JsonObject,
        history: list[JsonObject],
    ) -> DecisionResult:
        response = await self.gateway.structured_generate(
            profile=self.profile,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Choose exactly one eligible capability or finish. Never reference "
                        "a capability outside the supplied list."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "goal": goal,
                            "state": state,
                            "eligible_capabilities": [
                                {
                                    "id": item.id,
                                    "version": item.version,
                                    "description": item.description,
                                    "requires": item.requires,
                                    "provides": item.provides,
                                }
                                for item in eligible
                            ],
                            "completion_schema": completion_schema,
                            "history": history[-10:],
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            output_schema=PLANNER_DECISION.json_schema(),
        )
        return DecisionResult(
            decision=PLANNER_DECISION.validate_python(response.output),
            token_count=response.usage.total_tokens,
        )


class AdaptiveAgentExecutor:
    def __init__(
        self,
        *,
        catalog: CapabilityCatalog,
        executors: ExecutorRegistry,
        decision_provider: DecisionProvider | None = None,
    ) -> None:
        self.catalog = catalog
        self.executors = executors
        self.decision_provider = decision_provider or HeuristicDecisionProvider()

    async def execute(
        self,
        *,
        parent_node: ManifestNode,
        state: JsonObject,
        approved_nodes: frozenset[str],
        observer: object | None = None,
        capability_context: CapabilityExecutionContext,
    ) -> JsonObject:
        config = DynamicAgentConfig.model_validate(parent_node.config)
        started = monotonic()
        working = dict(state)
        calls: Counter[tuple[str, str]] = Counter()
        history: list[JsonObject] = []
        consecutive_failures = 0
        no_progress_steps = 0
        tokens = 0
        policy = config.planning_policy or AdaptivePlanningPolicy(
            locked_capabilities=config.allowed_capabilities[:8],
            preferred_capabilities=config.allowed_capabilities[:3],
            stop_conditions=["completion_schema_satisfied"],
        )

        max_steps = min(config.max_steps, policy.max_total_steps)
        for step_no in range(1, max_steps + 1):
            if monotonic() - started >= config.max_total_seconds:
                raise DynamicAgentLimitError(
                    "DEADLINE_EXCEEDED",
                    "dynamic agent exceeded its total execution time",
                )
            eligible = self._eligible(config, working, calls)
            preview = self._preview(
                config=config,
                policy=policy,
                state=working,
                eligible=eligible,
            )
            first_preview = preview.preview[0].capability
            preview_eligible = [
                item
                for item in eligible
                if (item.id, item.version)
                == (first_preview.id, first_preview.version)
            ]
            working.setdefault("_planner_audits", [])
            planner_audits = working["_planner_audits"]
            if isinstance(planner_audits, list):
                planner_audits.append(preview.model_dump(mode="json"))
            decision_result = await self.decision_provider.decide(
                goal=config.goal,
                state=working,
                eligible=preview_eligible,
                completion_schema=config.completion_schema,
                history=history,
            )
            tokens += decision_result.token_count
            if tokens > config.max_model_tokens:
                raise DynamicAgentLimitError(
                    "TOKEN_BUDGET_EXCEEDED",
                    "dynamic agent exceeded its model token budget",
                )
            decision = decision_result.decision
            if isinstance(decision, FinishDecision):
                if not _completion_satisfied(working, config.completion_schema):
                    raise DynamicAgentLimitError(
                        "COMPLETION_SCHEMA_NOT_SATISFIED",
                        "planner finished before the completion schema was satisfied",
                    )
                return working

            capability = self._validate_invoke(decision, preview_eligible)
            key = (capability.id, capability.version)
            calls[key] += 1
            step_id = f"{parent_node.id}__{step_no:02d}_{_safe_id(capability.id)}"
            step_node = ManifestNode(
                id=step_id,
                capability=decision.capability,
                timeout_seconds=capability.timeout_seconds,
                retry=capability.retry,
                approval=parent_node.approval,
                allowed_capabilities=[] if capability.kind.value == "agent" else None,
            )
            if capability.side_effects.requires_approval and parent_node.id not in approved_nodes:
                raise ApprovalRequired(parent_node.id, parent_node.approval.role)
            await _observe(observer, "step_started", step_node, working)
            try:
                fields_before = set(working)
                values_before = {
                    key_name: working.get(key_name) for key_name in capability.provides
                }
                output = await self._invoke(capability_context, capability, working)
                validated = dict(output)
                Draft202012Validator(capability.output_schema).validate(validated)
                for key_name in capability.provides:
                    if key_name in validated:
                        working[key_name] = validated[key_name]
                made_progress = bool(
                    (set(working) - fields_before)
                    or any(
                        key_name in validated
                        and validated[key_name] != values_before.get(key_name)
                        for key_name in capability.provides
                    )
                )
                no_progress_steps = 0 if made_progress else no_progress_steps + 1
                if no_progress_steps >= policy.max_no_progress_steps:
                    raise DynamicAgentLimitError(
                        "NO_PROGRESS_LIMIT_EXCEEDED",
                        "adaptive planner produced no progress for consecutive steps",
                    )
                consecutive_failures = 0
                history.append(
                    {
                        "step": step_no,
                        "capability": capability.id,
                        "status": "SUCCEEDED",
                        "reason": decision.reason,
                    }
                )
                await _observe(observer, "step_succeeded", step_node, working)
            except Exception as exc:
                if isinstance(exc, DynamicAgentLimitError):
                    raise
                consecutive_failures += 1
                history.append(
                    {
                        "step": step_no,
                        "capability": capability.id,
                        "status": "FAILED",
                        "error": str(exc)[:1000],
                    }
                )
                working["_agent_errors"] = list(history)
                await _observe(observer, "step_failed", step_node, exc)
                if consecutive_failures >= config.max_consecutive_failures:
                    raise DynamicAgentLimitError(
                        "CONSECUTIVE_FAILURES_EXCEEDED",
                        "dynamic agent exceeded its consecutive failure limit",
                    ) from exc

            if _completion_satisfied(working, config.completion_schema):
                return working

        raise DynamicAgentLimitError(
            "MAX_STEPS_EXCEEDED",
            "dynamic agent exceeded its maximum step count",
        )

    def _preview(
        self,
        *,
        config: DynamicAgentConfig,
        policy: AdaptivePlanningPolicy,
        state: JsonObject,
        eligible: list[CapabilityManifest],
    ) -> AdaptivePlanSpecV2:
        locked = {(item.id, item.version) for item in policy.locked_capabilities}
        preferred = {
            (item.id, item.version): index
            for index, item in enumerate(policy.preferred_capabilities)
        }
        forbidden = set(policy.forbidden_capability_ids)
        rejected: dict[str, str] = {}
        candidates: list[CapabilityManifest] = []
        for capability in eligible:
            key = (capability.id, capability.version)
            if key not in locked:
                rejected[capability.id] = "outside locked delivery allowlist"
                continue
            if capability.id in forbidden:
                rejected[capability.id] = "forbidden by planning policy"
                continue
            candidates.append(capability)
        missing_information = sorted(
            {
                requirement
                for reference in policy.locked_capabilities
                for requirement in self.catalog.require(reference.id, reference.version).requires
                if requirement not in state
            }
        )
        completion_required = set(config.completion_schema.get("required") or [])
        available = set(state)
        preview: list[AdaptivePlanStep] = []
        remaining = list(candidates)
        for ordinal in range(1, policy.max_preview_steps + 1):
            step_candidates = [item for item in remaining if set(item.requires).issubset(available)]
            if not step_candidates:
                break
            step_candidates.sort(
                key=lambda item: (
                    preferred.get((item.id, item.version), 10_000),
                    -len(set(item.provides) & (completion_required - available)),
                    -len(set(item.provides) - available),
                    item.id,
                )
            )
            chosen = step_candidates[0]
            preview.append(
                AdaptivePlanStep(
                    ordinal=ordinal,
                    capability={
                        "id": chosen.id,
                        "version": chosen.version,
                        "content_sha256": chosen.content_sha256,
                    },
                    reason="eligible locked capability selected for bounded preview",
                    expected_provides=chosen.provides,
                )
            )
            available.update(chosen.provides)
            remaining.remove(chosen)
            if completion_required.issubset(available):
                break
        if not preview:
            raise DynamicAgentLimitError(
                "NO_ELIGIBLE_CAPABILITY",
                "no locked capability can produce a valid adaptive preview",
            )
        audit = PlannerAudit(
            planner="deterministic",
            policy_sha256=content_sha256(policy),
            eligible_capability_ids=[item.id for item in candidates],
            rejected=rejected,
            missing_information=missing_information,
        )
        plan = AdaptivePlanSpecV2(
            goal=config.goal,
            policy=policy,
            preview=preview,
            audit=audit,
        )
        for step in plan.preview:
            if (
                step.capability.id,
                step.capability.version,
            ) not in {(item.id, item.version) for item in candidates}:
                raise ValueError("adaptive preview escaped the locked capability set")
        return plan

    def _eligible(
        self,
        config: DynamicAgentConfig,
        state: JsonObject,
        calls: Counter[tuple[str, str]],
    ) -> list[CapabilityManifest]:
        eligible: list[CapabilityManifest] = []
        for reference in config.allowed_capabilities:
            capability = self.catalog.require(reference.id, reference.version)
            if calls[(capability.id, capability.version)] >= config.max_calls_per_capability:
                continue
            if not set(capability.requires).issubset(state):
                continue
            if (
                capability.side_effects.mode in {"write", "external"}
                and calls[(capability.id, capability.version)]
            ):
                continue
            eligible.append(capability)
        return eligible

    @staticmethod
    def _validate_invoke(
        decision: InvokeDecision,
        eligible: list[CapabilityManifest],
    ) -> CapabilityManifest:
        for capability in eligible:
            if (
                capability.id == decision.capability.id
                and capability.version == decision.capability.version
            ):
                if (
                    decision.capability.content_sha256
                    and decision.capability.content_sha256 != capability.content_sha256
                ):
                    break
                return capability
        raise ValueError("planner selected a capability outside the eligible allowlist")

    async def _invoke(
        self,
        context: CapabilityExecutionContext,
        capability: CapabilityManifest,
        state: JsonObject,
    ) -> JsonObject:
        executor = self.executors.require(capability.executor_ref)
        last_error: Exception | None = None
        for attempt in range(1, capability.retry.max_attempts + 1):
            try:
                async with asyncio.timeout(capability.timeout_seconds):
                    execution = cast(
                        CapabilityExecutionResult,
                        await executor(context, dict(state)),
                    )
                    return execution.output
            except Exception as exc:
                last_error = exc
                if attempt >= capability.retry.max_attempts:
                    break
                backoff = min(
                    capability.retry.initial_backoff_seconds
                    * (2 ** (attempt - 1) if capability.retry.strategy == "exponential" else 1),
                    capability.retry.max_backoff_seconds,
                )
                if backoff:
                    await asyncio.sleep(backoff)
        assert last_error is not None
        raise last_error


def _completion_satisfied(state: JsonObject, schema: JsonObject) -> bool:
    return not list(Draft202012Validator(schema).iter_errors(state))


def _safe_id(value: str) -> str:
    return "".join(character if character.isalnum() else "_" for character in value)


async def _observe(
    observer: object | None,
    method: str,
    node: ManifestNode,
    value: object,
) -> None:
    if observer is None:
        return
    callback = getattr(observer, method, None)
    if callback is not None:
        await callback(node, value)
