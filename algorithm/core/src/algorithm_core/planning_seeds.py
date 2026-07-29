"""Built-in workflows exposed as normal, high-quality planning candidates."""

from collections.abc import Callable

from agent_contracts import CapabilityKind, SolutionManifest

from algorithm_core.catalog import CapabilityCatalog
from algorithm_core.paper_solution import (
    build_literature_paper_manifest,
    build_section_paper_manifest,
    build_standard_paper_manifest,
)

HIGH_QUALITY_SEED_RELIABILITY: dict[str, float] = {
    "paper-analysis-standard": 0.90,
    "paper-analysis-sections": 0.88,
    "literature-paper-analysis": 0.88,
}


def high_quality_seed_manifests(catalog: CapabilityCatalog) -> list[SolutionManifest]:
    """Return immutable seed graphs used by the same retrieval pipeline as history."""
    builders: tuple[Callable[[], SolutionManifest], ...] = (
        lambda: build_standard_paper_manifest(catalog),
        lambda: build_section_paper_manifest(catalog),
        lambda: build_literature_paper_manifest(catalog),
    )
    seeds: list[SolutionManifest] = []
    for build in builders:
        try:
            manifest = build()
            nodes = []
            for node in manifest.nodes:
                capability = catalog.require(node.capability.id, node.capability.version)
                nodes.append(
                    node.model_copy(
                        update={"allowed_capabilities": []}
                        if capability.kind is CapabilityKind.AGENT
                        and node.allowed_capabilities is None
                        else {}
                    )
                )
            seeds.append(manifest.model_copy(update={"nodes": nodes}))
        except KeyError:
            # Small unit-test catalogs intentionally omit built-ins. A missing
            # seed simply cannot participate in that catalog's retrieval.
            continue
    return seeds
