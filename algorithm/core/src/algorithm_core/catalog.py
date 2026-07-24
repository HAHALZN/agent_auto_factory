from __future__ import annotations

import re
from collections.abc import Iterable

from agent_contracts import CapabilityManifest, CapabilityStatus
from packaging.specifiers import SpecifierSet
from packaging.version import Version


class CapabilityCatalog:
    def __init__(self, manifests: Iterable[CapabilityManifest]) -> None:
        self._items = {(item.id, item.version): item for item in manifests}

    def all(self) -> list[CapabilityManifest]:
        return sorted(self._items.values(), key=lambda item: (item.id, Version(item.version)))

    def require(self, capability_id: str, version: str) -> CapabilityManifest:
        try:
            return self._items[(capability_id, version)]
        except KeyError as exc:
            raise KeyError(f"unknown capability: {capability_id}@{version}") from exc

    def retrieve(
        self,
        *,
        query: str,
        workspace_id: str | None = None,
        permissions: frozenset[str] = frozenset(),
        runtime_version: str = "1.0.0",
        required_outputs: frozenset[str] = frozenset(),
        limit: int = 20,
    ) -> list[CapabilityManifest]:
        query_terms = _terms(query)
        eligible: list[tuple[float, CapabilityManifest]] = []
        for item in self._latest_versions():
            if item.status not in {CapabilityStatus.VERIFIED, CapabilityStatus.STABLE}:
                continue
            if item.workspace_id and item.workspace_id != workspace_id:
                continue
            if not set(item.permissions).issubset(permissions):
                continue
            if Version(runtime_version) not in SpecifierSet(item.runtime_compatibility):
                continue
            corpus = " ".join(
                [
                    item.id,
                    item.display_name,
                    item.description,
                    *item.tags,
                    *item.business_examples,
                    *item.requires,
                    *item.provides,
                ]
            )
            overlap = len(query_terms & _terms(corpus))
            target_bonus = sum(2 for provided in item.provides if provided.lower() in query.lower())
            eligible.append((float(overlap + target_bonus), item))
        eligible.sort(key=lambda pair: (-pair[0], pair[1].id, pair[1].version))
        if not query_terms:
            return [item for _, item in eligible][:limit]
        seeds = [item for score, item in eligible if score > 0]
        if not seeds:
            return []
        seeds.extend(
            item
            for _, item in eligible
            if set(item.provides) & required_outputs and item not in seeds
        )
        selected = {(item.id, item.version): item for item in seeds}
        needed = {name for item in seeds for name in item.requires}
        all_items = [item for _, item in eligible]
        while needed and len(selected) < limit:
            producers = [
                item
                for item in all_items
                if (item.id, item.version) not in selected and set(item.provides) & needed
            ]
            if not producers:
                break
            producers.sort(
                key=lambda item: (
                    -len(set(item.provides) & needed),
                    item.id,
                )
            )
            producer = producers[0]
            selected[(producer.id, producer.version)] = producer
            needed.update(producer.requires)
            needed.difference_update(name for item in selected.values() for name in item.provides)
        return list(selected.values())[:limit]

    def _latest_versions(self) -> list[CapabilityManifest]:
        latest: dict[str, CapabilityManifest] = {}
        for item in self._items.values():
            current = latest.get(item.id)
            if current is None or Version(item.version) > Version(current.version):
                latest[item.id] = item
        return list(latest.values())


def _terms(text: str) -> set[str]:
    lowered = text.lower()
    latin = set(re.findall(r"[a-z0-9_.-]{2,}", lowered))
    chinese_runs = re.findall(r"[\u4e00-\u9fff]+", lowered)
    chinese = {
        run[index : index + 2] for run in chinese_runs for index in range(max(len(run) - 1, 1))
    }
    return latin | chinese
