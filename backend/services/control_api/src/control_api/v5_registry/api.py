from __future__ import annotations

from typing import Annotated

from agent_contracts import (
    CapabilityDefinition,
    CapabilityDefinitionView,
    CapabilityProviderBinding,
    CapabilityProviderBindingView,
    HumanProviderTemplate,
    HumanProviderTemplateView,
    ProviderDefinition,
    ProviderDefinitionView,
    ProviderExecutor,
    ProviderExecutorView,
    RegistryImportRequest,
    RegistryImportResult,
    RegistryItemV5,
    RegistryStatusTransitionRequest,
    RegistryVersionListV5,
    V5ErrorCode,
)
from agent_contracts.v5_build import RegistryResourceType
from agent_sdk.auth import Principal
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from control_api.dependencies import authenticated_principal, database
from control_api.v5_registry.repositories import V5RegistryRepository
from control_api.v5_releases import V5ReleaseAPIError

router = APIRouter(prefix="/api/v5", tags=["v5-registry"])
Identity = Annotated[Principal, Depends(authenticated_principal)]


def _error(exc: Exception) -> V5ReleaseAPIError:
    if isinstance(exc, KeyError):
        return V5ReleaseAPIError(404, V5ErrorCode.NOT_FOUND, str(exc).strip("'"))
    message = str(exc)
    code = (
        V5ErrorCode.HASH_MISMATCH
        if "HASH_MISMATCH" in message
        else V5ErrorCode.IDEMPOTENCY_CONFLICT
        if "IDEMPOTENCY_CONFLICT" in message
        else V5ErrorCode.STALE_REVISION
        if "STALE_REVISION" in message
        else V5ErrorCode.INVALID_STATE_TRANSITION
        if "STATE_TRANSITION" in message
        else V5ErrorCode.VALIDATION_FAILED
    )
    return V5ReleaseAPIError(409, code, message)


async def _list(kind: RegistryResourceType, identity: Principal) -> RegistryVersionListV5:
    async with database.session(workspace_id=identity.workspace_id) as session:
        return await V5RegistryRepository(
            session, workspace_id=identity.workspace_id
        ).list(kind)


async def _create(
    kind: RegistryResourceType, resource: BaseModel, identity: Principal
) -> BaseModel:
    try:
        async with database.session(workspace_id=identity.workspace_id) as session:
            return await V5RegistryRepository(
                session, workspace_id=identity.workspace_id
            ).create(kind, resource, actor_id=identity.user_id)
    except (KeyError, ValueError) as exc:
        raise _error(exc) from exc


async def _item(
    kind: RegistryResourceType, resource_id: str, identity: Principal
) -> RegistryItemV5:
    try:
        async with database.session(workspace_id=identity.workspace_id) as session:
            return await V5RegistryRepository(
                session, workspace_id=identity.workspace_id
            ).item(kind, resource_id)
    except KeyError as exc:
        raise _error(exc) from exc


async def _version(
    kind: RegistryResourceType, resource_id: str, version: int, identity: Principal
) -> BaseModel:
    try:
        async with database.session(workspace_id=identity.workspace_id) as session:
            return await V5RegistryRepository(
                session, workspace_id=identity.workspace_id
            ).version(kind, resource_id, version)
    except KeyError as exc:
        raise _error(exc) from exc


async def _transition(
    kind: RegistryResourceType,
    resource_id: str,
    version: int,
    body: RegistryStatusTransitionRequest,
    identity: Principal,
) -> BaseModel:
    try:
        async with database.session(workspace_id=identity.workspace_id) as session:
            return await V5RegistryRepository(
                session, workspace_id=identity.workspace_id
            ).transition(kind, resource_id, version, body, actor_id=identity.user_id)
    except (KeyError, ValueError) as exc:
        raise _error(exc) from exc


@router.get("/capabilities", response_model=RegistryVersionListV5)
async def list_capabilities(identity: Identity) -> RegistryVersionListV5:
    return await _list("CAPABILITY", identity)


