from __future__ import annotations

from datetime import UTC, datetime

import pytest
from agent_contracts import (
    AgentVersion,
    ProjectRequirements,
    ProjectSolutionRevision,
    content_sha256,
)
from algorithm_core.project_planning import ProjectSolutionOrchestrator
from control_api.project_compiler import build_project_release_package

from algorithm.tests.test_project_solution import _version


def _revision() -> tuple[AgentVersion, ProjectSolutionRevision]:
    base = _version("base", deployment_modes=["on_premise"])
    proposal = ProjectSolutionOrchestrator().propose(
        proposal_id="proposal",
        project_id="project-1",
        workspace_id="workspace-1",
        requirements=ProjectRequirements(
            objective="Hospital search",
            required_scenario_ids=["search"],
            required_capability_ids=["paper.search"],
            deployment_mode="on_premise",
        ),
        candidate_versions=[base],
    )[0]
    revision = ProjectSolutionRevision(
        id="project-revision-1",
        solution_id="solution-1",
        revision=1,
        proposal=proposal,
        content_hash=content_sha256(proposal),
        status="confirmed",
        confirmed_by="delivery-1",
        confirmed_at=datetime(2026, 7, 30, tzinfo=UTC),
    )
    return base, revision


def test_project_release_package_locks_the_exact_base_agent_version() -> None:
    base, revision = _revision()
    first = build_project_release_package(base, revision, compiler_version="2.0.0")
    second = build_project_release_package(base, revision, compiler_version="2.0.0")

    assert first.package_sha256 == second.package_sha256
    assert first.base_agent_version_id == base.id
    assert first.base_agent_version_hash == base.manifest_sha256


def test_project_compiler_rejects_a_silent_base_agent_upgrade() -> None:
    base, revision = _revision()
    upgraded = base.model_copy(update={"id": "different-version", "version": "1.1.0"})

    with pytest.raises(ValueError, match="base AgentVersion"):
        build_project_release_package(upgraded, revision, compiler_version="2.0.0")
