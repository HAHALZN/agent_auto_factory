import pytest
from agent_runtime_service import main
from fastapi import HTTPException


@pytest.mark.asyncio
async def test_health_is_independent_of_llm_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)

    assert await main.health() == {"status": "ok", "service": "agent-runtime"}


@pytest.mark.asyncio
async def test_ready_requires_every_llm_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_BASE_URL", "http://model.local/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.delenv("LLM_MODEL", raising=False)

    with pytest.raises(HTTPException) as error:
        await main.ready()

    assert error.value.status_code == 503
    assert "LLM_MODEL" in str(error.value.detail)


@pytest.mark.asyncio
async def test_ready_accepts_complete_llm_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_BASE_URL", "http://model.local/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")

    monkeypatch.setattr(main, "runtime", object())
    assert await main.ready() == {"status": "ready", "service": "agent-runtime"}


@pytest.mark.asyncio
async def test_ready_rejects_configuration_not_initialized_at_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_BASE_URL", "http://model.local/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setattr(main, "runtime", None)

    with pytest.raises(HTTPException, match="not initialized") as error:
        await main.ready()

    assert error.value.status_code == 503