@router.post("/capabilities", response_model=CapabilityDefinitionView, status_code=201)
async def create_capability(
    body: CapabilityDefinition, identity: Identity
) -> CapabilityDefinitionView:
    return CapabilityDefinitionView.model_validate(
        await _create("CAPABILITY", body, identity)
    )


@router.get("/capabilities/{resource_id}", response_model=RegistryItemV5)
async def get_capability_item(resource_id: str, identity: Identity) -> RegistryItemV5:
    return await _item("CAPABILITY", resource_id, identity)


@router.get(
    "/capabilities/{resource_id}/versions/{version}",
    response_model=CapabilityDefinitionView,
)
async def get_capability_version(
    resource_id: str, version: int, identity: Identity
) -> CapabilityDefinitionView:
    return CapabilityDefinitionView.model_validate(
        await _version("CAPABILITY", resource_id, version, identity)
    )


@router.post(
    "/capabilities/{resource_id}/versions/{version}/transitions",
    response_model=CapabilityDefinitionView,
)
async def transition_capability(
    resource_id: str,
    version: int,
    body: RegistryStatusTransitionRequest,
    identity: Identity,
) -> CapabilityDefinitionView:
    return CapabilityDefinitionView.model_validate(
        await _transition("CAPABILITY", resource_id, version, body, identity)
    )


@router.get("/providers", response_model=RegistryVersionListV5)
async def list_providers(identity: Identity) -> RegistryVersionListV5:
    return await _list("PROVIDER", identity)


@router.post("/providers", response_model=ProviderDefinitionView, status_code=201)
async def create_provider(
    body: ProviderDefinition, identity: Identity
) -> ProviderDefinitionView:
    return ProviderDefinitionView.model_validate(await _create("PROVIDER", body, identity))


@router.get("/providers/{resource_id}", response_model=RegistryItemV5)
async def get_provider_item(resource_id: str, identity: Identity) -> RegistryItemV5:
    return await _item("PROVIDER", resource_id, identity)


@router.get(
    "/providers/{resource_id}/versions/{version}", response_model=ProviderDefinitionView
)
async def get_provider_version(
    resource_id: str, version: int, identity: Identity
) -> ProviderDefinitionView:
    return ProviderDefinitionView.model_validate(
        await _version("PROVIDER", resource_id, version, identity)
    )


@router.post(
    "/providers/{resource_id}/versions/{version}/transitions",
    response_model=ProviderDefinitionView,
)
async def transition_provider(
    resource_id: str,
    version: int,
    body: RegistryStatusTransitionRequest,
    identity: Identity,
) -> ProviderDefinitionView:
    return ProviderDefinitionView.model_validate(
        await _transition("PROVIDER", resource_id, version, body, identity)
    )


@router.get("/capability-provider-bindings", response_model=RegistryVersionListV5)
async def list_bindings(identity: Identity) -> RegistryVersionListV5:
    return await _list("BINDING", identity)


@router.post(
    "/capability-provider-bindings",
    response_model=CapabilityProviderBindingView,
    status_code=201,
)
async def create_binding(
    body: CapabilityProviderBinding, identity: Identity
) -> CapabilityProviderBindingView:
    return CapabilityProviderBindingView.model_validate(
        await _create("BINDING", body, identity)
    )


@router.get("/capability-provider-bindings/{resource_id}", response_model=RegistryItemV5)
async def get_binding_item(resource_id: str, identity: Identity) -> RegistryItemV5:
    return await _item("BINDING", resource_id, identity)


@router.get(
    "/capability-provider-bindings/{resource_id}/versions/{version}",
    response_model=CapabilityProviderBindingView,
)
async def get_binding_version(
    resource_id: str, version: int, identity: Identity
) -> CapabilityProviderBindingView:
    return CapabilityProviderBindingView.model_validate(
        await _version("BINDING", resource_id, version, identity)
    )


