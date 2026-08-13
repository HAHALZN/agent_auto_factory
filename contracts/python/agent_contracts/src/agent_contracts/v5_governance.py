from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from agent_contracts.base import JsonObject, Sha256, StrictModel
from agent_contracts.v5_build import LockedProviderCandidate
from agent_contracts.v5_common import (
    ActionExecutionStrategy,
    DataClassification,
    DatasetKind,
    DatasetStatus,
    GapStatus,
    GovernanceOutcome,
    PromotionMode,
    ResolutionOutcome,
    ResourceRefV5,
    V5EventName,
)
from agent_contracts.v5_workflow import ActionContract


class DeriveCapabilityRequirementRequest(StrictModel):
    action_contract: ActionContract
    workflow_revision_ref: ResourceRefV5
    stage_id: str
    non_functional_constraints: JsonObject = Field(default_factory=dict)


class CandidateAssessmentV5(StrictModel):
    capability_ref: ResourceRefV5
    provider_ref: ResourceRefV5
    binding_ref: ResourceRefV5
    executor_ref: ResourceRefV5
    input_adapter_ref: ResourceRefV5 | None = None
    output_adapter_ref: ResourceRefV5 | None = None
    prompt_ref: ResourceRefV5 | None = None
    model_route_ref: ResourceRefV5 | None = None
    compatibility_class: Literal["EXACT_MATCH", "ADAPTABLE", "COMPOSABLE"] | None
    compatible: bool
    policy_blocked: bool
    reasons: list[str]
    reliability: float
    estimated_cost: float = Field(ge=0)
    estimated_latency_seconds: float = Field(ge=0)


class CapabilityRequirement(StrictModel):
    schema_version: Literal["capability.requirement.v5"] = "capability.requirement.v5"
    id: str
    version: int = Field(ge=1)
    workflow_revision_ref: ResourceRefV5
    stage_id: str
    action_id: str
    action_contract_ref: ResourceRefV5
    required_semantics: list[str] = Field(min_length=1)
    compatibility: JsonObject
    risk_constraints: JsonObject
    non_functional_constraints: JsonObject
    content_sha256: Sha256


class ResolveCapabilityRequirementRequest(StrictModel):
    requirement: CapabilityRequirement
    assessments: list[CandidateAssessmentV5] = Field(default_factory=list)
    governance_policy_ref: ResourceRefV5
    human_template_ref: ResourceRefV5 | None = None
    human_policy_blocked: bool = False
    timeout_seconds: int = Field(default=60, gt=0, le=3_600)
    max_attempts: int = Field(default=1, ge=1, le=10)
    max_cost: float | None = Field(default=None, ge=0)


class CapabilityResolutionReport(StrictModel):
    schema_version: Literal["capability-resolution.report.v5"] = (
        "capability-resolution.report.v5"
    )
    requirement: CapabilityRequirement
    outcome: ResolutionOutcome
    ordered_candidates: list[LockedProviderCandidate] = Field(default_factory=list)
    rejected_candidates: list[JsonObject] = Field(default_factory=list)
    human_template_ref: ResourceRefV5 | None = None
    gap_required: bool
    reason_codes: list[str]
    content_sha256: Sha256

    @model_validator(mode="after")
    def validate_outcome(self) -> CapabilityResolutionReport:
        automatic = {
            ResolutionOutcome.EXACT_MATCH,
            ResolutionOutcome.ADAPTABLE,
            ResolutionOutcome.COMPOSABLE,
        }
        if self.outcome in automatic and not self.ordered_candidates:
            raise ValueError(f"{self.outcome} requires locked candidates")
        if self.outcome is ResolutionOutcome.POLICY_BLOCKED:
            if self.ordered_candidates or self.human_template_ref is not None or self.gap_required:
                raise ValueError("POLICY_BLOCKED has no candidate, fallback, or Gap")
        if self.outcome is ResolutionOutcome.HUMAN_COVERED:
            if self.human_template_ref is None:
                raise ValueError("HUMAN_COVERED requires a Human template")
            if not self.ordered_candidates and not self.gap_required:
                raise ValueError("Human-only coverage must retain a Capability Gap")
        if self.outcome is ResolutionOutcome.GAP and not self.gap_required:
            raise ValueError("GAP outcomes require a Capability Gap")
        return self


