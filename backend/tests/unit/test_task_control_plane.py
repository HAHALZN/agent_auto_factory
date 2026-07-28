from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from agent_contracts import (
    AlgorithmTaskStatus,
    BusinessTaskStatus,
    BusinessTaskType,
    CreateBusinessTaskRequest,
    PlanSolutionPayload,
    RequirementSpec,
    RunSolutionPayload,
)
from agent_sdk.auth import AuthenticationError, decode_service_token, issue_service_token
from agent_sdk.settings import Settings
from pydantic import ValidationError
from task_api.state_machine import can_transition, map_algorithm_status
from tests.generic_manifest import build_generic_manifest


def _settings(**overrides: object) -> Settings:
    return Settings(
        _env_file=None,
        jwt_signing_key="a-development-signing-key-with-32-bytes",
        service_jwt_development_secret=(  # noqa: S106 - deterministic test key
            "a-development-service-signing-key-with-at-least-32-bytes"
        ),
        **overrides,
    )


def _plan_payload() -> PlanSolutionPayload:
    return PlanSolutionPayload(
        requirement=RequirementSpec(
            business_goal="Generate structured content",
            audience_roles=["operator"],
            input_schema={"type": "object"},
            output_schema={"type": "object"},
        ),
        solution_version="1.0.0",
    )


def test_task_contract_rejects_payload_from_another_task_type() -> None:
    with pytest.raises(ValidationError, match=r"task_type must match payload\.kind"):
        CreateBusinessTaskRequest(
            task_type=BusinessTaskType.RUN_SOLUTION,
            domain_type="build",
            domain_id=str(uuid4()),
            payload=_plan_payload(),
        )


@pytest.mark.parametrize(
    ("algorithm_status", "business_status"),
    [
        (AlgorithmTaskStatus.QUEUED, BusinessTaskStatus.PROCESSING),
        (AlgorithmTaskStatus.RUNNING, BusinessTaskStatus.PROCESSING),
        (AlgorithmTaskStatus.RETRYING, BusinessTaskStatus.PROCESSING),
        (AlgorithmTaskStatus.SUCCEEDED, BusinessTaskStatus.SUCCEEDED),
        (AlgorithmTaskStatus.FAILED, BusinessTaskStatus.FAILED),
        (AlgorithmTaskStatus.TIMEOUT, BusinessTaskStatus.FAILED),
        (AlgorithmTaskStatus.CANCELLED, BusinessTaskStatus.CANCELLED),
    ],
)
def test_algorithm_status_projection(
    algorithm_status: AlgorithmTaskStatus,
    business_status: BusinessTaskStatus,
) -> None:
    assert map_algorithm_status(algorithm_status) is business_status


def test_terminal_business_state_cannot_be_overwritten() -> None:
    assert not can_transition(BusinessTaskStatus.SUCCEEDED, BusinessTaskStatus.FAILED)
    assert not can_transition(BusinessTaskStatus.CANCELLED, BusinessTaskStatus.SUCCEEDED)
    assert can_transition(BusinessTaskStatus.FAILED, BusinessTaskStatus.SUBMITTING)


def test_service_token_is_short_lived_and_audience_scoped() -> None:
    settings = _settings(service_jwt_ttl_seconds=30)
    token = issue_service_token(
        subject="task-api",
        audience="algorithm-api",
        request_id="request-1",
        business_task_id="business-task-1",
        workspace_id="workspace-1",
        settings=settings,
    )
    claims = decode_service_token(
        token,
        audience="algorithm-api",
        public_key="",
        settings=settings,
    )
    assert claims.request_id == "request-1"
    assert claims.exp - claims.iat <= 30
    with pytest.raises(AuthenticationError):
        decode_service_token(
            token,
            audience="business-task-callback",
            public_key="",
            settings=settings,
        )


def test_run_payload_is_discriminated_and_json_safe() -> None:
    payload = RunSolutionPayload.model_validate(
        {
            "kind": BusinessTaskType.RUN_SOLUTION,
            "manifest": build_generic_manifest().model_dump(mode="json"),
            "entrypoint": "generate",
            "input": {},
        }
    )
    request = CreateBusinessTaskRequest(
        task_type=BusinessTaskType.RUN_SOLUTION,
        domain_type="run",
        domain_id=str(uuid4()),
        payload=payload,
        deadline_at=datetime.now(UTC) + timedelta(minutes=10),
    )
    assert request.payload.kind is BusinessTaskType.RUN_SOLUTION
