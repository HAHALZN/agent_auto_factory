"""Pure V5 JSON-pointer patching and immutable candidate confirmation."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    ConfirmWorkflowCandidateRequest,
    PatchOperationV5,
    StageDefinition,
    StageFlowCandidateView,
    StageFlowPatch,
    WorkflowCandidateView,
    WorkflowGraphV5,
    WorkflowPatch,
    WorkflowRevision,
    resource_content_sha256,
)
from agent_contracts.base import StrictModel


class PatchRejected(ValueError):
    pass


class CandidateConflict(ValueError):
    pass


def apply_workflow_operations(
    base: WorkflowGraphV5, operations: list[PatchOperationV5]
) -> WorkflowGraphV5:
    payload = base.model_dump(mode="json")
    for operation in operations:
        _apply(payload, operation)
    return WorkflowGraphV5.model_validate(payload)


def apply_stage_flow_operations(
    base: WorkflowGraphV5, patch: StageFlowPatch
) -> WorkflowGraphV5:
    return apply_workflow_operations(base, patch.operations)


def canonical_diff(
    committed: StrictModel, candidate: StrictModel, *, path: str = "/graph"
) -> list[PatchOperationV5]:
    left = committed.model_dump(mode="json")
    right = candidate.model_dump(mode="json")
    if left == right:
        return []
    return [PatchOperationV5(op="replace", path=path, value=right)]


def stage_for(graph: WorkflowGraphV5, stage_id: str) -> StageDefinition | None:
    return next(
        (node.stage for node in graph.nodes if node.kind == "STAGE" and node.id == stage_id),
        None,
    )


class V5CandidateService:
    def __init__(self, validator: object | None = None) -> None:
        if validator is None:
            from workflow_core.v5_validation import V5PatchValidator

            validator = V5PatchValidator()
        self.validator = validator

    def propose_workflow(
        self, base: WorkflowRevision, patch: WorkflowPatch
    ) -> WorkflowCandidateView:
        report = self.validator.validate_workflow_patch(base.graph, patch)  # type: ignore[attr-defined]
        if not report.valid:
            raise PatchRejected(report.model_dump_json())
        candidate = apply_workflow_operations(base.graph, patch.operations)
        candidate_hash = resource_content_sha256(candidate)
        candidate_id = uuid5(NAMESPACE_URL, f"{patch.id}:{candidate_hash}")
        return WorkflowCandidateView(
            candidate_id=candidate_id,
            workflow_id=patch.workflow_id,
            committed_revision=base.revision,
            committed_revision_ref=_revision_ref(base),
            committed_graph=base.graph,
            candidate_graph=candidate,
            pending_patch=patch,
            validation_report=report,
            diff=canonical_diff(base.graph, candidate, path="/graph"),
            content_hash=candidate_hash,
        )

    def propose_stage_flow(
        self, base: WorkflowRevision, patch: StageFlowPatch
    ) -> StageFlowCandidateView:
        report = self.validator.validate_stage_flow_patch(base.graph, patch)  # type: ignore[attr-defined]
        if not report.valid:
            raise PatchRejected(report.model_dump_json())
        committed_stage = stage_for(base.graph, patch.stage_id)
        if committed_stage is None:
            raise PatchRejected(f"unknown Stage {patch.stage_id}")
        candidate_graph = apply_stage_flow_operations(base.graph, patch)
        candidate_stage = stage_for(candidate_graph, patch.stage_id)
        if candidate_stage is None:
            raise PatchRejected("StageFlow patch removed its owning Stage")
        return StageFlowCandidateView(
            workflow_id=patch.workflow_id,
            stage_id=patch.stage_id,
            base_revision=base.revision,
            committed_flow=committed_stage.flow,
            candidate_flow=candidate_stage.flow,
            pending_patch=patch,
            diff=canonical_diff(
                committed_stage.flow,
                candidate_stage.flow,
                path=f"/stages/{patch.stage_id}/flow",
            ),
        )

    def confirm(
        self,
        base: WorkflowRevision,
        candidate: WorkflowCandidateView,
        request: ConfirmWorkflowCandidateRequest,
        *,
        actor_id: str,
        confirmed_at: datetime,
    ) -> WorkflowRevision:
        patch = candidate.pending_patch
        expected_patch_id = UUID(str(patch.id))
        checks = (
            (request.candidate_id == candidate.candidate_id, "candidate_id mismatch"),
            (request.base_revision == base.revision, "stale base revision"),
            (request.base_content_sha256 == base.content_hash, "base hash mismatch"),
            (request.patch_id == expected_patch_id, "patch_id mismatch"),
            (request.patch_content_sha256 == patch.content_sha256, "patch hash mismatch"),
            (
                request.candidate_content_sha256 == candidate.content_hash,
                "candidate hash mismatch",
            ),
        )
        failure = next((message for passed, message in checks if not passed), None)
        if failure is not None:
            raise CandidateConflict(failure)
        reapplied = apply_workflow_operations(base.graph, patch.operations)
        if resource_content_sha256(reapplied) != candidate.content_hash:
            raise CandidateConflict("candidate could not be reproduced from locked patch")
        graph = reapplied.model_copy(update={"revision": base.revision + 1})
        graph_hash = resource_content_sha256(graph)
        return WorkflowRevision(
            id=uuid5(NAMESPACE_URL, f"{base.workflow_id}:{base.revision + 1}:{graph_hash}"),
            workspace_id=base.workspace_id,
            workflow_id=base.workflow_id,
            revision=base.revision + 1,
            graph=graph,
            content_hash=graph_hash,
            created_from_patch_id=expected_patch_id,
            created_by=actor_id,
            created_at=confirmed_at,
        )


def _revision_ref(revision: WorkflowRevision):  # type: ignore[no-untyped-def]
    from agent_contracts import ResourceRefV5

    return ResourceRefV5(
        id=revision.workflow_id,
        version=revision.revision,
        content_sha256=revision.content_hash,
    )


def _apply(document: Any, operation: PatchOperationV5) -> None:
    path = _tokens(operation.path)
    if operation.op == "test":
        if _get(document, path) != operation.value:
            raise ValueError(f"test operation failed at {operation.path}")
        return
    if operation.op in {"move", "copy"}:
        if operation.from_path is None:
            raise ValueError(f"{operation.op} operation requires from")
        source = _tokens(operation.from_path)
        value = deepcopy(_get(document, source))
        if operation.op == "move":
            _remove(document, source)
        _set(document, path, value, add=True)
        return
    if operation.op == "remove":
        _remove(document, path)
        return
    _set(document, path, deepcopy(operation.value), add=operation.op == "add")


def _tokens(pointer: str) -> list[str]:
    return [part.replace("~1", "/").replace("~0", "~") for part in pointer[1:].split("/")]


def _get(document: Any, tokens: list[str]) -> Any:
    current = document
    for token in tokens:
        current = current[int(token)] if isinstance(current, list) else current[token]
    return current


def _parent(document: Any, tokens: list[str]) -> tuple[Any, str]:
    if not tokens:
        raise ValueError("root replacement is not supported")
    return _get(document, tokens[:-1]), tokens[-1]


def _set(document: Any, tokens: list[str], value: Any, *, add: bool) -> None:
    parent, key = _parent(document, tokens)
    if isinstance(parent, list):
        if key == "-":
            parent.append(value)
        elif add:
            parent.insert(int(key), value)
        else:
            parent[int(key)] = value
    else:
        if not add and key not in parent:
            raise KeyError(key)
        parent[key] = value


def _remove(document: Any, tokens: list[str]) -> None:
    parent, key = _parent(document, tokens)
    if isinstance(parent, list):
        parent.pop(int(key))
    else:
        del parent[key]