class CapabilityGap(StrictModel):
    schema_version: Literal["capability.gap.v5"] = "capability.gap.v5"
    id: UUID
    dedupe_key: Sha256
    requirement_ref: ResourceRefV5
    workflow_revision_ref: ResourceRefV5
    stage_id: str
    action_id: str
    resolution_outcome: ResolutionOutcome
    human_covered: bool = False
    missing_reason: str = Field(min_length=1, max_length=4_000)
    expected_contract: JsonObject
    constraints: JsonObject
    priority: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] = "MEDIUM"
    owner_id: UUID | None = None
    version: int = Field(ge=1)
    status: GapStatus = GapStatus.OPEN
    resolution: JsonObject | None = None
    content_sha256: Sha256

    @model_validator(mode="after")
    def policy_denial_is_not_a_gap(self) -> CapabilityGap:
        if self.resolution_outcome is ResolutionOutcome.POLICY_BLOCKED:
            raise ValueError("POLICY_BLOCKED cannot be recorded as a Capability Gap")
        return self


class GovernanceDecision(StrictModel):
    schema_version: Literal["governance.decision.v5"] = "governance.decision.v5"
    id: UUID
    workspace_id: UUID
    run_id: UUID
    action_execution_id: UUID
    candidate_ordinal: int = Field(ge=0)
    provider_ref: ResourceRefV5
    policy_ref: ResourceRefV5
    outcome: GovernanceOutcome
    reason_codes: list[str] = Field(min_length=1)
    evaluated_facts: JsonObject
    decided_at: datetime
    content_sha256: Sha256


class ProcessCaptureEvent(StrictModel):
    schema_version: Literal["process-capture.event.v5"] = "process-capture.event.v5"
    id: UUID
    workspace_id: UUID
    run_id: UUID
    action_execution_id: UUID | None = None
    event_name: V5EventName
    sequence: int = Field(ge=1)
    source_event_id: str = Field(min_length=1, max_length=200)
    workflow_revision_ref: ResourceRefV5
    stage_id: str
    action_contract_ref: ResourceRefV5
    human_template_ref: ResourceRefV5 | None = None
    binding_ref: ResourceRefV5 | None = None
    provider_ref: ResourceRefV5 | None = None
    snapshot_ref: ResourceRefV5
    input_summary: JsonObject
    output_summary: JsonObject
    suggestion_summary: JsonObject | None = None
    human_edit_summary: JsonObject | None = None
    evidence_refs: list[ResourceRefV5] = Field(default_factory=list)
    queue_duration_ms: int | None = Field(default=None, ge=0)
    work_duration_ms: int | None = Field(default=None, ge=0)
    end_to_end_duration_ms: int | None = Field(default=None, ge=0)
    validation_errors: list[JsonObject] = Field(default_factory=list)
    revision_count: int = Field(default=0, ge=0)
    rejection_reason: str | None = None
    fallback_reason: str | None = None
    handoff: JsonObject | None = None
    escalation: JsonObject | None = None
    interruption: JsonObject | None = None
    data_classification: DataClassification
    purpose: str
    consent_policy_ref: ResourceRefV5
    redaction_policy_ref: ResourceRefV5
    occurred_at: datetime
    retention_until: datetime
    dataset_eligible: bool = False
    content_sha256: Sha256


class ProcessMetricObservation(StrictModel):
    schema_version: Literal["process-metric.observation.v5"] = (
        "process-metric.observation.v5"
    )
    id: UUID
    workflow_revision_ref: ResourceRefV5
    stage_id: str
    action_contract_ref: ResourceRefV5 | None = None
    binding_ref: ResourceRefV5 | None = None
    provider_ref: ResourceRefV5 | None = None
    dataset_ref: ResourceRefV5 | None = None
    snapshot_ref: ResourceRefV5
    window_version: int = Field(ge=1)
    metric_name: str
    metric_value: float | None = None
    sample_count: int = Field(ge=0)
    dimensions: JsonObject
    window_start: datetime
    window_end: datetime
    content_sha256: Sha256


class DatasetItem(StrictModel):
    id: UUID
    source_capture_event_id: UUID
    source_event_sha256: Sha256
    item_sha256: Sha256
    input_ref: ResourceRefV5
    output_ref: ResourceRefV5
    provenance: JsonObject
    review_status: Literal[
        "UNREVIEWED", "IN_REVIEW", "APPROVED", "REJECTED", "ADJUDICATED"
    ]
    included: bool
    retention_until: datetime


class DatasetReview(StrictModel):
    id: UUID
    dataset_item_id: UUID
    reviewer_id: str
    review_round: int = Field(ge=1)
    decision: Literal["APPROVE", "REJECT", "ABSTAIN"]
    rationale: str
    evidence: JsonObject
    independent: bool = True
    created_at: datetime


class DatasetAdjudication(StrictModel):
    id: UUID
    dataset_item_id: UUID
    review_ids: list[UUID] = Field(min_length=2)
    adjudicator_id: str
    decision: Literal["APPROVE", "REJECT"]
    rationale: str
    evidence: JsonObject
    created_at: datetime


