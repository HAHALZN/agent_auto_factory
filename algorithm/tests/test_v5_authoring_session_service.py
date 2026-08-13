from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from agent_contracts import (
    AuthoringCandidateStatus,
    CreateAuthoringSessionRequest,
    CreateAuthoringTurnRequest,
    SessionState,
    TurnState,
    V5ErrorCode,
    WorkflowCandidateView,
    WorkflowRevision,
    resource_content_sha256,
)
from algorithm_api.v5_authoring import AuthoringAPIError
from algorithm_api.v5_authoring_model_route import (
    AuthoringModelRoute,
    AuthoringModelRouteResolver,
)
from algorithm_api.v5_authoring_repository import V5AuthoringRepository
from algorithm_api.v5_authoring_session_repository import V5AuthoringSessionRepository
from algorithm_api.v5_authoring_session_service import AuthoringSessionService
from algorithm_core import StageFirstAuthoringService
from model_gateway import ModelGatewayError, ModelProfile
from workflow_core import CandidateConflict, V5CandidateService

from algorithm.tests.test_v5_stage_first_authoring import SCHEMA_VALID, _schema

WORKSPACE = UUID(int=2)


def _materialize(row: Any) -> None:
    from datetime import UTC, datetime

    if getattr(row, "id", None) is None:
        if _materialize.seen:
            row.id = UUID(int=max(_materialize.seen) + 1)
        else:
            row.id = UUID(int=1)
        _materialize.seen.add(int(row.id))
    if getattr(row, "created_at", None) is None:
        row.created_at = datetime.now(UTC)
    if getattr(row, "updated_at", None) is None:
        row.updated_at = datetime.now(UTC)
    if getattr(row, "lock_version", None) is None:
        row.lock_version = 1


_materialize.seen: set[int] = set()


def _base() -> WorkflowRevision:
    graph = StageFirstAuthoringService().propose(
        workflow_id="review",
        name="Review",
        goal="Accepted output",
        steps=(
            __import__("algorithm_core.v5_authoring", fromlist=["BusinessStepIntent"])
            .BusinessStepIntent(
                key="review",
                name="Review",
                objective="Review material",
                depends_on=(),
                input_schema=_schema("request"),
                output_schema=_schema("report"),
                acceptance=(SCHEMA_VALID,),
            ),
        ),
        source_message_ids=("message-1",),
    )
    return WorkflowRevision(
        id=UUID(int=1),
        workspace_id=WORKSPACE,
        workflow_id=graph.id,
        revision=1,
        graph=graph,
        content_hash=resource_content_sha256(graph),
        created_by="designer",
        created_at=datetime(2026, 8, 12, tzinfo=UTC),
    )


def _intent(steps: list[dict[str, object]]) -> dict[str, object]:
    return {
        "workflow_name": "literature_review",
        "goal": {
            "outcome": "Produce an evidence-backed review",
            "success_measures": ["Coverage"],
            "constraints": [],
        },
        "steps": steps,
    }


def _step(
    key: str,
    *,
    depends_on: list[str] | None = None,
    input_field: str = "request",
    output_field: str = "report",
) -> dict[str, object]:
    return {
        "key": key,
        "name": key.replace("_", " ").title(),
        "objective": f"Complete {key}",
        "depends_on": depends_on or [],
        "input_fields": [
            {"name": input_field, "type": "string", "required": True, "description": None}
        ],
        "output_fields": [
            {"name": output_field, "type": "string", "required": True, "description": None}
        ],
        "acceptance": ["Output matches the contract"],
    }


def _single_step_intent() -> dict[str, object]:
    return _intent([_step("acquire_sources", input_field="query", output_field="sources")])


def _two_step_intent() -> dict[str, object]:
    return _intent(
        [
            _step("acquire_sources", input_field="query", output_field="sources"),
            _step(
                "summarize",
                depends_on=["acquire_sources"],
                input_field="sources",
                output_field="report",
            ),
        ]
    )


def _three_step_intent() -> dict[str, object]:
    return _intent(
        [
            _step("acquire_sources", input_field="query", output_field="sources"),
            _step(
                "summarize",
                depends_on=["acquire_sources"],
                input_field="sources",
                output_field="report",
            ),
            _step(
                "publish",
                depends_on=["summarize"],
                input_field="report",
                output_field="publication",
            ),
        ]
    )


