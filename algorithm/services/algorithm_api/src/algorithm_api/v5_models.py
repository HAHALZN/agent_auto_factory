"""Frozen tenant-scoped V5 Algorithm persistence skeletons."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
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

from algorithm_api.models import AlgorithmBase


class _V5RecordMixin:
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)


class _V5TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class WorkflowDefinitionRecordV5(AlgorithmBase, _V5RecordMixin, _V5TimestampMixin):
    __tablename__ = "workflow_definitions_v5"
    __table_args__ = (
        UniqueConstraint("workspace_id", "workflow_key", name="uq_v5_workflow_definition_key"),
        Index(
            "ix_v5_workflow_definition_workspace_maturity",
            "workspace_id",
            "business_maturity",
        ),
    )
    workflow_key: Mapped[str] = mapped_column(String(300), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    business_maturity: Mapped[str] = mapped_column(String(30), nullable=False)
    created_by: Mapped[str] = mapped_column(String(500), nullable=False)


class WorkflowRevisionRecordV5(AlgorithmBase, _V5RecordMixin):
    __tablename__ = "workflow_revisions_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "workflow_id", "revision", name="uq_v5_workflow_revision"
        ),
        UniqueConstraint(
            "workspace_id", "content_hash", name="uq_v5_workflow_revision_content_hash"
        ),
        Index("ix_v5_workflow_revision_workspace_status", "workspace_id", "status"),
    )
    workflow_id: Mapped[str] = mapped_column(String(300), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    graph: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_from_patch_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    confirmed_by: Mapped[str | None] = mapped_column(String(500))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class WorkflowPatchV5Record(AlgorithmBase, _V5RecordMixin, _V5TimestampMixin):
    __tablename__ = "workflow_patches_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "workflow_id", "content_hash", name="uq_v5_workflow_patch_hash"
        ),
        Index(
            "uq_v5_workflow_patch_pending",
            "workspace_id",
            "workflow_id",
            unique=True,
            postgresql_where=text("status IN ('PROPOSED','VALIDATING','VALIDATED')"),
        ),
        Index("ix_v5_workflow_patch_workspace_status", "workspace_id", "status"),
    )
    workflow_id: Mapped[str] = mapped_column(String(300), nullable=False)
    base_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    base_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    patch: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    validation_report: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    candidate: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    candidate_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    supersedes_patch_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    source_message_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[str] = mapped_column(String(500), nullable=False)
    rejected_by: Mapped[str | None] = mapped_column(String(500))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(Text)


class StageFlowPatchV5Record(AlgorithmBase, _V5RecordMixin, _V5TimestampMixin):
    __tablename__ = "stage_flow_patches_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "workflow_id",
            "stage_id",
            "content_hash",
            name="uq_v5_stage_flow_patch_hash",
        ),
        Index(
            "uq_v5_stage_flow_patch_pending",
            "workspace_id",
            "workflow_id",
            "stage_id",
            unique=True,
            postgresql_where=text("status IN ('PROPOSED','VALIDATING','VALIDATED')"),
        ),
        Index("ix_v5_stage_flow_patch_workspace_status", "workspace_id", "status"),
    )
    workflow_id: Mapped[str] = mapped_column(String(300), nullable=False)
    stage_id: Mapped[str] = mapped_column(String(300), nullable=False)
    base_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    base_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    patch: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    validation_report: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    candidate: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    candidate_content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    supersedes_patch_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    source_message_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[str] = mapped_column(String(500), nullable=False)
    rejected_by: Mapped[str | None] = mapped_column(String(500))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(Text)


class ProcessMetricObservationRecord(AlgorithmBase, _V5RecordMixin):
    __tablename__ = "process_metric_observations_v5"
    __table_args__ = (
        CheckConstraint("window_end > window_start", name="v5_metric_window_order"),
        UniqueConstraint(
            "workspace_id",
            "workflow_revision_ref_hash",
            "stage_id",
            "action_contract_ref_hash",
            "binding_ref_hash",
            "provider_ref_hash",
            "dataset_ref_hash",
            "snapshot_ref_hash",
            "metric_name",
            "window_start",
            "window_version",
            name="uq_v5_process_metric_dimensions",
        ),
        Index(
            "ix_v5_process_metric_workspace_workflow_name_window",
            "workspace_id",
            "workflow_revision_ref_hash",
            "metric_name",
            "window_start",
        ),
    )
    workflow_revision_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    workflow_revision_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    stage_id: Mapped[str] = mapped_column(String(300), nullable=False)
    action_contract_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    action_contract_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    binding_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    binding_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    provider_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    provider_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    dataset_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    dataset_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    snapshot_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    snapshot_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    window_version: Mapped[int] = mapped_column(Integer, nullable=False)
    metric_name: Mapped[str] = mapped_column(String(200), nullable=False)
    metric_value: Mapped[float | None] = mapped_column(Float)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    dimensions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ReferenceDatasetRecord(AlgorithmBase, _V5RecordMixin, _V5TimestampMixin):
    __tablename__ = "reference_datasets_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "dataset_key", "version", name="uq_v5_reference_dataset_version"
        ),
        Index(
            "ix_v5_reference_dataset_workspace_kind_status",
            "workspace_id",
            "kind",
            "status",
        ),
    )
    dataset_key: Mapped[str] = mapped_column(String(300), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    action_contract_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    binding_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    binding_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    consent_policy_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    redaction_policy_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    retention_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    access_policy_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    selection_query_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    item_hashes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    review_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    adjudication_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    training_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    governance: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    quality_statement: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str] = mapped_column(String(500), nullable=False)


class DatasetItemRecord(AlgorithmBase, _V5RecordMixin):
    __tablename__ = "dataset_items_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "dataset_id", "item_sha256", name="uq_v5_dataset_item_hash"
        ),
        Index(
            "ix_v5_dataset_item_workspace_dataset_status",
            "workspace_id",
            "dataset_id",
            "review_status",
        ),
    )
    dataset_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("reference_datasets_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_capture_event_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    source_event_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    item_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    input_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    output_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    review_status: Mapped[str] = mapped_column(String(30), nullable=False)
    included: Mapped[bool] = mapped_column(Boolean, nullable=False)
    retention_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DatasetReviewRecord(AlgorithmBase, _V5RecordMixin):
    __tablename__ = "dataset_reviews_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "dataset_item_id",
            "reviewer_id",
            "review_round",
            name="uq_v5_dataset_review_round",
        ),
        Index("ix_v5_dataset_review_workspace_decision", "workspace_id", "decision"),
    )
    dataset_item_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("dataset_items_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reviewer_id: Mapped[str] = mapped_column(String(500), nullable=False)
    review_round: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[str] = mapped_column(String(30), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    independent: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DatasetAdjudicationRecord(AlgorithmBase, _V5RecordMixin):
    __tablename__ = "dataset_adjudications_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "dataset_item_id", name="uq_v5_dataset_adjudication_item"
        ),
        Index("ix_v5_dataset_adjudication_workspace_decision", "workspace_id", "decision"),
    )
    dataset_item_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("dataset_items_v5.id", ondelete="RESTRICT"),
        nullable=False,
    )
    review_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    adjudicator_id: Mapped[str] = mapped_column(String(500), nullable=False)
    decision: Mapped[str] = mapped_column(String(30), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PromotionEvaluationRecord(AlgorithmBase, _V5RecordMixin, _V5TimestampMixin):
    __tablename__ = "promotion_evaluations_v5"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "provider_ref_hash",
            "binding_ref_hash",
            "dataset_ref_hash",
            "proposed_mode",
            "content_sha256",
            name="uq_v5_promotion_evaluation_content",
        ),
        Index(
            "ix_v5_promotion_workspace_status_mode",
            "workspace_id",
            "status",
            "proposed_mode",
        ),
    )
    provider_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    provider_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    binding_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    binding_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    dataset_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    dataset_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_ref: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    policy_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    baseline_metric_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    baseline_metric_refs_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    current_metric_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    current_metric_refs_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    from_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    criteria: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    decision: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    new_binding_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    new_release_ref: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    drift_action: Mapped[str | None] = mapped_column(String(30))
    target_strategy: Mapped[str | None] = mapped_column(String(40))
    allow_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)


class AuthoringSessionRecordV5(AlgorithmBase, _V5RecordMixin, _V5TimestampMixin):
    __tablename__ = "authoring_sessions_v5"
    __table_args__ = (
        Index("ix_v5_authoring_session_workspace_state", "workspace_id", "state"),
        Index("ix_v5_authoring_session_workspace_workflow", "workspace_id", "workflow_id"),
    )
    mode: Mapped[str] = mapped_column(String(20), nullable=False)
    workflow_id: Mapped[str | None] = mapped_column(String(300))
    base_revision: Mapped[int | None] = mapped_column(Integer)
    base_content_sha256: Mapped[str | None] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_ref: Mapped[str] = mapped_column(String(500), nullable=False)
    model_route_ref: Mapped[str] = mapped_column(String(500), nullable=False)
    model_route_version: Mapped[str] = mapped_column(String(50), nullable=False)
    provider_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    model_route_ref_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    lock_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[str] = mapped_column(String(500), nullable=False)


class AuthoringTurnRecordV5(AlgorithmBase, _V5RecordMixin, _V5TimestampMixin):
    __tablename__ = "authoring_turns_v5"
    __table_args__ = (
        UniqueConstraint("session_id", "seq", name="uq_v5_authoring_turn_seq"),
        Index("ix_v5_authoring_turn_session_state", "session_id", "state"),
    )
    session_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    user_text: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(40))
    error_message: Mapped[str | None] = mapped_column(Text)


class AuthoringMessageRecordV5(AlgorithmBase, _V5RecordMixin):
    __tablename__ = "authoring_messages_v5"
    __table_args__ = (
        UniqueConstraint("session_id", "seq", name="uq_v5_authoring_message_seq"),
        Index("ix_v5_authoring_message_session_seq", "session_id", "seq"),
    )
    session_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AuthoringCandidateLinkRecordV5(AlgorithmBase, _V5RecordMixin, _V5TimestampMixin):
    __tablename__ = "authoring_candidate_links_v5"
    __table_args__ = (
        UniqueConstraint("session_id", "patch_id", name="uq_v5_authoring_candidate_link_patch"),
        Index("ix_v5_authoring_candidate_link_turn_status", "turn_id", "status"),
    )
    session_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    patch_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    candidate_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    candidate_content_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), nullable=False)


class AuthoringSessionEventRecordV5(AlgorithmBase, _V5RecordMixin):
    __tablename__ = "authoring_session_events_v5"
    __table_args__ = (
        UniqueConstraint("session_id", "seq", name="uq_v5_authoring_event_seq"),
        Index("ix_v5_authoring_session_event_session_seq", "session_id", "seq"),
    )
    session_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
