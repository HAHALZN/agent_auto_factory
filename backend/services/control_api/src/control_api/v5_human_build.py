"""Pure, Catalog-independent Human-first V5 Build Candidate construction."""

from __future__ import annotations

from datetime import datetime
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    ActionBuildCandidate,
    BuildCandidateStatus,
    ConfirmWorkflowBuildCandidateRequest,
    CreateHumanFirstBuildCandidateRequest,
    ExecutionBindingProposal,
    HumanProviderTemplate,
    ResourceRefV5,
    WorkflowBuildCandidate,
    WorkflowBuildReview,
    WorkflowRevision,
    resource_content_sha256,
)

HUMAN_GOVERNANCE_POLICY_REF = ResourceRefV5(
    id="governance.human-primary",
    version=1,
    content_sha256="b" * 64,
)


class BuildConflict(ValueError):
    pass


class HumanFirstBuildService:
    def create_candidate(
        self,
        revision: WorkflowRevision,
        request: CreateHumanFirstBuildCandidateRequest,
    ) -> WorkflowBuildCandidate:
        _validate_revision_identity(revision, request)
        actions = ordinary_actions(revision)
        templates = [
            _human_template(stage, action, request.default_eligible_roles)
            for stage, action in actions
        ]
        action_candidates: list[ActionBuildCandidate] = []
        for (stage, action), template in zip(actions, templates, strict=True):
            contract_ref = action_contract_ref(action.contract)
            proposal = ExecutionBindingProposal(
                id=uuid5(
                    NAMESPACE_URL,
                    f"v5:binding-proposal:{revision.content_hash}:{stage.id}:{action.id}",
                ),
                version=1,
                stage_id=stage.id,
                action_id=action.id,
                action_contract_ref=contract_ref,
                strategy="HUMAN_PRIMARY",
                human_template_ref=resource_ref(template),
                capability_binding_refs=[],
                fallback_order=[0],
                limits={"max_attempts": 1, "timeout_seconds": template.sla_seconds},
                governance_policy_ref=HUMAN_GOVERNANCE_POLICY_REF,
                action_validator_refs=[
                    criterion.validator_ref for criterion in action.contract.acceptance
                ],
                stage_validator_refs=[
                    criterion.validator_ref for criterion in stage.acceptance
                ],
                resolution_outcome="HUMAN_COVERED",
                status="PROPOSED",
                content_hash="0" * 64,
            )
            proposal = proposal.model_copy(
                update={"content_hash": resource_content_sha256(proposal)}
            )
            action_candidates.append(
                ActionBuildCandidate(
                    stage_id=stage.id,
                    action_id=action.id,
                    action_contract_ref=contract_ref,
                    proposal=proposal,
                    coverage="HUMAN_COVERED",
                )
            )
        candidate = WorkflowBuildCandidate(
            id=uuid5(
                NAMESPACE_URL,
                f"v5:build-candidate:{revision.id}:{revision.content_hash}:1",
            ),
            version=1,
            workflow_revision_ref=revision_ref(revision),
            status="VALIDATED",
            actions=action_candidates,
            human_provider_templates=templates,
            human_gate_ids=sorted(
                node.id for node in revision.graph.nodes if node.kind == "HUMAN_GATE"
            ),
            content_hash="0" * 64,
        )
        return candidate.model_copy(
            update={"content_hash": resource_content_sha256(candidate)}
        )

    def review(self, candidate: WorkflowBuildCandidate) -> WorkflowBuildReview:
        errors = []
        if candidate.content_hash != resource_content_sha256(candidate):
            from agent_contracts import V5ErrorCode, V5ErrorDetail

            errors.append(
                V5ErrorDetail(
                    code=V5ErrorCode.HASH_MISMATCH,
                    message="Build Candidate content hash does not match its content",
                )
            )
        return WorkflowBuildReview(
            candidate_ref=resource_ref(candidate),
            workflow_revision_ref=candidate.workflow_revision_ref,
            actions=sorted(
                candidate.actions, key=lambda item: (item.stage_id, item.action_id)
            ),
            human_gate_ids=sorted(candidate.human_gate_ids),
            execution_coverage="HUMAN_ONLY",
            blocking_errors=errors,
        )

    def confirm(
        self,
        candidate: WorkflowBuildCandidate,
        request: ConfirmWorkflowBuildCandidateRequest,
        *,
        actor_id: UUID,
        confirmed_at: datetime,
    ) -> WorkflowBuildCandidate:
        if candidate.status != BuildCandidateStatus.VALIDATED:
            raise BuildConflict("INVALID_STATE_TRANSITION")
        actual = (
            candidate.id,
            candidate.content_hash,
            candidate.workflow_revision_ref.id,
            candidate.workflow_revision_ref.content_sha256,
        )
        expected = (
            request.candidate_id,
            request.candidate_content_hash,
            str(request.workflow_revision_id),
            request.workflow_revision_hash,
        )
        if actual != expected or candidate.content_hash != resource_content_sha256(candidate):
            raise BuildConflict("CONTENT_HASH_MISMATCH")
        return candidate.model_copy(
            update={
                "status": BuildCandidateStatus.CONFIRMED,
                "confirmed_by": actor_id,
                "confirmed_at": confirmed_at,
            }
        )


