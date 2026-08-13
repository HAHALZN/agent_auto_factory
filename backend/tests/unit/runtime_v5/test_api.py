import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import runtime_api.v5 as runtime_v5_api
from agent_contracts import CreateWorkflowRunV5Request, ExecutionPlanSnapshot, ResourceRefV5
from fastapi.testclient import TestClient
from runtime_api.main import app
from runtime_api.v5_runtime import V5RuntimeEngine

ROOT = Path(__file__).resolve().parents[4] / "tests/fixtures/top_down_v5/p3"
NOW = datetime(2026, 8, 12, tzinfo=UTC)
ACTOR = UUID("00000000-0000-0000-0000-000000000077")
WORKSPACE = UUID("00000000-0000-0000-0000-000000000001")
HEADERS = {"X-Actor-ID": str(ACTOR), "X-Workspace-ID": str(WORKSPACE)}


def _request() -> CreateWorkflowRunV5Request:
    snapshot = ExecutionPlanSnapshot.model_validate(
        json.loads((ROOT / "multi-action-human-snapshot.v5.json").read_text(encoding="utf-8"))
    )
    release = json.loads((ROOT / "multi-action-human-release.v5.json").read_text(encoding="utf-8"))
    return CreateWorkflowRunV5Request(
        workspace_id=WORKSPACE,
        release_ref=ResourceRefV5(
            id=release["id"],
            version=release["version"],
            content_sha256=release["manifest_hash"],
        ),
        snapshot=snapshot,
        input={"query": "human workflow"},
        idempotency_key="api-run-1",
    )


def test_runtime_api_creates_claims_and_submits_first_human_action(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(runtime_v5_api, "engine", V5RuntimeEngine(clock=lambda: NOW))
    monkeypatch.setattr(runtime_v5_api, "persistence_enabled", False)
    request = _request()
    client = TestClient(app)
    created = client.post(
        f"/internal/v5/workflow-releases/{request.release_ref.id}/runs",
        headers=HEADERS,
        json=request.model_dump(mode="json"),
    )
    assert created.status_code == 202
    run_id = created.json()["id"]
    debugger = client.get(f"/internal/v5/runs/{run_id}/debugger", headers=HEADERS)
    task = debugger.json()["human_tasks"][0]
    claimed = client.post(
        f"/internal/v5/human-tasks/{task['id']}/claim",
        headers=HEADERS,
        json={"expected_version": task["version"], "idempotency_key": "claim-api"},
    )
    assert claimed.status_code == 200
    submitted = client.post(
        f"/internal/v5/human-tasks/{task['id']}/submissions",
        headers=HEADERS,
        json={
            "submission_id": "submit-api",
            "expected_version": claimed.json()["version"],
            "output": {"sources": "source-1"},
        },
    )
    assert submitted.status_code == 200
    assert submitted.json()["task"]["status"] == "COMPLETED"
    executions = client.get(f"/internal/v5/runs/{run_id}/action-executions", headers=HEADERS)
    assert executions.json()[0]["status"] == "COMPLETED"
    assert len(executions.json()) == 2


def test_runtime_api_returns_frozen_not_found_error(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(runtime_v5_api, "engine", V5RuntimeEngine(clock=lambda: NOW))
    monkeypatch.setattr(runtime_v5_api, "persistence_enabled", False)
    response = TestClient(app).get(f"/internal/v5/runs/{UUID(int=999)}", headers=HEADERS)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_human_task_routes_fail_closed_without_required_permission(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    runtime = V5RuntimeEngine(clock=lambda: NOW)
    run = runtime.create_run(_request(), actor_id=ACTOR)
    task = runtime.list_tasks(run.id)[0]
    monkeypatch.setattr(runtime_v5_api, "engine", runtime)
    monkeypatch.setattr(runtime_v5_api, "persistence_enabled", False)
    monkeypatch.setattr(
        runtime_v5_api,
        "_identity",
        lambda _: runtime_v5_api.RuntimeIdentity(
            actor_id=ACTOR,
            workspace_id=WORKSPACE,
            permissions=frozenset(),
        ),
    )
    client = TestClient(app)

    listed = client.get("/internal/v5/human-tasks", headers=HEADERS)
    claimed = client.post(
        f"/internal/v5/human-tasks/{task.id}/claim",
        headers=HEADERS,
        json={"expected_version": task.version, "idempotency_key": "denied-claim"},
    )
    submitted = client.post(
        f"/internal/v5/human-tasks/{task.id}/submissions",
        headers=HEADERS,
        json={
            "submission_id": "denied-submit",
            "expected_version": task.version,
            "output": {"sources": "source-1"},
        },
    )

    assert [listed.status_code, claimed.status_code, submitted.status_code] == [403, 403, 403]
    assert all(
        response.json()["error"]["code"] == "FORBIDDEN" for response in (listed, claimed, submitted)
    )
