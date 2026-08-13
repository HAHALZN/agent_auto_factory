from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID

import jwt
import pytest
from agent_contracts import (
    AuthoringMessage,
    AuthoringMessageKind,
    AuthoringMessagePage,
    AuthoringMessageRole,
    AuthoringSession,
    AuthoringSessionMode,
    AuthoringSessionView,
    AuthoringTurn,
    AuthoringTurnView,
    SessionState,
    TurnState,
    V5ErrorCode,
)
from algorithm_api.main import app
from algorithm_api.settings import AlgorithmSettings
from algorithm_api.v5_authoring import AuthoringAPIError
from algorithm_api.v5_authoring_session_api import (
    AuthoringSessionContext,
    authoring_session_context,
)
from fastapi.testclient import TestClient
from workflow_core import CandidateConflict

DEV_SECRET = "change-me-development-service-signing-key-at-least-32-bytes"  # noqa: S105 - dev signing secret, not a credential


def _session(
    state: str = "OPEN", mode: str = "NEW", workflow_id: str | None = None
) -> AuthoringSession:
    return AuthoringSession(
        id=UUID(int=10),
        workspace_id=UUID(int=2),
        mode=AuthoringSessionMode(mode),
        workflow_id=workflow_id,
        base_revision=1 if workflow_id else None,
        base_content_sha256="c" * 64 if workflow_id else None,
        state=SessionState(state),
        provider_ref="deployment:authoring-default",
        model_route_ref="authoring-default:deepseek-v4-pro",
        model_route_version="1.0.0",
        provider_ref_hash="a" * 64,
        model_route_ref_hash="b" * 64,
        created_by="designer-1",
        created_at=datetime(2026, 8, 12, tzinfo=UTC),
        updated_at=datetime(2026, 8, 12, tzinfo=UTC),
    )


class StubService:
    def __init__(self) -> None:
        self.session = _session()

    async def create_session(self, request):  # type: ignore[no-untyped-def]
        assert request.mode == "NEW"
        return AuthoringSessionView(session=self.session, candidate_links=[])

    async def session_view(self, session_id: UUID) -> AuthoringSessionView:  # type: ignore[no-untyped-def]
        if session_id != self.session.id:
            raise KeyError("authoring session not found")
        return AuthoringSessionView(session=self.session, candidate_links=[])

    async def message_page(self, session_id, *, cursor=None, limit=50):  # type: ignore[no-untyped-def]
        messages = [
            AuthoringMessage(
                id=UUID(int=1),
                session_id=session_id,
                turn_id=None,
                seq=1,
                role=AuthoringMessageRole.SYSTEM,
                kind=AuthoringMessageKind.TEXT,
                content="welcome",
                created_at=datetime(2026, 8, 12, tzinfo=UTC),
            ),
            AuthoringMessage(
                id=UUID(int=2),
                session_id=session_id,
                turn_id=None,
                seq=2,
                role=AuthoringMessageRole.USER,
                kind=AuthoringMessageKind.TEXT,
                content="build a review workflow",
                created_at=datetime(2026, 8, 12, tzinfo=UTC),
            ),
        ]
        page = messages if cursor is None else messages[cursor:]
        return AuthoringMessagePage(messages=page, next_cursor=None)

    async def create_turn(self, session_id, request):  # type: ignore[no-untyped-def]
        if session_id == UUID(int=9):
            raise AuthoringAPIError(409, V5ErrorCode.SESSION_CLOSED, "authoring session is closed")
        if session_id != self.session.id:
            raise KeyError("authoring session not found")
        return AuthoringTurnView(
            session=self.session,
            turn=AuthoringTurn(
                id=UUID(int=3),
                session_id=session_id,
                seq=1,
                state=TurnState.SUCCEEDED,
                user_text=request.user_text,
                created_at=datetime(2026, 8, 12, tzinfo=UTC),
                updated_at=datetime(2026, 8, 12, tzinfo=UTC),
            ),
            messages=[
                AuthoringMessage(
                    id=UUID(int=4),
                    session_id=session_id,
                    turn_id=UUID(int=3),
                    seq=1,
                    role=AuthoringMessageRole.ASSISTANT,
                    kind=AuthoringMessageKind.INTENT,
                    content="generated",
                    created_at=datetime(2026, 8, 12, tzinfo=UTC),
                )
            ],
        )

    async def close_session(self, session_id):  # type: ignore[no-untyped-def]
        return AuthoringSessionView(session=_session(state="CLOSED"), candidate_links=[])


