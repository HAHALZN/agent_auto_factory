from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from agent_contracts import (
    AlgorithmTaskCallback,
    AlgorithmTaskStatus,
    BusinessTaskEventView,
    BusinessTaskStatus,
    ConversationRouteRequest,
    ConversationRouteResponse,
    ConversationIntent,
    RequirementAgentMode,
)
from algorithm_api import main as algorithm_main
from builder_api.main import _stream_fallback_event
from fastapi import HTTPException
from task_api.main import _event_cursor, _stream_event
from task_api.repository import _callback_stream_event


def test_workflow_step_callback_exposes_only_safe_display_fields() -> None:
    callback = AlgorithmTaskCallback(
        event_id="event-1",
        event_seq=1,
        algorithm_task_id="algorithm-task-1",
        workspace_id="workspace-1",
        business_task_id="business-task-1",
        request_id="request-1",
        status=AlgorithmTaskStatus.RUNNING,
        event_type="workflow.step",
        payload={
            "node_id": "extract",
            "capability_id": "document.extract",
            "capability_version": "1.0.0",
            "phase": "started",
            "input": {"sensitive": "must-not-leak"},
        },
        trace_id="trace-1",
        occurred_at=datetime.now(UTC),
    )

    event = _callback_stream_event(callback)

    assert event is not None
    assert event["event_type"] == "workflow.step"
    assert event["display"] == {
        "title": "extract",
        "summary": "节点开始执行。",
        "status": "started",
        "node_id": "extract",
        "capability_id": "document.extract",
    }
    assert event["payload"] == {
        "node_id": "extract",
        "capability_id": "document.extract",
        "capability_version": "1.0.0",
        "phase": "started",
    }


def test_planning_stage_callback_exposes_progress_without_requirement_content() -> None:
    callback = AlgorithmTaskCallback(
        event_id="event-1b",
        event_seq=2,
        algorithm_task_id="algorithm-task-1",
        workspace_id="workspace-1",
        business_task_id="business-task-1",
        request_id="request-1",
        status=AlgorithmTaskStatus.RUNNING,
        event_type="planning.stage",
        payload={
            "stage": "capability_retrieval",
            "status": "succeeded",
            "summary": "已完成硬约束过滤与混合召回。",
            "metrics": {"retrieval_explanations": 3},
            "requirement": {"sensitive": "must-not-leak"},
        },
        trace_id="trace-1",
        occurred_at=datetime.now(UTC),
    )

    event = _callback_stream_event(callback)

    assert event is not None
    assert event["event_type"] == "task.lifecycle"
    assert event["display"] == {
        "title": "检索流程与能力",
        "summary": "已完成硬约束过滤与混合召回。",
        "status": "succeeded",
    }
    assert event["payload"] == {
        "stage": "capability_retrieval",
        "status": "succeeded",
        "metrics": {"retrieval_explanations": 3},
    }


def test_task_event_cursor_prefers_last_event_id_and_rejects_invalid_values() -> None:
    assert _event_cursor(2, "5") == 5
    with pytest.raises(HTTPException, match="Last-Event-ID"):
        _event_cursor(2, "not-a-sequence")


def test_default_task_lifecycle_event_does_not_forward_source_payload() -> None:
    task_id = uuid4()
    event = _stream_event(
        task_id,
        BusinessTaskEventView(
            event_id="event-2",
            seq=2,
            request_id="request-2",
            trace_id="trace-2",
            event_type="business_task.algorithm_running",
            status=BusinessTaskStatus.PROCESSING,
            occurred_at=datetime.now(UTC),
            payload={"input": {"sensitive": "must-not-leak"}},
        ),
    )

    assert event.event_type == "task.lifecycle"
    assert event.payload == {
        "task_id": str(task_id),
        "task_status": "PROCESSING",
        "business_event_type": "business_task.algorithm_running",
    }


def test_model_unavailable_stream_falls_back_to_a_completed_business_reply() -> None:
    frame = _stream_fallback_event(
        "request-3",
        ConversationRouteRequest(
            message="平台能做什么？",
            client_session_id="browser-1",
        ),
        "模型服务暂不可用。",
    ).decode()

    assert "event: conversation.event" in frame
    assert '"event_type":"assistant.completed"' in frame
    assert '"response"' in frame


@pytest.mark.asyncio
async def test_requirement_stream_uses_verified_response_without_second_model_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def response_once(**_: object) -> ConversationRouteResponse:
        nonlocal calls
        calls += 1
        return ConversationRouteResponse(
            intent=ConversationIntent.GENERAL_QA,
            reply="这是经过结构化校验的回复。",
            mode=RequirementAgentMode.GENERAL,
        )

    class UnexpectedGateway:
        def __init__(self, *_: object, **__: object) -> None:
            raise AssertionError("streaming must not make a second model request")

    monkeypatch.setattr(algorithm_main, "_requirement_agent_response", response_once)
    monkeypatch.setattr(algorithm_main, "ModelGateway", UnexpectedGateway)

    frames = [
        frame
        async for frame in algorithm_main._requirement_agent_event_stream(
            request=ConversationRouteRequest(
                message="平台能做什么？",
                client_session_id="browser-1",
            ),
            workspace_id="workspace-1",
            subject="user-1",
            correlation_id="request-4",
        )
    ]

    assert calls == 1
    assert len(frames) == 2
    assert '"event_type":"assistant.delta"' not in "".join(frames)
    assert "这是经过结构化校验的回复。" in frames[-1]
