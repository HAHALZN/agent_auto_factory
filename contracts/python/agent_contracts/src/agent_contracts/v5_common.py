from __future__ import annotations

import hashlib
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from agent_contracts.base import JsonObject, Sha256, StrictModel, canonical_json


class V5ErrorCode(StrEnum):
    FOUNDATION_BEHAVIOR_NOT_IMPLEMENTED = "FOUNDATION_BEHAVIOR_NOT_IMPLEMENTED"
    UNSUPPORTED_WORKFLOW_VERSION = "UNSUPPORTED_WORKFLOW_VERSION"
    INVALID_CONTRACT = "INVALID_CONTRACT"
    INVALID_PATCH = "INVALID_PATCH"
    STALE_REVISION = "STALE_REVISION"
    HASH_MISMATCH = "HASH_MISMATCH"
    CONFLICT = "CONFLICT"
    NOT_FOUND = "NOT_FOUND"
    FORBIDDEN = "FORBIDDEN"
    POLICY_BLOCKED = "POLICY_BLOCKED"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    SNAPSHOT_MISMATCH = "SNAPSHOT_MISMATCH"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
    AUTHORING_INTENT_INVALID = "AUTHORING_INTENT_INVALID"
    SESSION_CLOSED = "SESSION_CLOSED"


class PatchStatus(StrEnum):
    PROPOSED = "PROPOSED"
    VALIDATING = "VALIDATING"
    VALIDATED = "VALIDATED"
    INVALID = "INVALID"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class ActionExecutionStrategy(StrEnum):
    HUMAN_PRIMARY = "HUMAN_PRIMARY"
    HUMAN_ASSISTED = "HUMAN_ASSISTED"
    AUTO_WITH_HUMAN_FALLBACK = "AUTO_WITH_HUMAN_FALLBACK"
    AGENT_WITH_HUMAN_FALLBACK = "AGENT_WITH_HUMAN_FALLBACK"


class ResolutionOutcome(StrEnum):
    EXACT_MATCH = "EXACT_MATCH"
    ADAPTABLE = "ADAPTABLE"
    COMPOSABLE = "COMPOSABLE"
    HUMAN_COVERED = "HUMAN_COVERED"
    GAP = "GAP"
    POLICY_BLOCKED = "POLICY_BLOCKED"


class PromotionMode(StrEnum):
    OFFLINE = "OFFLINE"
    SHADOW = "SHADOW"
    ASSISTED = "ASSISTED"
    ACTIVE = "ACTIVE"
    DEGRADED = "DEGRADED"
    SUSPENDED = "SUSPENDED"


class BusinessMaturity(StrEnum):
    DRAFT = "DRAFT"
    DEFINED = "DEFINED"
    VALIDATED = "VALIDATED"
    OPERATIONALLY_PROVEN = "OPERATIONALLY_PROVEN"


class ExecutionCoverage(StrEnum):
    HUMAN_ONLY = "HUMAN_ONLY"
    ASSISTED = "ASSISTED"
    PARTIALLY_AUTOMATED = "PARTIALLY_AUTOMATED"
    MOSTLY_AUTOMATED = "MOSTLY_AUTOMATED"
    AGENTIC = "AGENTIC"
    POLICY_BLOCKED = "POLICY_BLOCKED"


class BuildCandidateStatus(StrEnum):
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class RegistryStatus(StrEnum):
    DRAFT = "DRAFT"
    REVIEWED = "REVIEWED"
    VERIFIED = "VERIFIED"
    TESTED = "TESTED"
    APPROVED = "APPROVED"
    ACTIVE = "ACTIVE"
    DEGRADED = "DEGRADED"
    SUSPENDED = "SUSPENDED"
    DEPRECATED = "DEPRECATED"
    RETIRED = "RETIRED"


class ProviderKind(StrEnum):
    FUNCTION = "FUNCTION"
    HTTP = "HTTP"
    MODEL = "MODEL"
    AGENT = "AGENT"
    HUMAN = "HUMAN"


class HumanTaskKind(StrEnum):
    ACTION_WORK = "ACTION_WORK"
    GATE_DECISION = "GATE_DECISION"


class HumanTaskStatus(StrEnum):
    PENDING = "PENDING"
    AVAILABLE = "AVAILABLE"
    ASSIGNED = "ASSIGNED"
    CLAIMED = "CLAIMED"
    SUBMITTED = "SUBMITTED"
    NEEDS_REVISION = "NEEDS_REVISION"
    COMPLETED = "COMPLETED"
    ESCALATED = "ESCALATED"
    CANCELLED = "CANCELLED"


class ActionExecutionStatus(StrEnum):
    PENDING = "PENDING"
    RESOLVING = "RESOLVING"
    RUNNING = "RUNNING"
    WAITING_FOR_HUMAN = "WAITING_FOR_HUMAN"
    VALIDATING = "VALIDATING"
    COMPLETED = "COMPLETED"
    NEEDS_REVISION = "NEEDS_REVISION"
    FAILED = "FAILED"
    ESCALATED = "ESCALATED"
    CANCELLED = "CANCELLED"


class InvocationStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    DENIED = "DENIED"
    CANCELLED = "CANCELLED"


class GovernanceOutcome(StrEnum):
    ALLOWED = "ALLOWED"
    DENIED = "DENIED"


