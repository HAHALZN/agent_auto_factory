from algorithm_api.v2_catalog_repository import reciprocal_rank_fusion
from evaluation_engine import (
    GoldRankingCase,
    evidence_state_accuracy,
    hard_constraint_violation_rate,
    recall_at_k,
)


def test_recall_at_k_scores_versioned_gold_cases() -> None:
    cases = [
        GoldRankingCase(
            id="download-paper",
            relevant_ids=["paper.download"],
            ranked_ids=["paper.search", "paper.download", "paper.analyze"],
        ),
        GoldRankingCase(
            id="analyze-paper",
            relevant_ids=["paper.analyze"],
            ranked_ids=["paper.analyze", "paper.search"],
        ),
    ]

    assert recall_at_k(cases, k=3) == 1.0
    assert recall_at_k(cases, k=1) == 0.5


def test_hard_constraint_violation_rate_counts_any_forbidden_result() -> None:
    assert hard_constraint_violation_rate(
        ranked_results=[["safe"], ["safe", "forbidden"]],
        forbidden_ids=[set(), {"forbidden"}],
    ) == 0.5


def test_evidence_state_accuracy_requires_exact_deterministic_labels() -> None:
    assert evidence_state_accuracy(
        expected=["verified", "delivered", "supported"],
        actual=["verified", "supported", "supported"],
    ) == 2 / 3


def test_reciprocal_rank_fusion_combines_lexical_vector_and_contract_channels() -> None:
    fused = reciprocal_rank_fusion(
        [
            ["lexical-first", "shared"],
            ["vector-first", "shared"],
            ["shared", "contract-only"],
        ]
    )

    assert fused[0] == "shared"
    assert set(fused) == {
        "lexical-first",
        "vector-first",
        "shared",
        "contract-only",
    }
