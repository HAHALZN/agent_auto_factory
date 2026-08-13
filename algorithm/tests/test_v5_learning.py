from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from agent_contracts import (
    CreateReferenceDatasetV5Request,
    DatasetAdjudication,
    DatasetItem,
    DatasetReview,
    PromotionEvaluation,
    ReferenceDataset,
    ResourceRefV5,
    resource_content_sha256,
)
from algorithm_api.v5_learning import V5LearningRepository
from algorithm_api.v5_models import (
    DatasetAdjudicationRecord,
    DatasetItemRecord,
    DatasetReviewRecord,
    PromotionEvaluationRecord,
    ReferenceDatasetRecord,
)

WORKSPACE_ID = UUID(int=91)
NOW = datetime(2026, 8, 12, tzinfo=UTC)


class ScalarRows:
    def __init__(self, rows: list[object]) -> None:
        self.rows = rows

    def all(self) -> list[object]:
        return self.rows


class MemorySession:
    def __init__(self) -> None:
        self.datasets: list[ReferenceDatasetRecord] = []
        self.items: list[DatasetItemRecord] = []
        self.reviews: list[DatasetReviewRecord] = []
        self.adjudications: list[DatasetAdjudicationRecord] = []
        self.promotions: list[PromotionEvaluationRecord] = []

    def add(self, row: object) -> None:
        targets: dict[type[object], list[Any]] = {
            ReferenceDatasetRecord: self.datasets,
            DatasetItemRecord: self.items,
            DatasetReviewRecord: self.reviews,
            DatasetAdjudicationRecord: self.adjudications,
            PromotionEvaluationRecord: self.promotions,
        }
        targets[type(row)].append(row)

    async def flush(self) -> None:
        return None

    async def get(self, entity: type[object], row_id: UUID) -> Any:
        rows = {
            ReferenceDatasetRecord: self.datasets,
            DatasetItemRecord: self.items,
            DatasetReviewRecord: self.reviews,
            DatasetAdjudicationRecord: self.adjudications,
            PromotionEvaluationRecord: self.promotions,
        }[entity]
        return next((row for row in rows if row.id == row_id), None)

    async def scalar(self, statement: Any) -> Any:
        entity = statement.column_descriptions[0]["entity"]
        rows = {
            ReferenceDatasetRecord: self.datasets,
            PromotionEvaluationRecord: self.promotions,
        }[entity]
        params = list(statement.compile().params.values())
        flattened = {
            value
            for param in params
            for value in (param if isinstance(param, list) else [param])
        }
        for row in rows:
            if row.workspace_id != WORKSPACE_ID:
                continue
            identities = {row.id}
            if isinstance(row, ReferenceDatasetRecord):
                identities.add(row.dataset_key)
                if row.version not in flattened:
                    continue
            if identities & flattened:
                return row
        return None

    async def scalars(self, statement: Any) -> ScalarRows:
        entity = statement.column_descriptions[0]["entity"]
        rows = {
            ReferenceDatasetRecord: self.datasets,
            DatasetReviewRecord: self.reviews,
            DatasetAdjudicationRecord: self.adjudications,
        }[entity]
        return ScalarRows([row for row in rows if row.workspace_id == WORKSPACE_ID])


def _ref(name: str, version: int = 1, digit: str = "1") -> ResourceRefV5:
    return ResourceRefV5(id=name, version=version, content_sha256=digit * 64)


def _item(*, item_id: int, item_hash: str = "3" * 64) -> DatasetItem:
    return DatasetItem(
        id=UUID(int=item_id),
        source_capture_event_id=UUID(int=100 + item_id),
        source_event_sha256="2" * 64,
        item_sha256=item_hash,
        input_ref=_ref(f"artifact:input:{item_id}", digit="4"),
        output_ref=_ref(f"artifact:output:{item_id}", digit="5"),
        provenance={"consent": "recorded", "source_actor_id": "operator-1"},
        review_status="UNREVIEWED",
        included=True,
        retention_until=NOW + timedelta(days=20),
    )


def _dataset(
    *,
    dataset_id: int,
    key: str,
    item_hashes: list[str],
    kind: str = "REFERENCE",
    status: str = "DRAFT",
    review_ids: list[UUID] | None = None,
    adjudication_ids: list[UUID] | None = None,
) -> ReferenceDataset:
    draft = ReferenceDataset(
        id=UUID(int=dataset_id),
        dataset_key=key,
        version=1,
        kind=kind,
        status=status,
        action_contract_ref=_ref("action:review", digit="6"),
        binding_ref=_ref("binding:review", digit="7"),
        purpose="Governed evaluation only; training is not authorized",
        consent_policy_ref=_ref("policy:consent", digit="8"),
        redaction_policy_ref=_ref("policy:redaction", digit="9"),
        access_policy_ref=_ref("policy:access", digit="a"),
        retention_until=NOW + timedelta(days=30),
        selection_query_sha256="b" * 64,
        item_hashes=item_hashes,
        quality_statement=(
            {"method": "two independent reviewers"} if kind == "GOLD" else None
        ),
        review_ids=review_ids or [],
        adjudication_ids=adjudication_ids or [],
        training_allowed=False,
        content_sha256="0" * 64,
    )
    return draft.model_copy(update={"content_sha256": resource_content_sha256(draft)})


