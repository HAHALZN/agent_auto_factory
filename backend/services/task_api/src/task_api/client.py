from __future__ import annotations

from typing import Protocol
from uuid import UUID

import httpx
from agent_contracts import (
    AlgorithmTaskSignal,
    AlgorithmTaskView,
    CancelAlgorithmTaskRequest,
    SubmitAlgorithmTaskRequest,
    SubmitAlgorithmTaskResponse,
)
from agent_sdk.auth import issue_service_token
from agent_sdk.settings import Settings


class AlgorithmClient(Protocol):
    async def submit(
        self,
        request: SubmitAlgorithmTaskRequest,
    ) -> SubmitAlgorithmTaskResponse: ...

    async def get(
        self,
        algorithm_task_id: UUID,
        *,
        workspace_id: str,
        business_task_id: str,
        request_id: str,
    ) -> AlgorithmTaskView: ...

    async def cancel(
        self,
        algorithm_task_id: UUID,
        request: CancelAlgorithmTaskRequest,
        *,
        workspace_id: str,
        business_task_id: str,
    ) -> AlgorithmTaskView: ...

    async def signal(
        self,
        algorithm_task_id: UUID,
        request: AlgorithmTaskSignal,
        *,
        workspace_id: str,
        business_task_id: str,
    ) -> AlgorithmTaskView: ...


class HttpAlgorithmClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.base_url = settings.algorithm_service_base_url.rstrip("/")
        self.timeout = httpx.Timeout(10.0, connect=3.0)

    def _headers(
        self,
        *,
        request_id: str,
        business_task_id: str,
        workspace_id: str,
    ) -> dict[str, str]:
        token = issue_service_token(
            subject=self.settings.business_service_name,
            audience=self.settings.algorithm_service_audience,
            request_id=request_id,
            business_task_id=business_task_id,
            workspace_id=workspace_id,
            settings=self.settings,
        )
        return {"Authorization": f"Bearer {token}"}

    async def submit(
        self,
        request: SubmitAlgorithmTaskRequest,
    ) -> SubmitAlgorithmTaskResponse:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/internal/v1/algorithm-tasks",
                json=request.model_dump(mode="json"),
                headers=self._headers(
                    request_id=request.request_id,
                    business_task_id=request.business_task_id,
                    workspace_id=request.workspace_id,
                ),
            )
        response.raise_for_status()
        return SubmitAlgorithmTaskResponse.model_validate(response.json())

    async def get(
        self,
        algorithm_task_id: UUID,
        *,
        workspace_id: str,
        business_task_id: str,
        request_id: str,
    ) -> AlgorithmTaskView:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/internal/v1/algorithm-tasks/{algorithm_task_id}",
                headers=self._headers(
                    request_id=request_id,
                    business_task_id=business_task_id,
                    workspace_id=workspace_id,
                ),
            )
        response.raise_for_status()
        return AlgorithmTaskView.model_validate(response.json())

    async def cancel(
        self,
        algorithm_task_id: UUID,
        request: CancelAlgorithmTaskRequest,
        *,
        workspace_id: str,
        business_task_id: str,
    ) -> AlgorithmTaskView:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/internal/v1/algorithm-tasks/{algorithm_task_id}/cancel",
                json=request.model_dump(mode="json"),
                headers=self._headers(
                    request_id=request.request_id,
                    business_task_id=business_task_id,
                    workspace_id=workspace_id,
                ),
            )
        response.raise_for_status()
        return AlgorithmTaskView.model_validate(response.json())

    async def signal(
        self,
        algorithm_task_id: UUID,
        request: AlgorithmTaskSignal,
        *,
        workspace_id: str,
        business_task_id: str,
    ) -> AlgorithmTaskView:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/internal/v1/algorithm-tasks/{algorithm_task_id}/signals",
                json=request.model_dump(mode="json"),
                headers=self._headers(
                    request_id=request.request_id,
                    business_task_id=business_task_id,
                    workspace_id=workspace_id,
                ),
            )
        response.raise_for_status()
        return AlgorithmTaskView.model_validate(response.json())
