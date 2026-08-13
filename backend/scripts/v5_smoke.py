"""Run the seeded all-Human V5 workflow through the public Control API."""

from __future__ import annotations

import argparse
import asyncio
import os
from dataclasses import dataclass
from uuid import UUID, uuid4

import httpx
from agent_contracts import (
    ClaimHumanTaskV5Request,
    CreateWorkflowRunV5Request,
    ExecutionPlanSnapshot,
    HumanTaskSubmissionV5,
    HumanTaskV5,
    LocalTokenResponse,
    RuntimeDebuggerV5View,
    SubmitHumanTaskV5Request,
    WorkflowReleaseV5,
    WorkflowRunV5View,
    content_sha256,
)

from backend.scripts.v5_demo import (
    DEMO_FINAL_OUTPUT,
    DEMO_INPUT,
    WORKSPACE_ID,
    demo_release_package,
)


@dataclass(frozen=True, slots=True)
class V5SmokeResult:
    run_id: UUID
    status: str
    revision_loops: int
    gate_decisions: int
    checkpoints: int
    worker_invocations: int
    final_output_hash: str


class V5SmokeClient:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self.key_prefix = f"v5-smoke:{uuid4()}"

    async def run(self) -> V5SmokeResult:
        await self._authenticate()
        run_id = await self._start_through_checkpoint()
        return await self._finish_from_checkpoint(run_id)

    async def start_through_checkpoint(self) -> UUID:
        await self._authenticate()
        return await self._start_through_checkpoint()

    async def finish_from_checkpoint(self, run_id: UUID) -> V5SmokeResult:
        await self._authenticate()
        return await self._finish_from_checkpoint(run_id)

    async def _authenticate(self) -> None:
        ready = await self._json("GET", "/ready")
        if not isinstance(ready, dict) or ready.get("status") != "ready":
            raise RuntimeError("Control API is not ready")
        token_body = await self._json(
            "POST",
            "/api/v2/auth/local-token",
            payload={
                "subject": "designer@example.test",
                "workspace_id": str(WORKSPACE_ID),
            },
            guarded=False,
        )
        token = LocalTokenResponse.model_validate(token_body)
        self.client.headers.update(
            {
                "Authorization": f"Bearer {token.access_token}",
                "X-Workspace-ID": str(WORKSPACE_ID),
            }
        )

    async def _start_through_checkpoint(self) -> UUID:
        expected_release = demo_release_package().release
        release = WorkflowReleaseV5.model_validate(
            await self._json(
                "GET", f"/api/v5/workflow-releases/{expected_release.id}"
            )
        )
        if release.manifest_hash != expected_release.manifest_hash:
            raise RuntimeError("seeded V5 demo Release hash does not match source")
        snapshot = ExecutionPlanSnapshot.model_validate(
            await self._json(
                "GET", f"/api/v5/execution-plan-snapshots/{release.snapshot_ref.id}"
            )
        )
        run = WorkflowRunV5View.model_validate(
            await self._json(
                "POST",
                f"/api/v5/workflow-releases/{release.id}/runs",
                payload=CreateWorkflowRunV5Request(
                    workspace_id=WORKSPACE_ID,
                    release_ref={
                        "id": str(release.id),
                        "version": release.version,
                        "content_sha256": release.manifest_hash,
                    },
                    snapshot=snapshot,
                    input=DEMO_INPUT,
                    idempotency_key=f"{self.key_prefix}:run",
                ).model_dump(mode="json"),
            )
        )

        action_a = await self._claim(await self._active_task(run.id))
        if action_a.action_id != "collect_sources":
            raise RuntimeError("V5 smoke did not start at Action A")
        contract_ref = action_a.request.get("action_contract_ref")
        if (
            not isinstance(contract_ref, dict)
            or contract_ref.get("id") != "collect_sources"
            or action_a.request.get("sla_seconds") != 86400
            or action_a.deadline_at is None
        ):
            raise RuntimeError("V5 smoke Human Task did not lock its Contract and SLA")
        await self._submit(action_a, "action-a", output={"sources": "source-1"})

        action_b = await self._claim(await self._active_task(run.id))
        if action_b.action_id != "synthesize_findings":
            raise RuntimeError("V5 smoke did not advance to Action B")
        rejected = await self._submit(
            action_b,
            "action-b-rejected",
            output={"wrong": "draft"},
        )
        if rejected.task.status != "NEEDS_REVISION":
            raise RuntimeError("V5 smoke did not exercise the revision loop")
        accepted_b = await self._submit(
            rejected.task,
            "action-b-revised",
            output={"draft": "evidence-backed draft"},
        )
        if accepted_b.task.status != "COMPLETED":
            raise RuntimeError("revised Action B output was not accepted")
        waiting = WorkflowRunV5View.model_validate(
            await self._json("GET", f"/api/v5/runs/{run.id}")
        )
        debugger = RuntimeDebuggerV5View.model_validate(
            await self._json("GET", f"/api/v5/runs/{run.id}/debugger")
        )
        if waiting.status != "WAITING_FOR_HUMAN":
            raise RuntimeError("V5 smoke Run is not resumable at its Human gate")
        if len(debugger.checkpoints) != 1:
            raise RuntimeError("V5 smoke did not persist the first Stage checkpoint")
        return run.id

    async def _finish_from_checkpoint(self, run_id: UUID) -> V5SmokeResult:
        gate = await self._claim(await self._active_task(run_id))
        if gate.kind != "GATE_DECISION":
            raise RuntimeError("V5 smoke did not reach the Human gate")
        await self._submit(
            gate,
            "gate-approved",
            decision_id="approval",
            selected_route="approve",
        )

        action_c = await self._claim(await self._active_task(run_id))
        if action_c.action_id != "default_action":
            raise RuntimeError("V5 smoke did not advance to Action C")
        await self._submit(action_c, "action-c", output=DEMO_FINAL_OUTPUT)

        completed = WorkflowRunV5View.model_validate(
            await self._json("GET", f"/api/v5/runs/{run_id}")
        )
        debugger = RuntimeDebuggerV5View.model_validate(
            await self._json("GET", f"/api/v5/runs/{run_id}/debugger")
        )
        if completed.status != "COMPLETED" or completed.output != DEMO_FINAL_OUTPUT:
            raise RuntimeError("V5 smoke Run did not complete with the locked output")
        if len(debugger.action_executions) != 3 or len(debugger.human_tasks) != 4:
            raise RuntimeError("V5 smoke trace does not contain three Actions and one gate")
        if len(debugger.checkpoints) != 2:
            raise RuntimeError("V5 smoke trace does not contain two Stage checkpoints")
        if debugger.invocations:
            raise RuntimeError("all-Human V5 smoke unexpectedly invoked a capability Worker")
        revised_task = next(
            task
            for task in debugger.human_tasks
            if task.action_id == "synthesize_findings"
        )
        revision_history = revised_task.request.get("revision_history")
        if (
            not isinstance(revision_history, list)
            or len(revision_history) != 1
            or not isinstance(revision_history[0], dict)
            or revision_history[0].get("round") != 1
        ):
            raise RuntimeError("V5 smoke revision history did not survive recovery")
        return V5SmokeResult(
            run_id=run_id,
            status=str(completed.status),
            revision_loops=1,
            gate_decisions=1,
            checkpoints=len(debugger.checkpoints),
            worker_invocations=len(debugger.invocations),
            final_output_hash=content_sha256(completed.output or {}),
        )

    async def _active_task(self, run_id: UUID) -> HumanTaskV5:
        body = await self._json("GET", "/api/v5/human-tasks?scope=all")
        if not isinstance(body, list):
            raise RuntimeError("Human Task listing returned an invalid response")
        active = [
            task
            for item in body
            if (task := HumanTaskV5.model_validate(item)).run_id == run_id
            and task.status not in {"COMPLETED", "CANCELLED"}
        ]
        if len(active) != 1:
            raise RuntimeError(f"expected one active Human Task, found {len(active)}")
        return active[0]

    async def _claim(self, task: HumanTaskV5) -> HumanTaskV5:
        return HumanTaskV5.model_validate(
            await self._json(
                "POST",
                f"/api/v5/human-tasks/{task.id}/claim",
                payload=ClaimHumanTaskV5Request(
                    expected_version=task.version,
                    idempotency_key=f"{self.key_prefix}:claim:{task.id}:{task.version}",
                ).model_dump(mode="json"),
            )
        )

    async def _submit(
        self,
        task: HumanTaskV5,
        label: str,
        *,
        output: dict[str, object] | None = None,
        decision_id: str | None = None,
        selected_route: str | None = None,
    ) -> HumanTaskSubmissionV5:
        return HumanTaskSubmissionV5.model_validate(
            await self._json(
                "POST",
                f"/api/v5/human-tasks/{task.id}/submissions",
                payload=SubmitHumanTaskV5Request(
                    submission_id=f"{self.key_prefix}:{label}",
                    expected_version=task.version,
                    output=output,
                    decision_id=decision_id,
                    selected_route=selected_route,
                ).model_dump(mode="json"),
            )
        )

    async def _json(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, object] | None = None,
        guarded: bool = True,
    ) -> object:
        headers = (
            {"Idempotency-Key": f"{self.key_prefix}:{uuid4()}"}
            if guarded and method != "GET"
            else None
        )
        response = await self.client.request(method, path, json=payload, headers=headers)
        if response.status_code >= 400:
            raise RuntimeError(
                f"{method} {path} failed with {response.status_code}: {response.text}"
            )
        return response.json()


