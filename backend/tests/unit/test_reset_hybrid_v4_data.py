from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import AsyncMock

import pytest

from backend.scripts import reset_hybrid_v4_data as reset_script


@pytest.mark.parametrize(
    ("main_versions", "algorithm_versions"),
    [
        ((), ()),
        (("0025_hybrid_stage_v4",), ("0008_workflow_graph_v4",)),
    ],
)
def test_reset_action_skips_new_or_current_databases(
    main_versions: tuple[str, ...], algorithm_versions: tuple[str, ...]
) -> None:
    assert reset_script._reset_action(main_versions, algorithm_versions) == "skip"


def test_reset_action_allows_only_expected_previous_heads() -> None:
    assert (
        reset_script._reset_action(
            ("0024_business_stage_human_tasks",),
            ("0007_asset_governance_projections",),
        )
        == "reset"
    )


@pytest.mark.parametrize(
    ("main_versions", "algorithm_versions"),
    [
        ((), ("0007_asset_governance_projections",)),
        (("0024_business_stage_human_tasks",), ("0008_workflow_graph_v4",)),
        (("9999_future",), ("0007_asset_governance_projections",)),
        (
            ("0024_business_stage_human_tasks", "9999_other_head"),
            ("0007_asset_governance_projections",),
        ),
    ],
)
def test_reset_action_rejects_mixed_unknown_future_and_multiple_heads(
    main_versions: tuple[str, ...], algorithm_versions: tuple[str, ...]
) -> None:
    with pytest.raises(RuntimeError) as error:
        reset_script._reset_action(main_versions, algorithm_versions)

    message = str(error.value)
    assert reset_script._format_versions(main_versions) in message
    assert reset_script._format_versions(algorithm_versions) in message


class _Engine:
    def __init__(self) -> None:
        self.dispose = AsyncMock()


def _configure_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[_Engine, _Engine, AsyncMock, AsyncMock]:
    main = _Engine()
    algorithm = _Engine()
    engines: Iterator[_Engine] = iter((main, algorithm))
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://main")
    monkeypatch.setenv("ALGORITHM_DATABASE_URL", "postgresql+asyncpg://algorithm")
    monkeypatch.setattr(reset_script, "create_async_engine", lambda _: next(engines))
    monkeypatch.setattr(
        reset_script,
        "_versions",
        AsyncMock(
            side_effect=[
                ("0024_business_stage_human_tasks",),
                ("0007_asset_governance_projections",),
            ]
        ),
    )
    object_keys = AsyncMock(return_value=["release/archive.zip"])
    delete_rows = AsyncMock()
    monkeypatch.setattr(reset_script, "_object_keys", object_keys)
    monkeypatch.setattr(reset_script, "_delete_rows", delete_rows)
    return main, algorithm, object_keys, delete_rows


@pytest.mark.asyncio
async def test_reset_requires_explicit_maintenance_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    main, algorithm, object_keys, delete_rows = _configure_reset(monkeypatch)
    monkeypatch.delenv("MAINTENANCE_WINDOW", raising=False)

    with pytest.raises(RuntimeError, match="MAINTENANCE_WINDOW=1"):
        await reset_script.reset()

    object_keys.assert_not_awaited()
    delete_rows.assert_not_awaited()
    main.dispose.assert_awaited_once()
    algorithm.dispose.assert_awaited_once()


@pytest.mark.asyncio
async def test_object_deletion_failure_does_not_delete_database_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, _, _, delete_rows = _configure_reset(monkeypatch)
    monkeypatch.setenv("MAINTENANCE_WINDOW", "1")

    class FailingStore:
        def __init__(self, _: object) -> None:
            pass

        def delete(self, _: str) -> None:
            raise RuntimeError("object deletion failed")

    monkeypatch.setattr(reset_script, "ArtifactObjectStore", FailingStore)

    with pytest.raises(RuntimeError, match="object deletion failed"):
        await reset_script.reset()

    delete_rows.assert_not_awaited()
