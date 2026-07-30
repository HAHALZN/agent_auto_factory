from __future__ import annotations

from dataclasses import dataclass

from agent_contracts import (
    RequirementContextRevision,
    RequirementDecision,
    RequirementEvidence,
    RequirementFact,
    RequirementFactStatus,
)


@dataclass(frozen=True)
class RequirementLedger:
    """Deterministic reducer for the append-only requirement fact ledger."""

    def merge(
        self,
        context: RequirementContextRevision,
        candidates: list[RequirementFact],
        *,
        evidence: list[RequirementEvidence] | None = None,
    ) -> RequirementContextRevision:
        revision = context.revision + 1
        facts = list(context.facts)
        for candidate in candidates:
            normalized = candidate.model_copy(update={"revision": revision})
            key = (normalized.key, normalized.scope)
            active_indices = [
                index
                for index, fact in enumerate(facts)
                if (fact.key, fact.scope) == key
                and fact.status
                in {
                    RequirementFactStatus.PROPOSED,
                    RequirementFactStatus.ASSUMED,
                    RequirementFactStatus.CONFIRMED,
                }
            ]
            if any(
                facts[index].value == normalized.value
                and facts[index].status == normalized.status
                for index in active_indices
            ):
                continue
            confirmed_conflict = any(
                facts[index].status is RequirementFactStatus.CONFIRMED
                and facts[index].value != normalized.value
                for index in active_indices
            )
            if normalized.status is not RequirementFactStatus.PROPOSED or not confirmed_conflict:
                for index in active_indices:
                    facts[index] = facts[index].model_copy(
                        update={"status": RequirementFactStatus.SUPERSEDED}
                    )
            facts.append(normalized)
        return RequirementContextRevision(
            session_id=context.session_id,
            revision=revision,
            facts=facts,
            decisions=list(context.decisions),
            evidence=[*context.evidence, *(evidence or [])],
        )

    def decide(
        self,
        context: RequirementContextRevision,
        decision: RequirementDecision,
        fact: RequirementFact,
    ) -> RequirementContextRevision:
        updated = self.merge(
            context,
            [
                fact.model_copy(
                    update={
                        "status": RequirementFactStatus.CONFIRMED,
                        "revision": context.revision + 1,
                    }
                )
            ],
        )
        return updated.model_copy(
            update={
                "decisions": [
                    *updated.decisions,
                    decision.model_copy(update={"revision": updated.revision}),
                ]
            }
        )
