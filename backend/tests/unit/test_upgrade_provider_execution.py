from __future__ import annotations

from unittest.mock import Mock

import pytest

from backend.scripts import upgrade_provider_execution as upgrade_script


@pytest.mark.asyncio
async def test_upgrade_refuses_production_before_opening_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine_factory = Mock()
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://main")
    monkeypatch.setenv("MAINTENANCE_WINDOW", "1")
    monkeypatch.setattr(upgrade_script, "create_async_engine", engine_factory)

    with pytest.raises(RuntimeError, match="operator-approved production"):
        await upgrade_script.upgrade()

    engine_factory.assert_not_called()


@pytest.mark.asyncio
async def test_upgrade_requires_maintenance_window_before_opening_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine_factory = Mock()
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://main")
    monkeypatch.delenv("MAINTENANCE_WINDOW", raising=False)
    monkeypatch.setattr(upgrade_script, "create_async_engine", engine_factory)

    with pytest.raises(RuntimeError, match="MAINTENANCE_WINDOW=1"):
        await upgrade_script.upgrade()

    engine_factory.assert_not_called()
