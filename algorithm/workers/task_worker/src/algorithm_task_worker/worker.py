from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import socket
from contextlib import suppress
from datetime import UTC, datetime
from uuid import UUID

import boto3  # type: ignore[import-untyped]
from agent_contracts import (
    AlgorithmArtifactRef,
    AlgorithmTaskError,
    BusinessTaskType,
    RunSolutionPayload,
    content_sha256,
)
from agent_contracts.base import JsonObject
from agent_contracts.solutions import ManifestNode
from algorithm_api.database import AlgorithmDatabase
from algorithm_api.outbox import ALGORITHM_TASK_STREAM
from algorithm_api.repository import AlgorithmTaskRepository
from algorithm_api.settings import AlgorithmSettings
from algorithm_core import (
    AlgorithmExecutionContext,
    AlgorithmExecutionObserver,
    AlgorithmTaskHandler,
    AlgorithmTaskResult,
    create_handler_registry,
)
from algorithm_core.adaptive import ModelDecisionProvider
from algorithm_core.errors import (
    ApprovalRequired,
    CapabilityGapError,
    DynamicAgentLimitError,
)
from algorithm_core.planning import StructuredPlanningModel
from builtin_capabilities.executors import create_executor_registry
from builtin_capabilities.runtime import (
    MemoryWorkspaceArtifactStore,
    S3WorkspaceArtifactStore,
    WorkspaceArtifactStore,
)
from model_gateway import ModelGateway, ModelProfile
from redis.asyncio import Redis
from redis.exceptions import ResponseError

WORKER_GROUP = "algorithm-task-workers"
LOGGER = logging.getLogger(__name__)


class _SettingsSecretResolver:
    def __init__(self, value: str) -> None:
        self.value = value

    async def resolve(self, reference: str) -> str:
        del reference
        return self.value


class TaskExecutionCancelled(RuntimeError):
    pass


class DatabaseStepObserver(AlgorithmExecutionObserver):
    def __init__(self, database: AlgorithmDatabase, task_id: UUID) -> None:
        self.database = database
        self.task_id = task_id

    async def step_started(self, node: ManifestNode, input: JsonObject) -> None:
        async with self.database.session() as session:
            await AlgorithmTaskRepository(session).start_step(
                self.task_id,
                node_id=node.id,
                capability_id=node.capability.id,
                capability_version=node.capability.version,
                input=_step_state_summary(input),
            )

    async def step_succeeded(
        self,
        node: ManifestNode,
        output: JsonObject,
    ) -> None:
        async with self.database.session() as session:
            await AlgorithmTaskRepository(session).succeed_step(
                self.task_id,
                node_id=node.id,
                output=_step_state_summary(output),
            )

    async def step_failed(self, node: ManifestNode, error: Exception) -> None:
        async with self.database.session() as session:
            await AlgorithmTaskRepository(session).fail_step(
                self.task_id,
                node_id=node.id,
                error=AlgorithmTaskError(
                    code="CAPABILITY_EXECUTION_FAILED",
                    message=str(error)[:2000] or type(error).__name__,
                    retryable=not isinstance(error, (KeyError, TypeError, ValueError)),
                    details={"error_type": type(error).__name__},
                ),
            )

    async def planning_stage(
        self,
        *,
        stage: str,
        status: str,
        summary: str,
        metrics: dict[str, int | float],
    ) -> None:
        """Forward planner progress without exposing requirement or model data."""

        async with self.database.session() as session:
            await AlgorithmTaskRepository(session).record_planning_stage(
                self.task_id,
                stage=stage,
                status=status,
                summary=summary,
                metrics=metrics,
            )


