"""The single legal V5 ActionExecution transition table."""

from agent_contracts import ActionExecutionStatus


class ActionTransitionError(ValueError):
    pass


LEGAL_TRANSITIONS: dict[ActionExecutionStatus, frozenset[ActionExecutionStatus]] = {
    ActionExecutionStatus.PENDING: frozenset(
        {ActionExecutionStatus.RESOLVING, ActionExecutionStatus.CANCELLED}
    ),
    ActionExecutionStatus.RESOLVING: frozenset(
        {
            ActionExecutionStatus.RUNNING,
            ActionExecutionStatus.WAITING_FOR_HUMAN,
            ActionExecutionStatus.FAILED,
            ActionExecutionStatus.CANCELLED,
        }
    ),
    ActionExecutionStatus.RUNNING: frozenset(
        {
            ActionExecutionStatus.WAITING_FOR_HUMAN,
            ActionExecutionStatus.VALIDATING,
            ActionExecutionStatus.FAILED,
            ActionExecutionStatus.CANCELLED,
        }
    ),
    ActionExecutionStatus.WAITING_FOR_HUMAN: frozenset(
        {
            ActionExecutionStatus.VALIDATING,
            ActionExecutionStatus.ESCALATED,
            ActionExecutionStatus.CANCELLED,
        }
    ),
    ActionExecutionStatus.VALIDATING: frozenset(
        {
            ActionExecutionStatus.COMPLETED,
            ActionExecutionStatus.NEEDS_REVISION,
            ActionExecutionStatus.FAILED,
        }
    ),
    ActionExecutionStatus.NEEDS_REVISION: frozenset(
        {
            ActionExecutionStatus.WAITING_FOR_HUMAN,
            ActionExecutionStatus.ESCALATED,
            ActionExecutionStatus.CANCELLED,
        }
    ),
    ActionExecutionStatus.COMPLETED: frozenset(),
    ActionExecutionStatus.FAILED: frozenset(),
    ActionExecutionStatus.ESCALATED: frozenset(),
    ActionExecutionStatus.CANCELLED: frozenset(),
}


def assert_transition(
    source: ActionExecutionStatus, target: ActionExecutionStatus
) -> None:
    if target not in LEGAL_TRANSITIONS[source]:
        raise ActionTransitionError(
            f"illegal ActionExecution transition: {source.value} -> {target.value}"
        )
