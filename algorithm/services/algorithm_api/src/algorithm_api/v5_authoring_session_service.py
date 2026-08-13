"""Orchestration for natural-language V5 Workflow authoring sessions.

The model emits a restricted ``AuthoringIntent``; a deterministic compiler
builds the full graph, and revisions/candidates only materialise through the
existing hash-bound authoring repository paths.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from agent_contracts import (
    AUTHORING_INTENT_JSON_SCHEMA,
    AcceptanceCriterion,
    AuthoringCandidateLink,
    AuthoringCandidateStatus,
    AuthoringIntent,
    AuthoringMessageKind,
    AuthoringMessagePage,
    AuthoringMessageRole,
    AuthoringSessionView,
    AuthoringTurnView,
    CreateAuthoringSessionRequest,
    CreateAuthoringTurnRequest,
    GoalDefinition,
    ResourceRefV5,
    SessionState,
    V5ErrorCode,
    WorkflowCandidateView,
    WorkflowGraphV5,
    WorkflowPatch,
    WorkflowRevision,
    resource_content_sha256,
)
from agent_contracts.base import JsonObject
from algorithm_core import BusinessStepIntent, StageFirstAuthoringService
from model_gateway import ModelGateway, ModelGatewayError
from pydantic import ValidationError
from workflow_core import CandidateConflict, PatchRejected

from algorithm_api.v5_authoring import AuthoringAPIError
from algorithm_api.v5_authoring_model_route import (
    AUTHORING_SECRET_REF,
    AuthoringModelRoute,
    AuthoringModelRouteResolver,
    DeploymentSecretResolver,
)
from algorithm_api.v5_authoring_repository import V5AuthoringRepository
from algorithm_api.v5_authoring_session_repository import V5AuthoringSessionRepository

AUTHORING_SYSTEM_PROMPT = """\
你是 V5 Workflow 建模助手。把用户的自然语言需求转换为受限结构化意图，\
只输出符合给定 JSON Schema 的 JSON，不要输出任何额外文字。

