"""Deterministic V4 preference decisions for chat-driven workflow design."""

from __future__ import annotations

from dataclasses import dataclass

from agent_contracts import (
    AssumedDecision,
    DecisionBundle,
    DecisionControlKind,
    DecisionOption,
    DecisionQuestion,
    ParameterSemanticKind,
    RequirementContextRevision,
    RequirementFact,
    RequirementFactSource,
    RequirementFactStatus,
)
from agent_contracts.base import content_sha256

from algorithm_core.v2_ledger import RequirementLedger


@dataclass(frozen=True)
class DecisionResolution:
    context: RequirementContextRevision
    bundle: DecisionBundle | None


class DecisionOptionResolver:
    """Rule-first resolver. It never turns outputs or provider gaps into input.

    This deliberately has no catalog dependency: a missing Provider is a runtime
    concern for a Hybrid BusinessStage, not a question for the workflow author.
    """

    def resolve(self, context: RequirementContextRevision) -> DecisionResolution:
        active = context.active_facts()
        goal = str(
            active.get("goal.business_outcome", "").value
            if active.get("goal.business_outcome")
            else ""
        )
        assumptions = self._safe_defaults(active, goal)
        updated = self._apply_assumptions(context, assumptions)
        active = updated.active_facts()
        questions = self._questions(active, goal)
        if not questions:
            return DecisionResolution(context=updated, bundle=None)
        payload = {
            "revision": updated.revision,
            "questions": [item.model_dump(mode="json") for item in questions],
            "assumed": [item.model_dump(mode="json") for item in assumptions],
        }
        return DecisionResolution(
            context=updated,
            bundle=DecisionBundle(
                id=f"bundle-{updated.session_id}-{updated.revision}",
                requirement_revision=updated.revision,
                content_sha256=content_sha256(payload),
                questions=questions,
                assumed=assumptions,
            ),
        )

    @staticmethod
    def _safe_defaults(active: dict[str, RequirementFact], goal: str) -> list[AssumedDecision]:
        assumptions: list[AssumedDecision] = []
        lowered = goal.casefold()
        if "output.format" not in active and any(
            token in lowered for token in ("论文", "paper", "文献")
        ):
            assumptions.append(
                AssumedDecision(
                    fact_key="output.format",
                    value="structured_paper_analysis_report",
                    source="template",
                    reason="论文分析场景默认采用结构化论文分析报告；该值可在方案确认前修改。",
                )
            )
        return assumptions

    @staticmethod
    def _apply_assumptions(
        context: RequirementContextRevision,
        assumptions: list[AssumedDecision],
    ) -> RequirementContextRevision:
        active = context.active_facts()
        missing = [item for item in assumptions if item.fact_key not in active]
        if not missing:
            return context
        revision = context.revision + 1
        facts = [
            RequirementFact(
                id=f"assumed-{revision}-{item.fact_key.replace('.', '-')}",
                key=item.fact_key,
                namespace=item.fact_key.split(".", 1)[0],
                value=item.value,
                value_type="string",
                status=RequirementFactStatus.ASSUMED,
                source=RequirementFactSource(type="default", reference_id=item.source),
                confidence=1.0,
                revision=revision,
            )
            for item in missing
        ]
        return RequirementLedger().merge(context, facts)

    @staticmethod
    def _questions(active: dict[str, RequirementFact], goal: str) -> list[DecisionQuestion]:
        # Runtime values (files, datasets, dates) intentionally do not appear
        # here. They are represented by entrypoint input_ui_schema instead.
        lowered = goal.casefold()
        questions: list[DecisionQuestion] = []
        if "analysis.focus" not in active and any(
            token in lowered for token in ("论文", "paper", "文献")
        ):
            questions.append(
                DecisionQuestion(
                    id="analysis-focus",
                    fact_key="analysis.focus",
                    label="论文分析重点",
                    description="选择希望报告优先覆盖的内容。",
                    parameter_kind=ParameterSemanticKind.DESIGN_CONFIG,
                    control=DecisionControlKind.MULTI_SELECT,
                    options=[
                        DecisionOption(
                            id="method",
                            value="method",
                            label="方法与实验设计",
                            description="研究方法、数据和实验设置",
                            recommended=True,
                            source="template",
                        ),
                        DecisionOption(
                            id="conclusion",
                            value="conclusion",
                            label="结论与证据",
                            description="核心发现、证据强度和适用边界",
                            recommended=True,
                            source="template",
                        ),
                        DecisionOption(
                            id="limitations",
                            value="limitations",
                            label="局限与风险",
                            description="限制条件、偏差和后续验证建议",
                            recommended=True,
                            source="template",
                        ),
                        DecisionOption(
                            id="related-work",
                            value="related_work",
                            label="相关工作",
                            description="与已有研究的关系",
                            recommended=False,
                            source="template",
                        ),
                    ],
                    allow_custom=True,
                    min_selections=1,
                    max_selections=4,
                    validation_schema={
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "maxItems": 4,
                    },
                )
            )
        return questions[:5]
