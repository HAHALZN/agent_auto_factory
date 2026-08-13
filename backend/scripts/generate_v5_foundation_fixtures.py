"""Generate the deterministic public V5 Foundation fixture set."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from agent_contracts import (
    CapabilityDefinition,
    CapabilityProviderBinding,
    DatasetItem,
    ExecutionBinding,
    LockedProviderCandidate,
    LockedProviderExecutionRequest,
    LockedProviderExecutionResult,
    ProcessCaptureEvent,
    PromotionEvaluation,
    ProviderDefinition,
    ProviderExecutor,
    ReferenceDataset,
    ResourceRefV5,
    WorkflowGraphV5,
    WorkflowRevision,
    WorkflowRunQueueV5View,
    content_sha256,
    resource_content_sha256,
)
from control_api.v5_human_build import (
    HumanFirstBuildService,
    resource_ref,
    revision_ref,
)
from control_api.v5_release_compiler import compile_execution_snapshot
from runtime_api.v5_runtime import V5RuntimeEngine

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_ROOT = PROJECT_ROOT / "contracts/fixtures/v5/foundation"
NOW = datetime(2026, 8, 12, tzinfo=UTC)
WORKSPACE = UUID(int=1)
REVISION_ID = UUID(int=2)
ACTOR = UUID(int=3)
RUN_ACTOR = UUID(int=4)
VALIDATOR_REF = ResourceRefV5(
    id="validator.json-schema", version=1, content_sha256="a" * 64
)
POLICY_REF = ResourceRefV5(
    id="governance.human-primary", version=1, content_sha256="b" * 64
)


def _hashed(model):  # type: ignore[no-untyped-def]
    field = (
        "content_hash"
        if "content_hash" in type(model).model_fields
        else "content_sha256"
    )
    return model.model_copy(update={field: resource_content_sha256(model)})


def _workflow() -> WorkflowGraphV5:
    return WorkflowGraphV5.model_validate(
        {
            "id": "foundation-human-review",
            "revision": 1,
            "name": "Foundation Human Review",
            "goal": {
                "outcome": "Review a submitted document and decide whether to approve it",
                "success_measures": ["A schema-valid review is checkpointed"],
                "constraints": ["Human-only execution"],
            },
            "business_maturity": "VALIDATED",
            "entrypoints": [
                {
                    "id": "default",
                    "start_node": "start",
                    "input_schema": {
                        "type": "object",
                        "properties": {"submission": {"type": "string"}},
                        "required": ["submission"],
                        "additionalProperties": False,
                    },
                    "output_schema": {
                        "type": "object",
                        "properties": {"review": {"type": "string"}},
                        "required": ["review"],
                        "additionalProperties": False,
                    },
                }
            ],
            "nodes": [
                {"id": "start", "kind": "START"},
                {
                    "id": "review",
                    "kind": "STAGE",
                    "stage": {
                        "id": "review",
                        "name": "Review",
                        "objective": "Review the submission",
                        "input_schema": {
                            "type": "object",
                            "properties": {"submission": {"type": "string"}},
                            "required": ["submission"],
                            "additionalProperties": False,
                        },
                        "output_schema": {
                            "type": "object",
                            "properties": {"review": {"type": "string"}},
                            "required": ["review"],
                            "additionalProperties": False,
                        },
                        "acceptance": [
                            {
                                "id": "schema_valid",
                                "description": "The Stage output matches its JSON Schema",
                                "validator_ref": VALIDATOR_REF.model_dump(mode="json"),
                            }
                        ],
                        "flow": {
                            "actions": [
                                {
                                    "id": "review_submission",
                                    "source_message_ids": ["foundation-message-1"],
                                    "contract": {
                                        "id": "review_submission",
                                        "version": 1,
                                        "name": "Review Submission",
                                        "objective": "Produce a concise review of the submission",
                                        "input_schema": {
                                            "type": "object",
                                            "properties": {
                                                "submission": {"type": "string"}
                                            },
                                            "required": ["submission"],
                                            "additionalProperties": False,
                                        },
                                        "standard_output_schema": {
                                            "type": "object",
                                            "properties": {"review": {"type": "string"}},
                                            "required": ["review"],
                                            "additionalProperties": False,
                                        },
                                        "acceptance": [
                                            {
                                                "id": "schema_valid",
                                                "description": (
                                                    "The Action output matches its JSON Schema"
                                                ),
                                                "validator_ref": VALIDATOR_REF.model_dump(
                                                    mode="json"
                                                ),
                                            }
                                        ],
                                        "failure_semantics": [
                                            "Return invalid output to the Human for revision"
                                        ],
                                        "data_classification": "INTERNAL",
                                    },
                                }
                            ],
                            "entry_action_ids": ["review_submission"],
                            "completion_action_ids": ["review_submission"],
                        },
                        "handoff": {"mode": "schema_bound"},
                        "failure_policy": {"mode": "human_revision"},
                        "source_message_ids": ["foundation-message-1"],
                    },
                },
                {
                    "id": "approval_gate",
                    "kind": "HUMAN_GATE",
                    "title": "Approval decision",
                    "instructions": "Approve or reject the reviewed submission",
                    "decision_schema": {
                        "type": "object",
                        "properties": {"decision_id": {"type": "string"}},
                        "required": ["decision_id"],
                    },
                    "routes": ["approve", "reject"],
                },
                {"id": "end", "kind": "END"},
            ],
            "edges": [
                {"id": "start_review", "source": "start", "target": "review"},
                {"id": "review_gate", "source": "review", "target": "approval_gate"},
                {
                    "id": "gate_approve",
                    "source": "approval_gate",
                    "target": "end",
                    "control": {"type": "HUMAN_DECISION", "route": "approve"},
                },
                {
                    "id": "gate_reject",
                    "source": "approval_gate",
                    "target": "end",
                    "control": {"type": "HUMAN_DECISION", "route": "reject"},
                },
            ],
        }
    )


def _revision(graph: WorkflowGraphV5) -> WorkflowRevision:
    return WorkflowRevision(
        id=REVISION_ID,
        workspace_id=WORKSPACE,
        workflow_id=graph.id,
        revision=graph.revision,
        graph=graph,
        content_hash=resource_content_sha256(graph),
        created_by="foundation",
        created_at=NOW,
    )


def _build(revision: WorkflowRevision):  # type: ignore[no-untyped-def]
    from agent_contracts import (
        ConfirmWorkflowBuildCandidateRequest,
        CreateHumanFirstBuildCandidateRequest,
    )

    service = HumanFirstBuildService()
    candidate = service.create_candidate(
        revision,
        CreateHumanFirstBuildCandidateRequest(
            workflow_revision_id=revision.id,
            workflow_revision_hash=revision.content_hash,
            default_eligible_roles=["workflow_operator"],
        ),
    )
    return service.confirm(
        candidate,
        ConfirmWorkflowBuildCandidateRequest(
            candidate_id=candidate.id,
            candidate_content_hash=candidate.content_hash,
            workflow_revision_id=revision.id,
            workflow_revision_hash=revision.content_hash,
        ),
        actor_id=ACTOR,
        confirmed_at=NOW,
    )


def _locked_execution(snapshot, contract_ref):  # type: ignore[no-untyped-def]
    capability = _hashed(
        CapabilityDefinition(
            id="document.review",
            version=1,
            name="Document Review",
            description="Review a document",
            semantic_input_schema={"type": "object"},
            semantic_output_schema={"type": "object"},
            content_sha256="0" * 64,
        )
    )
    provider = _hashed(
        ProviderDefinition(
            id="provider.review-function",
            version=1,
            kind="FUNCTION",
            implementation={"entrypoint": "review:execute"},
            required_executor_kind="python-function",
            content_sha256="0" * 64,
        )
    )
    binding = _hashed(
        CapabilityProviderBinding(
            id="binding.document-review.function",
            version=1,
            capability_ref=resource_ref(capability),
            provider_ref=resource_ref(provider),
            compatibility={"contract": "exact"},
            allowed_executor_kinds=["python-function"],
            content_sha256="0" * 64,
        )
    )
    executor = _hashed(
        ProviderExecutor(
            id="executor.python-function",
            version=1,
            kind="python-function",
            supported_provider_kinds=["FUNCTION"],
            config_sha256="c" * 64,
            artifact_sha256="d" * 64,
            deployment_allowlist=["review:execute"],
            content_sha256="0" * 64,
        )
    )
    candidate = LockedProviderCandidate(
        ordinal=0,
        provider_ref=resource_ref(provider),
        capability_binding_ref=resource_ref(binding),
        executor_ref=resource_ref(executor),
        governance_policy_ref=POLICY_REF,
        timeout_seconds=30,
        max_attempts=1,
    )
    request = LockedProviderExecutionRequest.model_construct(
        workspace_id=WORKSPACE,
        run_id=UUID(int=10),
        action_execution_id=UUID(int=11),
        invocation_id=UUID(int=12),
        idempotency_key="foundation-invocation-1",
        release_ref=ResourceRefV5(
            id=str(UUID(int=13)), version=1, content_sha256="e" * 64
        ),
        snapshot_ref=resource_ref(snapshot),
        action_contract_ref=contract_ref,
        capability=capability,
        provider=provider,
        binding=binding,
        executor=executor,
        candidate=candidate,
        input={"submission": "example"},
        request_sha256="0" * 64,
    )
    request = LockedProviderExecutionRequest.model_validate(
        request.model_copy(
            update={"request_sha256": resource_content_sha256(request)}
        ).model_dump(mode="json")
    )
    result = LockedProviderExecutionResult.model_construct(
        invocation_id=request.invocation_id,
        idempotency_key=request.idempotency_key,
        status="SUCCEEDED",
        output={"review": "accepted"},
        output_sha256=content_sha256({"review": "accepted"}),
        metrics={"duration_ms": 12},
        completed_at=NOW,
        result_sha256="0" * 64,
    )
    result = LockedProviderExecutionResult.model_validate(
        result.model_copy(
            update={"result_sha256": resource_content_sha256(result)}
        ).model_dump(mode="json")
    )
    return {
        "schema_version": "foundation.locked-provider-execution.v5",
        "request": request.model_dump(mode="json"),
        "result": result.model_dump(mode="json"),
    }, resource_ref(provider), resource_ref(binding)


def build_fixtures() -> dict[str, object]:
    from agent_contracts import (
        ClaimHumanTaskV5Request,
        CreateWorkflowRunV5Request,
        SubmitHumanTaskV5Request,
    )

    graph = _workflow()
    revision = _revision(graph)
    candidate = _build(revision)
    snapshot = compile_execution_snapshot(revision, candidate, compiler_version="5.0.0")
    contract_ref = candidate.actions[0].action_contract_ref
    locked, provider_ref, binding_ref = _locked_execution(snapshot, contract_ref)

    release_ref = ResourceRefV5(
        id=str(UUID(int=13)), version=1, content_sha256="e" * 64
    )
    engine = V5RuntimeEngine(clock=lambda: NOW)
    run = engine.create_run(
        CreateWorkflowRunV5Request(
            workspace_id=WORKSPACE,
            release_ref=release_ref,
            snapshot=snapshot,
            input={"submission": "example"},
            idempotency_key="foundation-run-1",
        ),
        actor_id=RUN_ACTOR,
    )
    task = engine.list_tasks(run.id)[0]
    task = engine.claim_task(
        task.id,
        ClaimHumanTaskV5Request(
            expected_version=task.version, idempotency_key="foundation-claim-1"
        ),
        actor_id=RUN_ACTOR,
    )
    submission_request = SubmitHumanTaskV5Request(
        submission_id="foundation-submission-1",
        expected_version=task.version,
        output={"review": "accepted"},
    )
    submission = engine.submit_task(task.id, submission_request, actor_id=RUN_ACTOR)
    debugger = engine.debugger(run.id)
    queue = WorkflowRunQueueV5View(
        run_id=run.id,
        attempts=1,
        available_at=NOW,
        lease_expires_at=NOW + timedelta(minutes=5),
        claimed_by="runtime-worker-1",
    )

    action = debugger.action_executions[0]
    process_binding_ref = resource_ref(
        _hashed(
            ExecutionBinding(
                id=UUID(int=21),
                version=1,
                stage_id=action.stage_id,
                action_id=action.action_id,
                action_contract_ref=contract_ref,
                strategy="HUMAN_PRIMARY",
                human_template_ref=candidate.actions[0].proposal.human_template_ref,
                fallback_order=[0],
                limits={"max_attempts": 1},
                governance_policy_ref=POLICY_REF,
                action_validator_refs=[VALIDATOR_REF],
                stage_validator_refs=[VALIDATOR_REF],
                content_hash="0" * 64,
            )
        )
    )
    capture = ProcessCaptureEvent(
        id=UUID(int=20),
        workspace_id=WORKSPACE,
        run_id=run.id,
        action_execution_id=action.id,
        event_name="v5.process_capture.recorded",
        sequence=1,
        source_event_id="foundation-capture-1",
        workflow_revision_ref=revision_ref(revision),
        stage_id=action.stage_id,
        action_contract_ref=contract_ref,
        human_template_ref=candidate.actions[0].proposal.human_template_ref,
        binding_ref=process_binding_ref,
        snapshot_ref=resource_ref(snapshot),
        input_summary={"fields": ["submission"]},
        output_summary={"fields": ["review"]},
        evidence_refs=[
            ResourceRefV5(id="evidence.review-1", version=1, content_sha256="f" * 64)
        ],
        queue_duration_ms=100,
        work_duration_ms=900,
        end_to_end_duration_ms=1_000,
        revision_count=0,
        handoff={"from": "requester", "to": "reviewer"},
        data_classification="INTERNAL",
        purpose="Operational process improvement",
        consent_policy_ref=ResourceRefV5(
            id="policy.consent", version=1, content_sha256="1" * 64
        ),
        redaction_policy_ref=ResourceRefV5(
            id="policy.redaction", version=1, content_sha256="2" * 64
        ),
        occurred_at=NOW,
        retention_until=NOW + timedelta(days=30),
        dataset_eligible=False,
        content_sha256="0" * 64,
    )
    capture = capture.model_copy(
        update={"content_sha256": resource_content_sha256(capture)}
    )
    item = DatasetItem(
        id=UUID(int=22),
        source_capture_event_id=capture.id,
        source_event_sha256=content_sha256(capture.model_dump(mode="json")),
        item_sha256="3" * 64,
        input_ref=ResourceRefV5(
            id="artifact.input-1", version=1, content_sha256="4" * 64
        ),
        output_ref=ResourceRefV5(
            id="artifact.output-1", version=1, content_sha256="5" * 64
        ),
        provenance={"source_event_id": capture.source_event_id, "consent": "recorded"},
        review_status="UNREVIEWED",
        included=True,
        retention_until=capture.retention_until,
    )
    dataset = _hashed(
        ReferenceDataset(
            id=UUID(int=23),
            dataset_key="review-submission-reference",
            version=1,
            kind="REFERENCE",
            status="DRAFT",
            action_contract_ref=contract_ref,
            binding_ref=process_binding_ref,
            purpose="Offline evaluation only; training is not authorized",
            consent_policy_ref=capture.consent_policy_ref,
            redaction_policy_ref=capture.redaction_policy_ref,
            access_policy_ref=ResourceRefV5(
                id="policy.dataset-access", version=1, content_sha256="6" * 64
            ),
            retention_until=capture.retention_until,
            selection_query_sha256="7" * 64,
            item_hashes=[item.item_sha256],
            content_sha256="0" * 64,
        )
    )
    promotion = _hashed(
        PromotionEvaluation(
            id=UUID(int=24),
            provider_ref=provider_ref,
            current_binding_ref=binding_ref,
            dataset_ref=resource_ref(dataset),
            policy_ref=ResourceRefV5(
                id="policy.promotion", version=1, content_sha256="8" * 64
            ),
            baseline_metric_refs=[
                ResourceRefV5(id="metric.quality", version=1, content_sha256="9" * 64)
            ],
            from_mode="OFFLINE",
            proposed_mode="SHADOW",
            criteria={"minimum_quality": 0.95},
            metrics={"quality": 0.96},
            decision="PENDING",
            reason_codes=["AWAITING_APPROVAL"],
            content_sha256="0" * 64,
        )
    )
    return {
        "workflow-graph.v5.json": graph,
        "workflow-revision.v5.json": revision,
        "human-build-candidate.v5.json": candidate,
        "execution-plan-snapshot.v5.json": snapshot,
        "process-capture.v5.json": capture,
        "locked-provider-execution.v5.json": locked,
        "runtime-debugger.v5.json": {
            "schema_version": "foundation.runtime-debugger.v5",
            "queue": queue.model_dump(mode="json"),
            "submissions": [submission.model_dump(mode="json")],
            "debugger": debugger.model_dump(mode="json"),
        },
        "reference-dataset.v5.json": {
            "schema_version": "foundation.reference-dataset.v5",
            "dataset": dataset.model_dump(mode="json"),
            "items": [item.model_dump(mode="json")],
            "reviews": [],
            "adjudications": [],
        },
        "promotion-evaluation.v5.json": promotion,
    }


def write() -> None:
    FIXTURE_ROOT.mkdir(parents=True, exist_ok=True)
    for name, value in build_fixtures().items():
        payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
        (FIXTURE_ROOT / name).write_text(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    write()
