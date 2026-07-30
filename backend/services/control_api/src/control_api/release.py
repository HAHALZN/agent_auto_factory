from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass

from agent_contracts import (
    CapabilityPackageLock,
    CapabilityPackageSpec,
    WorkflowDraft,
    canonical_json,
    content_sha256,
)
from workflow_core import ExecutionPolicyEvaluator


@dataclass(frozen=True)
class WorkflowReleasePackage:
    content: bytes
    graph_sha256: str
    package_sha256: str


def build_workflow_release_package(
    draft: WorkflowDraft,
    *,
    version: str,
    package_lock: list[CapabilityPackageLock],
    packages: list[CapabilityPackageSpec],
    actor_permissions: frozenset[str],
) -> WorkflowReleasePackage:
    if draft.validation_errors:
        raise ValueError("cannot release a Draft with validation errors")
    if draft.pending_decision is not None:
        raise ValueError("cannot release a Draft with a pending decision")
    if any(item.decision != "allowed" for item in draft.risk_decisions):
        raise ValueError("all Draft risk decisions must be allowed before release")
    policy = ExecutionPolicyEvaluator().evaluate(
        graph=draft.graph,
        packages=packages,
        risk_decisions=draft.risk_decisions,
        actor_permissions=actor_permissions,
    )
    if not policy.allowed:
        raise ValueError("release policy rejected the Draft: " + "; ".join(policy.errors))
    graph_sha256 = content_sha256(draft.graph)
    capability_lock = [item.model_dump(mode="json") for item in draft.capability_refs]
    resolved_package_lock = [
        item.model_dump(mode="json") for item in package_lock
    ]
    risk_lock = [item.model_dump(mode="json") for item in draft.risk_decisions]
    metadata = {
        "schema_version": "workflow.release.v2",
        "graph_id": draft.graph.id,
        "graph_revision": draft.graph.revision,
        "version": version,
        "graph_sha256": graph_sha256,
        "draft_id": draft.id,
        "package_lock": resolved_package_lock,
        "risk_decisions": risk_lock,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        _write_json(archive, "workflow/graph.json", draft.graph)
        _write_json(archive, "workflow/capabilities.lock.json", {"capabilities": capability_lock})
        _write_json(archive, "workflow/packages.lock.json", {"packages": resolved_package_lock})
        _write_json(archive, "workflow/risk.lock.json", {"decisions": risk_lock})
        _write_json(archive, "workflow/release.json", metadata)
    content = buffer.getvalue()
    return WorkflowReleasePackage(
        content=content,
        graph_sha256=graph_sha256,
        package_sha256=hashlib.sha256(content).hexdigest(),
    )


def _write_json(archive: zipfile.ZipFile, name: str, value: object) -> None:
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    if hasattr(value, "model_dump"):
        payload = canonical_json(value)  # type: ignore[arg-type]
    elif isinstance(value, dict):
        payload = canonical_json(value)
    else:
        raise TypeError(f"unsupported release package value: {type(value).__name__}")
    archive.writestr(info, payload.encode("utf-8"))