def _repository() -> tuple[V5LearningRepository, MemorySession]:
    session = MemorySession()
    return (
        V5LearningRepository(session, workspace_id=WORKSPACE_ID),  # type: ignore[arg-type]
        session,
    )


@pytest.mark.asyncio
async def test_reference_dataset_creation_is_immutable_and_idempotent() -> None:
    repository, session = _repository()
    item = _item(item_id=1)
    dataset = _dataset(dataset_id=10, key="review-reference", item_hashes=[item.item_sha256])
    request = CreateReferenceDatasetV5Request(dataset=dataset, items=[item])

    assert await repository.create_dataset(request, actor_id="designer-1") == dataset
    assert await repository.create_dataset(request, actor_id="designer-1") == dataset
    assert len(session.datasets) == 1
    assert len(session.items) == 1
    assert session.datasets[0].training_allowed is False
    assert session.datasets[0].binding_ref_hash == dataset.binding_ref.content_sha256


@pytest.mark.asyncio
async def test_gold_requires_two_independent_approvals_and_preserves_reference() -> None:
    repository, session = _repository()
    source_item = _item(item_id=2)
    reference = _dataset(
        dataset_id=20, key="review-reference", item_hashes=[source_item.item_sha256]
    )
    await repository.create_dataset(
        CreateReferenceDatasetV5Request(dataset=reference, items=[source_item]),
        actor_id="designer-1",
    )
    reviews = [
        DatasetReview(
            id=UUID(int=30 + index),
            dataset_item_id=source_item.id,
            reviewer_id=f"reviewer-{index}",
            review_round=1,
            decision="APPROVE",
            rationale="Meets the locked Action Contract",
            evidence={"contract_check": "passed"},
            created_at=NOW,
        )
        for index in (1, 2)
    ]
    for review in reviews:
        await repository.review_item(reference.id, source_item.id, review)

    gold_item = _item(item_id=3, item_hash=source_item.item_sha256)
    gold = _dataset(
        dataset_id=21,
        key="review-gold",
        item_hashes=[gold_item.item_sha256],
        kind="GOLD",
        status="APPROVED",
        review_ids=[review.id for review in reviews],
    )
    created = await repository.create_dataset(
        CreateReferenceDatasetV5Request(dataset=gold, items=[gold_item]),
        actor_id="review-lead",
    )

    assert created.kind == "GOLD"
    assert session.datasets[0].kind == "REFERENCE"
    assert created.training_allowed is False


@pytest.mark.asyncio
async def test_adjudicator_must_be_distinct_and_resolves_disagreement() -> None:
    repository, _ = _repository()
    item = _item(item_id=4)
    dataset = _dataset(dataset_id=40, key="adjudication", item_hashes=[item.item_sha256])
    await repository.create_dataset(
        CreateReferenceDatasetV5Request(dataset=dataset, items=[item]),
        actor_id="designer-1",
    )
    reviews = [
        DatasetReview(
            id=UUID(int=50 + index),
            dataset_item_id=item.id,
            reviewer_id=f"reviewer-{index}",
            review_round=1,
            decision=decision,
            rationale="Independent assessment",
            evidence={},
            created_at=NOW,
        )
        for index, decision in ((1, "APPROVE"), (2, "REJECT"))
    ]
    for review in reviews:
        await repository.review_item(dataset.id, item.id, review)
    invalid = DatasetAdjudication(
        id=UUID(int=60),
        dataset_item_id=item.id,
        review_ids=[review.id for review in reviews],
        adjudicator_id="reviewer-1",
        decision="APPROVE",
        rationale="Resolved against contract",
        evidence={},
        created_at=NOW,
    )
    with pytest.raises(ValueError, match="distinct"):
        await repository.adjudicate_item(dataset.id, item.id, invalid)

    valid = invalid.model_copy(
        update={"id": UUID(int=61), "adjudicator_id": "adjudicator-1"}
    )
    assert await repository.adjudicate_item(dataset.id, item.id, valid) == valid


@pytest.mark.asyncio
async def test_promotion_requires_exact_approved_gold_dataset() -> None:
    repository, _ = _repository()
    item = _item(item_id=5)
    reference = _dataset(dataset_id=70, key="promotion-reference", item_hashes=[item.item_sha256])
    await repository.create_dataset(
        CreateReferenceDatasetV5Request(dataset=reference, items=[item]),
        actor_id="designer-1",
    )
    draft = PromotionEvaluation(
        id=UUID(int=71),
        provider_ref=_ref("provider:review", digit="c"),
        current_binding_ref=reference.binding_ref,
        dataset_ref=ResourceRefV5(
            id=str(reference.id),
            version=reference.version,
            content_sha256=reference.content_sha256,
        ),
        policy_ref=_ref("policy:promotion", digit="d"),
        from_mode="OFFLINE",
        proposed_mode="SHADOW",
        criteria={"quality": {"minimum": 0.95}},
        metrics={"quality": 0.99},
        decision="PENDING",
        content_sha256="0" * 64,
    )
    evaluation = draft.model_copy(
        update={"content_sha256": resource_content_sha256(draft)}
    )
    with pytest.raises(ValueError, match="APPROVED Gold"):
        await repository.create_promotion(evaluation)
