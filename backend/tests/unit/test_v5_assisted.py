from datetime import UTC, datetime

import pytest
from runtime_api.v5_runtime.assisted import AssistedSuggestionExecutor
from runtime_api.v5_runtime.automatic_execution import OutputValidation
from runtime_api.v5_runtime.governance import GovernanceEvaluator

from backend.tests.unit.test_v5_automatic_execution import (
    ResultInvoker,
    _action,
    _context,
    _locked,
    _plan,
    _resources,
)

NOW = datetime(2026, 8, 12, tzinfo=UTC)


def _assisted_action(request):  # type: ignore[no-untyped-def]
    return _action(request).model_copy(
        update={
            "strategy": "HUMAN_ASSISTED",
            "status": "WAITING_FOR_HUMAN",
            "version": 3,
        }
    )


def _assisted_plan(request):  # type: ignore[no-untyped-def]
    return _plan(request).model_copy(update={"strategy": "HUMAN_ASSISTED"})


@pytest.mark.asyncio
async def test_assisted_provider_attaches_non_authoritative_suggestion_only() -> None:
    request, success = _locked()
    action = _assisted_action(request)
    result = await AssistedSuggestionExecutor(
        governance=GovernanceEvaluator(),
        provider_client=ResultInvoker([success]),
        clock=lambda: NOW,
    ).execute(
        action,
        _assisted_plan(request),
        release_ref=request.release_ref,
        resources=_resources(request),
        governance_context=lambda _: _context(request),
        validate_output=lambda output: OutputValidation(True, output),
    )
    assert result.assistance["status"] == "READY"
    assert result.assistance["suggestion"] == success.output
    assert result.assistance["responsible_party"] == "HUMAN"
    assert action.status == "WAITING_FOR_HUMAN"
    assert action.standard_output is None
    assert result.requests[0].idempotency_key.startswith("assisted:")


@pytest.mark.asyncio
async def test_assisted_policy_denial_returns_no_suggestion_and_never_fallbacks() -> None:
    request, success = _locked()
    action = _assisted_action(request)
    result = await AssistedSuggestionExecutor(
        governance=GovernanceEvaluator(),
        provider_client=ResultInvoker([success]),
        clock=lambda: NOW,
    ).execute(
        action,
        _assisted_plan(request),
        release_ref=request.release_ref,
        resources=_resources(request),
        governance_context=lambda _: _context(request, permission=False),
        validate_output=lambda output: OutputValidation(True, output),
    )
    assert result.assistance["status"] == "POLICY_BLOCKED"
    assert result.assistance["suggestion"] is None
    assert result.invocations == ()
    assert action.status == "WAITING_FOR_HUMAN"
