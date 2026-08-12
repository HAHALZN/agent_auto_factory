"""Builtin capability bundle entry point.

The current domain implementations are exposed as a single immutable bundle;
deployment discovers this module through package metadata rather than a worker
side catalog list.
"""

from __future__ import annotations

from typing import Any, cast

from agent_contracts import (
    CapabilityPlanningSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    RequirementFieldSpec,
)

# These modules declare package-scoped implementation bindings.  The bundle
# imports them once when discovered; no worker-owned manifest list exists.
from builtin_capabilities import files as _files  # noqa: F401
from builtin_capabilities import literature as _literature  # noqa: F401
from builtin_capabilities import literature_acquisition as _literature_acquisition  # noqa: F401
from builtin_capabilities import paper as _paper  # noqa: F401
from builtin_capabilities import runtime_adapters as _runtime_adapters  # noqa: F401
from builtin_capabilities.authoring import BuiltinCapabilityDefinition
from builtin_capabilities.bindings import bindings
from builtin_capabilities.definitions import builtin_definitions
from builtin_capabilities.provider_specs import provider_for
from builtin_capabilities.sdk import CapabilityBundle


def load_bundle() -> CapabilityBundle:
    capabilities = tuple(_capability(definition) for definition in builtin_definitions())
    # Binding refs are resolved by the deployment-approved python executor.
    return CapabilityBundle(
        package_id="builtin.capabilities",
        package_version="2.0.0",
        capabilities=capabilities,
        bindings=cast(dict[str, Any], bindings()),
        content_sha256=_hash(capabilities),
    )


def _hash(capabilities: tuple[CapabilitySpec, ...]) -> str:
    from agent_contracts import content_sha256

    return content_sha256(
        {
            "package_id": "builtin.capabilities",
            "package_version": "2.0.0",
            "capabilities": [item.model_dump(mode="json") for item in capabilities],
        }
    )


def _capability(manifest: BuiltinCapabilityDefinition) -> CapabilitySpec:
    # The adapter is intentionally temporary within the destructive migration:
    # it preserves all 32 public business contracts while the decorators become
    # the sole authoring surface for new packages.
    data = manifest.model_dump(mode="json")
    return CapabilitySpec.model_validate(
        {
            "id": data["id"],
            "version": data["version"],
            "status": "stable",
            "package_id": "builtin.capabilities",
            "input_schema": data["input_schema"],
            "output_schema": data["output_schema"],
            "requires": data["requires"],
            "provides": data["provides"],
            "planning": CapabilityPlanningSpec(
                domains=data["tags"],
                intents=[data["display_name"], data["description"]],
                requirement_contract=[
                    RequirementFieldSpec(
                        key=f"input.{key}", value_type="string", prompt=f"Please provide {key}."
                    )
                    for key in data["requires"]
                ],
            ),
            "risk": CapabilityRiskProfile(side_effect="none"),
            "provider": provider_for(manifest),
            "content_sha256": data["content_sha256"],
        }
    )
