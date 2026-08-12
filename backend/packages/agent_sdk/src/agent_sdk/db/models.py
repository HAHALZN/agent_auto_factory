"""Active V2 persistence models.

Legacy Builder, Proposal, Task and V1 Runtime tables live in
``legacy_models`` solely so historical Alembic revisions remain replayable.
Application services must import models only from this module.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from agent_sdk.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Organization(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "organizations"
    __table_args__ = {"schema": "platform"}
    name: Mapped[str] = mapped_column(String(200), nullable=False)


class Workspace(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "workspaces"
    __table_args__ = {"schema": "platform"}
    organization_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("platform.organizations.id"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)


class WorkspaceStagePolicyRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "workspace_stage_policies"
    __table_args__ = (UniqueConstraint("workspace_id"), {"schema": "control"})
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    policy: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class User(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("issuer", "subject"), {"schema": "platform"})
    issuer: Mapped[str] = mapped_column(String(500), nullable=False)
    subject: Mapped[str] = mapped_column(String(500), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320))


class Membership(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"), {"schema": "platform"})
    workspace_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("platform.workspaces.id"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("platform.users.id"),
        nullable=False,
    )
    roles: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)


class CapabilityPackageRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "capability_packages"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "package_id",
            "version",
            name="uq_capability_packages_workspace_package_version",
        ),
        {"schema": "control"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    package_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    package: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    registered_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class WorkflowReleaseRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "workflow_releases"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "graph_id",
            "version",
            name="uq_workflow_releases_workspace_graph_version",
        ),
        {"schema": "control"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    session_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    draft_id: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    graph_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    graph: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    capability_lock: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    package_lock: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    risk_decisions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    graph_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    package_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PUBLISHED", index=True)
    published_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class AgentRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agents"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "definition_id",
            name="uq_agents_workspace_definition",
        ),
        {"schema": "control"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    definition_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class AgentDraftRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agent_drafts"
    __table_args__ = ({"schema": "control"},)
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    agent_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class AgentDraftRevisionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agent_draft_revisions"
    __table_args__ = (
        UniqueConstraint("draft_id", "revision", name="uq_agent_draft_revisions_revision"),
        {"schema": "control"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    agent_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    draft_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.agent_drafts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    proposal: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    approved_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentCompileJobRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agent_compile_jobs"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_agent_compile_jobs_idempotency"),
        {"schema": "control"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    agent_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    draft_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    revision_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_version: Mapped[str] = mapped_column(String(50), nullable=False)
    compiler_version: Mapped[str] = mapped_column(String(50), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    claimed_by: Mapped[str | None] = mapped_column(String(200))
    result_version_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    requested_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class AgentVersionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agent_versions"
    __table_args__ = (
        UniqueConstraint(
            "agent_id",
            "version",
            name="uq_agent_versions_agent_version",
        ),
        {"schema": "control"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    agent_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    approved_revision_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    approved_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    package_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    compiler_version: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    published_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class AgentVersionScenarioRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agent_version_scenarios"
    __table_args__ = (
        UniqueConstraint(
            "agent_version_id",
            "scenario_id",
            name="uq_agent_version_scenarios_scenario",
        ),
        {"schema": "control"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    agent_version_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    scenario_id: Mapped[str] = mapped_column(String(200), nullable=False)
    scenario: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class AgentVersionWorkflowRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agent_version_workflows"
    __table_args__ = (
        UniqueConstraint(
            "agent_version_id",
            "workflow_id",
            name="uq_agent_version_workflows_workflow",
        ),
        {"schema": "control"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    agent_version_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    workflow_id: Mapped[str] = mapped_column(String(300), nullable=False)
    graph: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    execution_plan: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class AgentEvaluationReportRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agent_evaluation_reports"
    __table_args__ = ({"schema": "control"},)
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    agent_version_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    passed: Mapped[bool] = mapped_column(nullable=False, index=True)


class ProjectSolutionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "project_solutions"
    __table_args__ = ({"schema": "control"},)
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class ProjectSolutionRevisionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "project_solution_revisions"
    __table_args__ = (
        UniqueConstraint("solution_id", "revision", name="uq_project_solution_revision"),
        {"schema": "control"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    solution_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.project_solutions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    proposal: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    confirmed_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProjectReleaseRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "project_releases"
    __table_args__ = (
        UniqueConstraint(
            "solution_revision_id",
            name="uq_project_releases_solution_revision",
        ),
        {"schema": "control"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    solution_revision_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    base_agent_version_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    base_agent_version_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    project_diff: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    package_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    compiler_version: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    released_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class Artifact(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "artifacts"
    __table_args__ = {"schema": "runtime"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    object_key: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    content_type: Mapped[str] = mapped_column(String(200), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    sensitivity: Mapped[str] = mapped_column(String(30), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class WorkflowRunRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "workflow_runs"
    __table_args__ = {"schema": "runtime"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    release_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    graph_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    graph_version: Mapped[str] = mapped_column(String(50), nullable=False)
    entrypoint_id: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    trace_id: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    thread_id: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    latest_checkpoint_id: Mapped[str | None] = mapped_column(String(200), index=True)
    compiler_version: Mapped[str] = mapped_column(String(100), nullable=False, default="v3")
    execution_request: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    checkpoint: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    waiting_node_id: Mapped[str | None] = mapped_column(String(200))
    waiting_task_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.human_tasks.id", ondelete="SET NULL"),
        index=True,
    )
    created_by: Mapped[str] = mapped_column(String(500), nullable=False)


class HumanTaskRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "human_tasks"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "stage_id",
            "delegation_sequence",
            name="uq_runtime_human_tasks_run_stage_delegation",
        ),
        {"schema": "runtime"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    node_id: Mapped[str] = mapped_column(String(200), nullable=False)
    delegation_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    request: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    assigned_to: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)
    assigned_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    validation_errors: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class ConstrainedAgentProviderRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "constrained_agent_providers"
    __table_args__ = ({"schema": "control"},)
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    stage_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    specification: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    tool_allowlist: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    side_effect_class: Mapped[str] = mapped_column(String(30), nullable=False)
    approved_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HumanTaskEventRecord(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "human_task_events"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "sequence",
            name="uq_runtime_human_task_events_task_sequence",
        ),
        UniqueConstraint(
            "task_id",
            "source_event_id",
            name="uq_runtime_human_task_events_source",
        ),
        {"schema": "runtime"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    task_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.human_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    source_event_id: Mapped[str] = mapped_column(String(200), nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    actor_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class WorkflowRunQueueRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "workflow_run_queue"
    __table_args__ = (
        UniqueConstraint("run_id", name="uq_runtime_workflow_run_queue_run"),
        {"schema": "runtime"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    claimed_by: Mapped[str | None] = mapped_column(String(200))


class WorkflowRunEventRecord(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "workflow_run_events"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "sequence",
            name="uq_runtime_workflow_run_events_run_sequence",
        ),
        UniqueConstraint(
            "run_id",
            "source_event_id",
            name="uq_runtime_workflow_run_events_source",
        ),
        {"schema": "runtime"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.workflow_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    source_event_id: Mapped[str] = mapped_column(String(200), nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    node_id: Mapped[str | None] = mapped_column(String(200))
    capability_id: Mapped[str | None] = mapped_column(String(300))
    checkpoint_id: Mapped[str | None] = mapped_column(String(200), index=True)
    namespace: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    step: Mapped[int | None] = mapped_column(Integer)
    edge_id: Mapped[str | None] = mapped_column(String(200))
    task_id: Mapped[str | None] = mapped_column(String(200))
    attempt: Mapped[int | None] = mapped_column(Integer)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
