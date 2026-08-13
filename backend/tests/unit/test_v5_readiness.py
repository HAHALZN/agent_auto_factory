from __future__ import annotations

from typing import Any

import algorithm_api.main as algorithm_main
import capability_worker.main as worker_main
import control_api.main as control_main
import pytest
import runtime_api.main as runtime_main


class _Connection:
    async def __aenter__(self) -> _Connection:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def execute(self, statement: object) -> None:
        del statement


class _Engine:
    def connect(self) -> _Connection:
        return _Connection()


class _Database:
    engine = _Engine()

    def session(self, **kwargs: Any) -> _Connection:
        del kwargs
        return _Connection()


@pytest.mark.asyncio
async def test_all_v5_readiness_payloads_publish_foundation_and_single_head(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for module in (control_main, algorithm_main, runtime_main, worker_main):
        monkeypatch.setattr(module, "database", _Database())

    payloads = [
        await control_main.ready(),
        await algorithm_main.ready(),
        await runtime_main.ready(),
        await worker_main.ready(),
    ]
    assert [payload["status"] for payload in payloads] == ["ready"] * 4
    assert all(len(payload["foundation_commit"]) == 40 for payload in payloads)
    assert [payload["migration_head"] for payload in payloads] == [
        "0027_v5_foundation",
        "0010_v5_authoring_session",
        "0027_v5_foundation",
        "0027_v5_foundation",
    ]
