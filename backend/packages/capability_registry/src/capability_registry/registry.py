from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from agent_contracts.capabilities import (
    CapabilityKind,
    CapabilityManifest,
    CapabilityStatus,
    Visibility,
)
from packaging.specifiers import SpecifierSet
from packaging.version import Version

from capability_registry.errors import CapabilityNotFound, DuplicateCapability


@dataclass(frozen=True)
class CapabilityQuery:
    workspace_id: str
    runtime_version: str
    kind: CapabilityKind | None = None
    permissions: frozenset[str] = frozenset()
    include_workspace_ids: frozenset[str] = frozenset()
    allow_side_effects: bool = False


class CapabilityRegistry:
    """Immutable-version registry used by planners and workers.

    Persistence adapters can hydrate this class from PostgreSQL; all filtering
    rules remain here so Builder and Worker apply identical policy.
    """

    def __init__(self, manifests: Iterable[CapabilityManifest] = ()) -> None:
        self._items: dict[tuple[str, str], CapabilityManifest] = {}
        for manifest in manifests:
            self.register(manifest)

    def register(self, manifest: CapabilityManifest) -> None:
        key = (manifest.id, manifest.version)
        if key in self._items:
            raise DuplicateCapability(
                f"capability version already exists: {manifest.id}@{manifest.version}"
            )
        self._items[key] = manifest

    def require(self, capability_id: str, version: str) -> CapabilityManifest:
        try:
            return self._items[(capability_id, version)]
        except KeyError as exc:
            raise CapabilityNotFound(f"unknown capability: {capability_id}@{version}") from exc

    def query(self, query: CapabilityQuery) -> list[CapabilityManifest]:
        results: list[CapabilityManifest] = []
        for manifest in self._items.values():
            if manifest.status not in {CapabilityStatus.VERIFIED, CapabilityStatus.STABLE}:
                continue
            if query.kind is not None and manifest.kind is not query.kind:
                continue
            if Version(query.runtime_version) not in SpecifierSet(manifest.runtime_compatibility):
                continue
            if not set(manifest.permissions).issubset(query.permissions):
                continue
            if manifest.side_effects.mode in {"write", "external"} and not query.allow_side_effects:
                continue
            if manifest.visibility is Visibility.PRIVATE:
                continue
            if manifest.visibility is Visibility.WORKSPACE:
                if manifest.workspace_id not in {query.workspace_id, *query.include_workspace_ids}:
                    continue
            results.append(manifest)
        return sorted(results, key=lambda item: (item.id, Version(item.version)), reverse=False)

    def all(self) -> list[CapabilityManifest]:
        return sorted(self._items.values(), key=lambda item: (item.id, Version(item.version)))
