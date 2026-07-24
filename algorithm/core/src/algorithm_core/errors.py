from __future__ import annotations


class ApprovalRequired(RuntimeError):
    def __init__(self, node_id: str, required_role: str) -> None:
        super().__init__(f"approval required for node {node_id}")
        self.node_id = node_id
        self.required_role = required_role


class CapabilityGapError(ValueError):
    def __init__(
        self,
        *,
        required_input: list[str],
        expected_output: list[str],
        description: str,
    ) -> None:
        super().__init__(description)
        self.required_input = required_input
        self.expected_output = expected_output
        self.description = description


class DynamicAgentLimitError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
