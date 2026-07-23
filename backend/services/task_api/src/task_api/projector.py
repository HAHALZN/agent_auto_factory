from __future__ import annotations

from uuid import UUID, uuid5

from agent_contracts import (
    BuildStatus,
    BusinessTaskStatus,
    BusinessTaskType,
    RunStatus,
    SolutionManifest,
    content_sha256,
)
from agent_sdk.db.models import (
    Approval,
    Build,
    BusinessTask,
    EvaluationRecord,
    ManifestRevisionRecord,
    Run,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from task_api.errors import TaskConflict


class BusinessDomainProjector:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def bind(self, task: BusinessTask) -> None:
        task_type = BusinessTaskType(task.task_type)
        if task_type in {
            BusinessTaskType.PLAN_SOLUTION,
            BusinessTaskType.REVISE_SOLUTION,
            BusinessTaskType.EVALUATE_SOLUTION,
        }:
            if task.domain_type != "build":
                raise TaskConflict(f"{task_type} requires domain_type=build")
            build = await self.session.scalar(
                select(Build)
                .where(
                    Build.id == UUID(task.domain_id),
                    Build.workspace_id == task.workspace_id,
                )
                .with_for_update()
            )
            if build is None:
                raise TaskConflict("business task references an unavailable build")
            build.current_business_task_id = task.id
            return
        if task.domain_type != "run":
            raise TaskConflict("RUN_SOLUTION requires domain_type=run")
        run = await self.session.scalar(
            select(Run)
            .where(
                Run.id == UUID(task.domain_id),
                Run.workspace_id == task.workspace_id,
            )
            .with_for_update()
        )
        if run is None:
            raise TaskConflict("business task references an unavailable run")
        if run.business_task_id not in {None, task.id}:
            raise TaskConflict("run is already bound to another business task")
        run.business_task_id = task.id

    async def project_terminal(self, task: BusinessTask) -> None:
        task_type = BusinessTaskType(task.task_type)
        status = BusinessTaskStatus(task.status)
        if task.domain_type == "build":
            build = await self.session.scalar(
                select(Build)
                .where(Build.id == UUID(task.domain_id))
                .with_for_update()
            )
            if build is None:
                raise TaskConflict("bound build disappeared")
            if status is BusinessTaskStatus.SUCCEEDED:
                if task_type in {
                    BusinessTaskType.PLAN_SOLUTION,
                    BusinessTaskType.REVISE_SOLUTION,
                }:
                    await self._project_manifest(build, task)
                elif task_type is BusinessTaskType.EVALUATE_SOLUTION:
                    await self._project_evaluation(build, task)
            elif status is BusinessTaskStatus.FAILED:
                build.status = (
                    BuildStatus.EVALUATION_FAILED
                    if task_type is BusinessTaskType.EVALUATE_SOLUTION
                    else BuildStatus.CANCELLED
                )
            elif status is BusinessTaskStatus.CANCELLED:
                build.status = BuildStatus.CANCELLED
            return
        if task.domain_type == "run":
            run = await self.session.scalar(
                select(Run).where(Run.id == UUID(task.domain_id)).with_for_update()
            )
            if run is None:
                raise TaskConflict("bound run disappeared")
            if status is BusinessTaskStatus.SUCCEEDED:
                run.status = RunStatus.SUCCEEDED
                run.result = task.result or {}
                run.error = None
            elif status is BusinessTaskStatus.FAILED:
                run.status = RunStatus.FAILED
                run.error = task.error
            elif status is BusinessTaskStatus.CANCELLED:
                run.status = RunStatus.CANCELLED

    async def project_approval(
        self,
        task: BusinessTask,
        *,
        node_id: str,
        required_role: str,
    ) -> None:
        if task.domain_type != "run":
            return
        run = await self.session.scalar(
            select(Run).where(Run.id == UUID(task.domain_id)).with_for_update()
        )
        if run is None:
            raise TaskConflict("bound run disappeared")
        step_id = uuid5(task.id, f"algorithm-node:{node_id}")
        existing = await self.session.scalar(
            select(Approval).where(Approval.run_id == run.id, Approval.step_id == step_id)
        )
        if existing is None:
            self.session.add(
                Approval(
                    workspace_id=task.workspace_id,
                    run_id=run.id,
                    step_id=step_id,
                    status="PENDING",
                    required_role=required_role,
                    requested_by=task.created_by,
                    comment="",
                )
            )
        run.status = RunStatus.WAITING_APPROVAL

    async def _project_manifest(self, build: Build, task: BusinessTask) -> None:
        if not task.result or not isinstance(task.result.get("manifest"), dict):
            raise TaskConflict("planning task succeeded without a manifest")
        manifest = SolutionManifest.model_validate(task.result["manifest"])
        revision = (build.current_manifest_revision or 0) + 1
        self.session.add(
            ManifestRevisionRecord(
                workspace_id=task.workspace_id,
                build_id=build.id,
                revision=revision,
                manifest=manifest.model_dump(mode="json"),
                content_sha256=content_sha256(manifest),
                created_by=task.created_by,
            )
        )
        build.current_manifest_revision = revision
        build.status = BuildStatus.GENERATED

    async def _project_evaluation(self, build: Build, task: BusinessTask) -> None:
        if not task.result or not isinstance(task.result.get("evaluation_report"), dict):
            raise TaskConflict("evaluation task succeeded without a report")
        if build.current_manifest_revision is None:
            raise TaskConflict("evaluated build has no manifest revision")
        report = task.result["evaluation_report"]
        passed = bool(report.get("passed"))
        self.session.add(
            EvaluationRecord(
                workspace_id=task.workspace_id,
                build_id=build.id,
                manifest_revision=build.current_manifest_revision,
                status="PASSED" if passed else "FAILED",
                report=report,
                artifact_id=None,
            )
        )
        build.status = (
            BuildStatus.READY_FOR_REVIEW if passed else BuildStatus.EVALUATION_FAILED
        )
