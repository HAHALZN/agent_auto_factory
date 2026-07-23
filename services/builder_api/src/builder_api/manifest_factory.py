from __future__ import annotations

from agent_contracts import CapabilityRef, SolutionManifest
from agent_contracts.solutions import ManifestEdge, ManifestEntrypoint, ManifestNode

from builtin_capabilities.catalog import builtin_manifests
from builtin_capabilities.mronj.resources import mronj_resource_refs


def build_mronj_manifest(
    *,
    version: str = "1.0.0",
    profile_extract_version: str = "1.0.1",
) -> SolutionManifest:
    capabilities = {item.id: item for item in builtin_manifests()}
    capabilities["mronj.profile-extract"] = next(
        item
        for item in builtin_manifests()
        if item.id == "mronj.profile-extract" and item.version == profile_extract_version
    )

    def ref(capability_id: str) -> CapabilityRef:
        manifest = capabilities[capability_id]
        return CapabilityRef(
            id=manifest.id,
            version=manifest.version,
            content_sha256=manifest.content_sha256,
        )

    resources = mronj_resource_refs()
    return SolutionManifest(
        id="mronj.consultation",
        version=version,
        name="MRONJ Consultation",
        description="MRONJ risk assessment and consultation support for oral clinicians.",
        entrypoints=[
            ManifestEntrypoint(
                name="consult_text",
                input_schema_ref="schemas/mronj-text-input.v1.json",
                output_schema_ref="schemas/mronj-result.v1.json",
                start_nodes=["profile_extract"],
            ),
            ManifestEntrypoint(
                name="consult_record",
                input_schema_ref="schemas/mronj-record-input.v1.json",
                output_schema_ref="schemas/mronj-result.v1.json",
                start_nodes=["file_inspect"],
            ),
        ],
        nodes=[
            ManifestNode(id="file_inspect", capability=ref("file.inspect")),
            ManifestNode(id="text_extract", capability=ref("document.text-extract")),
            ManifestNode(
                id="profile_extract",
                capability=ref("mronj.profile-extract"),
                allowed_capabilities=[],
            ),
            ManifestNode(id="profile_validate", capability=ref("structured-data.validate")),
            ManifestNode(id="risk_score", capability=ref("mronj.risk-score")),
            ManifestNode(
                id="consultation_generate",
                capability=ref("mronj.consultation-generate"),
                allowed_capabilities=[],
            ),
            ManifestNode(id="response_compose", capability=ref("response.compose")),
        ],
        edges=[
            ManifestEdge(source="file_inspect", target="text_extract"),
            ManifestEdge(source="text_extract", target="profile_extract"),
            ManifestEdge(source="profile_extract", target="profile_validate"),
            ManifestEdge(source="profile_validate", target="risk_score"),
            ManifestEdge(source="risk_score", target="consultation_generate"),
            ManifestEdge(source="consultation_generate", target="response_compose"),
        ],
        **resources,
    )
