from __future__ import annotations

from agent_contracts.base import StrictModel
from pydantic import Field


class GoldRankingCase(StrictModel):
    id: str
    relevant_ids: list[str] = Field(min_length=1)
    ranked_ids: list[str] = Field(default_factory=list)


def recall_at_k(cases: list[GoldRankingCase], *, k: int) -> float:
    if k < 1:
        raise ValueError("k must be positive")
    if not cases:
        return 1.0
    total = 0.0
    for case in cases:
        relevant = set(case.relevant_ids)
        total += len(relevant.intersection(case.ranked_ids[:k])) / len(relevant)
    return total / len(cases)


def hard_constraint_violation_rate(
    *,
    ranked_results: list[list[str]],
    forbidden_ids: list[set[str]],
) -> float:
    if len(ranked_results) != len(forbidden_ids):
        raise ValueError("ranked results and forbidden sets must have the same length")
    if not ranked_results:
        return 0.0
    violations = sum(
        bool(set(results).intersection(forbidden))
        for results, forbidden in zip(ranked_results, forbidden_ids, strict=True)
    )
    return violations / len(ranked_results)


def evidence_state_accuracy(*, expected: list[str], actual: list[str]) -> float:
    if len(expected) != len(actual):
        raise ValueError("expected and actual states must have the same length")
    if not expected:
        return 1.0
    return sum(
        expected_state == actual_state
        for expected_state, actual_state in zip(expected, actual, strict=True)
    ) / len(expected)
