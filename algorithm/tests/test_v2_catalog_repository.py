from __future__ import annotations

from typing import Any

import pytest
from algorithm_api.v2_catalog_repository import CapabilityProjectionRepository


class _RecordingSession:
    def __init__(self) -> None:
        self.statements: list[Any] = []

    async def scalars(self, statement: Any) -> list[Any]:
        self.statements.append(statement)
        return []


@pytest.mark.asyncio
async def test_nonempty_catalog_search_binds_the_fulltext_query() -> None:
    session = _RecordingSession()
    repository = CapabilityProjectionRepository(session)  # type: ignore[arg-type]

    results = await repository.search(
        workspace_id="workspace-1",
        query="构建论文分析流程",
    )

    assert results == []
    assert session.statements[0].compile().params["catalog_query"] == "构建论文分析流程"
