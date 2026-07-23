from evaluation_engine import EvaluationEngine, EvaluationKind, EvaluationOutcome, Severity


def outcome(
    case_id: str,
    kind: EvaluationKind,
    *,
    passed: bool = True,
    severity: Severity = Severity.MEDIUM,
    cost: float = 0,
    latency: float = 0,
) -> EvaluationOutcome:
    return EvaluationOutcome(
        case_id=case_id,
        kind=kind,
        passed=passed,
        severity=severity,
        metrics={"cost_usd": cost, "latency_seconds": latency},
    )


def test_required_gate_is_one_hundred_percent() -> None:
    report = EvaluationEngine().build_report(
        [
            outcome("contract-1", EvaluationKind.CONTRACT),
            outcome("contract-2", EvaluationKind.CONTRACT, passed=False),
            outcome("business-1", EvaluationKind.BUSINESS),
        ]
    )
    assert report.passed is False
    assert any("contract pass rate" in failure for failure in report.gate_failures)


def test_high_severity_failure_always_blocks() -> None:
    outcomes = [outcome(f"business-{index}", EvaluationKind.BUSINESS) for index in range(20)]
    outcomes.append(
        outcome(
            "security-critical",
            EvaluationKind.BUSINESS,
            passed=False,
            severity=Severity.CRITICAL,
        )
    )
    report = EvaluationEngine().build_report(outcomes)
    assert report.pass_rate > 0.95
    assert report.passed is False
    assert any("critical" in failure for failure in report.gate_failures)


def test_budget_overrun_blocks() -> None:
    report = EvaluationEngine().build_report(
        [outcome("model", EvaluationKind.BUSINESS, cost=0.12, latency=3.0)],
        max_cost_usd=0.10,
        max_latency_seconds=2.0,
    )
    assert report.passed is False
    assert len(report.gate_failures) == 2