class FakeGateway:
    def __init__(
        self,
        output: dict[str, object] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.output = output
        self.error = error
        self.calls: list[list[dict[str, str]]] = []

    async def structured_generate(
        self,
        *,
        profile: ModelProfile,
        messages: list[dict[str, str]],
        output_schema: dict[str, object],
    ) -> Any:
        self.calls.append(messages)
        if self.error is not None:
            raise self.error
        assert self.output is not None
        return type("Response", (), {"output": self.output})()


class FakeRouteResolver(AuthoringModelRouteResolver):
    def __init__(self) -> None:
        pass

    def resolve(self) -> AuthoringModelRoute:
        return AuthoringModelRoute(
            provider_ref="deployment:authoring-default",
            model_route_ref="authoring-default:deepseek-v4-pro",
            model_route_version="1.0.0",
            provider_ref_hash="a" * 64,
            model_route_ref_hash="b" * 64,
            profile=ModelProfile(
                id="authoring-default",
                version="1.0.0",
                base_url="https://model.test/v1",
                model="deepseek-v4-pro",
                api_key_secret_ref="authoring.llm.api_key",  # noqa: S106 - reference, not a secret
            ),
        )


class FakeSessionRepository(V5AuthoringSessionRepository):
    def __init__(self, workspace_id: UUID = WORKSPACE) -> None:
        self.workspace_id = workspace_id
        from algorithm_api.v5_models import (
            AuthoringCandidateLinkRecordV5,
            AuthoringMessageRecordV5,
            AuthoringSessionEventRecordV5,
            AuthoringSessionRecordV5,
            AuthoringTurnRecordV5,
        )

        self.session_records: list[AuthoringSessionRecordV5] = []
        self.turn_records: list[AuthoringTurnRecordV5] = []
        self.message_records: list[AuthoringMessageRecordV5] = []
        self.link_records: list[AuthoringCandidateLinkRecordV5] = []
        self.event_records: list[AuthoringSessionEventRecordV5] = []
        self._refresh: list[Any] = []

    async def create_session(
        self, *, mode, workflow_id, base_revision, base_content_sha256, route, actor_id
    ):
        from algorithm_api.v5_models import AuthoringSessionRecordV5

        row = AuthoringSessionRecordV5(
            workspace_id=self.workspace_id,
            mode=mode.value,
            workflow_id=workflow_id,
            base_revision=base_revision,
            base_content_sha256=base_content_sha256,
            state=SessionState.OPEN.value,
            provider_ref=route.provider_ref,
            model_route_ref=route.model_route_ref,
            model_route_version=route.model_route_version,
            provider_ref_hash=route.provider_ref_hash,
            model_route_ref_hash=route.model_route_ref_hash,
            created_by=actor_id,
        )
        _materialize(row)
        self.session_records.append(row)
        return row

    async def session_by_id(self, session_id, *, for_update=False):
        for row in self.session_records:
            if row.id == session_id:
                return row
        raise KeyError("authoring session not found")

    async def update_session_workflow(
        self, row, *, workflow_id, base_revision, base_content_sha256
    ):
        row.workflow_id = workflow_id
        row.base_revision = base_revision
        row.base_content_sha256 = base_content_sha256
        row.lock_version += 1

    async def close_session(self, row):
        row.state = SessionState.CLOSED.value
        row.lock_version += 1

    async def create_turn(self, *, session_id, user_text):
        from algorithm_api.v5_models import AuthoringTurnRecordV5

        row = AuthoringTurnRecordV5(
            workspace_id=self.workspace_id,
            session_id=session_id,
            seq=len(self.turn_records) + 1,
            state=TurnState.RUNNING.value,
            user_text=user_text,
        )
        _materialize(row)
        self.turn_records.append(row)
        return row

    async def turn_by_id(self, turn_id):
        for row in self.turn_records:
            if row.id == turn_id:
                return row
        raise KeyError("authoring turn not found")

    async def finish_turn_success(self, turn, *, intent):
        turn.state = TurnState.SUCCEEDED.value
        turn.intent = intent.model_dump(mode="json")

    async def finish_turn_failure(self, turn, *, code, message):
        turn.state = TurnState.FAILED.value
        turn.error_code = code.value
        turn.error_message = message

    async def append_message(self, *, session_id, turn_id, role, kind, content):
        from algorithm_api.v5_models import AuthoringMessageRecordV5

        row = AuthoringMessageRecordV5(
            workspace_id=self.workspace_id,
            session_id=session_id,
            turn_id=turn_id,
            seq=len(self.message_records) + 1,
            role=role.value,
            kind=kind.value,
            content=content,
        )
        _materialize(row)
        self.message_records.append(row)
        return row

    async def list_messages(self, session_id, *, cursor=None, limit=None):
        rows = sorted(
            (row for row in self.message_records if row.session_id == session_id),
            key=lambda row: row.seq,
        )
        if cursor is not None:
            rows = [row for row in rows if row.seq > cursor]
        if limit is not None:
            rows = rows[:limit]
        return rows

    async def append_event(self, *, session_id, event_type, payload):
        from algorithm_api.v5_models import AuthoringSessionEventRecordV5

        row = AuthoringSessionEventRecordV5(
            workspace_id=self.workspace_id,
            session_id=session_id,
            seq=len(self.event_records) + 1,
            event_type=event_type,
            payload=payload,
        )
        _materialize(row)
        self.event_records.append(row)
        return row

    async def create_candidate_link(
        self,
        *,
        session_id,
        turn_id,
        patch_id=None,
        candidate_id=None,
        candidate_content_hash=None,
        status=AuthoringCandidateStatus.PENDING,
    ):
        from algorithm_api.v5_models import AuthoringCandidateLinkRecordV5

        row = AuthoringCandidateLinkRecordV5(
            workspace_id=self.workspace_id,
            session_id=session_id,
            turn_id=turn_id,
            patch_id=patch_id,
            candidate_id=candidate_id,
            candidate_content_hash=candidate_content_hash,
            status=status.value,
        )
        _materialize(row)
        self.link_records.append(row)
        return row

    async def candidate_links(self, session_id):
        return [row for row in self.link_records if row.session_id == session_id]

    async def pending_candidate_link(self, session_id):
        for row in reversed(self.link_records):
            if (
                row.session_id == session_id
                and row.status == AuthoringCandidateStatus.PENDING.value
                and row.patch_id is not None
            ):
                return row
        return None

    async def supersede_candidate_link(self, link):
        link.status = AuthoringCandidateStatus.SUPERSEDED.value


class FakeAuthoringRepository(V5AuthoringRepository):
    def __init__(self) -> None:
        self.workspace_id = WORKSPACE
        self.revisions: list[WorkflowRevision] = []
        self.pending_patch_id: str | None = None
        self.service = V5CandidateService()

    async def revision(self, workflow_id: str, revision: int) -> WorkflowRevision:
        for row in self.revisions:
            if row.workflow_id == workflow_id and row.revision == revision:
                return row
        raise KeyError("workflow revision not found")

    async def latest_revision(
        self, workflow_id: str, *, for_update: bool = False
    ) -> WorkflowRevision | None:
        matches = [row for row in self.revisions if row.workflow_id == workflow_id]
        return max(matches, key=lambda row: row.revision) if matches else None

    async def create_initial_revision(self, revision: WorkflowRevision) -> WorkflowRevision:
        existing = await self.latest_revision(revision.workflow_id)
        if existing is not None:
            if existing.content_hash != revision.content_hash:
                raise CandidateConflict("Workflow already has a different initial revision")
            return existing
        self.revisions.append(revision)
        return revision

    async def propose(self, patch, *, actor_id):
        base = await self.latest_revision(patch.workflow_id)
        if base is None:
            raise KeyError("workflow revision not found")
        if self.pending_patch_id is not None and self.pending_patch_id != patch.id:
            raise CandidateConflict("INVALID_STATE_TRANSITION: a different patch is pending")
        view = self.service.propose_workflow(base, patch)
        self.pending_patch_id = patch.id
        return view

    async def revise(self, previous_patch_id, patch, *, actor_id):
        if self.pending_patch_id != str(previous_patch_id):
            raise CandidateConflict("INVALID_STATE_TRANSITION: patch is not pending")
        self.pending_patch_id = None
        return await self.propose(patch, actor_id=actor_id)


def _service(
    *,
    output: dict[str, object] | None = None,
    error: Exception | None = None,
    base: WorkflowRevision | None = None,
) -> AuthoringSessionService:
    session_repository = FakeSessionRepository()
    authoring_repository = FakeAuthoringRepository()
    if base is not None:
        authoring_repository.revisions.append(base)
    return AuthoringSessionService(
        session_repository=session_repository,
        authoring_repository=authoring_repository,
        route_resolver=FakeRouteResolver(),
        gateway=FakeGateway(output=output, error=error),
        actor_id="designer-1",
    )


@pytest.mark.asyncio
async def test_new_session_turn_materialises_revision_one() -> None:
    service = _service(output=_single_step_intent())
    view = await service.create_session(
        CreateAuthoringSessionRequest(mode="NEW", name="literature_review")
    )
    session_id = view.session.id
    assert view.session.state == SessionState.OPEN
    assert view.session.workflow_id is None

    turn_view = await service.create_turn(
        session_id, CreateAuthoringTurnRequest(user_text="创建一个文献综述工作流")
    )
    assert turn_view.turn.state == TurnState.SUCCEEDED
    assert turn_view.session.workflow_id == "literature_review"
    assert turn_view.candidate is None
    assert turn_view.candidate_link is not None
    assert turn_view.candidate_link.status == AuthoringCandidateStatus.CONFIRMED
    roles = {message.role for message in turn_view.messages}
    assert "user" in roles and "assistant" in roles
    assert service.authoring_repository.revisions[0].revision == 1  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_edit_turn_produces_pending_candidate() -> None:
    service = _service(output=_two_step_intent(), base=_base())
    view = await service.create_session(
        CreateAuthoringSessionRequest(mode="EDIT", workflow_id="review", base_revision=1)
    )
    turn_view = await service.create_turn(
        view.session.id, CreateAuthoringTurnRequest(user_text="增加一个汇总步骤")
    )
    assert turn_view.turn.state == TurnState.SUCCEEDED
    assert isinstance(turn_view.candidate, WorkflowCandidateView)
    assert turn_view.candidate.workflow_id == "review"
    assert turn_view.candidate.pending_patch.base_revision == 1
    assert turn_view.candidate_link is not None
    assert turn_view.candidate_link.status == AuthoringCandidateStatus.PENDING
    assert turn_view.candidate_link.patch_id is not None


@pytest.mark.asyncio
async def test_model_failure_marks_turn_failed_and_session_stays_open() -> None:
    service = _service(error=ModelGatewayError("boom"))
    view = await service.create_session(CreateAuthoringSessionRequest(mode="NEW"))
    turn_view = await service.create_turn(
        view.session.id, CreateAuthoringTurnRequest(user_text="触发模型失败")
    )
    assert turn_view.turn.state == TurnState.FAILED
    assert turn_view.turn.error_code == V5ErrorCode.MODEL_UNAVAILABLE
    assert any(message.kind.value == "error" for message in turn_view.messages)
    assert turn_view.session.state == SessionState.OPEN


@pytest.mark.asyncio
async def test_invalid_intent_marks_turn_failed() -> None:
    invalid = _single_step_intent()
    del invalid["steps"][0]["acceptance"]  # type: ignore[index]
    service = _service(output=invalid)
    view = await service.create_session(CreateAuthoringSessionRequest(mode="NEW"))
    turn_view = await service.create_turn(
        view.session.id, CreateAuthoringTurnRequest(user_text="非法意图")
    )
    assert turn_view.turn.state == TurnState.FAILED
    assert turn_view.turn.error_code == V5ErrorCode.AUTHORING_INTENT_INVALID


@pytest.mark.asyncio
async def test_duplicate_step_key_is_rejected() -> None:
    intent = _intent([_step("acquire_sources"), _step("acquire sources")])
    service = _service(output=intent)
    view = await service.create_session(CreateAuthoringSessionRequest(mode="NEW"))
    turn_view = await service.create_turn(
        view.session.id, CreateAuthoringTurnRequest(user_text="重复步骤")
    )
    assert turn_view.turn.state == TurnState.FAILED
    assert turn_view.turn.error_code == V5ErrorCode.AUTHORING_INTENT_INVALID


@pytest.mark.asyncio
async def test_edit_stale_base_raises_409() -> None:
    base = _base()
    service = _service(output=_two_step_intent(), base=base)
    view = await service.create_session(
        CreateAuthoringSessionRequest(mode="EDIT", workflow_id="review", base_revision=1)
    )
    advanced = base.model_copy(
        update={
            "revision": 2,
            "graph": base.graph.model_copy(update={"revision": 2}),
        }
    )
    advanced = advanced.model_copy(update={"content_hash": resource_content_sha256(advanced.graph)})
    service.authoring_repository.revisions.append(advanced)  # type: ignore[union-attr]

    with pytest.raises(AuthoringAPIError) as exc_info:
        await service.create_turn(
            view.session.id, CreateAuthoringTurnRequest(user_text="修改")
        )
    assert exc_info.value.status_code == 409
    assert exc_info.value.code == V5ErrorCode.STALE_REVISION


@pytest.mark.asyncio
async def test_closed_session_rejects_turn() -> None:
    service = _service(output=_single_step_intent())
    view = await service.create_session(CreateAuthoringSessionRequest(mode="NEW"))
    closed = await service.close_session(view.session.id)
    assert closed.session.state == SessionState.CLOSED
    with pytest.raises(AuthoringAPIError) as exc_info:
        await service.create_turn(
            view.session.id, CreateAuthoringTurnRequest(user_text="已关闭")
        )
    assert exc_info.value.status_code == 409
    assert exc_info.value.code == V5ErrorCode.SESSION_CLOSED


@pytest.mark.asyncio
async def test_second_turn_supersedes_previous_pending_candidate() -> None:
    service = _service(output=_two_step_intent(), base=_base())
    view = await service.create_session(
        CreateAuthoringSessionRequest(mode="EDIT", workflow_id="review", base_revision=1)
    )
    first = await service.create_turn(
        view.session.id, CreateAuthoringTurnRequest(user_text="增加汇总步骤")
    )
    assert first.candidate_link is not None
    assert first.candidate_link.status == AuthoringCandidateStatus.PENDING
    service.gateway.output = _three_step_intent()
    second = await service.create_turn(
        view.session.id, CreateAuthoringTurnRequest(user_text="再增加发布步骤")
    )
    assert second.turn.state == TurnState.SUCCEEDED
    assert second.candidate_link is not None
    assert second.candidate_link.status == AuthoringCandidateStatus.PENDING
    links = await service.session_view(view.session.id)
    statuses = [link.status for link in links.candidate_links]
    assert statuses == [
        AuthoringCandidateStatus.SUPERSEDED,
        AuthoringCandidateStatus.PENDING,
    ]


@pytest.mark.asyncio
async def test_edit_base_mismatch_on_create_is_rejected() -> None:
    base = _base()
    service = _service(output=_two_step_intent(), base=base)
    with pytest.raises(AuthoringAPIError) as exc_info:
        await service.create_session(
            CreateAuthoringSessionRequest(
                mode="EDIT",
                workflow_id="review",
                base_revision=1,
                base_content_sha256="f" * 64,
            )
        )
    assert exc_info.value.status_code == 409
    assert exc_info.value.code == V5ErrorCode.STALE_REVISION


@pytest.mark.asyncio
async def test_edit_turn_conflicts_with_foreign_pending_patch_returns_409() -> None:
    base = _base()
    service = _service(output=_two_step_intent(), base=base)
    view = await service.create_session(
        CreateAuthoringSessionRequest(mode="EDIT", workflow_id="review", base_revision=1)
    )
    service.authoring_repository.pending_patch_id = str(UUID(int=99))  # type: ignore[union-attr]
    with pytest.raises(CandidateConflict):
        await service.create_turn(
            view.session.id, CreateAuthoringTurnRequest(user_text="修改")
        )
    turn_row = service.session_repository.turn_records[-1]
    assert turn_row.state == TurnState.FAILED.value
    assert turn_row.error_code == V5ErrorCode.CONFLICT.value