class ReferenceDataset(StrictModel):
    schema_version: Literal["reference-dataset.v5"] = "reference-dataset.v5"
    id: UUID
    dataset_key: str
    version: int = Field(ge=1)
    kind: DatasetKind
    status: DatasetStatus
    action_contract_ref: ResourceRefV5
    binding_ref: ResourceRefV5
    purpose: str
    consent_policy_ref: ResourceRefV5
    redaction_policy_ref: ResourceRefV5
    access_policy_ref: ResourceRefV5
    retention_until: datetime
    selection_query_sha256: Sha256
    item_hashes: list[Sha256] = Field(min_length=1)
    quality_statement: JsonObject | None = None
    review_ids: list[UUID] = Field(default_factory=list)
    adjudication_ids: list[UUID] = Field(default_factory=list)
    training_allowed: Literal[False] = False
    content_sha256: Sha256

    @model_validator(mode="after")
    def gold_requires_governed_review(self) -> ReferenceDataset:
        if self.kind is DatasetKind.GOLD:
            if not self.quality_statement or not (self.review_ids or self.adjudication_ids):
                raise ValueError("Gold Dataset requires a quality statement and reviewed items")
        return self


class CreateReferenceDatasetV5Request(StrictModel):
    dataset: ReferenceDataset
    items: list[DatasetItem] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_dataset_items(self) -> CreateReferenceDatasetV5Request:
        item_hashes = [item.item_sha256 for item in self.items]
        if len(item_hashes) != len(set(item_hashes)):
            raise ValueError("Reference Dataset item hashes must be unique")
        if self.dataset.item_hashes != item_hashes:
            raise ValueError("Reference Dataset must lock the exact ordered item hashes")
        if any(not item.included for item in self.items):
            raise ValueError("excluded Dataset items cannot enter a Reference Dataset")
        return self


class ReferenceDatasetExportV5(StrictModel):
    schema_version: Literal["reference-dataset.export.v5"] = (
        "reference-dataset.export.v5"
    )
    dataset_ref: ResourceRefV5
    action_contract_ref: ResourceRefV5
    binding_ref: ResourceRefV5
    item_hashes: list[Sha256] = Field(min_length=1)
    purpose: str
    training_allowed: Literal[False] = False
    exported_at: datetime
    content_sha256: Sha256


class PromotionEvaluation(StrictModel):
    schema_version: Literal["promotion.evaluation.v5"] = "promotion.evaluation.v5"
    id: UUID
    provider_ref: ResourceRefV5
    current_binding_ref: ResourceRefV5
    dataset_ref: ResourceRefV5
    policy_ref: ResourceRefV5
    baseline_metric_refs: list[ResourceRefV5] = Field(default_factory=list)
    current_metric_refs: list[ResourceRefV5] = Field(default_factory=list)
    from_mode: PromotionMode
    proposed_mode: PromotionMode
    criteria: JsonObject
    metrics: JsonObject
    decision: Literal["PENDING", "APPROVED", "REJECTED"]
    reason_codes: list[str] = Field(default_factory=list)
    drift_action: Literal["NONE", "DEGRADE", "DEMOTE", "SUSPEND"] = "NONE"
    target_strategy: ActionExecutionStrategy | None = None
    allow_fallback: bool = False
    new_binding_ref: ResourceRefV5 | None = None
    new_release_ref: ResourceRefV5 | None = None
    content_sha256: Sha256

    @model_validator(mode="after")
    def validate_lifecycle_decision(self) -> PromotionEvaluation:
        expected_promotions = {
            PromotionMode.OFFLINE: PromotionMode.SHADOW,
            PromotionMode.SHADOW: PromotionMode.ASSISTED,
            PromotionMode.ASSISTED: PromotionMode.ACTIVE,
        }
        if self.proposed_mode in {PromotionMode.DEGRADED, PromotionMode.SUSPENDED}:
            if self.drift_action == "NONE" or not (
                self.baseline_metric_refs and self.current_metric_refs
            ):
                raise ValueError("degradation requires drift evidence and an action")
        elif expected_promotions.get(self.from_mode) is not self.proposed_mode:
            raise ValueError("promotion must follow OFFLINE -> SHADOW -> ASSISTED -> ACTIVE")
        if self.decision == "APPROVED":
            if self.new_binding_ref is None or self.new_release_ref is None:
                raise ValueError("approved promotion requires a new Binding and Release")
        elif self.new_binding_ref is not None or self.new_release_ref is not None:
            raise ValueError("pending or rejected promotion cannot create Binding or Release refs")
        if any("POLICY" in reason.upper() for reason in self.reason_codes) and self.allow_fallback:
            raise ValueError("policy decisions cannot allow fallback")
        return self
