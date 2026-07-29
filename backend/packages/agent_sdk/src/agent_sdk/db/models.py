from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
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
        PGUUID(as_uuid=True), ForeignKey("platform.organizations.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)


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
        PGUUID(as_uuid=True), ForeignKey("platform.workspaces.id"), nullable=False, index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("platform.users.id"), nullable=False
    )
    roles: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)


class CapabilityRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "capabilities"
    __table_args__ = (
        UniqueConstraint("capability_id", "version"),
        {"schema": "registry"},
    )
    workspace_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)
    capability_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    visibility: Mapped[str] = mapped_column(String(30), nullable=False)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class Requirement(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "requirements"
    __table_args__ = {"schema": "builder"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class RequirementVersionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "requirement_versions"
    __table_args__ = (
        UniqueConstraint("requirement_id", "version"),
        {"schema": "builder"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    requirement_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("builder.requirements.id"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    change_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class Build(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "builds"
    __table_args__ = {"schema": "builder"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    requirement_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    requirement_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    current_manifest_revision: Mapped[int | None] = mapped_column(Integer)
    current_blueprint_revision: Mapped[int | None] = mapped_column(Integer)
    construction_state: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {"phase": "PROPOSE_BLUEPRINT", "blueprint_revision": 0},
    )
    submitted_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    current_business_task_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))


class ManifestRevisionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "manifest_revisions"
    __table_args__ = (
        UniqueConstraint("build_id", "revision"),
        {"schema": "builder"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    build_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("builder.builds.id"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    layout: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {"nodes": []},
    )
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class BlueprintRevisionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "blueprint_revisions"
    __table_args__ = (
        UniqueConstraint("build_id", "revision"),
        {"schema": "builder"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    build_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("builder.builds.id"), nullable=False, index=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    blueprint: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class BlockSubgraphRevisionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "block_subgraph_revisions"
    __table_args__ = (
        UniqueConstraint("build_id", "block_id", "revision"),
        {"schema": "builder"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    build_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("builder.builds.id"), nullable=False, index=True
    )
    block_id: Mapped[str] = mapped_column(String(200), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    subgraph: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="DRAFT")
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class EditProposalRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "edit_proposals"
    __table_args__ = {"schema": "builder"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    build_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    base_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    patch: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    validation: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    applied_revision: Mapped[int | None] = mapped_column(Integer)
    scope_type: Mapped[str] = mapped_column(String(30), nullable=False, default="manifest")
    scope_id: Mapped[str | None] = mapped_column(String(200))
    candidate_artifact: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class DesignMessage(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "design_messages"
    __table_args__ = (
        UniqueConstraint(
            "build_id",
            "sequence",
            name="uq_builder_design_messages_build_sequence",
        ),
        {"schema": "builder"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    build_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("builder.builds.id"),
        nullable=False,
        index=True,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    business_task_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
    )
    requirement_version: Mapped[int] = mapped_column(Integer, nullable=False)
    manifest_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    blueprint_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    block_id: Mapped[str | None] = mapped_column(String(200))
    block_revision: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class CustomizationRequestRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "customization_requests"
    __table_args__ = {"schema": "builder"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    build_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("builder.builds.id"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    request: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    decision: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    proposal_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    business_task_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class ResourceDraftRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "resource_drafts"
    __table_args__ = {"schema": "builder"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    build_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("builder.builds.id"),
        nullable=False,
        index=True,
    )
    customization_request_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("builder.customization_requests.id"),
        nullable=False,
        index=True,
    )
    resource_id: Mapped[str] = mapped_column(String(300), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(40), nullable=False)
    proposed_version: Mapped[str] = mapped_column(String(50), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    target_node_id: Mapped[str] = mapped_column(String(200), nullable=False)
    target_slot: Mapped[str] = mapped_column(String(100), nullable=False)
    approved_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    approval_comment: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ResourceVersionRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "resource_versions"
    __table_args__ = (
        UniqueConstraint("workspace_id", "resource_id", "version"),
        {"schema": "builder"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    resource_id: Mapped[str] = mapped_column(String(300), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(40), nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    source_draft_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("builder.resource_drafts.id"),
        nullable=False,
    )
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class EvaluationRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "evaluations"
    __table_args__ = {"schema": "builder"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    build_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    manifest_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    report: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    artifact_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))


class Review(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "reviews"
    __table_args__ = {"schema": "builder"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    build_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    manifest_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    submitted_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    decided_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    decision_comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    clinical_signoff: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PublishedSolution(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "published_solutions"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "solution_id",
            "version",
            name="uq_published_solutions_workspace_solution_version",
        ),
        {"schema": "builder"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    solution_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    solution_lock: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    artifact_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    clinical_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    published_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class Deployment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "deployments"
    __table_args__ = (
        UniqueConstraint("workspace_id", "name", name="uq_builder_deployments_workspace_name"),
        {"schema": "builder"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    build_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    solution_id: Mapped[str] = mapped_column(String(200), nullable=False)
    solution_version: Mapped[str] = mapped_column(String(50), nullable=False)
    release_artifact_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    release_artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(63), nullable=False)
    exposure: Mapped[str] = mapped_column(String(20), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    image_ref: Mapped[str | None] = mapped_column(String(500))
    image_digest: Mapped[str | None] = mapped_column(String(200))
    container_name: Mapped[str | None] = mapped_column(String(200))
    replicas: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    auth_policy: Mapped[str] = mapped_column(String(40), nullable=False)
    health_detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    failure_detail: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class Thread(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "threads"
    __table_args__ = {"schema": "runtime"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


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


class Run(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "runs"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "idempotency_key",
            name="uq_runs_workspace_id_idempotency_key",
        ),
        UniqueConstraint(
            "business_task_id",
            name="uq_runtime_runs_business_task_id",
        ),
        {"schema": "runtime"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    thread_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("runtime.threads.id"), nullable=False, index=True
    )
    solution_id: Mapped[str] = mapped_column(String(200), nullable=False)
    solution_version: Mapped[str] = mapped_column(String(50), nullable=False)
    entrypoint: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    artifact_refs: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    trace_id: Mapped[str] = mapped_column(String(100), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    business_task_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), unique=True)


class Step(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "steps"
    __table_args__ = (UniqueConstraint("run_id", "node_id"), {"schema": "runtime"})
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    node_id: Mapped[str] = mapped_column(String(200), nullable=False)
    capability_id: Mapped[str] = mapped_column(String(200), nullable=False)
    capability_version: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class RunEventRecord(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "run_events"
    __table_args__ = (
        UniqueConstraint("run_id", "seq"),
        Index("ix_run_events_run_seq", "run_id", "seq"),
        {"schema": "runtime"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    thread_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    step_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    invocation_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    solution_id: Mapped[str] = mapped_column(String(200), nullable=False)
    solution_version: Mapped[str] = mapped_column(String(50), nullable=False)
    capability_id: Mapped[str | None] = mapped_column(String(200))
    capability_version: Mapped[str | None] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class Approval(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "approvals"
    __table_args__ = (
        UniqueConstraint("run_id", "step_id", name="uq_runtime_approval_run_step"),
        {"schema": "runtime"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    step_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    required_role: Mapped[str] = mapped_column(String(100), nullable=False)
    requested_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    resolved_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    resolution: Mapped[str | None] = mapped_column(String(30))
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Invocation(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "invocations"
    __table_args__ = (
        UniqueConstraint("workspace_id", "capability_version", "idempotency_key"),
        {"schema": "runtime"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    step_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    capability_id: Mapped[str] = mapped_column(String(200), nullable=False)
    capability_version: Mapped[str] = mapped_column(String(50), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    envelope: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class AuditLog(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "audit_logs"
    __table_args__ = {"schema": "audit"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    actor_user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    action: Mapped[str] = mapped_column(String(200), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(200), nullable=False)
    before_sha256: Mapped[str | None] = mapped_column(String(64))
    after_sha256: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BusinessTask(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "business_tasks"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "client_idempotency_key",
            name="uq_business_tasks_workspace_idempotency",
        ),
        {"schema": "tasks"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    task_type: Mapped[str] = mapped_column(String(50), nullable=False)
    domain_type: Mapped[str] = mapped_column(String(100), nullable=False)
    domain_id: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    input_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    result_artifacts: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    current_attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    client_idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(100), nullable=False)
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class BusinessTaskAttempt(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "business_task_attempts"
    __table_args__ = (
        UniqueConstraint("business_task_id", "attempt_no"),
        UniqueConstraint("request_id"),
        UniqueConstraint("algorithm_task_id"),
        {"schema": "tasks"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    business_task_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tasks.business_tasks.id"), nullable=False, index=True
    )
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    request_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    algorithm_task_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    algorithm_status: Mapped[str | None] = mapped_column(String(30))
    last_event_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class BusinessTaskEvent(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "business_task_events"
    __table_args__ = (
        UniqueConstraint("business_task_id", "seq"),
        {"schema": "tasks"},
    )
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    business_task_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tasks.business_tasks.id"), nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(
        String(50), nullable=False, default="business-task.event.v1"
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    request_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(100), nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BusinessOutbox(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "business_outbox"
    __table_args__ = {"schema": "tasks"}
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    business_task_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tasks.business_tasks.id"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class AlgorithmCallbackInbox(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "algorithm_callback_inbox"
    __table_args__ = (UniqueConstraint("event_id"), {"schema": "tasks"})
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    business_task_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tasks.business_tasks.id"), nullable=False, index=True
    )
    algorithm_task_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    event_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    event_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_error: Mapped[str | None] = mapped_column(Text)
