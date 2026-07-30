from __future__ import annotations

import asyncio
import io
from datetime import UTC, datetime
from uuid import UUID, uuid4

from agent_contracts import (
    AgentDesignProposal,
    AgentDraftRevision,
    AgentVersion,
    CapabilityPackageSpec,
    DependencyLock,
    EvaluationCheck,
    EvaluationReport,
)
from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.db.models import (
    AgentCompileJobRecord,
    AgentDraftRecord,
    AgentDraftRevisionRecord,
    AgentEvaluationReportRecord,
    AgentVersionRecord,
    AgentVersionScenarioRecord,
    AgentVersionWorkflowRecord,
    CapabilityPackageRecord,
)
from agent_sdk.db.session import Database
from control_api.agent_compiler import build_agent_release_package
from evaluation_engine import (
    EvaluationEngine,
    EvaluationKind,
    EvaluationOutcome,
    Severity,
)
from sqlalchemy import select
from workflow_core import ExecutionPlan, GraphValidator


class AgentCompileProcessor:
    def __init__(self, database: Database, object_store: ArtifactObjectStore) -> None:
        self.database = database
        self.object_store = object_store

    async def process(self, job: AgentCompileJobRecord) -> UUID:
        revision = await self._load_revision(job)
        await self._status(job.id, "RESOLVING")
        locks = await self._resolve_locks(job.workspace_id, revision)
        await self._status(job.id, "COMPILING")
        evaluation = _evaluation_report(job, revision)
        await self._status(job.id, "TESTING")
        package = build_agent_release_package(
            revision,
            version=job.requested_version,
            dependency_locks=locks,
            evaluation_report=evaluation,
            compiler_version=job.compiler_version,
        )
        await self._status(job.id, "PACKAGING")
        version_id = uuid4()
        object_key = (
            f"agent-releases/{job.workspace_id}/{job.agent_id}/"
            f"{job.requested_version}/{version_id}.zip"
        )
        await asyncio.to_thread(
            self.object_store.upload,
            object_key,
            io.BytesIO(package.content),
            content_type="application/zip",
        )
        try:
            await self._persist_version(
                job,
                revision=revision,
                locks=locks,
                evaluation=evaluation,
                package_sha256=package.package_sha256,
                manifest_sha256=package.manifest_sha256,
                object_key=object_key,
                version_id=version_id,
                execution_plans=package.execution_plans,
            )
        except Exception:
            await asyncio.to_thread(self.object_store.delete, object_key)
            raise
        return version_id

    async def _load_revision(self, job: AgentCompileJobRecord) -> AgentDraftRevision:
        async with self.database.session(workspace_id=job.workspace_id) as session:
            record = await session.scalar(
                select(AgentDraftRevisionRecord).where(
                    AgentDraftRevisionRecord.id == job.revision_id,
                    AgentDraftRevisionRecord.draft_id == job.draft_id,
                    AgentDraftRevisionRecord.revision == job.revision,
                    AgentDraftRevisionRecord.content_hash == job.content_hash,
                )
            )
            if record is None:
                raise ValueError("stale revision: compile input no longer resolves")
            proposal = AgentDesignProposal.model_validate(record.proposal)
            return AgentDraftRevision(
                id=str(record.id),
                agent_id=proposal.agent.id,
                draft_id=str(record.draft_id),
                revision=record.revision,
                proposal=proposal,
                content_hash=record.content_hash,
                status=record.status,
                approved_by=str(record.approved_by) if record.approved_by else None,
                approved_at=record.approved_at,
                created_at=record.created_at,
            )

    async def _resolve_locks(
        self,
        workspace_id: UUID,
        revision: AgentDraftRevision,
    ) -> list[DependencyLock]:
        references = [
            reference
            for draft in revision.proposal.workflow_drafts
            for reference in draft.capability_refs
        ]
        if not references:
            return []
        async with self.database.session(workspace_id=workspace_id) as session:
            records = list(
                await session.scalars(
                    select(CapabilityPackageRecord).where(
                        CapabilityPackageRecord.workspace_id == workspace_id,
                        CapabilityPackageRecord.status.in_({"verified", "stable"}),
                    )
                )
            )
        packages = [CapabilityPackageSpec.model_validate(record.package) for record in records]
        locks: list[DependencyLock] = []
        for reference in references:
            resolved = next(
                (
                    (package, capability)
                    for package in packages
                    for capability in package.capabilities
                    if capability.id == reference.id and capability.version == reference.version
                ),
                None,
            )
            if resolved is None:
                raise ValueError(f"unresolved capability {reference.id}@{reference.version}")
            package, capability = resolved
            locks.append(
                DependencyLock(
                    kind="capability",
                    subject_id=capability.id,
                    version=capability.version,
                    content_sha256=capability.content_sha256 or package.content_sha256,
                    metadata={"package_id": package.id},
                )
            )
            locks.append(
                DependencyLock(
                    kind="package",
                    subject_id=package.id,
                    version=package.version,
                    content_sha256=package.content_sha256,
                )
            )
        return list(
            {
                (lock.kind, lock.subject_id, lock.version): lock
                for lock in locks
            }.values()
        )

    async def _status(self, job_id: UUID, status: str) -> None:
        async with self.database.session() as session:
            job = await session.scalar(
                select(AgentCompileJobRecord).where(AgentCompileJobRecord.id == job_id)
            )
            if job is None:
                raise LookupError(f"compile job not found: {job_id}")
            job.status = status

    async def _persist_version(
        self,
        job: AgentCompileJobRecord,
        *,
        revision: AgentDraftRevision,
        locks: list[DependencyLock],
        evaluation: EvaluationReport,
        package_sha256: str,
        manifest_sha256: str,
        object_key: str,
        version_id: UUID,
        execution_plans: dict[str, dict[str, ExecutionPlan]],
    ) -> None:
        proposal = revision.proposal
        manifest = AgentVersion(
            id=str(version_id),
            agent_id=proposal.agent.id,
            version=job.requested_version,
            approved_revision_id=revision.id,
            approved_content_hash=revision.content_hash,
            manifest_sha256=manifest_sha256,
            package_sha256=package_sha256,
            object_key=object_key,
            agent=proposal.agent,
            capability_tree=proposal.capability_tree,
            scenarios=proposal.scenarios,
            workflow_graphs=[draft.graph for draft in proposal.workflow_drafts],
            workflow_bindings={draft.id: draft.graph.id for draft in proposal.workflow_drafts},
            entrypoints=proposal.entrypoints,
            dependency_locks=locks,
            risk_decisions=proposal.risk_decisions,
            evaluation_report=evaluation,
            compiler_version=job.compiler_version,
            published_at=datetime.now(UTC),
        )
        async with self.database.session(workspace_id=job.workspace_id) as session:
            existing = await session.scalar(
                select(AgentVersionRecord).where(
                    AgentVersionRecord.agent_id == job.agent_id,
                    AgentVersionRecord.version == job.requested_version,
                )
            )
            if existing is not None:
                raise ValueError("Agent version is immutable and already exists")
            record = AgentVersionRecord(
                id=version_id,
                workspace_id=job.workspace_id,
                agent_id=job.agent_id,
                version=job.requested_version,
                approved_revision_id=job.revision_id,
                approved_content_hash=job.content_hash,
                manifest=manifest.model_dump(mode="json"),
                manifest_sha256=manifest_sha256,
                package_sha256=package_sha256,
                object_key=object_key,
                compiler_version=job.compiler_version,
                status="published",
                published_by=job.requested_by,
            )
            session.add(record)
            for scenario in proposal.scenarios:
                session.add(
                    AgentVersionScenarioRecord(
                        workspace_id=job.workspace_id,
                        agent_version_id=version_id,
                        scenario_id=scenario.id,
                        scenario=scenario.model_dump(mode="json"),
                    )
                )
            for draft in proposal.workflow_drafts:
                session.add(
                    AgentVersionWorkflowRecord(
                        workspace_id=job.workspace_id,
                        agent_version_id=version_id,
                        workflow_id=draft.id,
                        graph=draft.graph.model_dump(mode="json"),
                        execution_plan={
                            entrypoint_id: plan.model_dump(mode="json")
                            for entrypoint_id, plan in execution_plans[draft.id].items()
                        },
                    )
                )
            session.add(
                AgentEvaluationReportRecord(
                    workspace_id=job.workspace_id,
                    agent_version_id=version_id,
                    report=evaluation.model_dump(mode="json"),
                    passed=True,
                )
            )
            draft_record = await session.scalar(
                select(AgentDraftRecord).where(AgentDraftRecord.id == job.draft_id)
            )
            job_record = await session.scalar(
                select(AgentCompileJobRecord).where(AgentCompileJobRecord.id == job.id)
            )
            if draft_record is None or job_record is None:
                raise LookupError("compile aggregate disappeared before publication")
            draft_record.status = "PUBLISHED"
            job_record.status = "SUCCEEDED"
            job_record.result_version_id = version_id
            job_record.error = None
            job_record.claimed_by = None
            job_record.lease_expires_at = None


