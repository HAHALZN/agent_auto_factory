from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from agent_contracts import (
    AuthoringCandidateStatus,
    AuthoringMessageKind,
    AuthoringMessageRole,
    AuthoringSessionMode,
    SessionState,
)
from algorithm_api.v5_authoring_model_route import AuthoringModelRoute
from algorithm_api.v5_authoring_session_repository import V5AuthoringSessionRepository
from algorithm_api.v5_models import (
    AuthoringSessionRecordV5,
)
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import BinaryExpression, BooleanClauseList

WORKSPACE = UUID(int=2)
ROUTE = AuthoringModelRoute(
    provider_ref="deployment:authoring-default",
    model_route_ref="authoring-default:deepseek-v4-pro",
    model_route_version="1.0.0",
    provider_ref_hash="a" * 64,
    model_route_ref_hash="b" * 64,
    profile=object(),  # type: ignore[arg-type] - profile is not needed by the repository
)

_MISSING = object()


def _literal(value: Any) -> Any:
    if hasattr(value, "value"):
        return value.value
    if hasattr(value, "_value"):
        return value._value
    return value


def _extract_filters(whereclause: Any) -> dict[str, tuple[Any, Any]]:
    filters: dict[str, tuple[Any, Any]] = {}

    def walk(node: Any) -> None:
        if isinstance(node, BooleanClauseList):
            for child in node.get_children():
                walk(child)
        elif isinstance(node, BinaryExpression):
            left, right = node.left, node.right
            value = _literal(right)
            if value is not _MISSING and hasattr(left, "name"):
                filters[left.name] = (node.operator, value)

    walk(whereclause)
    return filters


def _matches(row: Any, filters: dict[str, tuple[Any, Any]]) -> bool:
    for name, (op, value) in filters.items():
        actual = getattr(row, name, _MISSING)
        if actual is _MISSING:
            return False
        if op == operators.eq and actual != value:
            return False
        if op == operators.ne and actual == value:
            return False
        if op in (operators.gt, operators.ge, operators.lt, operators.le):
            try:
                passed = {
                    operators.gt: actual > value,
                    operators.ge: actual >= value,
                    operators.lt: actual < value,
                    operators.le: actual <= value,
                }[op]
            except TypeError:
                return False
            if not passed:
                return False
    return True


class FakeAsyncSession:
    def __init__(self) -> None:
        self.rows: dict[Any, list[Any]] = {}
        self.refreshed: list[Any] = []

    def add(self, row: Any) -> None:
        _materialize(row)
        self.rows.setdefault(type(row), []).append(row)

    async def flush(self) -> None:
        return None

    async def refresh(self, row: Any) -> None:
        self.refreshed.append(row)

    async def scalar(self, statement: Any) -> Any:
        entity = statement.column_descriptions[0]["entity"]
        expr = statement.column_descriptions[0]["expr"]
        if "max(" in str(expr).lower():
            filters = _extract_filters(statement.whereclause)
            values = [
                getattr(row, "seq", 0)
                for row in self.rows.get(entity, [])
                if _matches(row, filters)
            ]
            return max(values) if values else None
        filters = _extract_filters(statement.whereclause)
        candidates = [row for row in self.rows.get(entity, []) if _matches(row, filters)]
        return candidates[-1] if candidates else None

    async def scalars(self, statement: Any) -> Any:
        entity = statement.column_descriptions[0]["entity"]
        filters = _extract_filters(statement.whereclause)
        candidates = [row for row in self.rows.get(entity, []) if _matches(row, filters)]
        order_by = getattr(statement, "_order_by_clauses", ())
        if order_by:
            clause = getattr(order_by[0], "element", order_by[0])
            candidates = sorted(
                candidates, key=lambda row: getattr(row, clause.name)
            )
        limit = getattr(statement, "_limit", None)
        if limit is not None:
            candidates = candidates[:limit]
        return _ScalarResult(candidates)


class _ScalarResult:
    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows

    def all(self) -> list[Any]:
        return list(self.rows)


def _materialize(row: Any) -> None:
    if getattr(row, "id", None) is None:
        row.id = uuid4()
    if getattr(row, "created_at", None) is None:
        row.created_at = datetime.now(UTC)
    if getattr(row, "updated_at", None) is None:
        row.updated_at = datetime.now(UTC)
    if getattr(row, "lock_version", None) is None:
        row.lock_version = 1


def _repository() -> tuple[V5AuthoringSessionRepository, FakeAsyncSession]:
    session = FakeAsyncSession()
    return (
        V5AuthoringSessionRepository(session, workspace_id=WORKSPACE),
        session,
    )


