from __future__ import annotations

import builtins
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Generic, TypeVar, cast
from uuid import NAMESPACE_URL, UUID, uuid5

from agent_contracts import (
    CapabilityDefinition,
    CapabilityDefinitionView,
    CapabilityProviderBinding,
    CapabilityProviderBindingView,
    HumanProviderTemplate,
    HumanProviderTemplateView,
    LockedProviderCandidate,
    LockedProviderResources,
    ProviderDefinition,
    ProviderDefinitionView,
    ProviderExecutor,
    ProviderExecutorView,
    RegistryImportRequest,
    RegistryImportResult,
    RegistryItemV5,
    RegistryLifecycleEvent,
    RegistryStatus,
    RegistryStatusTransitionRequest,
    RegistryVersionListV5,
    RegistryVersionV5,
    ResourceRefV5,
    content_sha256,
    resource_content_sha256,
)
from agent_contracts.v5_build import RegistryResourceType
from agent_sdk.db.v5_models import (
    CapabilityDefinitionRecord,
    CapabilityProviderBindingRecord,
    HumanProviderTemplateRecord,
    ProviderDefinitionRecord,
    ProviderExecutorRecord,
    RegistryImportRecord,
    RegistryLifecycleEventRecord,
)
from pydantic import BaseModel
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

ResourceT = TypeVar("ResourceT", bound=BaseModel)
ViewT = TypeVar("ViewT", bound=BaseModel)


CAPABILITY_TRANSITIONS = {
    "DRAFT": {"REVIEWED"},
    "REVIEWED": {"VERIFIED"},
    "VERIFIED": {"DEPRECATED"},
    "DEPRECATED": {"RETIRED"},
}
BINDING_TRANSITIONS = CAPABILITY_TRANSITIONS
OPERATIONAL_TRANSITIONS = {
    "DRAFT": {"TESTED"},
    "TESTED": {"APPROVED"},
    "APPROVED": {"ACTIVE"},
    "ACTIVE": {"DEGRADED", "SUSPENDED", "RETIRED"},
    "DEGRADED": {"ACTIVE", "SUSPENDED", "RETIRED"},
    "SUSPENDED": {"ACTIVE", "RETIRED"},
}
HUMAN_TRANSITIONS = {
    "DRAFT": {"REVIEWED"},
    "REVIEWED": {"VERIFIED"},
    "VERIFIED": {"ACTIVE", "DEPRECATED"},
    "ACTIVE": {"SUSPENDED", "DEPRECATED", "RETIRED"},
    "SUSPENDED": {"ACTIVE", "RETIRED"},
    "DEPRECATED": {"RETIRED"},
}


@dataclass(frozen=True)
class RegistryConfig(Generic[ResourceT, ViewT]):
    resource_type: RegistryResourceType
    model: type[ResourceT]
    view: type[ViewT]
    record: type[Any]
    key_attr: str
    payload_attr: str
    transitions: dict[str, set[str]]


CONFIGS: dict[RegistryResourceType, RegistryConfig[Any, Any]] = {
    "CAPABILITY": RegistryConfig(
        "CAPABILITY",
        CapabilityDefinition,
        CapabilityDefinitionView,
        CapabilityDefinitionRecord,
        "capability_key",
        "definition",
        CAPABILITY_TRANSITIONS,
    ),
    "PROVIDER": RegistryConfig(
        "PROVIDER",
        ProviderDefinition,
        ProviderDefinitionView,
        ProviderDefinitionRecord,
        "provider_key",
        "definition",
        OPERATIONAL_TRANSITIONS,
    ),
    "BINDING": RegistryConfig(
        "BINDING",
        CapabilityProviderBinding,
        CapabilityProviderBindingView,
        CapabilityProviderBindingRecord,
        "binding_key",
        "binding",
        BINDING_TRANSITIONS,
    ),
    "EXECUTOR": RegistryConfig(
        "EXECUTOR",
        ProviderExecutor,
        ProviderExecutorView,
        ProviderExecutorRecord,
        "executor_key",
        "executor",
        OPERATIONAL_TRANSITIONS,
    ),
    "HUMAN_TEMPLATE": RegistryConfig(
        "HUMAN_TEMPLATE",
        HumanProviderTemplate,
        HumanProviderTemplateView,
        HumanProviderTemplateRecord,
        "template_key",
        "template",
        HUMAN_TRANSITIONS,
    ),
}


