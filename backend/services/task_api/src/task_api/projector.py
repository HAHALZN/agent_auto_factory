from __future__ import annotations

from uuid import UUID, uuid5

from agent_contracts import (
    BuildStatus,
    BusinessTaskStatus,
    BusinessTaskType,
    DesignSolutionPayload,
    DesignTurnResponseKind,
    DesignTurnResult,
    ReviseSolutionPayload,
    RunStatus,
    SolutionManifest,
    content_sha256,
)
from agent_sdk.db.models import (
    Approval,
    BlockSubgraphRevisionRecord,
    BlueprintRevisionRecord,
    Build,
    BusinessTask,
    CustomizationRequestRecord,
    DesignMessage,
    EditProposalRecord,
    EvaluationRecord,
    ManifestRevisionRecord,
    Requirement,
    RequirementVersionRecord,
    ResourceDraftRecord,
    Run,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from task_api.errors import TaskConflict


class BusinessDomainProjector:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def bind(self, task: BusinessTask) -> None:
        task_type = BusinessTaskType(task.task_type)
        if task_type is BusinessTaskType.RUN_SOLUTION and task.domain_type == "build_sandbox":
            build = await self.session.scalar(
                select(Build).where(
                    Build.id == UUID(task.domain_id),
                    Build.workspace_id == task.workspace_id,
                )
            )
            if build is None:
                raise TaskConflict("sandbox task references an unavailable build")
            return
        if task_type in {
            BusinessTaskType.DESIGN_SOLUTION,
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
                select(Build).where(Build.id == UUID(task.domain_id)).with_for_update()
            )
            if build is None:
                raise TaskConflict("bound build disappeared")
            if status is BusinessTaskStatus.SUCCEEDED:
                if task_type is BusinessTaskType.DESIGN_SOLUTION:
                    await self._project_design_turn(build, task)
                elif task_type is BusinessTaskType.PLAN_SOLUTION:
                    await self._project_manifest(build, task)
                elif task_type is BusinessTaskType.REVISE_SOLUTION:
                    await self._project_edit_proposal(build, task)
                elif task_type is BusinessTaskType.EVALUATE_SOLUTION:
                    await self._project_evaluation(build, task)
            elif status is BusinessTaskStatus.FAILED:
                error_code = (task.error or {}).get("code")
                if task_type is BusinessTaskType.DESIGN_SOLUTION:
                    build.status = BuildStatus.NEEDS_INPUT
                    await self._fail_customization(task)
                elif task_type is BusinessTaskType.PLAN_SOLUTION and error_code == "CAPABILITY_GAP":
                    build.status = BuildStatus.NEEDS_CAPABILITY
                else:
                    build.status = (
                        BuildStatus.EVALUATION_FAILED
                        if task_type is BusinessTaskType.EVALUATE_SOLUTION
                        else BuildStatus.CANCELLED
                    )
            elif status is BusinessTaskStatus.CANCELLED:
                build.status = (
                    BuildStatus.NEEDS_INPUT
                    if task_type is BusinessTaskType.DESIGN_SOLUTION
                    else BuildStatus.CANCELLED
                )
                if task_type is BusinessTaskType.DESIGN_SOLUTION:
                    await self._fail_customization(task, cancelled=True)
            return
        if task.domain_type == "build_sandbox":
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
                layout={"nodes": []},
                content_sha256=content_sha256(manifest),
                created_by=task.created_by,
            )
        )
        build.current_manifest_revision = revision
        build.status = BuildStatus.GENERATED

    async def _project_design_turn(self, build: Build, task: BusinessTask) -> None:
        if not task.result:
            raise TaskConflict("design task succeeded without a result")
        payload = DesignSolutionPayload.model_validate(task.input)
        result = DesignTurnResult.model_validate(task.result)
        if payload.customization_request_id is not None:
            await self._project_customization(build, task, payload, result)
            return
        requirement = await self.session.scalar(
            select(Requirement).where(Requirement.id == build.requirement_id).with_for_update()
        )
        if requirement is None:
            raise TaskConflict("design build requirement disappeared")
        if (
            requirement.current_version != payload.requirement_version
            or (build.current_manifest_revision or 0) != payload.manifest_revision
            or (build.current_blueprint_revision or 0) != payload.blueprint_revision
        ):
            task.result = {
                **task.result,
                "projection_status": "STALE_BASELINE",
                "projection_error": (
                    "设计结果基于过期的 Requirement version 或 Manifest revision，未写入当前设计"
                ),
            }
            return
        if result.response_kind in {
            DesignTurnResponseKind.CAPABILITY_ANSWER,
            DesignTurnResponseKind.AGENT_ANSWER,
            DesignTurnResponseKind.SMART_DELETE_ANALYSIS,
            DesignTurnResponseKind.BLOCK_SELECTION_BLOCKED,
        }:
            next_sequence = (
                await self.session.scalar(
                    select(func.coalesce(func.max(DesignMessage.sequence), 0) + 1).where(
                        DesignMessage.build_id == build.id
                    )
                )
                or 1
            )
            self.session.add(
                DesignMessage(
                    workspace_id=task.workspace_id,
                    build_id=build.id,
                    sequence=next_sequence,
                    role="assistant",
                    content=result.assistant_message,
                    business_task_id=task.id,
                    requirement_version=requirement.current_version,
                    manifest_revision=payload.manifest_revision,
                    blueprint_revision=payload.blueprint_revision,
                    block_id=payload.construction_state.focused_block_id,
                    created_by=task.created_by,
                )
            )
            if result.construction_state is not None:
                build.construction_state = result.construction_state.model_dump(mode="json")
            task.result = {
                **result.model_dump(mode="json"),
                "proposal_id": None,
                "requirement_version": requirement.current_version,
            }
            return
        next_version = requirement.current_version + 1
        self.session.add(
            RequirementVersionRecord(
                workspace_id=task.workspace_id,
                requirement_id=requirement.id,
                version=next_version,
                spec=result.requirement.model_dump(mode="json"),
                change_summary="Conversational design turn",
                created_by=task.created_by,
            )
        )
        requirement.current_version = next_version
        requirement.status = "ANALYZED"
        build.requirement_version = next_version
        next_sequence = (
            await self.session.scalar(
                select(func.coalesce(func.max(DesignMessage.sequence), 0) + 1).where(
                    DesignMessage.build_id == build.id
                )
            )
            or 1
        )
        self.session.add(
            DesignMessage(
                workspace_id=task.workspace_id,
                build_id=build.id,
                sequence=next_sequence,
                role="assistant",
                content=result.assistant_message,
                business_task_id=task.id,
                requirement_version=next_version,
                manifest_revision=payload.manifest_revision,
                blueprint_revision=payload.blueprint_revision,
                block_id=(
                    result.construction_state.focused_block_id
                    if result.construction_state
                    else payload.construction_state.focused_block_id
                ),
                created_by=task.created_by,
            )
        )
        if result.construction_state is not None:
            build.construction_state = result.construction_state.model_dump(mode="json")

        if result.response_kind is DesignTurnResponseKind.BLUEPRINT_PROPOSAL:
            assert result.blueprint_proposal is not None
            stored = []
            for candidate in [result.blueprint_proposal, *result.alternative_blueprints]:
                proposal = EditProposalRecord(
                    workspace_id=task.workspace_id,
                    build_id=build.id,
                    kind="blueprint_proposal",
                    base_revision=candidate.base_revision,
                    patch=[],
                    validation={
                        "valid": candidate.validation.valid,
                        "validated_by": "algorithm",
                        "validation_errors": candidate.validation.errors,
                        "validation_warnings": candidate.validation.warnings,
                        "readiness": result.readiness.model_dump(mode="json"),
                        "score": candidate.score,
                        "reason": candidate.reason,
                    },
                    scope_type="blueprint",
                    scope_id=None,
                    candidate_artifact=candidate.candidate.model_dump(mode="json"),
                    created_by=task.created_by,
                )
                self.session.add(proposal)
                await self.session.flush()
                stored.append(candidate.model_copy(update={"proposal_id": str(proposal.id)}))
            build.construction_state = {
                **build.construction_state,
                "pending_proposal_id": stored[0].proposal_id,
            }
            build.status = BuildStatus.NEEDS_INPUT
            task.result = {
                **result.model_dump(mode="json"),
                "blueprint_proposal": stored[0].model_dump(mode="json"),
                "alternative_blueprints": [item.model_dump(mode="json") for item in stored[1:]],
                "proposal_id": stored[0].proposal_id,
                "requirement_version": next_version,
            }
            return

        if result.response_kind is DesignTurnResponseKind.BLOCK_GRAPH_PROPOSAL:
            assert result.block_proposal is not None
            block_candidate = result.block_proposal
            proposal = EditProposalRecord(
                workspace_id=task.workspace_id,
                build_id=build.id,
                kind="block_graph_proposal",
                base_revision=block_candidate.base_revision,
                patch=[],
                validation={
                    "valid": block_candidate.validation.valid,
                    "validated_by": "algorithm",
                    "validation_errors": block_candidate.validation.errors,
                    "validation_warnings": block_candidate.validation.warnings,
                    "impact_summary": block_candidate.change_summary,
                    "commands": [
                        command.model_dump(mode="json") for command in block_candidate.commands
                    ],
                    "readiness": result.readiness.model_dump(mode="json"),
                },
                scope_type="block_subgraph",
                scope_id=block_candidate.block_id,
                candidate_artifact=block_candidate.candidate.model_dump(mode="json"),
                created_by=task.created_by,
            )
            self.session.add(proposal)
            await self.session.flush()
            persisted = block_candidate.model_copy(update={"proposal_id": str(proposal.id)})
            build.construction_state = {
                **build.construction_state,
                "pending_proposal_id": str(proposal.id),
            }
            build.status = BuildStatus.NEEDS_INPUT
            task.result = {
                **result.model_dump(mode="json"),
                "block_proposal": persisted.model_dump(mode="json"),
                "proposal_id": str(proposal.id),
                "requirement_version": next_version,
            }
            return

        if result.blueprint is not None and result.response_kind in {
            DesignTurnResponseKind.BLOCK_COMPLETE,
            DesignTurnResponseKind.MANIFEST_COMPILED,
        }:
            blueprint_revision = (build.current_blueprint_revision or 0) + 1
            self.session.add(
                BlueprintRevisionRecord(
                    workspace_id=task.workspace_id,
                    build_id=build.id,
                    revision=blueprint_revision,
                    blueprint=result.blueprint.model_dump(mode="json"),
                    content_sha256=content_sha256(result.blueprint),
                    created_by=task.created_by,
                )
            )
            build.current_blueprint_revision = blueprint_revision
            build.construction_state = {
                **build.construction_state,
                "blueprint_revision": blueprint_revision,
            }
            action = payload.construction_action
            if action is not None and action.action == "finish_block":
                block_record = await self.session.scalar(
                    select(BlockSubgraphRevisionRecord)
                    .where(
                        BlockSubgraphRevisionRecord.build_id == build.id,
                        BlockSubgraphRevisionRecord.block_id == action.block_id,
                    )
                    .order_by(BlockSubgraphRevisionRecord.revision.desc())
                    .limit(1)
                )
                if block_record is None:
                    raise TaskConflict("completed block has no persisted subgraph revision")
                block_record.status = "CONFIRMED"
            if result.compiled_manifest is not None:
                manifest_revision = (build.current_manifest_revision or 0) + 1
                self.session.add(
                    ManifestRevisionRecord(
                        workspace_id=task.workspace_id,
                        build_id=build.id,
                        revision=manifest_revision,
                        manifest=result.compiled_manifest.model_dump(mode="json"),
                        layout={"nodes": []},
                        content_sha256=content_sha256(result.compiled_manifest),
                        created_by=task.created_by,
                    )
                )
                build.current_manifest_revision = manifest_revision
                build.status = BuildStatus.GENERATED
            else:
                build.status = BuildStatus.NEEDS_INPUT
            task.result = {
                **result.model_dump(mode="json"),
                "proposal_id": None,
                "blueprint_revision": blueprint_revision,
                "requirement_version": next_version,
            }
            return
        proposal_id = None
        if result.proposal is not None:
            proposal = EditProposalRecord(
                workspace_id=task.workspace_id,
                build_id=build.id,
                kind="design_turn",
                base_revision=result.proposal.base_revision,
                patch=result.proposal.patch,
                validation={
                    "valid": result.proposal.validation.valid,
                    "validated_by": "algorithm",
                    "validation_errors": result.proposal.validation.errors,
                    "validation_warnings": result.proposal.validation.warnings,
                    "affected_nodes": result.proposal.affected_nodes,
                    "impact_summary": result.proposal.change_summary,
                    "invalidated_evidence": ["evaluation_report"],
                    "candidate_manifest": result.proposal.manifest.model_dump(mode="json"),
                    "commands": [
                        command.model_dump(mode="json") for command in result.proposal.commands
                    ],
                    "readiness": result.readiness.model_dump(mode="json"),
                    "execution_plan": (
                        result.execution_plan.model_dump(mode="json")
                        if result.execution_plan
                        else None
                    ),
                    "planning_feedback": (
                        {
                            "token": result.planning_feedback_token,
                            "candidate_id": result.recommended_plan.id,
                            "accepted": None,
                            "operations": [
                                operation.model_dump(mode="json")
                                for operation in result.recommended_plan.operations
                            ],
                            "alternatives": [
                                candidate.id for candidate in result.alternative_plans
                            ],
                            "retrieval_sources": [
                                item.model_dump(mode="json")
                                for item in result.retrieval_explanations
                            ],
                        }
                        if result.planning_feedback_token and result.recommended_plan
                        else None
                    ),
                },
                created_by=task.created_by,
            )
            self.session.add(proposal)
            await self.session.flush()
            proposal_id = str(proposal.id)
        else:
            self.session.add(
                EditProposalRecord(
                    workspace_id=task.workspace_id,
                    build_id=build.id,
                    kind="design_turn_readiness",
                    base_revision=payload.manifest_revision,
                    patch=[],
                    validation={
                        "valid": True,
                        "validated_by": "algorithm",
                        "validation_errors": [],
                        "affected_nodes": [],
                        "impact_summary": [],
                        "invalidated_evidence": [],
                        "readiness": result.readiness.model_dump(mode="json"),
                        "execution_plan": (
                            result.execution_plan.model_dump(mode="json")
                            if result.execution_plan
                            else None
                        ),
                    },
                    created_by=task.created_by,
                )
            )
        build.status = (
            BuildStatus.NEEDS_INPUT
            if result.questions or not result.readiness.ready_for_test
            else (
                BuildStatus.GENERATED
                if build.current_manifest_revision is not None
                else BuildStatus.NEEDS_INPUT
            )
        )
        task.result = {
            **result.model_dump(mode="json"),
            "proposal_id": proposal_id,
            "requirement_version": next_version,
        }

    async def _project_customization(
        self,
        build: Build,
        task: BusinessTask,
        payload: DesignSolutionPayload,
        result: DesignTurnResult,
    ) -> None:
        assert payload.customization_request_id is not None
        record = await self.session.scalar(
            select(CustomizationRequestRecord)
            .where(
                CustomizationRequestRecord.id == UUID(payload.customization_request_id),
                CustomizationRequestRecord.build_id == build.id,
            )
            .with_for_update()
        )
        if record is None:
            raise TaskConflict("customization request disappeared")
        if (build.current_manifest_revision or 0) != payload.manifest_revision:
            record.status = "REJECTED"
            record.error = {
                "code": "STALE_BASELINE",
                "message": "customization result is based on a stale manifest revision",
            }
            return
        decision = result.customization_decision
        if decision is None or result.proposal is None:
            raise TaskConflict("customization task succeeded without a decision and proposal")
        proposal = EditProposalRecord(
            workspace_id=task.workspace_id,
            build_id=build.id,
            kind="customer_customization",
            base_revision=result.proposal.base_revision,
            patch=result.proposal.patch,
            validation={
                "valid": result.proposal.validation.valid,
                "validated_by": "algorithm",
                "validation_errors": result.proposal.validation.errors,
                "validation_warnings": result.proposal.validation.warnings,
                "affected_nodes": result.proposal.affected_nodes,
                "affected_block_ids": result.proposal.affected_block_ids,
                "impact_summary": result.proposal.change_summary,
                "invalidated_evidence": [
                    "evaluation_report",
                    "solution_lock",
                    "delivery_manifest",
                ],
                "candidate_manifest": result.proposal.manifest.model_dump(mode="json"),
                "commands": [
                    command.model_dump(mode="json") for command in result.proposal.commands
                ],
                "customization_request_id": str(record.id),
                "customization_mode": decision.mode.value,
                "scope_expansion": (
                    result.proposal.scope_expansion.model_dump(mode="json")
                    if result.proposal.scope_expansion
                    else None
                ),
                "resource_drafts": [
                    draft.model_dump(mode="json") for draft in result.proposal.resource_drafts
                ],
                "capability_gap": (
                    result.proposal.capability_gap.model_dump(mode="json")
                    if result.proposal.capability_gap
                    else None
                ),
            },
            created_by=task.created_by,
        )
        self.session.add(proposal)
        await self.session.flush()
        record.proposal_id = proposal.id
        record.decision = decision.model_dump(mode="json")
        for draft in decision.resource_drafts:
            self.session.add(
                ResourceDraftRecord(
                    id=UUID(draft.id),
                    workspace_id=task.workspace_id,
                    build_id=build.id,
                    customization_request_id=record.id,
                    resource_id=draft.resource_id,
                    resource_type=draft.resource_type,
                    proposed_version=draft.proposed_version,
                    content=draft.content,
                    content_sha256=draft.content_sha256,
                    status=draft.status,
                    target_node_id=draft.target_node_id,
                    target_slot=draft.target_slot,
                    approved_by=None,
                    approval_comment="",
                )
            )
        if decision.capability_gap is not None:
            record.status = "NEEDS_CAPABILITY"
        elif decision.resource_drafts:
            record.status = "NEEDS_RESOURCE"
        elif result.proposal.validation.valid:
            record.status = "PROPOSAL_READY"
        else:
            record.status = "REJECTED"
        task.result = {
            **result.model_dump(mode="json"),
            "proposal_id": str(proposal.id),
            "customization_request_id": str(record.id),
        }

    async def _fail_customization(
        self,
        task: BusinessTask,
        *,
        cancelled: bool = False,
    ) -> None:
        try:
            payload = DesignSolutionPayload.model_validate(task.input)
        except ValueError:
            return
        if payload.customization_request_id is None:
            return
        record = await self.session.scalar(
            select(CustomizationRequestRecord)
            .where(CustomizationRequestRecord.id == UUID(payload.customization_request_id))
            .with_for_update()
        )
        if record is not None:
            record.status = "REJECTED"
            record.error = task.error or {
                "code": "CANCELLED",
                "message": "customization task was cancelled" if cancelled else "task failed",
            }

    async def _project_edit_proposal(self, build: Build, task: BusinessTask) -> None:
        if not task.result or not isinstance(task.result.get("manifest"), dict):
            raise TaskConflict("revision task succeeded without a manifest")
        if not isinstance(task.result.get("patch"), list):
            raise TaskConflict("revision task succeeded without a patch")
        payload = ReviseSolutionPayload.model_validate(task.input)
        proposal = EditProposalRecord(
            workspace_id=task.workspace_id,
            build_id=build.id,
            kind="graph_commands" if payload.commands else "natural_language",
            base_revision=payload.base_revision,
            patch=task.result["patch"],
            validation={
                "valid": True,
                "validated_by": "algorithm",
                "validation_errors": [],
                "affected_nodes": task.result.get("affected_nodes", []),
                "impact_summary": task.result.get("change_summary", []),
                "invalidated_evidence": ["evaluation_report"],
            },
            created_by=task.created_by,
        )
        self.session.add(proposal)
        await self.session.flush()
        task.result = {
            **task.result,
            "proposal_id": str(proposal.id),
        }

    async def _project_evaluation(self, build: Build, task: BusinessTask) -> None:
        if not task.result or not isinstance(task.result.get("evaluation_report"), dict):
            raise TaskConflict("evaluation task succeeded without a report")
        if build.current_manifest_revision is None:
            raise TaskConflict("evaluated build has no manifest revision")
        report = {
            **task.result["evaluation_report"],
            "execution_plan": task.result.get("execution_plan"),
            "solution_lock": task.result.get("solution_lock"),
            "delivery_manifest": task.result.get("delivery_manifest"),
        }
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
        build.status = BuildStatus.READY_FOR_REVIEW if passed else BuildStatus.EVALUATION_FAILED
