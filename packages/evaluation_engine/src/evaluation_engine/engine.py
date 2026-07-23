from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable

from evaluation_engine.models import (
    EvaluationCase,
    EvaluationGatePolicy,
    EvaluationKind,
    EvaluationOutcome,
    EvaluationReport,
)

CaseExecutor = Callable[[EvaluationCase], Awaitable[EvaluationOutcome]]


class EvaluationEngine:
    def __init__(self, policy: EvaluationGatePolicy | None = None) -> None:
        self.policy = policy or EvaluationGatePolicy()

    async def evaluate(
        self,
        cases: Iterable[EvaluationCase],
        executor: CaseExecutor,
        *,
        max_cost_usd: float | None = None,
        max_latency_seconds: float | None = None,
    ) -> EvaluationReport:
        outcomes = [await executor(case) for case in cases]
        return self.build_report(
            outcomes,
            max_cost_usd=max_cost_usd,
            max_latency_seconds=max_latency_seconds,
        )

    def build_report(
        self,
        outcomes: list[EvaluationOutcome],
        *,
        max_cost_usd: float | None = None,
        max_latency_seconds: float | None = None,
    ) -> EvaluationReport:
        by_kind: dict[EvaluationKind, list[EvaluationOutcome]] = defaultdict(list)
        for outcome in outcomes:
            by_kind[outcome.kind].append(outcome)
        rates = {
            kind.value: _pass_rate(category_outcomes)
            for kind, category_outcomes in by_kind.items()
        }
        overall_rate = _pass_rate(outcomes)
        gate_failures: list[str] = []
        thresholds = {
            EvaluationKind.CONTRACT: self.policy.contract_pass_rate,
            EvaluationKind.SAFETY: self.policy.safety_pass_rate,
            EvaluationKind.BUSINESS_CORE: self.policy.business_core_pass_rate,
            EvaluationKind.DETERMINISTIC_REGRESSION: (
                self.policy.deterministic_regression_pass_rate
            ),
        }
        for kind, threshold in thresholds.items():
            if kind in by_kind and rates[kind.value] < threshold:
                gate_failures.append(
                    f"{kind.value} pass rate {rates[kind.value]:.3f} is below {threshold:.3f}"
                )
        if overall_rate < self.policy.overall_pass_rate:
            gate_failures.append(
                f"overall pass rate {overall_rate:.3f} is below {self.policy.overall_pass_rate:.3f}"
            )
        for outcome in outcomes:
            if not outcome.passed and outcome.severity in self.policy.block_severities:
                gate_failures.append(
                    f"blocking {outcome.severity.value} failure in {outcome.case_id}"
                )

        total_cost = sum(outcome.metrics.get("cost_usd", 0) for outcome in outcomes)
        maximum_latency = max(
            (outcome.metrics.get("latency_seconds", 0) for outcome in outcomes), default=0
        )
        if max_cost_usd is not None and total_cost > max_cost_usd:
            gate_failures.append(f"cost {total_cost:.6f} exceeds budget {max_cost_usd:.6f}")
        if max_latency_seconds is not None and maximum_latency > max_latency_seconds:
            gate_failures.append(
                f"latency {maximum_latency:.3f}s exceeds budget {max_latency_seconds:.3f}s"
            )

        return EvaluationReport(
            passed=not gate_failures,
            total_cases=len(outcomes),
            passed_cases=sum(outcome.passed for outcome in outcomes),
            pass_rate=overall_rate,
            category_pass_rates=rates,
            gate_failures=gate_failures,
            outcomes=outcomes,
            total_cost_usd=total_cost,
            max_latency_seconds=maximum_latency,
        )


def _pass_rate(outcomes: list[EvaluationOutcome]) -> float:
    return sum(outcome.passed for outcome in outcomes) / len(outcomes) if outcomes else 1.0