class ConflictStubService(StubService):
    async def create_turn(self, session_id, request):  # type: ignore[no-untyped-def]
        del session_id, request
        raise CandidateConflict("INVALID_STATE_TRANSITION: a different patch is pending")


def _client() -> tuple[TestClient, StubService]:
    service = StubService()

    async def override() -> AsyncIterator[AuthoringSessionContext]:
        yield AuthoringSessionContext(service=service)  # type: ignore[arg-type]

    app.dependency_overrides[authoring_session_context] = override
    return TestClient(app), service


def test_create_and_get_session() -> None:
    client, service = _client()
    try:
        created = client.post(
            "/internal/v5/authoring-sessions",
            json={"mode": "NEW", "name": "literature_review"},
        )
        fetched = client.get(f"/internal/v5/authoring-sessions/{service.session.id}")
    finally:
        app.dependency_overrides.clear()
    assert created.status_code == 201
    assert created.json()["session"]["state"] == "OPEN"
    assert fetched.status_code == 200
    assert fetched.json()["session"]["id"] == str(service.session.id)


def test_message_page_paginates_by_cursor() -> None:
    client, service = _client()
    try:
        response = client.get(
            f"/internal/v5/authoring-sessions/{service.session.id}/messages?cursor=1&limit=1"
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    body = response.json()
    assert body["messages"][0]["seq"] == 2
    assert body["next_cursor"] is None


def test_turn_endpoint_returns_turn_view() -> None:
    client, service = _client()
    try:
        response = client.post(
            f"/internal/v5/authoring-sessions/{service.session.id}/turns",
            json={"user_text": "build a review workflow"},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 201
    body = response.json()
    assert body["turn"]["state"] == "SUCCEEDED"
    assert body["messages"][0]["kind"] == "intent"


def test_closed_session_returns_409_session_closed() -> None:
    client, _ = _client()
    try:
        response = client.post(
            "/internal/v5/authoring-sessions/00000000-0000-0000-0000-000000000009/turns",
            json={"user_text": "no"},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SESSION_CLOSED"


def test_pending_patch_conflict_is_translated_to_409() -> None:
    service = ConflictStubService()
    app.dependency_overrides[authoring_session_context] = _override_service(service)
    client = TestClient(app)
    try:
        response = client.post(
            "/internal/v5/authoring-sessions/00000000-0000-0000-0000-000000000010/turns",
            json={"user_text": "modify"},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"


def _override_service(service: StubService):  # type: ignore[no-untyped-def]
    async def override() -> AsyncIterator[AuthoringSessionContext]:
        yield AuthoringSessionContext(service=service)  # type: ignore[arg-type]

    return override


def test_close_endpoint_returns_closed_view() -> None:
    client, service = _client()
    try:
        response = client.post(
            f"/internal/v5/authoring-sessions/{service.session.id}/close",
            json={"reason": "done"},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["session"]["state"] == "CLOSED"


@pytest.mark.asyncio
async def test_missing_bearer_token_is_rejected() -> None:
    async def iterate() -> None:
        async for _ in authoring_session_context(  # type: ignore[misc]
            _request(), UUID(int=2), "request-1", None
        ):
            raise AssertionError("context was granted without a token")

    with pytest.raises(AuthoringAPIError) as exc_info:
        await iterate()
    assert exc_info.value.status_code == 401
    assert exc_info.value.code == V5ErrorCode.FORBIDDEN


@pytest.mark.asyncio
async def test_wrong_business_task_scope_is_rejected() -> None:
    token = _service_token(business_task_id="progressive-learning")
    with pytest.raises(AuthoringAPIError) as exc_info:
        async for _ in authoring_session_context(  # type: ignore[misc]
            _request(), UUID(int=2), "request-1", f"Bearer {token}"
        ):
            raise AssertionError("context was granted for the wrong scope")
    assert exc_info.value.status_code == 403
    assert exc_info.value.code == V5ErrorCode.FORBIDDEN


def _request() -> object:
    settings = AlgorithmSettings()
    state = type("State", (), {"v5_settings": settings})()
    app_state = type("App", (), {"state": state})()
    return type("Request", (), {"app": app_state})()


def _service_token(*, business_task_id: str) -> str:
    now = int(datetime.now(UTC).timestamp())
    payload = {
        "sub": "control-api",
        "iss": "agent-auto-factory-local",
        "aud": "algorithm-api",
        "iat": now,
        "exp": now + 300,
        "token_use": "service",
        "request_id": "request-1",
        "business_task_id": business_task_id,
        "workspace_id": str(UUID(int=2)),
    }
    return jwt.encode(payload, DEV_SECRET, algorithm="HS256")
