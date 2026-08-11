from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, StrictModel
from agent_contracts.v2 import WorkflowGraph, WorkflowNodeKind, WorkflowRunStatus
from agent_contracts.v4 import WorkflowGraphV4

GraphRunEventType = Literal[
    "run.queued",
    "run.started",
    "node.started",
    "node.succeeded",
    "node.failed",
    "node.interrupted",
    "edge.traversed",
    "checkpoint.created",
    "run.succeeded",
    "run.failed",
    "run.cancelled",
    "run.waiting_external",
    "stage.providers_resolved",
    "stage.provider_selected",
    "stage.provider_failed",
    "stage.delegation_required",
    "stage.succeeded",
]


class WorkflowGraphV3(WorkflowGraph):
    schema_version: Literal["workflow.graph.v3"] = "workflow.graph.v3"

    @model_validator(mode="after")
    def contains_business_stage(self) -> WorkflowGraphV3:
        if not any(node.kind is WorkflowNodeKind.BUSINESS_STAGE for node in self.nodes):
            raise ValueError("workflow.graph.v3 requires at least one business_stage node")
        return self


class GraphNodeRuntimeStatus(StrEnum):
    IDLE = "IDLE"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    INTERRUPTED = "INTERRUPTED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"


class GraphRunEvent(StrictModel):
    source_event_id: str
    sequence: int = Field(ge=1)
    run_id: str
    thread_id: str
    checkpoint_id: str | None = None
    namespace: str = ""
    step: int | None = Field(default=None, ge=0)
    type: GraphRunEventType
    node_id: str | None = None
    edge_id: str | None = None
    task_id: str | None = None
    attempt: int | None = Field(default=None, ge=1)
    status: WorkflowRunStatus
    payload: JsonObject = Field(default_factory=dict)
    occurred_at: datetime


class GraphRunEventsView(StrictModel):
    run_id: str
    after_sequence: int = Field(ge=0)
    events: list[GraphRunEvent] = Field(default_factory=list)
    next_sequence: int = Field(ge=0)
    terminal: bool = False


class GraphNodeTask(StrictModel):
    task_id: str
    attempt: int = Field(default=1, ge=1)
    status: GraphNodeRuntimeStatus
    checkpoint_id: str | None = None
    input: JsonObject = Field(default_factory=dict)
    output: JsonObject = Field(default_factory=dict)
    metrics: JsonObject = Field(default_factory=dict)
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class GraphNodeRuntime(StrictModel):
    node_id: str
    namespace: str = ""
    status: GraphNodeRuntimeStatus
    attempt_count: int = Field(default=0, ge=0)
    tasks: list[GraphNodeTask] = Field(default_factory=list)


class GraphEdgeRuntime(StrictModel):
    edge_id: str
    status: Literal["IDLE", "ACTIVE", "TRAVERSED", "FAILED"] = "IDLE"
    traversal_count: int = Field(default=0, ge=0)


class GraphInterrupt(StrictModel):
    interrupt_id: str
    node_id: str
    namespace: str = ""
    checkpoint_id: str | None = None
    value: JsonObject = Field(default_factory=dict)


class GraphTopologyView(StrictModel):
    run_id: str
    graph_sha256: str
    graph: WorkflowGraph | WorkflowGraphV4


class GraphRunSnapshotView(StrictModel):
    run_id: str
    thread_id: str
    status: WorkflowRunStatus
    latest_checkpoint_id: str | None = None
    nodes: list[GraphNodeRuntime] = Field(default_factory=list)
    edges: list[GraphEdgeRuntime] = Field(default_factory=list)
    interrupts: list[GraphInterrupt] = Field(default_factory=list)
    next_nodes: list[str] = Field(default_factory=list)


class GraphCheckpointSummary(StrictModel):
    checkpoint_id: str
    sequence: int = Field(ge=1)
    step: int = Field(ge=0)
    node_id: str | None = None
    namespace: str = ""
    created_at: datetime


class GraphCheckpointListView(StrictModel):
    run_id: str
    checkpoints: list[GraphCheckpointSummary] = Field(default_factory=list)


class GraphCheckpointStateView(StrictModel):
    run_id: str
    checkpoint_id: str
    values: JsonObject = Field(default_factory=dict)
    next_nodes: list[str] = Field(default_factory=list)
    redacted: bool = False


class ResumeGraphRunRequest(StrictModel):
    checkpoint_id: str | None = None
    interrupts: dict[str, object] = Field(min_length=1)
