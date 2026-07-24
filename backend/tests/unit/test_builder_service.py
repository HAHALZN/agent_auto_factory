from types import SimpleNamespace
from typing import Any

import pytest
from agent_contracts import BuildStatus, RequirementSpec, RequirementStatus
from agent_sdk.db.models import Build, Requirement
from builder_api.errors import Conflict, InvalidRequest
from builder_api.service import BuilderService


@pytest.mark.asyncio
async def test_start_evaluation_rejects_a_build_that_already_passed() -> None:
    repository: Any = SimpleNamespace()
    build = Build(status=BuildStatus.READY_FOR_REVIEW)

    with pytest.raises(Conflict, match="only GENERATED builds can enter evaluation"):
        await BuilderService(repository).start_evaluation(build)


@pytest.mark.asyncio
async def test_start_evaluation_transitions_a_generated_build() -> None:
    audits: list[dict[str, object]] = []

    async def audit(**values: object) -> None:
        audits.append(values)

    repository: Any = SimpleNamespace(audit=audit)
    build = Build(
        id="57bfb77d-f87e-4679-b264-2ba33b25f8d9",
        status=BuildStatus.GENERATED,
        current_manifest_revision=3,
    )

    await BuilderService(repository).start_evaluation(build)

    assert build.status is BuildStatus.EVALUATING
    assert audits[0]["action"] == "build.evaluation_queued"


@pytest.mark.asyncio
async def test_design_requirement_cannot_confirm_before_release_readiness() -> None:
    spec = RequirementSpec(
        business_goal="Classify complaints",
        audience_roles=["designer"],
        input_schema={"type": "object"},
        output_schema={"type": "object"},
    )

    async def current_requirement_version(_: Requirement) -> SimpleNamespace:
        return SimpleNamespace(spec=spec.model_dump(mode="json"))

    async def latest_design_readiness(_: object) -> dict[str, bool]:
        return {"ready_for_release": False}

    repository: Any = SimpleNamespace(
        current_requirement_version=current_requirement_version,
        latest_design_readiness=latest_design_readiness,
    )
    requirement = Requirement(
        id="57bfb77d-f87e-4679-b264-2ba33b25f8d9",
        status=RequirementStatus.ANALYZED,
        current_version=2,
    )

    with pytest.raises(InvalidRequest, match="release readiness"):
        await BuilderService(repository).confirm_requirement(requirement)