@router.post(
    "/capability-provider-bindings/{resource_id}/versions/{version}/transitions",
    response_model=CapabilityProviderBindingView,
)
async def transition_binding(
    resource_id: str,
    version: int,
    body: RegistryStatusTransitionRequest,
    identity: Identity,
) -> CapabilityProviderBindingView:
    return CapabilityProviderBindingView.model_validate(
        await _transition("BINDING", resource_id, version, body, identity)
    )


@router.get("/provider-executors", response_model=RegistryVersionListV5)
async def list_executors(identity: Identity) -> RegistryVersionListV5:
    return await _list("EXECUTOR", identity)


@router.post("/provider-executors", response_model=ProviderExecutorView, status_code=201)
async def create_executor(
    body: ProviderExecutor, identity: Identity
) -> ProviderExecutorView:
    return ProviderExecutorView.model_validate(await _create("EXECUTOR", body, identity))


@router.get("/provider-executors/{resource_id}", response_model=RegistryItemV5)
async def get_executor_item(resource_id: str, identity: Identity) -> RegistryItemV5:
    return await _item("EXECUTOR", resource_id, identity)


@router.get(
    "/provider-executors/{resource_id}/versions/{version}",
    response_model=ProviderExecutorView,
)
async def get_executor_version(
    resource_id: str, version: int, identity: Identity
) -> ProviderExecutorView:
    return ProviderExecutorView.model_validate(
        await _version("EXECUTOR", resource_id, version, identity)
    )


@router.post(
    "/provider-executors/{resource_id}/versions/{version}/transitions",
    response_model=ProviderExecutorView,
)
async def transition_executor(
    resource_id: str,
    version: int,
    body: RegistryStatusTransitionRequest,
    identity: Identity,
) -> ProviderExecutorView:
    return ProviderExecutorView.model_validate(
        await _transition("EXECUTOR", resource_id, version, body, identity)
    )


@router.get("/human-provider-templates", response_model=RegistryVersionListV5)
async def list_human_templates(identity: Identity) -> RegistryVersionListV5:
    return await _list("HUMAN_TEMPLATE", identity)


@router.post(
    "/human-provider-templates",
    response_model=HumanProviderTemplateView,
    status_code=201,
)
async def create_human_template(
    body: HumanProviderTemplate, identity: Identity
) -> HumanProviderTemplateView:
    return HumanProviderTemplateView.model_validate(
        await _create("HUMAN_TEMPLATE", body, identity)
    )


@router.get("/human-provider-templates/{resource_id}", response_model=RegistryItemV5)
async def get_human_template_item(
    resource_id: str, identity: Identity
) -> RegistryItemV5:
    return await _item("HUMAN_TEMPLATE", resource_id, identity)


@router.get(
    "/human-provider-templates/{resource_id}/versions/{version}",
    response_model=HumanProviderTemplateView,
)
async def get_human_template_version(
    resource_id: str, version: int, identity: Identity
) -> HumanProviderTemplateView:
    return HumanProviderTemplateView.model_validate(
        await _version("HUMAN_TEMPLATE", resource_id, version, identity)
    )


@router.post(
    "/human-provider-templates/{resource_id}/versions/{version}/transitions",
    response_model=HumanProviderTemplateView,
)
async def transition_human_template(
    resource_id: str,
    version: int,
    body: RegistryStatusTransitionRequest,
    identity: Identity,
) -> HumanProviderTemplateView:
    return HumanProviderTemplateView.model_validate(
        await _transition("HUMAN_TEMPLATE", resource_id, version, body, identity)
    )


@router.post("/registry-imports", response_model=RegistryImportResult, status_code=201)
async def import_registry(
    body: RegistryImportRequest, identity: Identity
) -> RegistryImportResult:
    try:
        async with database.session(workspace_id=identity.workspace_id) as session:
            return await V5RegistryRepository(
                session, workspace_id=identity.workspace_id
            ).import_bundle(body, actor_id=identity.user_id)
    except (KeyError, ValueError) as exc:
        raise _error(exc) from exc
