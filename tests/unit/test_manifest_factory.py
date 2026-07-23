from builder_api.manifest_factory import build_mronj_manifest
from capability_registry import CapabilityRegistry, ManifestValidator

from builtin_capabilities.catalog import builtin_manifests


def test_mronj_manifest_has_two_entrypoints_and_valid_capabilities() -> None:
    manifest = build_mronj_manifest()
    assert {entrypoint.name for entrypoint in manifest.entrypoints} == {
        "consult_text",
        "consult_record",
    }
    ManifestValidator(
        CapabilityRegistry(builtin_manifests()), runtime_version="1.0.0"
    ).validate(manifest)
    profile_node = next(node for node in manifest.nodes if node.id == "profile_extract")
    assert profile_node.capability.version == "1.0.1"
