from enum import StrEnum


class Role(StrEnum):
    PLATFORM_ADMIN = "PlatformAdmin"
    CAPABILITY_MAINTAINER = "CapabilityMaintainer"
    BUSINESS_DESIGNER = "BusinessDesigner"
    REVIEWER = "Reviewer"
    OPERATOR = "Operator"
    VIEWER = "Viewer"
