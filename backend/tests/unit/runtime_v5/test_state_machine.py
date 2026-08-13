import pytest
from agent_contracts import ActionExecutionStatus
from runtime_api.v5_runtime.state_machine import (
    LEGAL_TRANSITIONS,
    ActionTransitionError,
    assert_transition,
)


def test_transition_table_is_exhaustive_and_rejects_every_other_edge() -> None:
    assert set(LEGAL_TRANSITIONS) == set(ActionExecutionStatus)
    for source in ActionExecutionStatus:
        for target in ActionExecutionStatus:
            if target in LEGAL_TRANSITIONS[source]:
                assert_transition(source, target)
            else:
                with pytest.raises(ActionTransitionError):
                    assert_transition(source, target)
