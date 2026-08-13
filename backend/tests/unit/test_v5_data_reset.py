from collections.abc import Iterator
from unittest.mock import AsyncMock, Mock

import pytest

from backend.scripts import v5_data_reset as reset_script


def test_reset_action_accepts_only_empty_or_exact_v5_heads() -> None:
    assert reset_script._reset_action((), ()) == "skip"
    assert reset_script._reset_action(
        ("0027_v5_foundation",), ("0009_v5_foundation",)
    ) == "reset"
    with pytest.raises(RuntimeError, match="refuses unsupported database revisions"):
        reset_script._reset_action(
            ("0026_provider_execution_upgrade",), ("0009_v5_foundation",)
        )


class _Engine:
    def __init__(self) -> None:
        self.dispose = AsyncMock()


def _configure(monkeypatch: pytest.MonkeyPatch) -> tuple[_Engine, _Engine, AsyncMock]:
    main = _Engine()
    algorithm = _Engine()
    engines: Iterator[_Engine] = iter((main, algorithm))
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("MAINTENANCE_WINDOW", "1")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://main")
    monkeypatch.setenv("ALGORITHM_DATABASE_URL", "postgresql+asyncpg://algorithm")
    monkeypatch.setattr(reset_script, "create_async_engine", lambda _: next(engines))
    monkeypatch.setattr(
        reset_script,
        "_versions",
        AsyncMock(
            side_effect=[("0027_v5_foundation",), ("0009_v5_foundation",)]
        ),
    )
    monkeypatch.setattr(reset_script, "_active_run_count", AsyncMock(return_value=0))
    monkeypatch.setattr(reset_script, "_object_keys", AsyncMock(return_value=[]))
    monkeypatch.setattr(reset_script, "_row_count", AsyncMock(side_effect=[12, 8, 0, 0]))
    delete_rows = AsyncMock()
    monkeypatch.setattr(reset_script, "_delete_rows", delete_rows)
    monkeypatch.setattr(reset_script, "ArtifactObjectStore", Mock())
    return main, algorithm, delete_rows


@pytest.mark.asyncio
async def test_reset_rejects_production_before_creating_engines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = Mock()
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("MAINTENANCE_WINDOW", "1")
    monkeypatch.setattr(reset_script, "create_async_engine", factory)
    with pytest.raises(RuntimeError, match="disabled in production"):
        await reset_script.reset()
    factory.assert_not_called()


@pytest.mark.asyncio
async def test_reset_requires_window_before_creating_engines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = Mock()
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("MAINTENANCE_WINDOW", raising=False)
    monkeypatch.setattr(reset_script, "create_async_engine", factory)
    with pytest.raises(RuntimeError, match="MAINTENANCE_WINDOW=1"):
        await reset_script.reset()
    factory.assert_not_called()


@pytest.mark.asyncio
async def test_reset_refuses_active_runs_before_object_deletion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    main, algorithm, delete_rows = _configure(monkeypatch)
    monkeypatch.setattr(reset_script, "_active_run_count", AsyncMock(return_value=1))
    object_keys = AsyncMock()
    monkeypatch.setattr(reset_script, "_object_keys", object_keys)
    with pytest.raises(RuntimeError, match="refuses active workflow runs"):
        await reset_script.reset()
    object_keys.assert_not_awaited()
    delete_rows.assert_not_awaited()
    main.dispose.assert_awaited_once()
    algorithm.dispose.assert_awaited_once()


@pytest.mark.asyncio
async def test_reset_deletes_objects_before_child_first_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, _, delete_rows = _configure(monkeypatch)
    object_keys = AsyncMock(return_value=["release/archive.zip"])
    store = Mock()
    monkeypatch.setattr(reset_script, "_object_keys", object_keys)
    monkeypatch.setattr(reset_script, "ArtifactObjectStore", Mock(return_value=store))
    report = await reset_script.reset()
    store.delete.assert_called_once_with("release/archive.zip")
    assert report == reset_script.ResetReport(
        action="reset", object_keys_deleted=1, before_rows=20, after_rows=0
    )
    assert delete_rows.await_args_list[0].args[1] is reset_script.MAIN_DELETE_ORDER
    assert delete_rows.await_args_list[1].args[1] is reset_script.ALGORITHM_DELETE_ORDER
    assert reset_script.MAIN_DELETE_ORDER.index("runtime.human_task_submissions_v5") < (
        reset_script.MAIN_DELETE_ORDER.index("runtime.human_tasks_v5")
    )


def test_validate_environment_accepts_only_explicit_non_production_window() -> None:
    reset_script.validate_environment("development", "1")
    with pytest.raises(RuntimeError, match="disabled in production"):
        reset_script.validate_environment("production", "1")
    with pytest.raises(RuntimeError, match="MAINTENANCE_WINDOW=1"):
        reset_script.validate_environment("development", "approved")


@pytest.mark.asyncio
async def test_reset_preserves_identities_unless_explicitly_requested(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure(monkeypatch)
    await reset_script.reset()
    calls = reset_script._delete_rows.await_args_list  # type: ignore[attr-defined]
    assert "platform.memberships" not in calls[0].args[1]
