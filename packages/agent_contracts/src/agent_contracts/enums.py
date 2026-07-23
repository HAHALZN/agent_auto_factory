from enum import StrEnum


class DataSensitivity(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class RequirementStatus(StrEnum):
    DRAFT = "DRAFT"
    ANALYZING = "ANALYZING"
    ANALYZED = "ANALYZED"
    ANALYSIS_FAILED = "ANALYSIS_FAILED"
    CONFIRMED = "CONFIRMED"
    ARCHIVED = "ARCHIVED"


class BuildStatus(StrEnum):
    DRAFT = "DRAFT"
    PLANNING = "PLANNING"
    NEEDS_INPUT = "NEEDS_INPUT"
    NEEDS_CAPABILITY = "NEEDS_CAPABILITY"
    GENERATED = "GENERATED"
    EVALUATING = "EVALUATING"
    EVALUATION_FAILED = "EVALUATION_FAILED"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    IN_REVIEW = "IN_REVIEW"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    APPROVED = "APPROVED"
    PUBLISHED = "PUBLISHED"
    CANCELLED = "CANCELLED"


class RunStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    CANCELLING = "CANCELLING"
    CANCELLED = "CANCELLED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"


class InvocationStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"


class ReviewDecision(StrEnum):
    APPROVE = "approve"
    REQUEST_CHANGES = "request_changes"


class Role(StrEnum):
    PLATFORM_ADMIN = "PlatformAdmin"
    CAPABILITY_MAINTAINER = "CapabilityMaintainer"
    BUSINESS_DESIGNER = "BusinessDesigner"
    REVIEWER = "Reviewer"
    OPERATOR = "Operator"
    VIEWER = "Viewer"
