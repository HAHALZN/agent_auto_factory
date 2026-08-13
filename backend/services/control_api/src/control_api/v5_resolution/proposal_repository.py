from __future__ import annotations

from uuid import UUID

from agent_contracts import (
    ActionBuildCandidate,
    CapabilityResolutionReport,
    ExecutionBindingProposal,
    ResolutionOutcome,
    WorkflowBuildCandidate,
    resource_content_sha256,
)
from agent_sdk.db.v5_models import (
    ExecutionBindingProposalRecordV5,
    WorkflowBuildCandidateRecordV5,
)
from algorithm_core import propose_execution_binding
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_api.v5_registry import V5RegistryRepository
from control_api.v5_resolution.gap_repository import CapabilityGapRepository


class ResolutionProposalRepository:
    """Apply deterministic reports to an unconfirmed Build Candidate atomically."""

    def __init__(self, session: AsyncSession, *, workspace_id: UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def apply(
        self,
        candidate_id: UUID,
        reports: list[CapabilityResolutionReport],
        *,
        actor_id: UUID,
    ) -> list[ExecutionBindingProposal]:
        row = await self.session.scalar(
            select(WorkflowBuildCandidateRecordV5)
            .where(
                WorkflowBuildCandidateRecordV5.workspace_id == self.workspace_id,
                WorkflowBuildCandidateRecordV5.id == candidate_id,
            )
            .with_for_update()
        )
        if row is None:
            raise KeyError("Build Candidate not found")
        candidate = WorkflowBuildCandidate.model_validate(row.content)
        if candidate.status == "CONFIRMED":
            raise ValueError("INVALID_STATE_TRANSITION")
        by_key = {(item.stage_id, item.action_id): item for item in candidate.actions}
        report_keys = [
            (item.requirement.stage_id, item.requirement.action_id) for item in reports
        ]
        if len(report_keys) != len(set(report_keys)):
            raise ValueError("duplicate Action resolution report")

        registry = V5RegistryRepository(self.session, workspace_id=self.workspace_id)
        gaps = CapabilityGapRepository(self.session, workspace_id=self.workspace_id)
        proposals: list[ExecutionBindingProposal] = []
        for report in reports:
            if report.content_sha256 != resource_content_sha256(report):
                raise ValueError("CONTENT_HASH_MISMATCH")
            key = (report.requirement.stage_id, report.requirement.action_id)
            current = by_key.get(key)
            if current is None:
                raise ValueError("resolution report targets an unknown Action")
            requirement = report.requirement
            if (
                requirement.workflow_revision_ref != candidate.workflow_revision_ref
                or requirement.action_contract_ref != current.action_contract_ref
            ):
                raise ValueError("CONTENT_HASH_MISMATCH")
            if (
                current.proposal.limits.get("resolution_report_sha256")
                == report.content_sha256
            ):
                proposals.append(current.proposal)
                continue
            proposal, gap = propose_execution_binding(report)
            proposal = proposal.model_copy(
                update={
                    "version": current.proposal.version + 1,
                    "human_template_ref": (
                        None
                        if report.outcome is ResolutionOutcome.POLICY_BLOCKED
                        else current.proposal.human_template_ref
                    ),
                    "action_validator_refs": current.proposal.action_validator_refs,
                    "stage_validator_refs": current.proposal.stage_validator_refs,
                    "content_hash": "0" * 64,
                }
            )
            if report.ordered_candidates:
                locked = await registry.locked_provider_resources(
                    stage_id=key[0],
                    action_id=key[1],
                    candidates=report.ordered_candidates,
                )
                proposal = proposal.model_copy(
                    update={
                        "limits": {
                            **proposal.limits,
                            "resolution_report_sha256": report.content_sha256,
                            "locked_provider_resources": [
                                item.model_dump(mode="json") for item in locked
                            ],
                        }
                    }
                )
            else:
                proposal = proposal.model_copy(
                    update={
                        "limits": {
                            **proposal.limits,
                            "resolution_report_sha256": report.content_sha256,
                        }
                    }
                )
            proposal = proposal.model_copy(
                update={"content_hash": resource_content_sha256(proposal)}
            )
            if gap is not None:
                await gaps.upsert(requirement, gap, actor_id=actor_id)
            old_row = await self.session.get(
                ExecutionBindingProposalRecordV5, current.proposal.id
            )
            if old_row is not None and old_row.id != proposal.id:
                old_row.status = "REJECTED"
            proposal_row = await self.session.get(
                ExecutionBindingProposalRecordV5, proposal.id
            )
            if proposal_row is None:
                self.session.add(
                    ExecutionBindingProposalRecordV5(
                        id=proposal.id,
                        workspace_id=self.workspace_id,
                        build_candidate_id=candidate.id,
                        stage_id=key[0],
                        action_id=key[1],
                        proposal_version=proposal.version,
                        status=proposal.status,
                        proposal=proposal.model_dump(mode="json"),
                        content_hash=proposal.content_hash,
                    )
                )
            elif (
                proposal_row.workspace_id != self.workspace_id
                or proposal_row.content_hash != proposal.content_hash
            ):
                raise ValueError("IDEMPOTENCY_CONFLICT")
            by_key[key] = ActionBuildCandidate(
                stage_id=key[0],
                action_id=key[1],
                action_contract_ref=current.action_contract_ref,
                proposal=proposal,
                coverage=report.outcome,
            )
            proposals.append(proposal)

        updated = candidate.model_copy(
            update={
                "actions": [
                    by_key[(item.stage_id, item.action_id)]
                    for item in candidate.actions
                ],
                "content_hash": "0" * 64,
            }
        )
        updated = updated.model_copy(
            update={"content_hash": resource_content_sha256(updated)}
        )
        row.content = updated.model_dump(mode="json")
        row.content_hash = updated.content_hash
        await self.session.flush()
        return proposals