def ordinary_actions(revision: WorkflowRevision):  # type: ignore[no-untyped-def]
    result = []
    for node in revision.graph.nodes:
        if node.kind != "STAGE":
            continue
        by_id = {action.id: action for action in node.stage.flow.actions}
        incoming = {action_id: 0 for action_id in by_id}
        outgoing: dict[str, list[str]] = {}
        for edge in node.stage.flow.edges:
            incoming[edge.target_action_id] += 1
            outgoing.setdefault(edge.source_action_id, []).append(edge.target_action_id)
        ready = sorted(action_id for action_id, count in incoming.items() if count == 0)
        while ready:
            action_id = ready.pop(0)
            result.append((node.stage, by_id[action_id]))
            for target in sorted(outgoing.get(action_id, [])):
                incoming[target] -= 1
                if incoming[target] == 0:
                    ready.append(target)
                    ready.sort()
    return result


def action_contract_ref(contract) -> ResourceRefV5:  # type: ignore[no-untyped-def]
    return ResourceRefV5(
        id=contract.id,
        version=contract.version,
        content_sha256=resource_content_sha256(contract),
    )


def revision_ref(revision: WorkflowRevision) -> ResourceRefV5:
    return ResourceRefV5(
        id=str(revision.id),
        version=revision.revision,
        content_sha256=revision.content_hash,
    )


def resource_ref(resource) -> ResourceRefV5:  # type: ignore[no-untyped-def]
    digest = (
        resource.content_sha256 if hasattr(resource, "content_sha256") else resource.content_hash
    )
    return ResourceRefV5(id=str(resource.id), version=resource.version, content_sha256=digest)


def _human_template(stage, action, roles: list[str]) -> HumanProviderTemplate:  # type: ignore[no-untyped-def]
    contract_ref = action_contract_ref(action.contract)
    template = HumanProviderTemplate(
        id=f"human.template.{stage.id}.{action.id}",
        version=1,
        action_contract_ref=contract_ref,
        task_instructions=action.contract.objective,
        eligible_roles=sorted(set(roles)),
        assignment_policy="SHARED_TASK_POOL",
        output_ui_schema={
            "schema_ref": contract_ref.model_dump(mode="json"),
            "presentation": "generated_from_standard_output_schema",
        },
        sla_seconds=86_400,
        escalation_policy={"after_seconds": 86_400, "target_role": "workflow_owner"},
        revision_policy={"allowed": True, "max_rounds": 5},
        rejection_semantics={"action": "RETURN_FOR_REVISION"},
        notification_policy={"on_assign": True, "on_escalate": True},
        content_sha256="0" * 64,
    )
    return template.model_copy(
        update={"content_sha256": resource_content_sha256(template)}
    )


def _validate_revision_identity(
    revision: WorkflowRevision,
    request: CreateHumanFirstBuildCandidateRequest,
) -> None:
    if (
        revision.id != request.workflow_revision_id
        or revision.content_hash != request.workflow_revision_hash
        or revision.content_hash != resource_content_sha256(revision.graph)
        or revision.status != "CONFIRMED"
    ):
        raise BuildConflict("CONTENT_HASH_MISMATCH")
    if not request.default_eligible_roles:
        raise BuildConflict("INVALID_CONTRACT")
