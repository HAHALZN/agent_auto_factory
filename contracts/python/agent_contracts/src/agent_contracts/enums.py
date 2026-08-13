from enum import StrEnum


class Role(StrEnum):
    PLATFORM_ADMIN = "PlatformAdmin"
    CAPABILITY_MAINTAINER = "CapabilityMaintainer"
    BUSINESS_DESIGNER = "BusinessDesigner"
    REVIEWER = "Reviewer"
    OPERATOR = "Operator"
    VIEWER = "Viewer"


class Permission(StrEnum):
    HUMAN_TASK_VIEW = "human_task.view"
    HUMAN_TASK_CLAIM = "human_task.claim"
    HUMAN_TASK_SUBMIT = "human_task.submit"
    HUMAN_TASK_ASSIGN = "human_task.assign"
    PROVIDER_INVOKE = "provider.invoke"
    STAGE_POLICY_OVERRIDE = "stage_policy.override"
