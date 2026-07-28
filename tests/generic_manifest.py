from agent_contracts import CapabilityRef, SolutionManifest
from agent_contracts.solutions import ManifestEntrypoint, ManifestNode
from builtin_capabilities.catalog import builtin_manifests


def build_generic_manifest(*, version: str = "1.0.0") -> SolutionManifest:
    capability = next(
        item for item in builtin_manifests() if item.id == "llm.structured-generate"
    )
    return SolutionManifest(
        id="generic.structured-generation",
        version=version,
        name="Generic Structured Generation",
        description="Generate schema-constrained output with a deterministic fallback.",
        entrypoints=[
            ManifestEntrypoint(
                name="generate",
                input_schema_ref="schemas/generic-structured-input.v1.json",
                output_schema_ref="schemas/generic-structured-output.v1.json",
                start_nodes=["structured_generate"],
            )
        ],
        nodes=[
            ManifestNode(
                id="structured_generate",
                capability=CapabilityRef(
                    id=capability.id,
                    version=capability.version,
                    content_sha256=capability.content_sha256,
                ),
                allowed_capabilities=[],
            )
        ],
        edges=[],
    )


def generic_input(answer: str = "ok") -> dict[str, object]:
    return {
        "prompt": "Return a structured answer.",
        "schema": {
            "type": "object",
            "properties": {"answer": {"type": "string"}},
            "required": ["answer"],
            "additionalProperties": False,
        },
        "fallback_output": {"answer": answer},
    }
