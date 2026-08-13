"""Evaluation gates and reports."""

from evaluation_engine.engine import EvaluationEngine
from evaluation_engine.lifecycle_metrics import (
    GoldRankingCase,
    evidence_state_accuracy,
    hard_constraint_violation_rate,
    recall_at_k,
)
from evaluation_engine.models import (
    EvaluationCase,
    EvaluationGatePolicy,
    EvaluationKind,
    EvaluationOutcome,
    EvaluationReport,
    Severity,
)
from evaluation_engine.v5_offline import (
    OfflineCaseResult,
    OfflineEvaluationPolicy,
    OfflineEvaluationReport,
    OfflineEvaluationRequest,
    run_offline_evaluation,
)

__all__ = [
    "EvaluationCase",
    "EvaluationEngine",
    "EvaluationGatePolicy",
    "EvaluationKind",
    "EvaluationOutcome",
    "EvaluationReport",
    "GoldRankingCase",
    "OfflineCaseResult",
    "OfflineEvaluationPolicy",
    "OfflineEvaluationReport",
    "OfflineEvaluationRequest",
    "Severity",
    "evidence_state_accuracy",
    "hard_constraint_violation_rate",
    "recall_at_k",
    "run_offline_evaluation",
]
