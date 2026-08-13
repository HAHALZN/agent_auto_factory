from __future__ import annotations

from uuid import UUID

import httpx
import pytest
from agent_contracts import (
    ClaimHumanTaskV5Request,
    CreateWorkflowRunV5Request,
    SubmitHumanTaskV5Request,
)
from runtime_api.v5_runtime import V5RuntimeEngine

from backend.scripts.v5_demo import DESIGNER_ID, demo_release_package
from backend.scripts.v5_smoke import V5SmokeClient


@pytest.mark.asyncio
async def test_smoke_client_completes_public_all_human_journey() -> None:
    package = demo_release_package()
    runtime = V5RuntimeEngine()

    def response(value: object, *, status_code: int = 200) -> httpx.Response:
        if hasattr(value, "model_dump"):
            value = value.model_dump(mode="json")  # type: ignore[attr-defined]
        return httpx.Response(status_code, json=value)

    async def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == "/ready":
            return response(
                {
                    "status": "ready",
                    "service": "control-api",
                    "foundation_commit": "a" * 40,
                    "migration_head": "0027_v5_foundation",
                }
            )
        if request.method == "POST" and path == "/api/v2/auth/local-token":
            return response(
                {"access_token": "local-test-token", "expires_in": 3600}
            )
        if request.method == "GET" and path.startswith(
            "/api/v5/workflow-releases/"
        ):
            return response(package.release)
        if request.method == "GET" and path.startswith(
            "/api/v5/execution-plan-snapshots/"
        ):
            return response(package.snapshot)
        if request.method == "POST" and path.endswith("/runs"):
            body = CreateWorkflowRunV5Request.model_validate_json(request.content)
            return response(runtime.create_run(body, actor_id=DESIGNER_ID), status_code=202)
        if request.method == "GET" and path == "/api/v5/human-tasks":
            return response(
                [item.model_dump(mode="json") for item in runtime.human_tasks.values()]
            )
        if request.method == "POST" and path.endswith("/claim"):
            task_id = UUID(path.split("/")[-2])
            body = ClaimHumanTaskV5Request.model_validate_json(request.content)
            return response(runtime.claim_task(task_id, body, actor_id=DESIGNER_ID))
        if request.method == "POST" and path.endswith("/submissions"):
            task_id = UUID(path.split("/")[-2])
            body = SubmitHumanTaskV5Request.model_validate_json(request.content)
            return response(runtime.submit_task(task_id, body, actor_id=DESIGNER_ID))
        if request.method == "GET" and path.endswith("/debugger"):
            run_id = UUID(path.split("/")[-2])
            return response(runtime.debugger(run_id))
        if request.method == "GET" and path.startswith("/api/v5/runs/"):
            run_id = UUID(path.split("/")[-1])
            return response(runtime.require_run(run_id))
        return response({"detail": f"unexpected {request.method} {path}"}, status_code=404)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://control.test"
    ) as client:
        result = await V5SmokeClient(client).run()

    assert result.status == "COMPLETED"
    assert result.revision_loops == 1
    assert result.gate_decisions == 1
    assert result.checkpoints == 2
    assert result.worker_invocations == 0