class AlgorithmTaskWorker:
    def __init__(
        self,
        *,
        database: AlgorithmDatabase,
        redis: Redis,
        settings: AlgorithmSettings,
        worker_id: str | None = None,
    ) -> None:
        self.database = database
        self.redis = redis
        self.settings = settings
        self.worker_id = worker_id or socket.gethostname()
        self._model_gateway: ModelGateway | None = None
        if (
            settings.llm_base_url.strip()
            and settings.llm_model.strip()
            and settings.llm_api_key.get_secret_value().strip()
        ):
            profile = ModelProfile(
                id="agent-factory-planner",
                version="1.0.0",
                base_url=settings.llm_base_url,
                model=settings.llm_model,
                api_key_secret_ref="settings://llm-api-key",  # noqa: S106 - secret reference
                timeout_seconds=settings.llm_timeout_seconds,
            )
            gateway = ModelGateway(_SettingsSecretResolver(settings.llm_api_key.get_secret_value()))
            self._model_gateway = gateway
            planning_model = StructuredPlanningModel(gateway, profile)
            decision_provider = ModelDecisionProvider(gateway, profile)
            executors = create_executor_registry(
                model_gateway=gateway,
                model_profile=profile,
            )
            self.handlers = create_handler_registry(
                planning_model=planning_model,
                decision_provider=decision_provider,
                executors=executors,
            )
        else:
            self.handlers = create_handler_registry()
        self._artifact_client = (
            boto3.client(
                "s3",
                endpoint_url=settings.artifact_s3_endpoint,
                aws_access_key_id=settings.artifact_s3_access_key,
                aws_secret_access_key=settings.artifact_s3_secret_key.get_secret_value(),
                region_name="us-east-1",
            )
            if settings.is_production or settings.artifact_store_backend == "s3"
            else None
        )
        if self._artifact_client is not None:
            try:
                self._artifact_client.head_bucket(Bucket=settings.artifact_s3_bucket)
            except Exception:
                self._artifact_client.create_bucket(Bucket=settings.artifact_s3_bucket)

    async def run_forever(self) -> None:
        await self._ensure_group()
        while True:
            await self.recover_expired_leases()
            reclaimed = await self.redis.xautoclaim(
                ALGORITHM_TASK_STREAM,
                WORKER_GROUP,
                self.worker_id,
                min_idle_time=self.settings.worker_lease_seconds * 1000,
                start_id="0-0",
                count=10,
            )
            for message_id, fields in reclaimed[1]:
                await self._process_message(message_id, fields)
            messages = await self.redis.xreadgroup(
                WORKER_GROUP,
                self.worker_id,
                {ALGORITHM_TASK_STREAM: ">"},
                count=1,
                block=self.settings.worker_block_milliseconds,
            )
            for _, entries in messages:
                for message_id, fields in entries:
                    await self._process_message(message_id, fields)

    async def _process_message(
        self,
        message_id: str,
        fields: dict[str, str],
    ) -> None:
        try:
            await self.process(UUID(str(fields["algorithm_task_id"])))
        finally:
            await self.redis.xack(
                ALGORITHM_TASK_STREAM,
                WORKER_GROUP,
                message_id,
            )

    async def process(self, task_id: UUID) -> None:
        async with self.database.session() as session:
            repository = AlgorithmTaskRepository(session)
            task = await repository.claim(
                task_id,
                worker_id=self.worker_id,
                lease_seconds=self.settings.worker_lease_seconds,
            )
            if task is None:
                return
            await session.flush()
            attempt_no = task.attempt_count
            task_type = BusinessTaskType(task.task_type)
            payload = dict(task.payload)
            deadline_at = task.deadline_at
            trace_id = task.trace_id
            checkpoint = dict(task.checkpoint)

        handler = self.handlers[task_type]
        approved_nodes = frozenset(
            str(item) for item in checkpoint.get("approved_nodes", []) if str(item)
        )
        context = AlgorithmExecutionContext(
            algorithm_task_id=str(task_id),
            trace_id=trace_id,
            workspace_id=task.workspace_id,
            approved_nodes=approved_nodes,
            observer=DatabaseStepObserver(self.database, task_id),
            artifact_workspace=self._artifact_workspace(
                str(task.workspace_id or "default"),
                str(task_id),
            ),
            model_gateway=(getattr(self, "_model_gateway", None)),
        )
        try:
            payload = await self._hydrate_run_artifact(
                payload,
                task_type=task_type,
                workspace_id=str(task.workspace_id or "default"),
            )
            remaining = max((deadline_at - datetime.now(UTC)).total_seconds(), 0.001)
            async with asyncio.timeout(remaining):
                result = await self._execute_with_heartbeat(
                    task_id=task_id,
                    attempt_no=attempt_no,
                    handler=handler,
                    context=context,
                    payload=payload,
                )
            async with self.database.session() as session:
                repository = AlgorithmTaskRepository(session)
                current = await repository.require(task_id, for_update=True)
                await repository.succeed(
                    current,
                    result=_persisted_output(result.output, result.artifacts),
                    metrics=result.metrics,
                    artifacts=[
                        item.model_dump(mode="json")
                        for item in result.artifacts
                    ],
                )
        except ApprovalRequired as exc:
            async with self.database.session() as session:
                repository = AlgorithmTaskRepository(session)
                current = await repository.require(task_id, for_update=True)
                await repository.wait_for_approval(
                    current,
                    node_id=exc.node_id,
                    required_role=exc.required_role,
                )
        except TaskExecutionCancelled:
            return
        except TimeoutError:
            await self._record_failure(
                task_id,
                AlgorithmTaskError(
                    code="TASK_TIMEOUT",
                    message="algorithm task exceeded its execution deadline",
                    retryable=False,
                ),
                retryable=False,
            )
        except CapabilityGapError as exc:
            await self._record_failure(
                task_id,
                AlgorithmTaskError(
                    code="CAPABILITY_GAP",
                    message=exc.description,
                    retryable=False,
                    details={
                        "required_input": exc.required_input,
                        "expected_output": exc.expected_output,
                    },
                ),
                retryable=False,
            )
        except DynamicAgentLimitError as exc:
            await self._record_failure(
                task_id,
                AlgorithmTaskError(
                    code=exc.code,
                    message=str(exc),
                    retryable=False,
                ),
                retryable=False,
            )
        except Exception as exc:
            retryable = not isinstance(exc, (KeyError, TypeError, ValueError))
            await self._record_failure(
                task_id,
                AlgorithmTaskError(
                    code="ALGORITHM_EXECUTION_FAILED",
                    message=str(exc)[:2000] or type(exc).__name__,
                    retryable=retryable,
                    details={"error_type": type(exc).__name__},
                ),
                retryable=retryable,
            )

    async def _execute_with_heartbeat(
        self,
        *,
        task_id: UUID,
        attempt_no: int,
        handler: AlgorithmTaskHandler,
        context: AlgorithmExecutionContext,
        payload: dict[str, object],
    ) -> AlgorithmTaskResult:
        execution = asyncio.create_task(handler.execute(context, payload))
        try:
            while not execution.done():
                try:
                    return await asyncio.wait_for(
                        asyncio.shield(execution),
                        timeout=self.settings.worker_heartbeat_seconds,
                    )
                except TimeoutError:
                    async with self.database.session() as session:
                        alive = await AlgorithmTaskRepository(session).heartbeat(
                            task_id,
                            attempt_no=attempt_no,
                            worker_id=self.worker_id,
                            lease_seconds=self.settings.worker_lease_seconds,
                        )
                    if not alive:
                        execution.cancel()
                        with suppress(asyncio.CancelledError):
                            await execution
                        raise TaskExecutionCancelled(str(task_id)) from None
            return await execution
        finally:
            if not execution.done():
                execution.cancel()

    async def _hydrate_run_artifact(
        self,
        payload: dict[str, object],
        *,
        task_type: BusinessTaskType,
        workspace_id: str,
    ) -> dict[str, object]:
        """Resolve sandbox artifact IDs only inside the execution worker.

        The business-task record keeps an immutable reference, never the uploaded bytes.  The
        resulting base64 payload exists only in the in-memory capability state for this run.
        """
        if task_type is not BusinessTaskType.RUN_SOLUTION:
            return payload
        request = RunSolutionPayload.model_validate(payload)
        if not request.artifact_refs:
            return payload
        if len(request.artifact_refs) != 1:
            raise ValueError("sandbox document workflows accept exactly one uploaded artifact")
        if self._artifact_client is None:
            raise RuntimeError("sandbox artifact storage is not configured")

        artifact_id = str(UUID(request.artifact_refs[0]))
        state = dict(request.input)
        source_key = (
            "paper_source"
            if isinstance(state.get("paper_source"), dict)
            else "artifact_payload"
        )
        source = state.get(source_key)
        if not isinstance(source, dict):
            raise ValueError("uploaded artifact requires paper_source or artifact_payload metadata")
        if str(source.get("artifact_id") or "") != artifact_id:
            raise ValueError("uploaded artifact metadata does not match artifact_refs")
        filename = str(source.get("filename") or "").strip()
        content_type = str(source.get("content_type") or "application/octet-stream")
        if not filename:
            raise ValueError("uploaded artifact requires filename metadata")

        object_key = f"workspaces/{workspace_id}/artifacts/{artifact_id}"
        try:
            response = await asyncio.to_thread(
                self._artifact_client.get_object,
                Bucket=self.settings.artifact_s3_bucket,
                Key=object_key,
            )
            content = bytes(response["Body"].read())
        except Exception as exc:
            raise ValueError("uploaded artifact is unavailable in this workspace") from exc
        state[source_key] = {
            "artifact_id": artifact_id,
            "filename": filename,
            "content_type": content_type,
            "content_base64": base64.b64encode(content).decode("ascii"),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        updated = request.model_copy(update={"input": state})
        return updated.model_dump(mode="json")

    async def _record_failure(
        self,
        task_id: UUID,
        error: AlgorithmTaskError,
        *,
        retryable: bool,
    ) -> None:
        async with self.database.session() as session:
            repository = AlgorithmTaskRepository(session)
            current = await repository.require(task_id, for_update=True)
            await repository.fail(current, error=error, retryable=retryable)

    async def recover_expired_leases(self) -> int:
        async with self.database.session() as session:
            return await AlgorithmTaskRepository(session).recover_expired_leases()

    async def _ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(
                ALGORITHM_TASK_STREAM,
                WORKER_GROUP,
                id="0",
                mkstream=True,
            )
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def _artifact_workspace(
        self,
        workspace_id: str,
        run_id: str,
    ) -> WorkspaceArtifactStore:
        if self._artifact_client is None:
            return MemoryWorkspaceArtifactStore(workspace_id, run_id)
        return S3WorkspaceArtifactStore(
            client=self._artifact_client,
            bucket=self.settings.artifact_s3_bucket,
            workspace_id=workspace_id,
            run_id=run_id,
        )


def _step_state_summary(state: JsonObject) -> JsonObject:
    fields: JsonObject = {}
    for key, value in sorted(state.items()):
        if key.startswith("_"):
            continue
        if value is None or isinstance(value, (bool, int, float)):
            fields[key] = value
        elif isinstance(value, str):
            fields[key] = {
                "type": "string",
                "length": len(value),
                "preview": value[:200],
                "sha256": content_sha256({"value": value}),
            }
        elif isinstance(value, list):
            fields[key] = {
                "type": "list",
                "count": len(value),
                "sha256": content_sha256({"value": value}),
            }
        elif isinstance(value, dict):
            fields[key] = {
                "type": "object",
                "keys": sorted(str(item) for item in value)[:100],
                "sha256": content_sha256({"value": value}),
            }
        else:
            fields[key] = {"type": type(value).__name__}
    return {
        "state_fields": sorted(fields),
        "field_summaries": fields,
    }


def _persisted_output(
    output: JsonObject,
    artifacts: list[AlgorithmArtifactRef],
) -> JsonObject:
    if output.get("schema_version") != "paper.analysis.v1":
        return output
    identity = output.get("identity")
    safe_identity = (
        {
            key: identity.get(key)
            for key in (
                "document_id",
                "title",
                "source_artifact_id",
                "content_sha256",
            )
        }
        if isinstance(identity, dict)
        else {}
    )
    collection_keys = (
        "sections",
        "chunks",
        "understandings",
        "relations",
        "extractions",
        "evidence_links",
        "knowledge",
    )
    official = next(
        (
            item.model_dump(mode="json")
            for item in artifacts
            if item.filename == "paper-analysis.json"
        ),
        None,
    )
    return {
        "schema_version": output["schema_version"],
        "identity": safe_identity,
        "summary": output.get("summary", ""),
        "quality": output.get("quality", {}),
        "generator": output.get("generator", {}),
        "warnings": output.get("warnings", []),
        "deterministic_digest": output.get("deterministic_digest"),
        "counts": {
            key: len(value) if isinstance(value, list) else 0
            for key in collection_keys
            if (value := output.get(key)) is not None
        },
        "analysis_artifact": official,
    }
