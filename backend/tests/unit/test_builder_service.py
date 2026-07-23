from types import SimpleNamespace
from typing import Any

import pytest
from agent_contracts import BuildStatus
from agent_sdk.db.models import Build
from builder_api.errors import Conflict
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
