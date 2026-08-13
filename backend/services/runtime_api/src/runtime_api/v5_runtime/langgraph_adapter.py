"""LangGraph top-level adapter over the independent V5 domain coordinator.

LangGraph owns only the outer execution boundary. All Action, Human Task,
validation, governance, and checkpoint transitions remain in the deterministic
domain engine and are durably committed by ``V5RuntimeRepository``.
"""

from __future__ import annotations

from typing import Protocol, TypedDict
from uuid import UUID

from agent_contracts import WorkflowRunV5View
from langgraph.graph import END, START, StateGraph


class V5DomainCoordinator(Protocol):
    def advance_domain(self, run_id: UUID) -> WorkflowRunV5View: ...

    def require_run(self, run_id: UUID) -> WorkflowRunV5View: ...


class _AdapterState(TypedDict):
    run_id: str
    status: str
    version: int


class V5LangGraphRuntimeAdapter:
    """Invoke one idempotent V5 domain-coordinator step through LangGraph."""

    def __init__(self, coordinator: V5DomainCoordinator) -> None:
        self.coordinator = coordinator
        graph: StateGraph[_AdapterState] = StateGraph(_AdapterState)
        graph.add_node("v5_domain_coordinator", self._coordinate)
        graph.add_edge(START, "v5_domain_coordinator")
        graph.add_edge("v5_domain_coordinator", END)
        self.compiled = graph.compile()

    def advance(self, run_id: UUID) -> WorkflowRunV5View:
        current = self.coordinator.require_run(run_id)
        self.compiled.invoke(
            {
                "run_id": str(run_id),
                "status": str(current.status),
                "version": current.version,
            },
            config={"configurable": {"thread_id": str(run_id)}},
        )
        return self.coordinator.require_run(run_id)

    def _coordinate(self, state: _AdapterState) -> _AdapterState:
        run = self.coordinator.advance_domain(UUID(state["run_id"]))
        return {
            "run_id": str(run.id),
            "status": str(run.status),
            "version": run.version,
        }
