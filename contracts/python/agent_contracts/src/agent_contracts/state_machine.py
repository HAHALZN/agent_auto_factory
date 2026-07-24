from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Generic, TypeVar

from agent_contracts.enums import BuildStatus, RequirementStatus, RunStatus

StateT = TypeVar("StateT", bound=StrEnum)


class InvalidTransition(ValueError):
    pass


class StateMachine(Generic[StateT]):
    def __init__(self, transitions: Mapping[StateT, set[StateT]]) -> None:
        self._transitions = {state: frozenset(targets) for state, targets in transitions.items()}

    def can_transition(self, current: StateT, target: StateT) -> bool:
        return target in self._transitions.get(current, frozenset())

    def require_transition(self, current: StateT, target: StateT) -> None:
        if not self.can_transition(current, target):
            raise InvalidTransition(f"invalid transition: {current} -> {target}")


REQUIREMENT_STATE_MACHINE = StateMachine(
    {
        RequirementStatus.DRAFT: {RequirementStatus.ANALYZING, RequirementStatus.ARCHIVED},
        RequirementStatus.ANALYZING: {
            RequirementStatus.ANALYZED,
            RequirementStatus.ANALYSIS_FAILED,
        },
        RequirementStatus.ANALYSIS_FAILED: {
            RequirementStatus.ANALYZING,
            RequirementStatus.ARCHIVED,
        },
        RequirementStatus.ANALYZED: {
            RequirementStatus.ANALYZING,
            RequirementStatus.CONFIRMED,
            RequirementStatus.ARCHIVED,
        },
        RequirementStatus.CONFIRMED: {RequirementStatus.ARCHIVED},
    }
)

BUILD_STATE_MACHINE = StateMachine(
    {
        BuildStatus.DRAFT: {
            BuildStatus.PLANNING,
            BuildStatus.NEEDS_INPUT,
            BuildStatus.GENERATED,
            BuildStatus.CANCELLED,
        },
        BuildStatus.PLANNING: {
            BuildStatus.NEEDS_INPUT,
            BuildStatus.NEEDS_CAPABILITY,
            BuildStatus.GENERATED,
            BuildStatus.CANCELLED,
        },
        BuildStatus.NEEDS_INPUT: {
            BuildStatus.PLANNING,
            BuildStatus.GENERATED,
            BuildStatus.CANCELLED,
        },
        BuildStatus.NEEDS_CAPABILITY: {BuildStatus.PLANNING, BuildStatus.CANCELLED},
        BuildStatus.GENERATED: {
            BuildStatus.PLANNING,
            BuildStatus.NEEDS_INPUT,
            BuildStatus.EVALUATING,
            BuildStatus.CANCELLED,
        },
        BuildStatus.EVALUATING: {
            BuildStatus.EVALUATION_FAILED,
            BuildStatus.READY_FOR_REVIEW,
            BuildStatus.CANCELLED,
        },
        BuildStatus.EVALUATION_FAILED: {BuildStatus.GENERATED, BuildStatus.CANCELLED},
        BuildStatus.READY_FOR_REVIEW: {BuildStatus.IN_REVIEW, BuildStatus.CANCELLED},
        BuildStatus.IN_REVIEW: {
            BuildStatus.CHANGES_REQUESTED,
            BuildStatus.APPROVED,
            BuildStatus.CANCELLED,
        },
        BuildStatus.CHANGES_REQUESTED: {BuildStatus.GENERATED, BuildStatus.CANCELLED},
        BuildStatus.APPROVED: {BuildStatus.PUBLISHED, BuildStatus.CANCELLED},
    }
)

RUN_STATE_MACHINE = StateMachine(
    {
        RunStatus.QUEUED: {RunStatus.RUNNING, RunStatus.CANCELLED},
        RunStatus.RUNNING: {
            RunStatus.WAITING_APPROVAL,
            RunStatus.SUCCEEDED,
            RunStatus.FAILED,
            RunStatus.TIMED_OUT,
            RunStatus.CANCELLING,
        },
        RunStatus.WAITING_APPROVAL: {
            RunStatus.RUNNING,
            RunStatus.FAILED,
            RunStatus.TIMED_OUT,
            RunStatus.CANCELLING,
        },
        RunStatus.CANCELLING: {RunStatus.CANCELLED, RunStatus.FAILED},
    }
)