@pytest.mark.asyncio
async def test_create_session_records_open_state_and_route_lock() -> None:
    repository, session = _repository()
    row = await repository.create_session(
        mode=AuthoringSessionMode.NEW,
        workflow_id=None,
        base_revision=None,
        base_content_sha256=None,
        route=ROUTE,
        actor_id="designer-1",
    )
    assert row.state == SessionState.OPEN.value
    assert row.provider_ref_hash == "a" * 64
    assert session.rows[AuthoringSessionRecordV5] == [row]


@pytest.mark.asyncio
async def test_turn_and_event_seq_are_monotonic_per_session() -> None:
    repository, _ = _repository()
    row = await repository.create_session(
        mode=AuthoringSessionMode.NEW,
        workflow_id=None,
        base_revision=None,
        base_content_sha256=None,
        route=ROUTE,
        actor_id="designer-1",
    )
    first = await repository.create_turn(session_id=row.id, user_text="one")
    second = await repository.create_turn(session_id=row.id, user_text="two")
    assert (first.seq, second.seq) == (1, 2)
    event = await repository.append_event(
        session_id=row.id, event_type="turn.started", payload={"turn_id": str(first.id)}
    )
    assert event.seq == 1


@pytest.mark.asyncio
async def test_message_pagination_is_cursor_based() -> None:
    repository, _ = _repository()
    row = await repository.create_session(
        mode=AuthoringSessionMode.NEW,
        workflow_id=None,
        base_revision=None,
        base_content_sha256=None,
        route=ROUTE,
        actor_id="designer-1",
    )
    turn = await repository.create_turn(session_id=row.id, user_text="prompt")
    for index in range(4):
        await repository.append_message(
            session_id=row.id,
            turn_id=turn.id,
            role=AuthoringMessageRole.USER if index % 2 == 0 else AuthoringMessageRole.ASSISTANT,
            kind=AuthoringMessageKind.TEXT,
            content=f"message-{index}",
        )
    page = await repository.list_messages(row.id, cursor=1, limit=2)
    assert [message.content for message in page] == ["message-1", "message-2"]
    rest = await repository.list_messages(row.id, cursor=3)
    assert [message.content for message in rest] == ["message-3"]


@pytest.mark.asyncio
async def test_queries_are_workspace_scoped() -> None:
    repository, session = _repository()
    row = await repository.create_session(
        mode=AuthoringSessionMode.NEW,
        workflow_id=None,
        base_revision=None,
        base_content_sha256=None,
        route=ROUTE,
        actor_id="designer-1",
    )
    other = await V5AuthoringSessionRepository(
        session, workspace_id=UUID(int=99)
    ).create_session(
        mode=AuthoringSessionMode.NEW,
        workflow_id=None,
        base_revision=None,
        base_content_sha256=None,
        route=ROUTE,
        actor_id="designer-2",
    )
    assert (await repository.session_by_id(row.id)).id == row.id
    with pytest.raises(KeyError):
        await repository.session_by_id(other.id)


@pytest.mark.asyncio
async def test_close_session_transitions_state_and_bumps_lock_version() -> None:
    repository, _ = _repository()
    row = await repository.create_session(
        mode=AuthoringSessionMode.NEW,
        workflow_id=None,
        base_revision=None,
        base_content_sha256=None,
        route=ROUTE,
        actor_id="designer-1",
    )
    await repository.close_session(row)
    assert row.state == SessionState.CLOSED.value
    assert row.lock_version == 2


@pytest.mark.asyncio
async def test_pending_candidate_link_returns_only_pending_with_patch() -> None:
    repository, _ = _repository()
    row = await repository.create_session(
        mode=AuthoringSessionMode.EDIT,
        workflow_id="review",
        base_revision=1,
        base_content_sha256="c" * 64,
        route=ROUTE,
        actor_id="designer-1",
    )
    turn = await repository.create_turn(session_id=row.id, user_text="modify")
    confirmed = await repository.create_candidate_link(
        session_id=row.id,
        turn_id=turn.id,
        patch_id=None,
        candidate_id=UUID(int=3),
        candidate_content_hash="d" * 64,
        status=AuthoringCandidateStatus.CONFIRMED,
    )
    pending = await repository.create_candidate_link(
        session_id=row.id,
        turn_id=turn.id,
        patch_id=UUID(int=4),
        candidate_id=UUID(int=5),
        candidate_content_hash="e" * 64,
        status=AuthoringCandidateStatus.PENDING,
    )
    assert confirmed.candidate_id == UUID(int=3)
    found = await repository.pending_candidate_link(row.id)
    assert found is not None and found.id == pending.id
    await repository.supersede_candidate_link(found)
    assert found.status == AuthoringCandidateStatus.SUPERSEDED.value
    assert await repository.pending_candidate_link(row.id) is None
