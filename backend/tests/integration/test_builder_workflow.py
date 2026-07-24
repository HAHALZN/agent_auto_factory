from __future__ import annotations

import hashlib
import json
import os
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from agent_contracts import RequirementSpec, Role
from agent_contracts.enums import BuildStatus, ReviewDecision
from agent_sdk.auth import Principal
from agent_sdk.db.session import Database
from builder_api.errors import Conflict
from builder_api.repository import BuilderRepository
from builder_api.service import BuilderService

from backend.scripts.seed_development import DESIGNER_ID, REVIEWER_ID, WORKSPACE_ID, seed

BUILDER_URL = os.environ.get("TEST_BUILDER_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not BUILDER_URL,
    reason="a real Builder PostgreSQL URL is required",
)


def actor(user_id, *roles: Role) -> Principal:
    return Principal(
        subject=str(user_id),
        user_id=user_id,
        workspace_id=WORKSPACE_ID,
        roles=frozenset(roles),
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_versioned_builder_review_and_publish_workflow() -> None:
    assert BUILDER_URL is not None
    await seed()
    database = Database(BUILDER_URL)
    designer = actor(DESIGNER_ID, Role.BUSINESS_DESIGNER)
    reviewer = actor(REVIEWER_ID, Role.REVIEWER)
    patch_version = uuid4().int % 100000
    solution_version = f"1.1.{patch_version}"
    spec = RequirementSpec(
        business_goal="构建 MRONJ 风险评估与会诊建议 Agent",
        audience_roles=["口腔科医生"],
        input_schema={"type": "object", "required": ["message"]},
        output_schema={"type": "object", "required": ["risk_assessment"]},
        approval_requirements=["临床 Reviewer 签署"],
    )
    async with database.session(workspace_id=WORKSPACE_ID) as session:
        repository = BuilderRepository(session, designer)
        requirement = await repository.create_requirement(spec)
        service = BuilderService(repository)
        await service.analyze_requirement(requirement)
        await service.confirm_requirement(requirement)
        build = await service.create_build(
            requirement=requirement,
            requirement_version=1,
            solution_version=solution_version,
        )
        proposal = await service.propose_edit(
            build=build,
            kind="natural_language",
            base_revision=1,
            instruction="将 response_compose 超时设置为 90 秒",
            requested_patch=[],
        )
        assert proposal.validation["valid"] is True
        await service.apply_edit(build=build, proposal=proposal)
        assert build.current_manifest_revision == 2
        report = await service.evaluate(build)
        assert report.passed is True
        review = await service.submit_review(build)
        build_id = build.id
        review_id = review.id

    async with database.session(workspace_id=WORKSPACE_ID) as session:
        repository = BuilderRepository(session, designer)
        review = await repository.require_review(review_id, for_update=True)
        with pytest.raises(Conflict, match="cannot approve their own"):
            await BuilderService(repository).decide_review(
                review=review,
                decision=ReviewDecision.APPROVE,
                comment="self approval must fail",
                clinical_signoff=True,
                allow_self_approval=False,
            )

    async with database.session(workspace_id=WORKSPACE_ID) as session:
        repository = BuilderRepository(session, reviewer)
        review = await repository.require_review(review_id, for_update=True)
        build = await BuilderService(repository).decide_review(
            review=review,
            decision=ReviewDecision.APPROVE,
            comment="临床规则与免责声明已审阅",
            clinical_signoff=True,
            allow_self_approval=False,
        )
        assert build.status == BuildStatus.APPROVED

    async with database.session(workspace_id=WORKSPACE_ID) as session:
        repository = BuilderRepository(session, reviewer)
        build = await repository.require_build(build_id, for_update=True)
        package = await BuilderService(repository).prepare_release(build)
        with ZipFile(BytesIO(package.content)) as archive:
            assert {
                "requirement.json",
                "plan.json",
                "solution.yaml",
                "solution.lock.json",
                "schemas/mronj-text-input.v1.json",
                "schemas/mronj-record-input.v1.json",
                "schemas/mronj-result.v1.json",
                "prompts/record-extraction.v1.md",
                "prompts/consultation.v1.md",
                "model-profiles/mronj-consultation-default.v1.json",
                "policies/runtime-policy.v1.json",
                "knowledge/drug-risk-catalog.v1.json",
                "evaluations/cases.v1.json",
                "build-provenance.json",
                "evaluation-report.json",
            }.issubset(archive.namelist())
            locked = json.loads(archive.read("solution.lock.json"))
            for resource in locked["resources"]:
                assert (
                    hashlib.sha256(archive.read(resource["id"])).hexdigest()
                    == resource["content_sha256"]
                )
        artifact_id = uuid4()
        digest = hashlib.sha256(package.content).hexdigest()
        artifact = await repository.create_release_artifact(
            artifact_id=artifact_id,
            object_key=f"integration/solutions/{artifact_id}.json",
            filename=f"mronj-{solution_version}.json",
            size_bytes=len(package.content),
            sha256=digest,
        )
        release = await repository.publish(
            build=build,
            manifest=package.manifest,
            solution_lock=package.solution_lock,
            artifact=artifact,
            clinical_approved=package.clinical_approved,
        )
        build.status = BuildStatus.PUBLISHED
        assert release.clinical_approved is True
        assert release.version == solution_version
        assert build.status == BuildStatus.PUBLISHED

    await database.dispose()