async def run(base_url: str) -> V5SmokeResult:
    async with httpx.AsyncClient(
        base_url=base_url.rstrip("/"), timeout=httpx.Timeout(60.0, connect=3.0)
    ) as client:
        return await V5SmokeClient(client).run()


async def start_through_checkpoint(base_url: str) -> UUID:
    async with httpx.AsyncClient(
        base_url=base_url.rstrip("/"), timeout=httpx.Timeout(60.0, connect=3.0)
    ) as client:
        return await V5SmokeClient(client).start_through_checkpoint()


async def finish_from_checkpoint(base_url: str, run_id: UUID) -> V5SmokeResult:
    async with httpx.AsyncClient(
        base_url=base_url.rstrip("/"), timeout=httpx.Timeout(60.0, connect=3.0)
    ) as client:
        return await V5SmokeClient(client).finish_from_checkpoint(run_id)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--base-url",
        default=os.environ.get("CONTROL_API_BASE_URL", "http://127.0.0.1:8000"),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--start-only", action="store_true")
    mode.add_argument("--resume-run-id", type=UUID)
    options = parser.parse_args()
    if options.start_only:
        run_id = asyncio.run(start_through_checkpoint(options.base_url))
        print(f"run_id={run_id}")
        print("status=WAITING_FOR_HUMAN")
        print("checkpoints=1")
        return
    result = asyncio.run(
        finish_from_checkpoint(options.base_url, options.resume_run_id)
        if options.resume_run_id is not None
        else run(options.base_url)
    )
    print(f"run_id={result.run_id}")
    print(f"status={result.status}")
    print(f"revision_loops={result.revision_loops}")
    print(f"gate_decisions={result.gate_decisions}")
    print(f"checkpoints={result.checkpoints}")
    print(f"worker_invocations={result.worker_invocations}")
    print(f"final_output_hash={result.final_output_hash}")


if __name__ == "__main__":
    main()