class GapStatus(StrEnum):
    OPEN = "OPEN"
    TRIAGED = "TRIAGED"
    PLANNED = "PLANNED"
    IN_PROGRESS = "IN_PROGRESS"
    VERIFIED = "VERIFIED"
    CLOSED = "CLOSED"
    WONT_FIX = "WONT_FIX"


class DatasetKind(StrEnum):
    REFERENCE = "REFERENCE"
    GOLD = "GOLD"


class DatasetStatus(StrEnum):
    DRAFT = "DRAFT"
    REVIEWING = "REVIEWING"
    APPROVED = "APPROVED"
    RETIRED = "RETIRED"


class DataClassification(StrEnum):
    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    CONFIDENTIAL = "CONFIDENTIAL"
    RESTRICTED = "RESTRICTED"


class V5EventName(StrEnum):
    WORKFLOW_PATCH_PROPOSED = "v5.workflow.patch.proposed"
    WORKFLOW_PATCH_VALIDATED = "v5.workflow.patch.validated"
    WORKFLOW_PATCH_CONFIRMED = "v5.workflow.patch.confirmed"
    WORKFLOW_PATCH_REJECTED = "v5.workflow.patch.rejected"
    WORKFLOW_REVISION_CREATED = "v5.workflow.revision.created"
    BUILD_CANDIDATE_CREATED = "v5.build_candidate.created"
    BUILD_CANDIDATE_CONFIRMED = "v5.build_candidate.confirmed"
    RELEASE_PUBLISHED = "v5.release.published"
    RUN_CREATED = "v5.run.created"
    RUN_STARTED = "v5.run.started"
    RUN_COMPLETED = "v5.run.completed"
    RUN_FAILED = "v5.run.failed"
    RUN_CANCELLED = "v5.run.cancelled"
    ACTION_EXECUTION_STARTED = "v5.action_execution.started"
    ACTION_EXECUTION_WAITING_FOR_HUMAN = "v5.action_execution.waiting_for_human"
    ACTION_EXECUTION_VALIDATING = "v5.action_execution.validating"
    ACTION_EXECUTION_COMPLETED = "v5.action_execution.completed"
    ACTION_EXECUTION_NEEDS_REVISION = "v5.action_execution.needs_revision"
    ACTION_EXECUTION_FAILED = "v5.action_execution.failed"
    INVOCATION_STARTED = "v5.invocation.started"
    INVOCATION_COMPLETED = "v5.invocation.completed"
    INVOCATION_FAILED = "v5.invocation.failed"
    HUMAN_TASK_CREATED = "v5.human_task.created"
    HUMAN_TASK_CLAIMED = "v5.human_task.claimed"
    HUMAN_TASK_SUBMITTED = "v5.human_task.submitted"
    HUMAN_TASK_COMPLETED = "v5.human_task.completed"
    HUMAN_TASK_ESCALATED = "v5.human_task.escalated"
    STAGE_CHECKPOINT_CREATED = "v5.stage_checkpoint.created"
    GOVERNANCE_DECISION_RECORDED = "v5.governance.decision.recorded"
    CAPABILITY_GAP_OPENED = "v5.capability_gap.opened"
    CAPABILITY_GAP_CLOSED = "v5.capability_gap.closed"
    PROCESS_CAPTURE_RECORDED = "v5.process_capture.recorded"
    DATASET_ITEM_REVIEWED = "v5.dataset.item.reviewed"
    PROMOTION_EVALUATED = "v5.promotion.evaluated"


class ResourceRefV5(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9._:-]*$")
    version: int = Field(ge=1)
    content_sha256: Sha256


RESOURCE_HASH_EXCLUDED_FIELDS = frozenset(
    {
        "content_sha256",
        "content_hash",
        "request_sha256",
        "result_sha256",
        "status",
        "validation_errors",
        "created_by",
        "created_at",
        "updated_by",
        "updated_at",
        "confirmed_by",
        "confirmed_at",
    }
)


def resource_content_sha256(model: BaseModel) -> str:
    payload = model.model_dump(mode="json", exclude=set(RESOURCE_HASH_EXCLUDED_FIELDS))
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


class V5ErrorDetail(StrictModel):
    code: V5ErrorCode
    message: str = Field(min_length=1, max_length=2_000)
    retryable: bool = False
    details: JsonObject = Field(default_factory=dict)


class V5ErrorResponse(StrictModel):
    error: V5ErrorDetail


class FixtureEntryV5(StrictModel):
    path: str = Field(pattern=r"^contracts/fixtures/v5/.+\.json$")
    schema_id: str
    content_sha256: Sha256


class FixtureManifestV5(StrictModel):
    schema_version: Literal["foundation.fixture-manifest.v5"] = "foundation.fixture-manifest.v5"
    foundation_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    generated_by_plan: Literal["P1"] = "P1"
    files: list[FixtureEntryV5] = Field(min_length=1)


class FoundationManifestV5(StrictModel):
    schema_version: Literal["foundation.manifest.v5"] = "foundation.manifest.v5"
    foundation_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    contract_schema_hash: Sha256
    control_database_migration_head: Literal["0027_v5_foundation"]
    algorithm_database_migration_head: Literal["0009_v5_foundation"]
    openapi_schema_hash: Sha256
    typescript_generated_types_hash: Sha256
    foundation_fixture_manifest_hash: Sha256
