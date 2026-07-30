from __future__ import annotations

import pytest
from control_api.agent_runtime import build_agent_execution_request

from algorithm.tests.test_project_solution import _version


def test_explicit_agent_entrypoint_resolves_to_its_locked_workflow() -> None:
    version = _version("agent-version", deployment_modes=["on_premise"])

    request = build_agent_execution_request(
        version,
        source_release_id="11111111-1111-1111-1111-111111111111",
        workspace_id="22222222-2222-2222-2222-222222222222",
        entrypoint_id="search",
        input={"query": "MRONJ"},
        packages=[],
        actor_permissions=["business_designer"],
    )

    assert request.release.id == "11111111-1111-1111-1111-111111111111"
    assert request.graph.id == "agent-version.workflow"
    assert request.entrypoint_id == "default"
    assert request.input == {"query": "MRONJ"}


def test_agent_entrypoint_router_never_falls_back_to_another_entrypoint() -> None:
    version = _version("agent-version", deployment_modes=["on_premise"])

    with pytest.raises(KeyError, match="unknown Agent entrypoint"):
        build_agent_execution_request(
            version,
            source_release_id="11111111-1111-1111-1111-111111111111",
            workspace_id="22222222-2222-2222-2222-222222222222",
            entrypoint_id="unapproved-route",
            input={},
            packages=[],
            actor_permissions=[],
        )