class V5RegistryRepository:
    def __init__(self, session: AsyncSession, *, workspace_id: UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def create(
        self,
        resource_type: RegistryResourceType,
        resource: BaseModel,
        *,
        actor_id: UUID,
    ) -> BaseModel:
        config = CONFIGS[resource_type]
        validated = config.model.model_validate(resource)
        if validated.content_sha256 != resource_content_sha256(validated):
            raise ValueError("CONTENT_HASH_MISMATCH")
        if resource_type == "PROVIDER":
            self._validate_provider(ProviderDefinition.model_validate(validated))
        if resource_type == "BINDING":
            await self._validate_binding(
                CapabilityProviderBinding.model_validate(validated)
            )
        row_id = _row_id(self.workspace_id, resource_type, validated.id, validated.version)
        existing = await self.session.get(config.record, row_id)
        if existing is not None:
            if existing.content_sha256 != validated.content_sha256:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return self._view(config, existing)
        values: dict[str, Any] = {
            "id": row_id,
            "workspace_id": self.workspace_id,
            config.key_attr: validated.id,
            "version": validated.version,
            "status": "DRAFT",
            config.payload_attr: validated.model_dump(mode="json"),
            "content_sha256": validated.content_sha256,
            "created_by": actor_id,
        }
        if resource_type == "PROVIDER":
            values["kind"] = validated.kind
        elif resource_type == "EXECUTOR":
            values.update(
                kind=validated.kind,
                config_sha256=validated.config_sha256,
                artifact_sha256=validated.artifact_sha256,
            )
        elif resource_type == "BINDING":
            values.update(
                capability_ref=validated.capability_ref.model_dump(mode="json"),
                provider_ref=validated.provider_ref.model_dump(mode="json"),
            )
        elif resource_type == "HUMAN_TEMPLATE":
            values["action_contract_sha256"] = (
                validated.action_contract_ref.content_sha256
            )
        row = config.record(**values)
        self.session.add(row)
        await self.session.flush()
        return self._view(config, row)

    async def list(
        self, resource_type: RegistryResourceType
    ) -> RegistryVersionListV5:
        config = CONFIGS[resource_type]
        key = getattr(config.record, config.key_attr)
        rows = (
            await self.session.scalars(
                select(config.record)
                .where(config.record.workspace_id == self.workspace_id)
                .order_by(key, config.record.version)
            )
        ).all()
        return RegistryVersionListV5(
            items=[self._generic_version(config, row) for row in rows]
        )

    async def item(
        self, resource_type: RegistryResourceType, resource_id: str
    ) -> RegistryItemV5:
        config = CONFIGS[resource_type]
        key = getattr(config.record, config.key_attr)
        rows = (
            await self.session.scalars(
                select(config.record)
                .where(
                    config.record.workspace_id == self.workspace_id,
                    key == resource_id,
                )
                .order_by(config.record.version)
            )
        ).all()
        if not rows:
            raise KeyError("Registry resource not found")
        return RegistryItemV5(
            resource_type=resource_type,
            resource_id=resource_id,
            latest_version=rows[-1].version,
            versions=[
                ResourceRefV5(
                    id=resource_id,
                    version=row.version,
                    content_sha256=row.content_sha256,
                )
                for row in rows
            ],
        )

    async def version(
        self, resource_type: RegistryResourceType, resource_id: str, version: int
    ) -> BaseModel:
        config = CONFIGS[resource_type]
        row = await self._row(config, resource_id, version)
        return self._view(config, row)

    async def transition(
        self,
        resource_type: RegistryResourceType,
        resource_id: str,
        version: int,
        request: RegistryStatusTransitionRequest,
        *,
        actor_id: UUID,
        occurred_at: datetime | None = None,
    ) -> BaseModel:
        config = CONFIGS[resource_type]
        row = await self._row(config, resource_id, version, for_update=True)
        replay = await self.session.scalar(
            select(RegistryLifecycleEventRecord).where(
                RegistryLifecycleEventRecord.workspace_id == self.workspace_id,
                RegistryLifecycleEventRecord.source_event_id == request.source_event_id,
            )
        )
        if replay is not None:
            if (
                replay.resource_type != resource_type
                or replay.resource_id != resource_id
                or replay.resource_version != version
                or replay.to_status != request.target_status
            ):
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return self._view(config, row)
        if row.status != request.expected_status:
            raise ValueError("STALE_REVISION")
        allowed = config.transitions.get(str(request.expected_status), set())
        if str(request.target_status) not in allowed:
            raise ValueError("INVALID_STATE_TRANSITION")
        sequence = (
            await self.session.scalar(
                select(RegistryLifecycleEventRecord.sequence)
                .where(
                    RegistryLifecycleEventRecord.workspace_id == self.workspace_id,
                    RegistryLifecycleEventRecord.resource_type == resource_type,
                    RegistryLifecycleEventRecord.resource_id == resource_id,
                    RegistryLifecycleEventRecord.resource_version == version,
                )
                .order_by(RegistryLifecycleEventRecord.sequence.desc())
                .limit(1)
            )
            or 0
        ) + 1
        when = occurred_at or datetime.now(UTC)
        event = RegistryLifecycleEvent(
            id=uuid5(
                NAMESPACE_URL,
                f"v5:registry-event:{self.workspace_id}:{request.source_event_id}",
            ),
            resource_type=resource_type,
            resource_id=resource_id,
            resource_version=version,
            sequence=sequence,
            from_status=request.expected_status,
            to_status=request.target_status,
            actor_id=actor_id,
            reason=request.reason,
            source_event_id=request.source_event_id,
            occurred_at=when,
        )
        row.status = request.target_status
        self.session.add(
            RegistryLifecycleEventRecord(
                id=event.id,
                workspace_id=self.workspace_id,
                resource_type=event.resource_type,
                resource_id=event.resource_id,
                resource_version=event.resource_version,
                sequence=event.sequence,
                from_status=event.from_status,
                to_status=event.to_status,
                actor_id=event.actor_id,
                reason=event.reason,
                source_event_id=event.source_event_id,
                occurred_at=event.occurred_at,
            )
        )
        await self.session.flush()
        return self._view(config, row, updated_by=actor_id, updated_at=when)

    async def import_bundle(
        self, request: RegistryImportRequest, *, actor_id: UUID
    ) -> RegistryImportResult:
        _reject_duplicate_versions(request)
        expected_hash = content_sha256(
            {
                "bundle_id": request.bundle_id,
                "bundle_version": request.bundle_version,
                "capabilities": [item.model_dump(mode="json") for item in request.capabilities],
                "providers": [item.model_dump(mode="json") for item in request.providers],
                "bindings": [item.model_dump(mode="json") for item in request.bindings],
                "human_provider_templates": [
                    item.model_dump(mode="json")
                    for item in request.human_provider_templates
                ],
            }
        )
        if expected_hash != request.bundle_hash:
            raise ValueError("CONTENT_HASH_MISMATCH")
        existing = await self.session.scalar(
            select(RegistryImportRecord).where(
                RegistryImportRecord.workspace_id == self.workspace_id,
                RegistryImportRecord.idempotency_key == request.idempotency_key,
            )
        )
        if existing is not None:
            if existing.bundle_hash != request.bundle_hash:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return RegistryImportResult(
                import_id=existing.id,
                status="REPLAYED",
                bundle_id=existing.bundle_id,
                bundle_version=existing.bundle_version,
                bundle_hash=existing.bundle_hash,
                resource_refs=existing.resource_refs,
            )
        existing_bundle = await self.session.scalar(
            select(RegistryImportRecord).where(
                RegistryImportRecord.workspace_id == self.workspace_id,
                RegistryImportRecord.bundle_id == request.bundle_id,
                RegistryImportRecord.bundle_version == request.bundle_version,
            )
        )
        if existing_bundle is not None:
            if existing_bundle.bundle_hash != request.bundle_hash:
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return RegistryImportResult(
                import_id=existing_bundle.id,
                status="REPLAYED",
                bundle_id=existing_bundle.bundle_id,
                bundle_version=existing_bundle.bundle_version,
                bundle_hash=existing_bundle.bundle_hash,
                resource_refs=existing_bundle.resource_refs,
            )
        for provider in request.providers:
            await self._require_approved_executor(provider)
        refs: list[ResourceRefV5] = []
        for resource_type, resources in (
            ("CAPABILITY", request.capabilities),
            ("PROVIDER", request.providers),
            ("BINDING", request.bindings),
            ("HUMAN_TEMPLATE", request.human_provider_templates),
        ):
            for resource in resources:
                await self.create(
                    cast(RegistryResourceType, resource_type),
                    resource,
                    actor_id=actor_id,
                )
                refs.append(_resource_ref(resource))
        import_id = uuid5(
            NAMESPACE_URL,
            f"v5:registry-import:{self.workspace_id}:{request.idempotency_key}",
        )
        self.session.add(
            RegistryImportRecord(
                id=import_id,
                workspace_id=self.workspace_id,
                bundle_id=request.bundle_id,
                bundle_version=request.bundle_version,
                bundle_hash=request.bundle_hash,
                status="IMPORTED",
                resource_refs=[item.model_dump(mode="json") for item in refs],
                idempotency_key=request.idempotency_key,
                imported_by=actor_id,
            )
        )
        await self.session.flush()
        return RegistryImportResult(
            import_id=import_id,
            status="IMPORTED",
            bundle_id=request.bundle_id,
            bundle_version=request.bundle_version,
            bundle_hash=request.bundle_hash,
            resource_refs=refs,
        )

    async def _validate_binding(self, binding: CapabilityProviderBinding) -> None:
        capability = CapabilityDefinitionView.model_validate(
            await self.version(
                "CAPABILITY", binding.capability_ref.id, binding.capability_ref.version
            )
        )
        provider = ProviderDefinitionView.model_validate(
            await self.version(
                "PROVIDER", binding.provider_ref.id, binding.provider_ref.version
            )
        )
        if (
            capability.resource.content_sha256
            != binding.capability_ref.content_sha256
            or provider.resource.content_sha256 != binding.provider_ref.content_sha256
        ):
            raise ValueError("CONTENT_HASH_MISMATCH")
        if provider.resource.required_executor_kind not in binding.allowed_executor_kinds:
            raise ValueError("Binding does not allow the Provider's required Executor kind")
        compatibility = binding.compatibility
        if compatibility.get("input_schema") != capability.resource.semantic_input_schema:
            raise ValueError("Binding input contract is incompatible with Capability")
        if (
            compatibility.get("standard_output_schema")
            != capability.resource.semantic_output_schema
        ):
            raise ValueError("Binding output contract is incompatible with Capability")

    @staticmethod
    def _validate_provider(provider: ProviderDefinition) -> None:
        entrypoint = provider.implementation.get("entrypoint")
        if not isinstance(entrypoint, str) or not entrypoint:
            raise ValueError("Provider requires a deployed implementation entrypoint")
        if provider.kind == "AGENT":
            allowlist = provider.implementation.get("capability_allowlist")
            if not isinstance(allowlist, list) or not allowlist:
                raise ValueError("Agent Provider requires an approved Capability allowlist")
            if provider.implementation.get("allow_nested_agents") is not False:
                raise ValueError("Agent Provider cannot enable nested Agents")

    async def _require_approved_executor(self, provider: ProviderDefinition) -> None:
        rows = (
            await self.session.scalars(
                select(ProviderExecutorRecord).where(
                    ProviderExecutorRecord.workspace_id == self.workspace_id,
                    ProviderExecutorRecord.status.in_(("APPROVED", "ACTIVE")),
                    ProviderExecutorRecord.kind == provider.required_executor_kind,
                )
            )
        ).all()
        if not any(
            provider.kind in executor.supported_provider_kinds
            and isinstance(provider.implementation.get("entrypoint"), str)
            and provider.implementation["entrypoint"] in executor.deployment_allowlist
            for executor in (
                ProviderExecutor.model_validate(row.executor) for row in rows
            )
        ):
            raise ValueError("Provider has no approved deployed Executor")

    async def locked_provider_resources(
        self,
        *,
        stage_id: str,
        action_id: str,
        candidates: builtins.list[LockedProviderCandidate],
    ) -> builtins.list[LockedProviderResources]:
        """Load an exact approved Registry closure without performing discovery."""

        result: builtins.list[LockedProviderResources] = []
        for candidate in candidates:
            if candidate.capability_binding_ref is None:
                raise ValueError("automatic candidate has no Capability Binding ref")
            binding_view = CapabilityProviderBindingView.model_validate(
                await self.version(
                    "BINDING",
                    candidate.capability_binding_ref.id,
                    candidate.capability_binding_ref.version,
                )
            )
            binding = binding_view.resource
            capability_view = CapabilityDefinitionView.model_validate(
                await self.version(
                    "CAPABILITY",
                    binding.capability_ref.id,
                    binding.capability_ref.version,
                )
            )
            provider_view = ProviderDefinitionView.model_validate(
                await self.version(
                    "PROVIDER",
                    candidate.provider_ref.id,
                    candidate.provider_ref.version,
                )
            )
            executor_view = ProviderExecutorView.model_validate(
                await self.version(
                    "EXECUTOR",
                    candidate.executor_ref.id,
                    candidate.executor_ref.version,
                )
            )
            if (
                candidate.capability_binding_ref.content_sha256
                != binding.content_sha256
                or candidate.provider_ref.content_sha256
                != provider_view.resource.content_sha256
                or candidate.executor_ref.content_sha256
                != executor_view.resource.content_sha256
                or binding.capability_ref.content_sha256
                != capability_view.resource.content_sha256
            ):
                raise ValueError("CONTENT_HASH_MISMATCH")
            if (
                binding_view.status != RegistryStatus.VERIFIED
                or capability_view.status != RegistryStatus.VERIFIED
                or provider_view.status
                not in {RegistryStatus.APPROVED, RegistryStatus.ACTIVE}
                or executor_view.status
                not in {RegistryStatus.APPROVED, RegistryStatus.ACTIVE}
            ):
                raise ValueError("Registry resource is not approved for publication")
            result.append(
                LockedProviderResources(
                    stage_id=stage_id,
                    action_id=action_id,
                    candidate_ordinal=candidate.ordinal,
                    capability=capability_view.resource,
                    provider=provider_view.resource,
                    binding=binding,
                    executor=executor_view.resource,
                )
            )
        return result

    async def _row(
        self,
        config: RegistryConfig[Any, Any],
        resource_id: str,
        version: int,
        *,
        for_update: bool = False,
    ) -> Any:
        key = getattr(config.record, config.key_attr)
        statement: Select[tuple[Any]] = select(config.record).where(
            config.record.workspace_id == self.workspace_id,
            key == resource_id,
            config.record.version == version,
        )
        if for_update:
            statement = statement.with_for_update()
        row = await self.session.scalar(statement)
        if row is None:
            raise KeyError("Registry resource version not found")
        return row

    def _view(
        self,
        config: RegistryConfig[Any, Any],
        row: Any,
        *,
        updated_by: UUID | None = None,
        updated_at: datetime | None = None,
    ) -> BaseModel:
        resource = config.model.model_validate(getattr(row, config.payload_attr))
        return cast(
            BaseModel,
            config.view(
                resource=resource,
                status=RegistryStatus(row.status),
                created_by=row.created_by,
                created_at=row.created_at,
                updated_by=updated_by or row.created_by,
                updated_at=updated_at or row.updated_at,
            ),
        )

    def _generic_version(
        self, config: RegistryConfig[Any, Any], row: Any
    ) -> RegistryVersionV5:
        return RegistryVersionV5(
            resource_type=config.resource_type,
            resource=config.model.model_validate(getattr(row, config.payload_attr)),
            status=row.status,
            created_by=row.created_by,
            created_at=row.created_at,
            updated_by=row.created_by,
            updated_at=row.updated_at,
        )


def _row_id(
    workspace_id: UUID,
    resource_type: RegistryResourceType,
    resource_id: str,
    version: int,
) -> UUID:
    return uuid5(
        NAMESPACE_URL,
        f"v5:registry:{workspace_id}:{resource_type}:{resource_id}:{version}",
    )


def _resource_ref(resource: BaseModel) -> ResourceRefV5:
    payload = resource.model_dump(mode="python")
    return ResourceRefV5(
        id=str(payload["id"]),
        version=int(payload["version"]),
        content_sha256=str(payload["content_sha256"]),
    )


def _reject_duplicate_versions(request: RegistryImportRequest) -> None:
    for name, resources in (
        ("Capability", request.capabilities),
        ("Provider", request.providers),
        ("Binding", request.bindings),
        ("Human template", request.human_provider_templates),
    ):
        identities = [(item.id, item.version) for item in resources]
        if len(identities) != len(set(identities)):
            raise ValueError(f"duplicate {name} id/version in Registry Bundle")
