from datetime import UTC, datetime

import pytest
from runtime_api.v5_runtime.automatic_execution import OutputValidation
from runtime_api.v5_runtime.governance import GovernanceEvaluator
from runtime_api.v5_runtime.shadow import ShadowExecutor
from runtime_api.v5_runtime.shadow_scheduler import (
    MemoryShadowEvaluationSink,
    ShadowCandidateJob,
    ShadowReconciler,
)

from backend.tests.unit.test_v5_automatic_execution import (
    ResultInvoker,
    _action,
    _context,
    _locked,
    _plan,
    _resources,
)

NOW = datetime(2026, 8, 12, tzinfo=UTC)


@pytest.mark.asyncio
async def test_shadow_wrong_output_cannot_affect_authoritative_action() -> None:
    request, success = _locked()
    authoritative = {"decision": "human-approved"}
    shadow_output = {"decision": "machine-rejected"}
    success = success.model_copy(
        update={"output": shadow_output, "output_sha256": None}
    )
    action = _action(request).model_copy(
        update={
            "status": "COMPLETED",
            "version": 5,
            "standard_output": authoritative,
            "validation_result": {"accepted": True, "errors": []},
        }
    )
    before = action.model_copy(deep=True)
    report = await ShadowExecutor(
        governance=GovernanceEvaluator(),
        provider_client=ResultInvoker([success]),
        clock=lambda: NOW,
    ).evaluate(
        action,
        _plan(request),
        authoritative_output=authoritative,
        release_ref=request.release_ref,
        resources=_resources(request),
        governance_context=lambda _: _context(request),
        validate_output=lambda output: OutputValidation(True, output),
    )
    assert report.affected_business_result is False
    assert report.exact_match is False
    assert report.requests[0].idempotency_key.startswith("shadow:")
    assert action == before
    assert action.standard_output == authoritative


@pytest.mark.asyncio
async def test_shadow_policy_denial_invokes_nothing_and_keeps_action_unchanged() -> None:
    request, success = _locked()
    authoritative = {"decision": "human-approved"}
    action = _action(request).model_copy(
        update={"status": "COMPLETED", "version": 5, "standard_output": authoritative}
    )
    invoker = ResultInvoker([success])
    report = await ShadowExecutor(
        governance=GovernanceEvaluator(),
        provider_client=invoker,
        clock=lambda: NOW,
    ).evaluate(
        action,
        _plan(request),
        authoritative_output=authoritative,
        release_ref=request.release_ref,
        resources=_resources(request),
        governance_context=lambda _: _context(request, permission=False),
        validate_output=lambda output: OutputValidation(True, output),
    )
    assert report.affected_business_result is False
    assert report.requests == ()
    assert report.invocations == ()
    assert invoker.requests == []


@pytest.mark.asyncio
async def test_shadow_reconciliation_is_restart_safe_and_business_state_free() -> None:
    request, success = _locked()
    authoritative = {"decision": "human-approved"}
    action = _action(request).model_copy(
        update={"status": "COMPLETED", "version": 5, "standard_output": authoritative}
    )
    before = action.model_copy(deep=True)
    invoker = ResultInvoker([success])
    sink = MemoryShadowEvaluationSink()
    reconciler = ShadowReconciler(
        ShadowExecutor(
            governance=GovernanceEvaluator(),
            provider_client=invoker,
            clock=lambda: NOW,
        ),
        sink,
    )
    job = ShadowCandidateJob(
        action=action,
        plan=_plan(request),
        release_ref=request.release_ref,
        resources=_resources(request),
        governance_context=lambda _: _context(request),
        validate_output=lambda output: OutputValidation(True, output),
    )
    first = await reconciler.reconcile([job])
    replay = await reconciler.reconcile([job])
    assert first.evaluated == (job.idempotency_key,)
    assert replay.replayed == (job.idempotency_key,)
    assert len(invoker.requests) == 1
    assert sink.reports[job.idempotency_key].affected_business_result is False
    assert action == before
