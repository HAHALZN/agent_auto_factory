from __future__ import annotations

import asyncio
import os
from uuid import UUID, uuid4

import pytest
from agent_contracts import (
    HumanTaskRequest,
    HumanTaskStatus,
    HumanTaskSubmissionRequest,
    WorkflowRunStatus,
)
from agent_sdk.db.models import WorkflowRunRecord
from agent_sdk.db.session import Database
from runtime_api.human_tasks import HumanTaskConflict, HumanTaskRepository

DATABASE_URL = os.environ.get("TEST_RUNTIME_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="a migrated PostgreSQL runtime database is required",
)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_claim_is_exclusive_and_submission_is_idempotent() -> None:
    assert DATABASE_URL is not None
    database = Database(DATABASE_URL)
    workspace_id = uuid4()
    run_id: UUID | None = None
    try:
        async with database.session(workspace_id=workspace_id) as session:
            run = WorkflowRunRecord(
                workspace_id=workspace_id,
                release_id=uuid4(),
                graph_id="human-task-integration",
                graph_version="1.0.0",
                entrypoint_id="main",
                status=WorkflowRunStatus.WAITING_EXTERNAL.value,
                input={},
                trace_id=str(uuid4()),
                thread_id=str(uuid4()),
                compiler_version="integration-test",
                execution_request={},
                checkpoint={},
                created_by="integration-test",
            )
            session.add(run)
            await session.flush()
            task = await HumanTaskRepository(session, workspace_id).create_for_stage(
                run=run,
                stage_id="contract_review",
                node_id="contract_review",
                delegation_sequence=0,
                request=HumanTaskRequest(
                    objective="确认合同",
                    output_schema={
                        "type": "object",
                        "properties": {"approved": {"type": "boolean"}},
                        "required": ["approved"],
                    },
                ),
            )
            run.waiting_task_id = task.id
            run_id = run.id
            task_id = task.id

        actors = [uuid4(), uuid4()]

        async def claim(actor_id: UUID) -> UUID | HumanTaskConflict:
            try:
                async with database.session(workspace_id=workspace_id) as session:
                    await HumanTaskRepository(session, workspace_id).claim(
                        task_id,
                        actor_id=actor_id,
                        expected_version=1,
                    )
                return actor_id
            except HumanTaskConflict as exc:
                return exc

        outcomes = await asyncio.gather(*(claim(actor) for actor in actors))
        winners = [item for item in outcomes if isinstance(item, UUID)]
        conflicts = [item for item in outcomes if isinstance(item, HumanTaskConflict)]
        assert len(winners) == 1
        assert len(conflicts) == 1
        next_actor = next(actor for actor in actors if actor != winners[0])
        async with database.session(workspace_id=workspace_id) as session:
            repository = HumanTaskRepository(session, workspace_id)
            released = await repository.release(
                task_id,
                actor_id=winners[0],
                expected_version=2,
            )
            assert released.status == HumanTaskStatus.OPEN.value
        async with database.session(workspace_id=workspace_id) as session:
            reclaimed = await HumanTaskRepository(session, workspace_id).claim(
                task_id,
                actor_id=next_actor,
                expected_version=3,
            )
            assert reclaimed.claimed_by == next_actor
        with pytest.raises(PermissionError, match="another member"):
            async with database.session(workspace_id=workspace_id) as session:
                await HumanTaskRepository(session, workspace_id).submit(
                    task_id,
                    actor_id=winners[0],
                    submission=HumanTaskSubmissionRequest(
                        submission_id="submission-not-claimant",
                        output={"approved": True},
                    ),
                )

        invalid_submission = HumanTaskSubmissionRequest(
            submission_id="submission-invalid",
            output={},
        )
        submission = HumanTaskSubmissionRequest(
            submission_id="submission-1",
            output={"approved": True},
        )
        async with database.session(workspace_id=workspace_id) as session:
            repository = HumanTaskRepository(session, workspace_id)
            needs_revision, invalid_run = await repository.submit(
                task_id,
                actor_id=next_actor,
                submission=invalid_submission,
            )
            assert needs_revision.status == HumanTaskStatus.NEEDS_REVISION.value
            assert needs_revision.validation_errors
            assert invalid_run is None
            completed, resumed = await repository.submit(
                task_id,
                actor_id=next_actor,
                submission=submission,
            )
            duplicate, duplicate_run = await repository.submit(
                task_id,
                actor_id=next_actor,
                submission=submission,
            )
            assert completed.status == HumanTaskStatus.COMPLETED.value
            assert resumed is not None
            assert duplicate.id == completed.id
            assert duplicate_run is None
    finally:
        if run_id is not None:
            async with database.session(workspace_id=workspace_id) as session:
                run = await session.get(WorkflowRunRecord, run_id)
                if run is not None:
                    await session.delete(run)
        await database.dispose()
