"""Generate deterministic P3 all-Human Build/Snapshot/Release fixtures."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    ConfirmWorkflowBuildCandidateRequest,
    CreateHumanFirstBuildCandidateRequest,
    PublishWorkflowReleaseRequest,
    WorkflowGraphV5,
    WorkflowRevision,
    resource_content_sha256,
)
from agent_contracts.base import canonical_json, content_sha256
from control_api.v5_human_build import HumanFirstBuildService
from control_api.v5_release_compiler import build_v5_release_package

ROOT = Path(__file__).resolve().parents[2]
P2_ROOT = ROOT / "tests/fixtures/top_down_v5/p2"
P3_ROOT = ROOT / "tests/fixtures/top_down_v5/p3"
NOW = datetime(2026, 8, 12, tzinfo=UTC)
WORKSPACE_ID = UUID("00000000-0000-0000-0000-000000000001")
ACTOR_ID = UUID("00000000-0000-0000-0000-000000000099")

SOURCES = {
    "single-action-human-build-candidate.v5.json": (
        "single-action-human-workflow.v5.json"
    ),
    "multi-action-human-build-candidate.v5.json": (
        "multi-action-human-workflow.v5.json"
    ),
    "human-gate-build-candidate.v5.json": "human-gate-workflow.v5.json",
}


def revision(filename: str) -> WorkflowRevision:
    graph = WorkflowGraphV5.model_validate_json(
        (P2_ROOT / filename).read_text(encoding="utf-8")
    )
    digest = resource_content_sha256(graph)
    return WorkflowRevision(
        id=uuid5(NAMESPACE_URL, f"v5:workflow-revision:{graph.id}:{digest}"),
        workspace_id=WORKSPACE_ID,
        workflow_id=graph.id,
        revision=graph.revision,
        graph=graph,
        content_hash=digest,
        created_by="fixture",
        created_at=NOW,
    )


def confirmed_candidate(filename: str):  # type: ignore[no-untyped-def]
    source = revision(filename)
    service = HumanFirstBuildService()
    candidate = service.create_candidate(
        source,
        CreateHumanFirstBuildCandidateRequest(
            workflow_revision_id=source.id,
            workflow_revision_hash=source.content_hash,
            default_eligible_roles=["reviewer", "workflow_operator"],
        ),
    )
    return service.confirm(
        candidate,
        ConfirmWorkflowBuildCandidateRequest(
            candidate_id=candidate.id,
            candidate_content_hash=candidate.content_hash,
            workflow_revision_id=source.id,
            workflow_revision_hash=source.content_hash,
        ),
        actor_id=ACTOR_ID,
        confirmed_at=NOW,
    )


def write() -> None:
    P3_ROOT.mkdir(parents=True, exist_ok=True)
    payloads: dict[str, dict[str, object]] = {}
    for output, source in sorted(SOURCES.items()):
        payloads[output] = confirmed_candidate(source).model_dump(mode="json")
    multi_source = revision("multi-action-human-workflow.v5.json")
    multi_candidate = confirmed_candidate("multi-action-human-workflow.v5.json")
    request = PublishWorkflowReleaseRequest(
        workflow_revision_id=multi_source.id,
        workflow_revision_hash=multi_source.content_hash,
        build_candidate_id=multi_candidate.id,
        build_candidate_hash=multi_candidate.content_hash,
        requested_version=1,
        idempotency_key="fixture:multi-action-human:1",
    )
    package = build_v5_release_package(
        multi_source,
        multi_candidate,
        request,
        compiler_version="5.0.0",
        published_by=ACTOR_ID,
        published_at=NOW,
    )
    payloads["multi-action-human-snapshot.v5.json"] = package.snapshot.model_dump(
        mode="json"
    )
    payloads["multi-action-human-release.v5.json"] = package.release.model_dump(
        mode="json"
    )
    entries = []
    for filename, payload in sorted(payloads.items()):
        (P3_ROOT / filename).write_text(canonical_json(payload) + "\n", encoding="utf-8")
        entries.append(
            {
                "path": filename,
                "schema_id": str(payload["schema_version"]),
                "content_sha256": content_sha256(payload),
            }
        )
    p2_manifest = json.loads((P2_ROOT / "manifest.json").read_text(encoding="utf-8"))
    manifest = {
        "schema_version": "p3.fixture-manifest.v5",
        "foundation_commit": p2_manifest["foundation_commit"],
        "generated_by_plan": "P3",
        "source_manifest": "tests/fixtures/top_down_v5/p2/manifest.json",
        "source_manifest_sha256": content_sha256(p2_manifest),
        "files": entries,
    }
    (P3_ROOT / "manifest.json").write_text(
        canonical_json(manifest) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    write()
