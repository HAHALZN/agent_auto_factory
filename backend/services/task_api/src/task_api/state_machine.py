from agent_contracts import AlgorithmTaskStatus, BusinessTaskStatus

TERMINAL_BUSINESS_STATUSES = frozenset(
    {
        BusinessTaskStatus.SUCCEEDED,
        BusinessTaskStatus.FAILED,
        BusinessTaskStatus.CANCELLED,
    }
)

ALLOWED_BUSINESS_TRANSITIONS: dict[BusinessTaskStatus, frozenset[BusinessTaskStatus]] = {
    BusinessTaskStatus.CREATED: frozenset(
        {BusinessTaskStatus.SUBMITTING, BusinessTaskStatus.CANCELLED}
    ),
    BusinessTaskStatus.SUBMITTING: frozenset(
        {
            BusinessTaskStatus.PROCESSING,
            BusinessTaskStatus.FAILED,
            BusinessTaskStatus.CANCELLED,
        }
    ),
    BusinessTaskStatus.PROCESSING: frozenset(
        {
            BusinessTaskStatus.SUCCEEDED,
            BusinessTaskStatus.FAILED,
            BusinessTaskStatus.CANCELLED,
        }
    ),
    BusinessTaskStatus.SUCCEEDED: frozenset(),
    BusinessTaskStatus.FAILED: frozenset({BusinessTaskStatus.SUBMITTING}),
    BusinessTaskStatus.CANCELLED: frozenset({BusinessTaskStatus.SUBMITTING}),
}


def map_algorithm_status(status: AlgorithmTaskStatus) -> BusinessTaskStatus:
    if status in {
        AlgorithmTaskStatus.QUEUED,
        AlgorithmTaskStatus.RUNNING,
        AlgorithmTaskStatus.RETRYING,
    }:
        return BusinessTaskStatus.PROCESSING
    if status is AlgorithmTaskStatus.SUCCEEDED:
        return BusinessTaskStatus.SUCCEEDED
    if status in {AlgorithmTaskStatus.FAILED, AlgorithmTaskStatus.TIMEOUT}:
        return BusinessTaskStatus.FAILED
    return BusinessTaskStatus.CANCELLED


def can_transition(
    current: BusinessTaskStatus,
    target: BusinessTaskStatus,
) -> bool:
    return current is target or target in ALLOWED_BUSINESS_TRANSITIONS[current]