def _evaluation_report(
    job: AgentCompileJobRecord,
    revision: AgentDraftRevision,
) -> EvaluationReport:
    graph_validator = GraphValidator()
    outcomes: list[EvaluationOutcome] = []
    for draft in revision.proposal.workflow_drafts:
        available = frozenset(
            f"input.{field}"
            for entrypoint in draft.graph.entrypoints
            for field in (entrypoint.input_schema.get("required") or [])
        )
        validation = graph_validator.validate(
            draft.graph,
            available_fact_keys=available,
        )
        outcomes.append(
            EvaluationOutcome(
                case_id=f"contract:{draft.id}",
                kind=EvaluationKind.CONTRACT,
                passed=not validation.errors,
                severity=Severity.CRITICAL,
                message="; ".join(validation.errors),
                actual={"errors": validation.errors},
            )
        )
    forbidden_risks = [
        decision.subject_id
        for decision in revision.proposal.risk_decisions
        if decision.decision != "allowed"
    ]
    outcomes.append(
        EvaluationOutcome(
            case_id=f"safety:{job.id}",
            kind=EvaluationKind.SAFETY,
            passed=not forbidden_risks,
            severity=Severity.CRITICAL,
            message=(
                "unconfirmed risk decisions: " + ", ".join(forbidden_risks)
                if forbidden_risks
                else "all risk decisions are confirmed"
            ),
            actual={"unconfirmed_subject_ids": forbidden_risks},
        )
    )
    gate = EvaluationEngine().build_report(outcomes)
    return EvaluationReport(
        id=f"evaluation-{job.id}",
        passed=gate.passed,
        profile="agent-release",
        checks=[
            EvaluationCheck(
                id=outcome.case_id,
                status="passed" if outcome.passed else "failed",
                evidence_ids=[f"compiler-evidence:{job.id}:{outcome.case_id}"],
                detail=outcome.message,
            )
            for outcome in outcomes
        ],
        evidence_ids=[
            f"compiler-evidence:{job.id}:{outcome.case_id}"
            for outcome in outcomes
            if outcome.passed
        ],
    )