要求：
- workflow_name：简洁的英文标识，例如 literature_review。
- goal.outcome：一句话业务目标；success_measures：可验收的成功度量；\
constraints：限制条件（可为空数组）。
- steps：至少一个业务步骤。key 必须是小写字母开头的英文下划线标识\
（例如 acquire_sources、summarize_report），name 为步骤名称，\
objective 一句话说明该步骤做什么。
- depends_on：引用其它步骤的 key，表示前置依赖；根步骤留空数组。\
不允许自引用或引用未知 key。
- input_fields / output_fields：每个字段给出 name（英文标识）、\
type（string/number/boolean/object/array）、required、description（可为 null）。
- acceptance：每个步骤至少一条验收描述。
- 不要设计循环，不要重复 key。
"""

NEW_WORKFLOW_CONTEXT = "\n目标：创建一个新的 Workflow。"
EDIT_WORKFLOW_CONTEXT = (
    "\n目标：在已有 Workflow（id={workflow_id}，base revision={base_revision}）"
    "基础上修改，输出的是修改后的完整目标意图。"
)


class AuthoringTurnFailure(Exception):
    """A recoverable turn failure that keeps the session OPEN."""

    def __init__(self, code: V5ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class AuthoringSessionService:
    session_repository: V5AuthoringSessionRepository
    authoring_repository: V5AuthoringRepository
    route_resolver: AuthoringModelRouteResolver
    gateway: ModelGateway
    compiler: StageFirstAuthoringService = field(default_factory=StageFirstAuthoringService)
    actor_id: str = "system"

    async def create_session(
        self, request: CreateAuthoringSessionRequest
    ) -> AuthoringSessionView:
        route = self._lock_route()
        workflow_id = request.workflow_id
        base_revision = request.base_revision
        base_content_sha256 = request.base_content_sha256
        if request.mode.value == "EDIT":
            base = await self.authoring_repository.revision(workflow_id, base_revision)  # type: ignore[arg-type]
            if base_content_sha256 is not None and base_content_sha256 != base.content_hash:
                raise AuthoringAPIError(
                    409,
                    V5ErrorCode.STALE_REVISION,
                    "base content hash does not match the locked revision",
                )
            latest = await self.authoring_repository.latest_revision(workflow_id)  # type: ignore[arg-type]
            if (
                latest is None
                or latest.revision != base_revision
                or latest.content_hash != base.content_hash
            ):
                raise AuthoringAPIError(
                    409,
                    V5ErrorCode.STALE_REVISION,
                    "base revision is not the latest; refresh before authoring",
                )
            base_content_sha256 = base.content_hash
        row = await self.session_repository.create_session(
            mode=request.mode,
            workflow_id=workflow_id,
            base_revision=base_revision,
            base_content_sha256=base_content_sha256,
            route=route,
            actor_id=self._actor_id(),
        )
        await self.session_repository.append_event(
            session_id=row.id,
            event_type="session.created",
            payload={
                "mode": request.mode.value,
                "workflow_id": workflow_id,
                "base_revision": base_revision,
                "provider_ref_hash": route.provider_ref_hash,
                "model_route_ref_hash": route.model_route_ref_hash,
            },
        )
        return await self.session_view(row.id)

    async def session_view(self, session_id: UUID) -> AuthoringSessionView:
        row = await self.session_repository.session_by_id(session_id)
        links = [
            self.session_repository.link_view(link)
            for link in await self.session_repository.candidate_links(session_id)
        ]
        return AuthoringSessionView(
            session=self.session_repository.session_view(row),
            candidate_links=links,
        )

    async def message_page(
        self, session_id: UUID, *, cursor: int | None = None, limit: int = 50
    ) -> AuthoringMessagePage:
        limit = max(1, min(limit, 200))
        rows = await self.session_repository.list_messages(
            session_id, cursor=cursor, limit=limit + 1
        )
        messages = [self.session_repository.message_view(row) for row in rows[:limit]]
        next_cursor = rows[limit].seq if len(rows) > limit else None
        return AuthoringMessagePage(messages=messages, next_cursor=next_cursor)

    async def close_session(self, session_id: UUID) -> AuthoringSessionView:
        row = await self.session_repository.session_by_id(session_id, for_update=True)
        if row.state == SessionState.CLOSED.value:
            raise AuthoringAPIError(
                409, V5ErrorCode.SESSION_CLOSED, "authoring session is already closed"
            )
        await self.session_repository.close_session(row)
        await self.session_repository.append_event(
            session_id=session_id,
            event_type="session.closed",
            payload={"session_state": SessionState.CLOSED.value},
        )
        return await self.session_view(session_id)

    async def create_turn(
        self, session_id: UUID, request: CreateAuthoringTurnRequest
    ) -> AuthoringTurnView:
        row = await self.session_repository.session_by_id(session_id, for_update=True)
        if row.state == SessionState.CLOSED.value:
            raise AuthoringAPIError(
                409, V5ErrorCode.SESSION_CLOSED, "authoring session is closed"
            )
        turn = await self.session_repository.create_turn(
            session_id=session_id, user_text=request.user_text
        )
        await self.session_repository.append_message(
            session_id=session_id,
            turn_id=turn.id,
            role=AuthoringMessageRole.USER,
            kind=AuthoringMessageKind.TEXT,
            content=request.user_text,
        )
        await self.session_repository.append_event(
            session_id=session_id,
            event_type="turn.started",
            payload={"turn_id": str(turn.id), "seq": turn.seq},
        )
        candidate: WorkflowCandidateView | None = None
        link: AuthoringCandidateLink | None = None
        try:
            intent = await self._generate_intent(row, turn)
            graph = self._compile(row, intent, turn)
            if row.workflow_id is None:
                link = await self._create_new_workflow(row, turn, intent, graph)
            else:
                link, candidate = await self._propose_edit(row, turn, intent, graph)
            await self.session_repository.append_message(
                session_id=session_id,
                turn_id=turn.id,
                role=AuthoringMessageRole.ASSISTANT,
                kind=AuthoringMessageKind.INTENT,
                content=_summary(intent, link),
            )
            await self.session_repository.finish_turn_success(turn, intent=intent)
            await self.session_repository.append_event(
                session_id=session_id,
                event_type="turn.succeeded",
                payload={
                    "turn_id": str(turn.id),
                    "seq": turn.seq,
                    "workflow_id": row.workflow_id,
                    "link_id": str(link.id) if link is not None else None,
                },
            )
        except AuthoringTurnFailure as exc:
            await self._fail_turn(row, turn, exc.code, exc.message)
        except (KeyError, CandidateConflict, AuthoringAPIError) as exc:
            code, message = _http_error(exc)
            await self._fail_turn(row, turn, code, message)
            raise
        except ValueError as exc:
            await self._fail_turn(
                row,
                turn,
                V5ErrorCode.AUTHORING_INTENT_INVALID,
                f"意图无法编译为工作流：{exc}",
            )
        return await self._turn_view(row.id, turn.id, link, candidate)

    async def _generate_intent(
        self,
        session_row: Any,
        turn: Any,
    ) -> AuthoringIntent:
        route = self._lock_route()
        context = (
            NEW_WORKFLOW_CONTEXT
            if session_row.workflow_id is None
            else EDIT_WORKFLOW_CONTEXT.format(
                workflow_id=session_row.workflow_id,
                base_revision=session_row.base_revision,
            )
        )
        messages: list[dict[str, str]] = [
            {"role": "system", "content": AUTHORING_SYSTEM_PROMPT + context}
        ]
        prior = await self.session_repository.list_messages(session_row.id)
        for message in prior:
            if message.turn_id == turn.id or message.kind == AuthoringMessageKind.ERROR.value:
                continue
            role = "user" if message.role == AuthoringMessageRole.USER.value else "assistant"
            messages.append({"role": role, "content": message.content})
        messages.append({"role": "user", "content": turn.user_text})
        try:
            response = await self.gateway.structured_generate(
                profile=route.profile,
                messages=messages,
                output_schema=AUTHORING_INTENT_JSON_SCHEMA,
            )
        except ModelGatewayError as exc:
            raise AuthoringTurnFailure(
                V5ErrorCode.MODEL_UNAVAILABLE, f"模型服务不可用：{exc}"
            ) from exc
        try:
            return AuthoringIntent.model_validate(response.output)
        except ValidationError as exc:
            raise AuthoringTurnFailure(
                V5ErrorCode.AUTHORING_INTENT_INVALID,
                f"模型输出的意图不符合契约：{exc}",
            ) from exc

    def _compile(
        self,
        session_row: Any,
        intent: AuthoringIntent,
        turn: Any,
    ) -> WorkflowGraphV5:
        try:
            steps = [_to_business_step(step) for step in intent.steps]
            keys = [step.key for step in steps]
            if len(keys) != len(set(keys)):
                raise ValueError("duplicate business step key after normalization")
            workflow_id = _slug(intent.workflow_name)
            if session_row.workflow_id is not None:
                workflow_id = session_row.workflow_id
            return self.compiler.propose(
                workflow_id=workflow_id,
                name=intent.workflow_name,
                goal=GoalDefinition(
                    outcome=intent.goal.outcome,
                    success_measures=intent.goal.success_measures,
                    constraints=intent.goal.constraints,
                ),
                steps=steps,
                source_message_ids=[str(turn.id)],
            )
        except (ValueError, PatchRejected) as exc:
            raise AuthoringTurnFailure(
                V5ErrorCode.AUTHORING_INTENT_INVALID, f"意图无法编译为工作流：{exc}"
            ) from exc

    async def _create_new_workflow(
        self,
        session_row: Any,
        turn: Any,
        intent: AuthoringIntent,
        graph: WorkflowGraphV5,
    ) -> AuthoringCandidateLink:
        workflow_id = graph.id
        content_hash = resource_content_sha256(graph)
        revision = WorkflowRevision(
            id=uuid5(NAMESPACE_URL, f"{workflow_id}:1:{content_hash}"),
            workspace_id=session_row.workspace_id,
            workflow_id=workflow_id,
            revision=1,
            graph=graph,
            content_hash=content_hash,
            created_from_patch_id=None,
            created_by=self._actor_id(),
            created_at=datetime.now(UTC),
        )
        await self.authoring_repository.create_initial_revision(revision)
        await self.session_repository.update_session_workflow(
            session_row,
            workflow_id=workflow_id,
            base_revision=1,
            base_content_sha256=content_hash,
        )
        link_row = await self.session_repository.create_candidate_link(
            session_id=session_row.id,
            turn_id=turn.id,
            candidate_id=revision.id,
            candidate_content_hash=content_hash,
            status=AuthoringCandidateStatus.CONFIRMED,
        )
        await self.session_repository.append_event(
            session_id=session_row.id,
            event_type="workflow.initial_revision_created",
            payload={
                "workflow_id": workflow_id,
                "revision": 1,
                "content_hash": content_hash,
                "candidate_id": str(revision.id),
            },
        )
        return self.session_repository.link_view(link_row)

    async def _propose_edit(
        self,
        session_row: Any,
        turn: Any,
        intent: AuthoringIntent,
        graph: WorkflowGraphV5,
    ) -> tuple[AuthoringCandidateLink, WorkflowCandidateView]:
        assert session_row.workflow_id is not None
        base = await self.authoring_repository.latest_revision(
            session_row.workflow_id, for_update=True
        )
        if base is None:
            raise KeyError("workflow revision not found")
        if (
            base.revision != session_row.base_revision
            or base.content_hash != session_row.base_content_sha256
        ):
            raise AuthoringAPIError(
                409,
                V5ErrorCode.STALE_REVISION,
                "base revision has advanced; refresh the authoring session",
            )
        operations = _full_graph_operations(base.graph, graph)
        patch = WorkflowPatch(
            id=str(uuid4()),
            workflow_id=base.workflow_id,
            base_revision=base.revision,
            base_content_sha256=base.content_hash,
            operations=operations,
            content_sha256="0" * 64,
            source_message_ids=[str(turn.id)],
            created_by=self._actor_id(),
            created_at=datetime.now(UTC),
        )
        patch = patch.model_copy(update={"content_sha256": resource_content_sha256(patch)})
        pending = await self.session_repository.pending_candidate_link(session_row.id)
        try:
            if pending is not None:
                assert pending.patch_id is not None
                view = await self.authoring_repository.revise(
                    pending.patch_id, patch, actor_id=self._actor_id()
                )
                await self.session_repository.supersede_candidate_link(pending)
            else:
                view = await self.authoring_repository.propose(
                    patch, actor_id=self._actor_id()
                )
        except CandidateConflict:
            if pending is not None:
                await self.session_repository.supersede_candidate_link(pending)
            view = await self.authoring_repository.propose(patch, actor_id=self._actor_id())
        assert isinstance(view, WorkflowCandidateView)
        link_row = await self.session_repository.create_candidate_link(
            session_id=session_row.id,
            turn_id=turn.id,
            patch_id=UUID(patch.id),
            candidate_id=view.candidate_id,
            candidate_content_hash=view.content_hash,
            status=AuthoringCandidateStatus.PENDING,
        )
        await self.session_repository.append_event(
            session_id=session_row.id,
            event_type="candidate.proposed",
            payload={
                "turn_id": str(turn.id),
                "patch_id": patch.id,
                "candidate_id": str(view.candidate_id),
                "candidate_content_hash": view.content_hash,
            },
        )
        return self.session_repository.link_view(link_row), view

    async def _fail_turn(
        self,
        session_row: Any,
        turn: Any,
        code: V5ErrorCode,
        message: str,
    ) -> None:
        await self.session_repository.finish_turn_failure(turn, code=code, message=message)
        await self.session_repository.append_message(
            session_id=session_row.id,
            turn_id=turn.id,
            role=AuthoringMessageRole.ASSISTANT,
            kind=AuthoringMessageKind.ERROR,
            content=message,
        )
        await self.session_repository.append_event(
            session_id=session_row.id,
            event_type="turn.failed",
            payload={
                "turn_id": str(turn.id),
                "seq": turn.seq,
                "error_code": code.value,
                "error_message": message,
            },
        )

    async def _turn_view(
        self,
        session_id: UUID,
        turn_id: UUID,
        link: AuthoringCandidateLink | None,
        candidate: WorkflowCandidateView | None,
    ) -> AuthoringTurnView:
        session_row = await self.session_repository.session_by_id(session_id)
        turn_row = await self.session_repository.turn_by_id(turn_id)
        messages = [
            self.session_repository.message_view(row)
            for row in await self.session_repository.list_messages(session_id)
        ]
        return AuthoringTurnView(
            session=self.session_repository.session_view(session_row),
            turn=self.session_repository.turn_view(turn_row),
            messages=messages,
            candidate_link=link,
            candidate=candidate,
        )

    def _lock_route(self) -> AuthoringModelRoute:
        try:
            return self.route_resolver.resolve()
        except ValueError as exc:
            raise AuthoringAPIError(
                503, V5ErrorCode.MODEL_UNAVAILABLE, str(exc)
            ) from exc

    def _actor_id(self) -> str:
        return self.actor_id


def _to_business_step(step: Any) -> BusinessStepIntent:
    key = _slug(step.key)
    return BusinessStepIntent(
        key=key,
        name=step.name,
        objective=step.objective,
        depends_on=tuple(_slug(dependency) for dependency in step.depends_on),
        input_schema=_object_schema(step.input_fields),
        output_schema=_object_schema(step.output_fields),
        acceptance=tuple(
            AcceptanceCriterion(
                id=f"accept_{index}",
                description=description,
                validator_ref=ResourceRefV5(
                    id="validator.authoring.rule",
                    version=1,
                    content_sha256=_sha256(description),
                ),
            )
            for index, description in enumerate(step.acceptance, start=1)
        ),
    )


def _object_schema(fields: Any) -> JsonObject:
    properties: dict[str, object] = {}
    required: list[str] = []
    for item in fields:
        description: dict[str, object] = {}
        if item.description:
            description["description"] = item.description
        properties[item.name] = {"type": item.type, **description}
        if item.required:
            required.append(item.name)
    return {"type": "object", "properties": properties, "required": required}


def _full_graph_operations(
    base: WorkflowGraphV5, candidate: WorkflowGraphV5
) -> list[Any]:
    base_dump = base.model_dump(mode="json")
    candidate_dump = candidate.model_dump(mode="json")
    operations = [
        {
            "op": "replace",
            "path": f"/{key}",
            "value": value,
        }
        for key, value in candidate_dump.items()
        if key not in {"schema_version", "id", "revision"}
        and base_dump.get(key) != value
    ]
    if not operations:
        raise ValueError("candidate is identical to the base revision")
    return operations


def _summary(intent: AuthoringIntent, link: AuthoringCandidateLink | None) -> str:
    steps = " → ".join(step.name for step in intent.steps)
    if link is not None and link.patch_id is not None:
        return (
            f"已生成修改候选（{len(intent.steps)} 个业务步骤：{steps}）。"
            "请确认 Patch 后生成新 Revision。"
        )
    return (
        f"已生成完整工作流「{intent.workflow_name}」"
        f"（{len(intent.steps)} 个业务步骤：{steps}），Revision 1 已持久化。"
    )


def _http_error(exc: Exception) -> tuple[V5ErrorCode, str]:
    if isinstance(exc, KeyError):
        return V5ErrorCode.NOT_FOUND, str(exc).strip("'")
    message = str(exc)
    if isinstance(exc, AuthoringAPIError):
        return exc.code, exc.message
    code = (
        V5ErrorCode.STALE_REVISION
        if "STALE" in message.upper()
        else V5ErrorCode.HASH_MISMATCH
        if "HASH" in message.upper()
        else V5ErrorCode.CONFLICT
    )
    return code, message


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9_]+", "_", value.casefold()).strip("_")
    if not slug:
        raise ValueError("identifier must contain at least one lowercase letter or digit")
    if slug[0].isdigit():
        slug = f"workflow_{slug}"
    return slug


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def make_session_service(
    *,
    session: Any,
    workspace_id: UUID,
    actor_id: str,
    settings: Any,
    gateway: ModelGateway | None = None,
    route_resolver: AuthoringModelRouteResolver | None = None,
) -> AuthoringSessionService:
    """Compose the service with the deployment-pinned authoring model route."""
    session_repository = V5AuthoringSessionRepository(session, workspace_id=workspace_id)
    authoring_repository = V5AuthoringRepository(session, workspace_id=workspace_id)
    resolver = route_resolver or AuthoringModelRouteResolver(settings)
    if gateway is None:
        api_key = settings.llm_api_key.get_secret_value()
        gateway = ModelGateway(
            DeploymentSecretResolver(reference=AUTHORING_SECRET_REF, value=api_key)
        )
    service = AuthoringSessionService(
        session_repository=session_repository,
        authoring_repository=authoring_repository,
        route_resolver=resolver,
        gateway=gateway,
        actor_id=actor_id,
    )
    return service
