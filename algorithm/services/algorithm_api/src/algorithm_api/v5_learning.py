"""Governed V5 Reference/Gold Dataset and promotion lifecycle persistence."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from agent_contracts import (
    CreateReferenceDatasetV5Request,
    DatasetAdjudication,
    DatasetKind,
    DatasetReview,
    DatasetStatus,
    PromotionEvaluation,
    ReferenceDataset,
    ReferenceDatasetExportV5,
    ResourceRefV5,
    content_sha256,
    resource_content_sha256,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from algorithm_api.v5_models import (
    DatasetAdjudicationRecord,
    DatasetItemRecord,
    DatasetReviewRecord,
    PromotionEvaluationRecord,
    ReferenceDatasetRecord,
)


class V5LearningRepository:
    def __init__(self, session: AsyncSession, *, workspace_id: UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def create_dataset(
        self,
        request: CreateReferenceDatasetV5Request,
        *,
        actor_id: str,
    ) -> ReferenceDataset:
        dataset = request.dataset
        if dataset.content_sha256 != resource_content_sha256(dataset):
            raise ValueError("CONTENT_HASH_MISMATCH")
        row = await self.session.scalar(
            select(ReferenceDatasetRecord).where(
                ReferenceDatasetRecord.workspace_id == self.workspace_id,
                (
                    (ReferenceDatasetRecord.id == dataset.id)
                    | (
                        (ReferenceDatasetRecord.dataset_key == dataset.dataset_key)
                        & (ReferenceDatasetRecord.version == dataset.version)
                    )
                ),
            )
        )
        if row is not None:
            persisted = _dataset(row)
            if persisted != dataset:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return persisted
        if dataset.kind is DatasetKind.GOLD:
            if dataset.status is not DatasetStatus.APPROVED:
                raise ValueError("Gold Dataset must be APPROVED")
            await self._validate_gold_evidence(request)
        self.session.add(
            ReferenceDatasetRecord(
                id=dataset.id,
                workspace_id=self.workspace_id,
                dataset_key=dataset.dataset_key,
                version=dataset.version,
                kind=dataset.kind,
                status=dataset.status,
                action_contract_ref=dataset.action_contract_ref.model_dump(mode="json"),
                binding_ref=dataset.binding_ref.model_dump(mode="json"),
                binding_ref_hash=dataset.binding_ref.content_sha256,
                purpose=dataset.purpose,
                consent_policy_ref=dataset.consent_policy_ref.model_dump(mode="json"),
                redaction_policy_ref=dataset.redaction_policy_ref.model_dump(mode="json"),
                retention_until=dataset.retention_until,
                access_policy_ref=dataset.access_policy_ref.model_dump(mode="json"),
                selection_query_sha256=dataset.selection_query_sha256,
                item_hashes=dataset.item_hashes,
                review_ids=[str(item) for item in dataset.review_ids],
                adjudication_ids=[str(item) for item in dataset.adjudication_ids],
                training_allowed=False,
                governance={"training_allowed": False},
                quality_statement=dataset.quality_statement,
                content_sha256=dataset.content_sha256,
                created_by=actor_id,
            )
        )
        for item in request.items:
            if item.retention_until > dataset.retention_until:
                raise ValueError("Dataset item retention exceeds Dataset retention")
            self.session.add(
                DatasetItemRecord(
                    id=item.id,
                    workspace_id=self.workspace_id,
                    dataset_id=dataset.id,
                    source_capture_event_id=item.source_capture_event_id,
                    source_event_sha256=item.source_event_sha256,
                    item_sha256=item.item_sha256,
                    input_ref=item.input_ref.model_dump(mode="json"),
                    output_ref=item.output_ref.model_dump(mode="json"),
                    provenance=item.provenance,
                    review_status=item.review_status,
                    included=item.included,
                    retention_until=item.retention_until,
                )
            )
        await self.session.flush()
        return dataset

    async def _validate_gold_evidence(
        self, request: CreateReferenceDatasetV5Request
    ) -> None:
        dataset = request.dataset
        reviews = (
            await self.session.scalars(
                select(DatasetReviewRecord).where(
                    DatasetReviewRecord.workspace_id == self.workspace_id,
                    DatasetReviewRecord.id.in_(dataset.review_ids),
                )
            )
        ).all()
        adjudications = (
            await self.session.scalars(
                select(DatasetAdjudicationRecord).where(
                    DatasetAdjudicationRecord.workspace_id == self.workspace_id,
                    DatasetAdjudicationRecord.id.in_(dataset.adjudication_ids),
                )
            )
        ).all()
        if len(reviews) != len(set(dataset.review_ids)):
            raise ValueError("Gold Dataset requires its exact independent reviews")
        if len(adjudications) != len(set(dataset.adjudication_ids)):
            raise ValueError("Gold Dataset requires its exact adjudications")

        decisions_by_hash: dict[str, list[tuple[str, str]]] = {}
        for review in reviews:
            source = await self.session.get(DatasetItemRecord, review.dataset_item_id)
            if source is None or source.workspace_id != self.workspace_id:
                raise ValueError("Gold Dataset review provenance is unavailable")
            if not review.independent:
                raise ValueError("Gold Dataset reviews must be independent")
            decisions_by_hash.setdefault(source.item_sha256, []).append(
                (review.reviewer_id, review.decision)
            )

        adjudicated_by_hash: dict[str, str] = {}
        for adjudication in adjudications:
            source = await self.session.get(
                DatasetItemRecord, adjudication.dataset_item_id
            )
            if source is None or source.workspace_id != self.workspace_id:
                raise ValueError("Gold Dataset adjudication provenance is unavailable")
            adjudicated_by_hash[source.item_sha256] = adjudication.decision

        for item in request.items:
            votes = decisions_by_hash.get(item.item_sha256, [])
            approving_reviewers = {
                reviewer for reviewer, decision in votes if decision == "APPROVE"
            }
            has_rejection = any(decision == "REJECT" for _, decision in votes)
            adjudicated = adjudicated_by_hash.get(item.item_sha256)
            if adjudicated == "REJECT":
                raise ValueError("rejected item cannot enter a Gold Dataset")
            if has_rejection and adjudicated != "APPROVE":
                raise ValueError("review disagreement requires approving adjudication")
            if adjudicated != "APPROVE" and len(approving_reviewers) < 2:
                raise ValueError(
                    "Gold Dataset item requires two independent approvals or adjudication"
                )

    async def list_datasets(self) -> list[ReferenceDataset]:
        rows = (
            await self.session.scalars(
                select(ReferenceDatasetRecord)
                .where(ReferenceDatasetRecord.workspace_id == self.workspace_id)
                .order_by(ReferenceDatasetRecord.dataset_key, ReferenceDatasetRecord.version)
            )
        ).all()
        return [_dataset(row) for row in rows]

    async def dataset(self, dataset_id: UUID, version: int) -> ReferenceDataset:
        row = await self.session.scalar(
            select(ReferenceDatasetRecord).where(
                ReferenceDatasetRecord.workspace_id == self.workspace_id,
                ReferenceDatasetRecord.id == dataset_id,
                ReferenceDatasetRecord.version == version,
            )
        )
        if row is None:
            raise KeyError("Reference Dataset not found")
        return _dataset(row)

    async def export_dataset(
        self, dataset_id: UUID, version: int
    ) -> ReferenceDatasetExportV5:
        dataset = await self.dataset(dataset_id, version)
        if dataset.status != "APPROVED":
            raise ValueError("Reference Dataset must be APPROVED before export")
        draft = ReferenceDatasetExportV5(
            dataset_ref=_ref(dataset),
            action_contract_ref=dataset.action_contract_ref,
            binding_ref=dataset.binding_ref,
            item_hashes=dataset.item_hashes,
            purpose=dataset.purpose,
            training_allowed=False,
            exported_at=datetime.now(UTC),
            content_sha256="0" * 64,
        )
        return draft.model_copy(
            update={"content_sha256": resource_content_sha256(draft)}
        )

    async def review_item(
        self, dataset_id: UUID, item_id: UUID, review: DatasetReview
    ) -> DatasetReview:
        item = await self.session.get(DatasetItemRecord, item_id)
        if (
            item is None
            or item.workspace_id != self.workspace_id
            or item.dataset_id != dataset_id
            or review.dataset_item_id != item_id
        ):
            raise KeyError("Dataset item not found")
        existing = await self.session.get(DatasetReviewRecord, review.id)
        if existing is not None:
            persisted = _review(existing)
            if persisted != review:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return persisted
        if not review.independent:
            raise ValueError("Dataset review must be independent")
        source_actor = item.provenance.get("source_actor_id")
        if source_actor and source_actor == review.reviewer_id:
            raise ValueError("Dataset reviewer cannot review their own source item")
        self.session.add(
            DatasetReviewRecord(
                id=review.id,
                workspace_id=self.workspace_id,
                dataset_item_id=item_id,
                reviewer_id=review.reviewer_id,
                review_round=review.review_round,
                decision=review.decision,
                rationale=review.rationale,
                evidence=review.evidence,
                independent=review.independent,
                created_at=review.created_at,
            )
        )
        item.review_status = "APPROVED" if review.decision == "APPROVE" else "REJECTED"
        await self.session.flush()
        return review

    async def adjudicate_item(
        self, dataset_id: UUID, item_id: UUID, adjudication: DatasetAdjudication
    ) -> DatasetAdjudication:
        item = await self.session.get(DatasetItemRecord, item_id)
        if (
            item is None
            or item.workspace_id != self.workspace_id
            or item.dataset_id != dataset_id
            or adjudication.dataset_item_id != item_id
        ):
            raise KeyError("Dataset item not found")
        reviews = (
            await self.session.scalars(
                select(DatasetReviewRecord).where(
                    DatasetReviewRecord.workspace_id == self.workspace_id,
                    DatasetReviewRecord.dataset_item_id == item_id,
                    DatasetReviewRecord.id.in_(adjudication.review_ids),
                )
            )
        ).all()
        if len(reviews) != len(set(adjudication.review_ids)):
            raise ValueError("Adjudication requires existing independent reviews")
        if len({row.reviewer_id for row in reviews}) < 2:
            raise ValueError("Adjudication requires two independent reviewers")
        if any(not row.independent for row in reviews):
            raise ValueError("Adjudication requires independent reviews")
        if adjudication.adjudicator_id in {row.reviewer_id for row in reviews}:
            raise ValueError("Adjudicator must be distinct from reviewers")
        existing = await self.session.get(DatasetAdjudicationRecord, adjudication.id)
        if existing is not None:
            persisted = _adjudication(existing)
            if persisted != adjudication:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return persisted
        self.session.add(
            DatasetAdjudicationRecord(
                id=adjudication.id,
                workspace_id=self.workspace_id,
                dataset_item_id=item_id,
                review_ids=[str(item) for item in adjudication.review_ids],
                adjudicator_id=adjudication.adjudicator_id,
                decision=adjudication.decision,
                rationale=adjudication.rationale,
                evidence=adjudication.evidence,
                created_at=adjudication.created_at,
            )
        )
        item.review_status = "ADJUDICATED"
        item.included = adjudication.decision == "APPROVE"
        await self.session.flush()
        return adjudication

    async def create_promotion(
        self, evaluation: PromotionEvaluation
    ) -> PromotionEvaluation:
        if evaluation.content_sha256 != resource_content_sha256(evaluation):
            raise ValueError("CONTENT_HASH_MISMATCH")
        existing = await self.session.get(PromotionEvaluationRecord, evaluation.id)
        if existing is not None:
            persisted = _promotion(existing)
            if persisted != evaluation:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return persisted
        if evaluation.decision == "APPROVED" and (
            evaluation.new_binding_ref == evaluation.current_binding_ref
        ):
            raise ValueError("promotion must create a new immutable Binding")
        try:
            dataset_id = UUID(evaluation.dataset_ref.id)
        except ValueError as exc:
            raise ValueError("Promotion Dataset ref must identify a Reference Dataset") from exc
        dataset = await self.dataset(dataset_id, evaluation.dataset_ref.version)
        if dataset.content_sha256 != evaluation.dataset_ref.content_sha256:
            raise ValueError("Promotion Dataset ref hash mismatch")
        if dataset.kind is not DatasetKind.GOLD or dataset.status is not DatasetStatus.APPROVED:
            raise ValueError("Promotion requires an APPROVED Gold Dataset")
        self.session.add(
            PromotionEvaluationRecord(
                id=evaluation.id,
                workspace_id=self.workspace_id,
                provider_ref=evaluation.provider_ref.model_dump(mode="json"),
                provider_ref_hash=evaluation.provider_ref.content_sha256,
                binding_ref=evaluation.current_binding_ref.model_dump(mode="json"),
                binding_ref_hash=evaluation.current_binding_ref.content_sha256,
                dataset_ref=evaluation.dataset_ref.model_dump(mode="json"),
                dataset_ref_hash=evaluation.dataset_ref.content_sha256,
                policy_ref=evaluation.policy_ref.model_dump(mode="json"),
                policy_ref_hash=evaluation.policy_ref.content_sha256,
                baseline_metric_refs=[
                    item.model_dump(mode="json") for item in evaluation.baseline_metric_refs
                ],
                baseline_metric_refs_hash=content_sha256(
                    {
                        "refs": [
                            item.model_dump(mode="json")
                            for item in evaluation.baseline_metric_refs
                        ]
                    }
                ),
                current_metric_refs=[
                    item.model_dump(mode="json") for item in evaluation.current_metric_refs
                ],
                current_metric_refs_hash=content_sha256(
                    {
                        "refs": [
                            item.model_dump(mode="json")
                            for item in evaluation.current_metric_refs
                        ]
                    }
                ),
                from_mode=evaluation.from_mode,
                proposed_mode=evaluation.proposed_mode,
                status=evaluation.decision,
                criteria=evaluation.criteria,
                metrics=evaluation.metrics,
                reason_codes=evaluation.reason_codes,
                decision=evaluation.model_dump(mode="json"),
                new_binding_ref=(
                    evaluation.new_binding_ref.model_dump(mode="json")
                    if evaluation.new_binding_ref
                    else None
                ),
                new_release_ref=(
                    evaluation.new_release_ref.model_dump(mode="json")
                    if evaluation.new_release_ref
                    else None
                ),
                drift_action=evaluation.drift_action,
                target_strategy=evaluation.target_strategy,
                allow_fallback=evaluation.allow_fallback,
                content_sha256=evaluation.content_sha256,
            )
        )
        await self.session.flush()
        return evaluation

    async def promotion(self, evaluation_id: UUID) -> PromotionEvaluation:
        row = await self.session.scalar(
            select(PromotionEvaluationRecord).where(
                PromotionEvaluationRecord.workspace_id == self.workspace_id,
                PromotionEvaluationRecord.id == evaluation_id,
            )
        )
        if row is None:
            raise KeyError("Promotion Evaluation not found")
        return _promotion(row)


def _dataset(row: ReferenceDatasetRecord) -> ReferenceDataset:
    return ReferenceDataset(
        id=row.id,
        dataset_key=row.dataset_key,
        version=row.version,
        kind=row.kind,
        status=row.status,
        action_contract_ref=row.action_contract_ref,
        binding_ref=row.binding_ref,
        purpose=row.purpose,
        consent_policy_ref=row.consent_policy_ref,
        redaction_policy_ref=row.redaction_policy_ref,
        access_policy_ref=row.access_policy_ref,
        retention_until=row.retention_until,
        selection_query_sha256=row.selection_query_sha256,
        item_hashes=row.item_hashes,
        quality_statement=row.quality_statement,
        review_ids=[UUID(item) for item in row.review_ids],
        adjudication_ids=[UUID(item) for item in row.adjudication_ids],
        training_allowed=False,
        content_sha256=row.content_sha256,
    )


def _review(row: DatasetReviewRecord) -> DatasetReview:
    return DatasetReview(
        id=row.id,
        dataset_item_id=row.dataset_item_id,
        reviewer_id=row.reviewer_id,
        review_round=row.review_round,
        decision=row.decision,
        rationale=row.rationale,
        evidence=row.evidence,
        independent=row.independent,
        created_at=row.created_at,
    )


def _adjudication(row: DatasetAdjudicationRecord) -> DatasetAdjudication:
    return DatasetAdjudication(
        id=row.id,
        dataset_item_id=row.dataset_item_id,
        review_ids=[UUID(item) for item in row.review_ids],
        adjudicator_id=row.adjudicator_id,
        decision=row.decision,
        rationale=row.rationale,
        evidence=row.evidence,
        created_at=row.created_at,
    )


def _promotion(row: PromotionEvaluationRecord) -> PromotionEvaluation:
    if row.decision is not None:
        return PromotionEvaluation.model_validate(row.decision)
    raise ValueError("Promotion Evaluation decision envelope is unavailable")


def _ref(dataset: ReferenceDataset) -> ResourceRefV5:
    return ResourceRefV5(
        id=str(dataset.id),
        version=dataset.version,
        content_sha256=dataset.content_sha256,
    )
