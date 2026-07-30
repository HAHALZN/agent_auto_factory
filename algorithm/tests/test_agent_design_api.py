from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from agent_contracts import RequirementContextRevision, RequirementFact, RequirementFactSource
from algorithm_api import main
from algorithm_core.agent_design import AgentDesignOrchestrator
from algorithm_core.v2_catalog import CapabilityCatalogProjection
from algorithm_core.v2_planning import GraphPlanner


def _token() -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": main.settings.control_service_name,
            "iss": main.settings.jwt_issuer,
            "aud": main.settings.algorithm_service_audience,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
            "token_use": "service",
            "request_id": "request-1",
            "business_task_id": "agent-design",
            "workspace_id": "workspace-1",
            "actor_subject": "designer-1",
            "permissions": [],
        },
        main.settings.service_jwt_development_secret.get_secret_value(),
        algorithm="HS256",
    )


@pytest.mark.asyncio
async def test_internal_agent_design_endpoint_returns_a_structured_proposal() -> None:
    main.app.state.agent_design_orchestrator = AgentDesignOrchestrator(
        GraphPlanner(CapabilityCatalogProjection([]))
    )
    context = RequirementContextRevision(
        session_id="session-api",
        revision=1,
        facts=[
            RequirementFact(
                id="agent-name",
                key="agent.name",
                namespace="agent",
                value="Research Agent",
                value_type="string",
                status="confirmed",
                source=RequirementFactSource(type="user", message_id="message-1"),
                revision=1,
            ),
            RequirementFact(
                id="agent-objective",
                key="agent.objective",
                namespace="agent",
                value="Support research",
                value_type="string",
                status="confirmed",
                source=RequirementFactSource(type="user", message_id="message-1"),
                revision=1,
            ),
        ],
    )
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/internal/v2/agent-design-proposals",
            params={"workspace_id": "workspace-1", "request_id": "request-1"},
            headers={"Authorization": f"Bearer {_token()}"},
            json={"proposal_id": "proposal-api", "context": context.model_dump(mode="json")},
        )

    assert response.status_code == 201
    assert response.json()["id"] == "proposal-api"
    assert response.json()["pending_decisions"][0]["fact_key"] == "agent.scenarios"
