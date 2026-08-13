"""Authenticated internal API for governed V5 learning resources."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from agent_contracts import (
    CreateReferenceDatasetV5Request,
    DatasetAdjudication,
    DatasetReview,
    PromotionEvaluation,
    ReferenceDataset,
    ReferenceDatasetExportV5,
    V5ErrorCode,
)
from fastapi import APIRouter, Depends, Header, Request, status

from algorithm_api.auth import ServiceAuthenticationError, decode_business_token
from algorithm_api.v5_authoring import AuthoringAPIError
from algorithm_api.v5_learning import V5LearningRepository

router = APIRouter(prefix="/internal/v5", tags=["v5-learning"])


@dataclass(frozen=True)
class LearningContext:
    repository: V5LearningRepository
    actor_id: str


async def learning_context(
    request: Request,
    workspace_id: UUID,
    request_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> AsyncIterator[LearningContext]:
    if not authorization or not authorization.startswith("Bearer "):
        raise AuthoringAPIError(401, V5ErrorCode.FORBIDDEN, "missing service bearer token")
    try:
        claims = decode_business_token(
            authorization.removeprefix("Bearer "), request.app.state.v5_settings
        )
    except ServiceAuthenticationError as exc:
        raise AuthoringAPIError(401, V5ErrorCode.FORBIDDEN, str(exc)) from exc
    if (
        claims.workspace_id != str(workspace_id)
        or claims.request_id != request_id
        or claims.business_task_id != "progressive-learning"
    ):
        raise AuthoringAPIError(403, V5ErrorCode.FORBIDDEN, "service token scope mismatch")
    async with request.app.state.v5_database.session(workspace_id=workspace_id) as session:
        yield LearningContext(
            repository=V5LearningRepository(session, workspace_id=workspace_id),
            actor_id=claims.actor_subject or claims.sub,
        )


Context = Annotated[LearningContext, Depends(learning_context)]


def _translate(exc: Exception) -> AuthoringAPIError:
    if isinstance(exc, KeyError):
        return AuthoringAPIError(404, V5ErrorCode.NOT_FOUND, str(exc).strip("'"))
    message = str(exc)
    code = (
        V5ErrorCode.HASH_MISMATCH
        if "HASH" in message.upper()
        else V5ErrorCode.INVALID_STATE_TRANSITION
        if "APPROVED" in message or "requires" in message
        else V5ErrorCode.CONFLICT
    )
    return AuthoringAPIError(409, code, message)


@router.get("/reference-datasets", response_model=list[ReferenceDataset])
async def list_reference_datasets(context: Context) -> list[ReferenceDataset]:
    return await context.repository.list_datasets()


@router.post(
    "/reference-datasets",
    response_model=ReferenceDataset,
    status_code=status.HTTP_201_CREATED,
)
async def create_reference_dataset(
    body: CreateReferenceDatasetV5Request, context: Context
) -> ReferenceDataset:
    try:
        return await context.repository.create_dataset(body, actor_id=context.actor_id)
    except (KeyError, ValueError) as exc:
        raise _translate(exc) from exc


@router.get(
    "/reference-datasets/{dataset_id}/versions/{version}",
    response_model=ReferenceDataset,
)
async def get_reference_dataset(
    dataset_id: UUID, version: int, context: Context
) -> ReferenceDataset:
    try:
        return await context.repository.dataset(dataset_id, version)
    except KeyError as exc:
        raise _translate(exc) from exc


@router.get(
    "/reference-datasets/{dataset_id}/versions/{version}/export",
    response_model=ReferenceDatasetExportV5,
)
async def export_reference_dataset(
    dataset_id: UUID, version: int, context: Context
) -> ReferenceDatasetExportV5:
    try:
        return await context.repository.export_dataset(dataset_id, version)
    except (KeyError, ValueError) as exc:
        raise _translate(exc) from exc


@router.post(
    "/reference-datasets/{dataset_id}/items/{item_id}/reviews",
    response_model=DatasetReview,
    status_code=status.HTTP_201_CREATED,
)
async def review_dataset_item(
    dataset_id: UUID,
    item_id: UUID,
    body: DatasetReview,
    context: Context,
) -> DatasetReview:
    try:
        return await context.repository.review_item(dataset_id, item_id, body)
    except (KeyError, ValueError) as exc:
        raise _translate(exc) from exc


@router.post(
    "/reference-datasets/{dataset_id}/items/{item_id}/adjudications",
    response_model=DatasetAdjudication,
    status_code=status.HTTP_201_CREATED,
)
async def adjudicate_dataset_item(
    dataset_id: UUID,
    item_id: UUID,
    body: DatasetAdjudication,
    context: Context,
) -> DatasetAdjudication:
    try:
        return await context.repository.adjudicate_item(dataset_id, item_id, body)
    except (KeyError, ValueError) as exc:
        raise _translate(exc) from exc


@router.post(
    "/promotion-evaluations",
    response_model=PromotionEvaluation,
    status_code=status.HTTP_201_CREATED,
)
async def create_promotion_evaluation(
    body: PromotionEvaluation, context: Context
) -> PromotionEvaluation:
    try:
        return await context.repository.create_promotion(body)
    except ValueError as exc:
        raise _translate(exc) from exc


@router.get(
    "/promotion-evaluations/{evaluation_id}",
    response_model=PromotionEvaluation,
)
async def get_promotion_evaluation(
    evaluation_id: UUID, context: Context
) -> PromotionEvaluation:
    try:
        return await context.repository.promotion(evaluation_id)
    except KeyError as exc:
        raise _translate(exc) from exc
