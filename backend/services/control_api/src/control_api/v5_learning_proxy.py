"""Public authenticated bridge for governed V5 datasets and promotion evidence."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID, uuid4

import httpx
from agent_contracts import (
    CreateReferenceDatasetV5Request,
    DatasetAdjudication,
    DatasetReview,
    PromotionEvaluation,
    ReferenceDataset,
    ReferenceDatasetExportV5,
    V5ErrorCode,
)
from agent_sdk.auth import Principal, issue_service_token
from agent_sdk.db.v5_models import ExecutionBindingRecordV5, WorkflowReleaseRecordV5
from fastapi import APIRouter, Depends, status
from sqlalchemy import select

from control_api.dependencies import authenticated_principal, database, settings
from control_api.v5_releases import V5ReleaseAPIError

router = APIRouter(prefix="/api/v5", tags=["v5-progressive-learning"])
Identity = Annotated[Principal, Depends(authenticated_principal)]


async def _algorithm_call(
    principal: Principal,
    *,
    method: str,
    path: str,
    payload: dict[str, object] | None = None,
) -> object:
    request_id = str(uuid4())
    token = issue_service_token(
        subject=settings.business_service_name,
        audience=settings.algorithm_service_audience,
        request_id=request_id,
        business_task_id="progressive-learning",
        workspace_id=str(principal.workspace_id),
        settings=settings,
        actor_subject=principal.subject,
        actor_user_id=principal.user_id,
        permissions=sorted(item.value for item in principal.permissions),
    )
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=3.0)) as client:
            response = await client.request(
                method,
                f"{settings.algorithm_service_base_url.rstrip('/')}{path}",
                params={
                    "workspace_id": str(principal.workspace_id),
                    "request_id": request_id,
                },
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
            )
    except httpx.HTTPError as exc:
        raise V5ReleaseAPIError(
            503, V5ErrorCode.CONFLICT, "Algorithm learning service is unavailable"
        ) from exc
    try:
        body = response.json()
    except ValueError as exc:
        raise V5ReleaseAPIError(
            502, V5ErrorCode.CONFLICT, "Algorithm service returned invalid JSON"
        ) from exc
    if response.status_code >= 400:
        error = body.get("error", {}) if isinstance(body, dict) else {}
        try:
            code = V5ErrorCode(error.get("code", "CONFLICT"))
        except ValueError:
            code = V5ErrorCode.CONFLICT
        raise V5ReleaseAPIError(
            response.status_code,
            code,
            str(error.get("message", "Algorithm learning request failed")),
        )
    return body


@router.get("/reference-datasets", response_model=list[ReferenceDataset])
async def list_reference_datasets(identity: Identity) -> list[ReferenceDataset]:
    body = await _algorithm_call(
        identity, method="GET", path="/internal/v5/reference-datasets"
    )
    if not isinstance(body, list):
        raise V5ReleaseAPIError(502, V5ErrorCode.CONFLICT, "Invalid Dataset list")
    return [ReferenceDataset.model_validate(item) for item in body]


@router.post(
    "/reference-datasets",
    response_model=ReferenceDataset,
    status_code=status.HTTP_201_CREATED,
)
async def create_reference_dataset(
    body: CreateReferenceDatasetV5Request, identity: Identity
) -> ReferenceDataset:
    return ReferenceDataset.model_validate(
        await _algorithm_call(
            identity,
            method="POST",
            path="/internal/v5/reference-datasets",
            payload=body.model_dump(mode="json"),
        )
    )


@router.get(
    "/reference-datasets/{dataset_id}/versions/{version}",
    response_model=ReferenceDataset,
)
async def get_reference_dataset(
    dataset_id: UUID, version: int, identity: Identity
) -> ReferenceDataset:
    return ReferenceDataset.model_validate(
        await _algorithm_call(
            identity,
            method="GET",
            path=f"/internal/v5/reference-datasets/{dataset_id}/versions/{version}",
        )
    )


@router.get(
    "/reference-datasets/{dataset_id}/versions/{version}/export",
    response_model=ReferenceDatasetExportV5,
)
async def export_reference_dataset(
    dataset_id: UUID, version: int, identity: Identity
) -> ReferenceDatasetExportV5:
    return ReferenceDatasetExportV5.model_validate(
        await _algorithm_call(
            identity,
            method="GET",
            path=(
                f"/internal/v5/reference-datasets/{dataset_id}/versions/{version}/export"
            ),
        )
    )


@router.post(
    "/reference-datasets/{dataset_id}/items/{item_id}/reviews",
    response_model=DatasetReview,
    status_code=status.HTTP_201_CREATED,
)
async def review_dataset_item(
    dataset_id: UUID,
    item_id: UUID,
    body: DatasetReview,
    identity: Identity,
) -> DatasetReview:
    return DatasetReview.model_validate(
        await _algorithm_call(
            identity,
            method="POST",
            path=f"/internal/v5/reference-datasets/{dataset_id}/items/{item_id}/reviews",
            payload=body.model_dump(mode="json"),
        )
    )


@router.post(
    "/reference-datasets/{dataset_id}/items/{item_id}/adjudications",
    response_model=DatasetAdjudication,
    status_code=status.HTTP_201_CREATED,
)
async def adjudicate_dataset_item(
    dataset_id: UUID,
    item_id: UUID,
    body: DatasetAdjudication,
    identity: Identity,
) -> DatasetAdjudication:
    return DatasetAdjudication.model_validate(
        await _algorithm_call(
            identity,
            method="POST",
            path=(
                f"/internal/v5/reference-datasets/{dataset_id}/items/{item_id}"
                "/adjudications"
            ),
            payload=body.model_dump(mode="json"),
        )
    )


@router.post(
    "/promotion-evaluations",
    response_model=PromotionEvaluation,
    status_code=status.HTTP_201_CREATED,
)
async def create_promotion_evaluation(
    body: PromotionEvaluation, identity: Identity
) -> PromotionEvaluation:
    if body.decision == "APPROVED":
        await _verify_approved_promotion(body, identity)
    return PromotionEvaluation.model_validate(
        await _algorithm_call(
            identity,
            method="POST",
            path="/internal/v5/promotion-evaluations",
            payload=body.model_dump(mode="json"),
        )
    )


async def _verify_approved_promotion(
    evaluation: PromotionEvaluation, principal: Principal
) -> None:
    assert evaluation.new_binding_ref is not None
    assert evaluation.new_release_ref is not None
    try:
        binding_id = UUID(evaluation.new_binding_ref.id)
        release_id = UUID(evaluation.new_release_ref.id)
    except ValueError as exc:
        raise V5ReleaseAPIError(
            409,
            V5ErrorCode.HASH_MISMATCH,
            "Approved promotion refs must identify persisted immutable resources",
        ) from exc
    async with database.session(workspace_id=principal.workspace_id) as session:
        binding = await session.scalar(
            select(ExecutionBindingRecordV5).where(
                ExecutionBindingRecordV5.workspace_id == principal.workspace_id,
                ExecutionBindingRecordV5.id == binding_id,
                ExecutionBindingRecordV5.version
                == evaluation.new_binding_ref.version,
                ExecutionBindingRecordV5.content_hash
                == evaluation.new_binding_ref.content_sha256,
            )
        )
        release = await session.scalar(
            select(WorkflowReleaseRecordV5).where(
                WorkflowReleaseRecordV5.workspace_id == principal.workspace_id,
                WorkflowReleaseRecordV5.id == release_id,
                WorkflowReleaseRecordV5.version == evaluation.new_release_ref.version,
                WorkflowReleaseRecordV5.manifest_hash
                == evaluation.new_release_ref.content_sha256,
                WorkflowReleaseRecordV5.status == "PUBLISHED",
            )
        )
    if binding is None or release is None:
        raise V5ReleaseAPIError(
            409,
            V5ErrorCode.HASH_MISMATCH,
            "Approved promotion requires exact persisted Binding and published Release refs",
        )
    if binding.build_candidate_id != release.build_candidate_id:
        raise V5ReleaseAPIError(
            409,
            V5ErrorCode.CONFLICT,
            "Promoted Binding and Release must originate from the same Build Candidate",
        )


@router.get(
    "/promotion-evaluations/{evaluation_id}",
    response_model=PromotionEvaluation,
)
async def get_promotion_evaluation(
    evaluation_id: UUID, identity: Identity
) -> PromotionEvaluation:
    return PromotionEvaluation.model_validate(
        await _algorithm_call(
            identity,
            method="GET",
            path=f"/internal/v5/promotion-evaluations/{evaluation_id}",
        )
    )
