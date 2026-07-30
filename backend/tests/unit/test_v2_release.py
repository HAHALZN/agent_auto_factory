import io
import zipfile

import pytest
from agent_contracts import (
    CapabilityPackageLock,
    CapabilityPackageSpec,
    CapabilityPackageStatus,
    CapabilityPlanningSpec,
    CapabilityRiskProfile,
    CapabilitySpec,
    RiskDecision,
    WorkflowDraft,
    WorkflowEdge,
    WorkflowEntrypoint,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeKind,
    WorkflowNodeRef,
)
from control_api.release import WorkflowReleasePackage, build_workflow_release_package


def _draft(*, risk_decision: str = "allowed") -> WorkflowDraft:
    reference = WorkflowNodeRef(id="test.capability", version="1.0.0")
    return WorkflowDraft(
        id="draft-release-1",
        session_id="session-release-1",
        graph=WorkflowGraph(
            id="release-test",
            name="Release test",
            entrypoints=[WorkflowEntrypoint(id="main", start_node="start")],
            nodes=[
                WorkflowNode(id="start", kind=WorkflowNodeKind.START),
                WorkflowNode(id="run", kind=WorkflowNodeKind.CAPABILITY, ref=reference),
                WorkflowNode(id="end", kind=WorkflowNodeKind.END),
            ],
            edges=[
                WorkflowEdge(id="start_run", source="start", target="run"),
                WorkflowEdge(id="run_end", source="run", target="end"),
            ],
        ),
        capability_refs=[reference],
        risk_decisions=[
            RiskDecision(
                subject_id="test.capability",
                decision=risk_decision,
                level="low" if risk_decision == "allowed" else "high",
                score=0.1 if risk_decision == "allowed" else 0.8,
            )
        ],
    )


def _package() -> CapabilityPackageSpec:
    return CapabilityPackageSpec(
        id="test.package",
        version="1.0.0",
        status=CapabilityPackageStatus.STABLE,
        runtime_kind="function",
        artifact_ref="builtin://registry",
        content_sha256="b" * 64,
        capabilities=[
            CapabilitySpec(
                id="test.capability",
                version="1.0.0",
                status="stable",
                input_schema={},
                output_schema={},
                planning=CapabilityPlanningSpec(intents=["test"]),
                risk=CapabilityRiskProfile(side_effect="none"),
                package_id="test.package",
                runtime_entrypoint="test.executor",
            )
        ],
    )


def _build(draft: WorkflowDraft) -> WorkflowReleasePackage:
    package = _package()
    return build_workflow_release_package(
        draft,
        version="1.0.0",
        package_lock=[
            CapabilityPackageLock(
                id=package.id,
                version=package.version,
                content_sha256=package.content_sha256,
            )
        ],
        packages=[package],
        actor_permissions=frozenset(),
    )


def test_release_package_is_deterministic_and_complete() -> None:
    first = _build(_draft())
    second = _build(_draft())

    assert first.package_sha256 == second.package_sha256
    with zipfile.ZipFile(io.BytesIO(first.content)) as archive:
        assert set(archive.namelist()) == {
            "workflow/capabilities.lock.json",
            "workflow/graph.json",
            "workflow/packages.lock.json",
            "workflow/release.json",
            "workflow/risk.lock.json",
        }


def test_release_package_rejects_unconfirmed_risk() -> None:
    with pytest.raises(ValueError, match="risk decisions"):
        _build(_draft(risk_decision="requires_confirmation"))
