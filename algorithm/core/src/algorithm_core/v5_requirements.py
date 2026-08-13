"""Deterministic Capability requirements derived only from frozen Action Contracts."""

from __future__ import annotations

import re

from agent_contracts import (
    ActionContract,
    CapabilityRequirement,
    ResourceRefV5,
    resource_content_sha256,
)
from agent_contracts.base import JsonObject


def derive_capability_requirement(
    contract: ActionContract,
    *,
    workflow_revision_ref: ResourceRefV5,
    stage_id: str,
    non_functional_constraints: JsonObject,
) -> CapabilityRequirement:
    """Project matching semantics without display labels, Providers, or Catalog state."""

    semantics = _unique(
        [_normalize(contract.objective), *(_normalize(item) for item in contract.failure_semantics)]
    )
    requirement = CapabilityRequirement(
        id=f"requirement:{contract.id}:{contract.version}",
        version=1,
        workflow_revision_ref=workflow_revision_ref,
        stage_id=stage_id,
        action_id=contract.id,
        action_contract_ref=ResourceRefV5(
            id=contract.id,
            version=contract.version,
            content_sha256=resource_content_sha256(contract),
        ),
        required_semantics=semantics,
        compatibility={
            "input_schema": contract.input_schema,
            "standard_output_schema": contract.standard_output_schema,
            "acceptance": [item.model_dump(mode="json") for item in contract.acceptance],
            "failure_semantics": list(contract.failure_semantics),
        },
        risk_constraints={
            "data_classification": contract.data_classification.value,
            "risk_tags": sorted(contract.risk_tags),
        },
        non_functional_constraints=non_functional_constraints,
        content_sha256="0" * 64,
    )
    return requirement.model_copy(
        update={"content_sha256": resource_content_sha256(requirement)}
    )


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).casefold()


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))
