from __future__ import annotations

import os

from agent_contracts import AgentRuntimeRequest, AgentRuntimeResult
from fastapi import FastAPI, HTTPException

from agent_runtime_service.runtime import ConstrainedAgentRuntime, OpenAICompatibleAgentModel

app = FastAPI(title="Agent Runtime", version="0.1.0")
runtime: ConstrainedAgentRuntime | None = (
    ConstrainedAgentRuntime(
        OpenAICompatibleAgentModel(
            base_url=os.environ["LLM_BASE_URL"],
            api_key=os.environ["LLM_API_KEY"],
            model=os.environ["LLM_MODEL"],
        ),
        {},
    )
    if all(os.environ.get(name) for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"))
    else None
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "agent-runtime"}


@app.get("/ready")
async def ready() -> dict[str, str]:
    missing = [
        name for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL") if not os.environ.get(name)
    ]
    if missing or runtime is None:
        raise HTTPException(
            status_code=503,
            detail=(
                f"agent runtime model configuration is missing: {', '.join(missing)}"
                if missing
                else "agent runtime model is not initialized"
            ),
        )
    return {"status": "ready", "service": "agent-runtime"}


@app.post("/internal/v4/agent-providers/execute", response_model=AgentRuntimeResult)
async def execute_agent_provider(request: AgentRuntimeRequest) -> AgentRuntimeResult:
    if runtime is None:
        raise HTTPException(status_code=503, detail="agent runtime model is not configured")
    return await runtime.execute(request)
