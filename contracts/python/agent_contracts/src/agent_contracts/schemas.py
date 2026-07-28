from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from agent_contracts.capabilities import CapabilityManifest
from agent_contracts.mronj import MRONJRecordInput, MRONJResult, MRONJTextInput
from agent_contracts.requirements import RequirementSpec
from agent_contracts.runtime import CapabilityResult, InvocationEnvelope, RunEvent
from agent_contracts.solutions import SolutionLock, SolutionManifest

PUBLIC_CONTRACTS: tuple[type[BaseModel], ...] = (
    RequirementSpec,
    CapabilityManifest,
    SolutionManifest,
    SolutionLock,
    InvocationEnvelope,
    CapabilityResult,
    RunEvent,
    MRONJTextInput,
    MRONJRecordInput,
    MRONJResult,
)


def export_public_schemas() -> dict[str, dict[str, Any]]:
    return {model.__name__: model.model_json_schema() for model in PUBLIC_CONTRACTS}
