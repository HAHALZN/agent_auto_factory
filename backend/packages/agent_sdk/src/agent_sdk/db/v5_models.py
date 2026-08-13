"""Frozen V5 Control and Runtime persistence skeletons.

The JSON columns in this module are wire-contract envelopes.  Domain services
validate them with ``agent_contracts`` before persistence; the ORM deliberately
contains no workflow, resolver, or runtime behavior.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from agent_sdk.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class _WorkspaceMixin:
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class WorkflowBuildCandidateRecordV5(
    Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin
):
    __tablename__ = "workflow_build_candidates_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "workflow_revision_id",
            "candidate_version",
            name="uq_v5_build_candidate_revision_version",
        ),
        UniqueConstraint(
            "workspace_id", "content_hash", name="uq_v5_build_candidate_content_hash"
        ),
        Index("ix_v5_build_candidate_workspace_status", "workspace_id", "status"),
        {"schema": "control"},
    )
    workflow_revision_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    workflow_revision_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    confirmed_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExecutionBindingProposalRecordV5(
    Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin
):
    __tablename__ = "execution_binding_proposals_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "build_candidate_id",
            "action_id",
            "proposal_version",
            name="uq_v5_binding_proposal_action_version",
        ),
        Index("ix_v5_binding_proposal_workspace_status", "workspace_id", "status"),
        {"schema": "control"},
    )
    build_candidate_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.workflow_build_candidates_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    stage_id: Mapped[str] = mapped_column(String(300), nullable=False)
    action_id: Mapped[str] = mapped_column(String(300), nullable=False)
    proposal_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    proposal: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    confirmed_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExecutionBindingRecordV5(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "execution_bindings_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "build_candidate_id",
            "action_id",
            "version",
            name="uq_v5_execution_binding_action_version",
        ),
        Index("ix_v5_execution_binding_workspace_action", "workspace_id", "action_id"),
        {"schema": "control"},
    )
    build_candidate_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.workflow_build_candidates_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    stage_id: Mapped[str] = mapped_column(String(300), nullable=False)
    action_id: Mapped[str] = mapped_column(String(300), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    strategy: Mapped[str] = mapped_column(String(40), nullable=False)
    binding: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class HumanProviderTemplateRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "human_provider_templates_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "template_key", "version", name="uq_v5_human_template_version"
        ),
        Index("ix_v5_human_template_workspace_status", "workspace_id", "status"),
        {"schema": "control"},
    )
    template_key: Mapped[str] = mapped_column(String(300), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    action_contract_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    template: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class CapabilityDefinitionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "capability_definitions_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "capability_key",
            "version",
            name="uq_v5_capability_definition_version",
        ),
        Index("ix_v5_capability_definition_workspace_status", "workspace_id", "status"),
        {"schema": "control"},
    )
    capability_key: Mapped[str] = mapped_column(String(300), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class ProviderDefinitionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "provider_definitions_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "provider_key", "version", name="uq_v5_provider_definition_version"
        ),
        Index(
            "ix_v5_provider_definition_workspace_kind_status",
            "workspace_id",
            "kind",
            "status",
        ),
        {"schema": "control"},
    )
    provider_key: Mapped[str] = mapped_column(String(300), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class CapabilityProviderBindingRecord(
    Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin
):
    __tablename__ = "capability_provider_bindings_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "binding_key", "version", name="uq_v5_capability_binding_version"
        ),
        Index("ix_v5_capability_binding_workspace_status", "workspace_id", "status"),
        {"schema": "control"},
    )
    binding_key: Mapped[str] = mapped_column(String(300), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    capability_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    provider_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    binding: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class ProviderExecutorRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "provider_executors_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "executor_key", "version", name="uq_v5_provider_executor_version"
        ),
        Index(
            "ix_v5_provider_executor_workspace_kind_status",
            "workspace_id",
            "kind",
            "status",
        ),
        {"schema": "control"},
    )
    executor_key: Mapped[str] = mapped_column(String(300), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    executor: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    config_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class CapabilityRequirementRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "capability_requirements_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "workflow_revision_id",
            "action_id",
            "version",
            name="uq_v5_capability_requirement_action_version",
        ),
        Index("ix_v5_capability_requirement_workspace_action", "workspace_id", "action_id"),
        {"schema": "control"},
    )
    workflow_revision_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    stage_id: Mapped[str] = mapped_column(String(300), nullable=False)
    action_id: Mapped[str] = mapped_column(String(300), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    requirement: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class CapabilityGapRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "capability_gaps_v5"
    __table_args__ = (
        UniqueConstraint("workspace_id", "dedupe_key", name="uq_v5_capability_gap_dedupe"),
        Index(
            "ix_v5_capability_gap_workspace_status_priority",
            "workspace_id",
            "status",
            "priority",
        ),
        Index(
            "ix_v5_capability_gap_workspace_revision_action",
            "workspace_id",
            "workflow_revision_id",
            "action_id",
        ),
        {"schema": "control"},
    )
    dedupe_key: Mapped[str] = mapped_column(String(64), nullable=False)
    requirement_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.capability_requirements_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    workflow_revision_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    stage_id: Mapped[str] = mapped_column(String(300), nullable=False)
    action_id: Mapped[str] = mapped_column(String(300), nullable=False)
    resolution_outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    human_covered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    priority: Mapped[str] = mapped_column(String(20), nullable=False)
    owner_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    missing_reason: Mapped[str] = mapped_column(Text, nullable=False)
    expected_contract: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    constraints: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    resolution: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class ExecutionPlanSnapshotRecord(Base, UUIDPrimaryKeyMixin, _WorkspaceMixin):
    __tablename__ = "execution_plan_snapshots_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "workflow_revision_id",
            "build_candidate_id",
            "snapshot_version",
            name="uq_v5_snapshot_source_version",
        ),
        UniqueConstraint("workspace_id", "content_hash", name="uq_v5_snapshot_content_hash"),
        Index("ix_v5_snapshot_workspace_revision", "workspace_id", "workflow_revision_id"),
        {"schema": "control"},
    )
    workflow_revision_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    workflow_revision_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    build_candidate_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.workflow_build_candidates_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    build_candidate_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_version: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class WorkflowReleaseRecordV5(Base, UUIDPrimaryKeyMixin, _WorkspaceMixin):
    __tablename__ = "workflow_releases_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "workflow_revision_id", "version", name="uq_v5_release_version"
        ),
        UniqueConstraint("object_key", name="uq_v5_release_object_key"),
        Index("ix_v5_release_workspace_status", "workspace_id", "status"),
        {"schema": "control"},
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    workflow_revision_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    workflow_revision_version: Mapped[int] = mapped_column(Integer, nullable=False)
    workflow_revision_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    build_candidate_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.workflow_build_candidates_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    build_candidate_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    build_candidate_version: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.execution_plan_snapshots_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_version: Mapped[int] = mapped_column(Integer, nullable=False)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    manifest_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    package_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    object_key: Mapped[str] = mapped_column(String(1_000), nullable=False)
    compiler_version: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    published_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class WorkflowCompileJobRecordV5(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "workflow_compile_jobs_v5"
    __table_args__ = (
        UniqueConstraint("workspace_id", "idempotency_key", name="uq_v5_compile_job_idempotency"),
        Index(
            "ix_v5_compile_job_workspace_status_available",
            "workspace_id",
            "status",
            "available_at",
        ),
        Index("ix_v5_compile_job_workspace_lease", "workspace_id", "lease_expires_at"),
        {"schema": "control"},
    )
    build_candidate_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.workflow_build_candidates_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    build_candidate_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    build_candidate_version: Mapped[int] = mapped_column(Integer, nullable=False)
    workflow_revision_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    workflow_revision_version: Mapped[int] = mapped_column(Integer, nullable=False)
    workflow_revision_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_version: Mapped[int] = mapped_column(Integer, nullable=False)
    compiler_version: Mapped[str] = mapped_column(String(100), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_by: Mapped[str | None] = mapped_column(String(200))
    result_release_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    requested_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class RegistryLifecycleEventRecord(Base, UUIDPrimaryKeyMixin, _WorkspaceMixin):
    __tablename__ = "registry_lifecycle_events_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "resource_type",
            "resource_id",
            "resource_version",
            "sequence",
            name="uq_v5_registry_event_sequence",
        ),
        UniqueConstraint("workspace_id", "source_event_id", name="uq_v5_registry_source_event"),
        Index(
            "ix_v5_registry_event_workspace_type_time",
            "workspace_id",
            "resource_type",
            "occurred_at",
        ),
        {"schema": "control"},
    )
    resource_type: Mapped[str] = mapped_column(String(30), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(300), nullable=False)
    resource_version: Mapped[int] = mapped_column(Integer, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    source_event_id: Mapped[str] = mapped_column(String(300), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RegistryImportRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "registry_imports_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "bundle_id", "bundle_version", name="uq_v5_registry_import_bundle"
        ),
        UniqueConstraint(
            "workspace_id", "idempotency_key", name="uq_v5_registry_import_idempotency"
        ),
        Index("ix_v5_registry_import_workspace_status", "workspace_id", "status"),
        {"schema": "control"},
    )
    bundle_id: Mapped[str] = mapped_column(String(300), nullable=False)
    bundle_version: Mapped[int] = mapped_column(Integer, nullable=False)
    bundle_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    resource_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(300), nullable=False)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    imported_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class WorkflowRunV5Record(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "workflow_runs_v5"
    __table_args__ = (
        UniqueConstraint("workspace_id", "idempotency_key", name="uq_v5_run_idempotency"),
        UniqueConstraint("workspace_id", "trace_id", name="uq_v5_run_trace"),
        Index("ix_v5_run_workspace_status", "workspace_id", "status"),
        {"schema": "runtime"},
    )
    release_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.workflow_releases_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    snapshot_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("control.execution_plan_snapshots_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    idempotency_key: Mapped[str] = mapped_column(String(300), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(300), nullable=False)
    created_by: Mapped[str] = mapped_column(String(500), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkflowRunQueueV5Record(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "workflow_run_queue_v5"
    __table_args__ = (
        UniqueConstraint("workspace_id", "run_id", name="uq_v5_run_queue_run"),
        Index(
            "ix_v5_run_queue_workspace_available_lease",
            "workspace_id",
            "available_at",
            "lease_expires_at",
        ),
        {"schema": "runtime"},
    )
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.workflow_runs_v5.id", ondelete="CASCADE"),
        nullable=False,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_by: Mapped[str | None] = mapped_column(String(200))


class ActionExecutionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "action_executions_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "run_id",
            "stage_id",
            "action_id",
            "attempt",
            name="uq_v5_action_execution_attempt",
        ),
        Index(
            "ix_v5_action_execution_workspace_run_status",
            "workspace_id",
            "run_id",
            "status",
        ),
        {"schema": "runtime"},
    )
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.workflow_runs_v5.id", ondelete="CASCADE"),
        nullable=False,
    )
    stage_id: Mapped[str] = mapped_column(String(300), nullable=False)
    action_id: Mapped[str] = mapped_column(String(300), nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    strategy: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    standard_output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    validation_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class GovernanceDecisionRecord(Base, UUIDPrimaryKeyMixin, _WorkspaceMixin):
    __tablename__ = "governance_decisions_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "action_execution_id",
            "candidate_index",
            "content_sha256",
            name="uq_v5_governance_decision_candidate",
        ),
        Index("ix_v5_governance_workspace_outcome", "workspace_id", "outcome"),
        {"schema": "runtime"},
    )
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.workflow_runs_v5.id", ondelete="CASCADE"),
        nullable=False,
    )
    action_execution_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.action_executions_v5.id", ondelete="CASCADE"),
        nullable=False,
    )
    candidate_index: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    decision: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    policy_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class InvocationRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "invocations_v5"
    __table_args__ = (
        UniqueConstraint("workspace_id", "idempotency_key", name="uq_v5_invocation_idempotency"),
        Index(
            "ix_v5_invocation_workspace_action_status",
            "workspace_id",
            "action_execution_id",
            "status",
        ),
        Index(
            "ix_v5_invocation_workspace_available_lease",
            "workspace_id",
            "available_at",
            "lease_expires_at",
        ),
        {"schema": "runtime"},
    )
    action_execution_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.action_executions_v5.id", ondelete="CASCADE"),
        nullable=False,
    )
    candidate_index: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    provider_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    executor_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    governance_decision_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.governance_decisions_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    idempotency_key: Mapped[str] = mapped_column(String(300), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    request: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    result_sha256: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_by: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HumanTaskV5Record(Base, UUIDPrimaryKeyMixin, TimestampMixin, _WorkspaceMixin):
    __tablename__ = "human_tasks_v5"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'ACTION_WORK' AND action_id IS NOT NULL AND gate_id IS NULL) OR "
            "(kind = 'GATE_DECISION' AND action_id IS NULL AND gate_id IS NOT NULL)",
            name="human_task_v5_exactly_one_target",
        ),
        Index(
            "uq_v5_human_task_target_version",
            "workspace_id",
            "run_id",
            "stage_id",
            text("coalesce(action_id, gate_id)"),
            "version",
            unique=True,
        ),
        Index(
            "ix_v5_human_task_workspace_status_assignee",
            "workspace_id",
            "status",
            "assigned_to",
        ),
        {"schema": "runtime"},
    )
    action_execution_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.action_executions_v5.id", ondelete="CASCADE"),
    )
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.workflow_runs_v5.id", ondelete="CASCADE"),
        nullable=False,
    )
    stage_id: Mapped[str] = mapped_column(String(300), nullable=False)
    action_id: Mapped[str | None] = mapped_column(String(300))
    gate_id: Mapped[str | None] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    template_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    request: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    submission: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    validation_errors: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    assigned_to: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    claimed_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    escalation_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class HumanTaskSubmissionRecord(Base, UUIDPrimaryKeyMixin, _WorkspaceMixin):
    __tablename__ = "human_task_submissions_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "human_task_id",
            "submission_id",
            name="uq_v5_human_task_submission_id",
        ),
        Index(
            "ix_v5_human_task_submission_workspace_task_time",
            "workspace_id",
            "human_task_id",
            "created_at",
        ),
        {"schema": "runtime"},
    )
    human_task_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.human_tasks_v5.id", ondelete="CASCADE"),
        nullable=False,
    )
    submission_id: Mapped[str] = mapped_column(String(300), nullable=False)
    expected_task_version: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    submission: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    validation_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    result_task: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class StageCheckpointRecord(Base, UUIDPrimaryKeyMixin, _WorkspaceMixin):
    __tablename__ = "stage_checkpoints_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "run_id", "stage_id", "sequence", name="uq_v5_stage_checkpoint"
        ),
        Index("ix_v5_stage_checkpoint_workspace_run", "workspace_id", "run_id"),
        {"schema": "runtime"},
    )
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("runtime.workflow_runs_v5.id", ondelete="CASCADE"),
        nullable=False,
    )
    stage_id: Mapped[str] = mapped_column(String(300), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    output_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    validator_result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RuntimeEventV5Record(Base, UUIDPrimaryKeyMixin, _WorkspaceMixin):
    __tablename__ = "runtime_events_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "aggregate_type",
            "aggregate_id",
            "sequence",
            name="uq_v5_runtime_event_sequence",
        ),
        UniqueConstraint(
            "workspace_id", "run_id", "source_event_id", name="uq_v5_runtime_source_event"
        ),
        Index(
            "ix_v5_runtime_event_workspace_run_name_sequence",
            "workspace_id",
            "run_id",
            "event_name",
            "sequence",
        ),
        {"schema": "runtime"},
    )
    aggregate_type: Mapped[str] = mapped_column(String(50), nullable=False)
    aggregate_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    event_name: Mapped[str] = mapped_column(String(100), nullable=False)
    sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_event_id: Mapped[str] = mapped_column(String(300), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProcessCaptureEventRecord(Base, UUIDPrimaryKeyMixin, _WorkspaceMixin):
    __tablename__ = "process_capture_events_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "source_event_id", name="uq_v5_process_capture_source_event"
        ),
        UniqueConstraint(
            "workspace_id", "run_id", "sequence", name="uq_v5_process_capture_run_sequence"
        ),
        Index(
            "ix_v5_process_capture_workspace_name_time",
            "workspace_id",
            "event_name",
            "occurred_at",
        ),
        {"schema": "runtime"},
    )
    source_event_id: Mapped[str] = mapped_column(String(300), nullable=False)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    action_execution_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    event_name: Mapped[str] = mapped_column(String(100), nullable=False)
    sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    workflow_revision_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    stage_id: Mapped[str] = mapped_column(String(300), nullable=False)
    action_contract_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    human_template_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    binding_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    provider_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    snapshot_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    input_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    output_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    suggestion_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    human_edit_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    evidence_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    timing: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    validation_errors: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    revision_count: Mapped[int] = mapped_column(Integer, nullable=False)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    fallback_reason: Mapped[str | None] = mapped_column(Text)
    handoff: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    escalation: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    interruption: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    data_classification: Mapped[str] = mapped_column(String(30), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    consent_policy_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    redaction_policy_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    retention_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    dataset_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
