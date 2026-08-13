from __future__ import annotations

from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Any
from uuid import UUID

import httpx
import jwt
from agent_contracts.base import StrictModel
from agent_contracts.enums import Permission, Role
from pydantic import Field

from agent_sdk.settings import Settings


class AuthenticationError(ValueError):
    pass


class AuthorizationError(PermissionError):
    pass


class TokenClaims(StrictModel):
    sub: str = Field(min_length=1)
    iss: str
    aud: str | list[str]
    iat: int
    exp: int
    token_use: str = "access"  # noqa: S105 - token classification, not a credential
    active_workspace_id: UUID | None = None


class InternalTokenClaims(StrictModel):
    sub: str
    iss: str
    aud: str | list[str]
    iat: int
    exp: int
    token_use: str
    workspace_id: UUID
    invocation_id: UUID


class ServiceTokenClaims(StrictModel):
    sub: str
    iss: str
    aud: str | list[str]
    iat: int
    exp: int
    token_use: str
    request_id: str
    business_task_id: str
    workspace_id: str
    actor_subject: str | None = None
    actor_user_id: UUID | None = None
    permissions: list[str] = Field(default_factory=list)


class Principal(StrictModel):
    subject: str
    user_id: UUID
    workspace_id: UUID
    roles: frozenset[Role]

    def require_any_role(self, *allowed: Role) -> None:
        if not self.roles.intersection(allowed):
            raise AuthorizationError(f"requires one of roles: {', '.join(allowed)}")

    @property
    def permissions(self) -> frozenset[Permission]:
        values: set[Permission] = set()
        if self.roles.intersection(
            {
                Role.PLATFORM_ADMIN,
                Role.CAPABILITY_MAINTAINER,
                Role.BUSINESS_DESIGNER,
                Role.REVIEWER,
                Role.OPERATOR,
            }
        ):
            values.update(
                {
                    Permission.HUMAN_TASK_VIEW,
                    Permission.HUMAN_TASK_CLAIM,
                    Permission.HUMAN_TASK_SUBMIT,
                }
            )
        if self.roles.intersection({Role.PLATFORM_ADMIN, Role.OPERATOR}):
            values.update(
                {Permission.HUMAN_TASK_ASSIGN, Permission.PROVIDER_INVOKE}
            )
        if Role.PLATFORM_ADMIN in self.roles:
            values.add(Permission.STAGE_POLICY_OVERRIDE)
        elif Role.VIEWER in self.roles:
            values.add(Permission.HUMAN_TASK_VIEW)
        return frozenset(values)

    def require_permission(self, permission: Permission) -> None:
        if permission not in self.permissions:
            raise AuthorizationError(f"requires permission: {permission.value}")


_OIDC_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def issue_local_token(
    *, subject: str, workspace_id: UUID | None, settings: Settings, ttl_seconds: int = 3600
) -> str:
    if settings.is_production or settings.auth_mode != "local":
        raise AuthenticationError("local token issuance is disabled")
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
        "token_use": "access",
    }
    if workspace_id is not None:
        payload["active_workspace_id"] = str(workspace_id)
    return jwt.encode(payload, settings.jwt_signing_key.get_secret_value(), algorithm="HS256")


def decode_local_token(token: str, settings: Settings) -> TokenClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_signing_key.get_secret_value(),
            algorithms=["HS256"],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["sub", "iss", "aud", "iat", "exp"]},
        )
        return TokenClaims.model_validate(_token_claim_fields(payload))
    except (jwt.PyJWTError, ValueError) as exc:
        raise AuthenticationError("invalid access token") from exc


async def decode_oidc_token(token: str, settings: Settings) -> TokenClaims:
    if not settings.oidc_issuer_url or not settings.oidc_client_id:
        raise AuthenticationError("OIDC issuer and client id must be configured")
    if settings.is_production and not settings.oidc_issuer_url.startswith("https://"):
        raise AuthenticationError("production OIDC issuer must use HTTPS")
    try:
        metadata = await _oidc_metadata(settings.oidc_issuer_url)
        header = jwt.get_unverified_header(token)
        key_id = str(header.get("kid") or "")
        algorithm = str(header.get("alg") or "")
        if algorithm not in {"RS256", "RS384", "RS512", "ES256", "ES384", "ES512"}:
            raise AuthenticationError("OIDC token uses an unsupported algorithm")
        jwks = await _cached_json(str(metadata["jwks_uri"]), ttl_seconds=300)
        matching = next(
            (candidate for candidate in jwks.get("keys", []) if candidate.get("kid") == key_id),
            None,
        )
        if matching is None:
            _OIDC_CACHE.pop(str(metadata["jwks_uri"]), None)
            jwks = await _cached_json(str(metadata["jwks_uri"]), ttl_seconds=300)
            matching = next(
                (candidate for candidate in jwks.get("keys", []) if candidate.get("kid") == key_id),
                None,
            )
        if matching is None:
            raise AuthenticationError("OIDC signing key is unavailable")
        signing_key = jwt.PyJWK.from_dict(matching, algorithm=algorithm).key
        payload = jwt.decode(
            token,
            signing_key,
            algorithms=[algorithm],
            issuer=settings.oidc_issuer_url.rstrip("/"),
            audience=settings.oidc_client_id,
            options={"require": ["sub", "iss", "aud", "iat", "exp"]},
        )
        return TokenClaims.model_validate(_token_claim_fields(payload))
    except AuthenticationError:
        raise
    except (httpx.HTTPError, jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise AuthenticationError("invalid OIDC access token") from exc


async def _oidc_metadata(issuer: str) -> dict[str, Any]:
    normalized = issuer.rstrip("/")
    metadata = await _cached_json(
        f"{normalized}/.well-known/openid-configuration",
        ttl_seconds=300,
    )
    if str(metadata.get("issuer") or "").rstrip("/") != normalized:
        raise AuthenticationError("OIDC discovery issuer mismatch")
    if not metadata.get("jwks_uri"):
        raise AuthenticationError("OIDC discovery has no jwks_uri")
    return metadata


async def oidc_metadata(settings: Settings) -> dict[str, Any]:
    if not settings.oidc_issuer_url or not settings.oidc_client_id:
        raise AuthenticationError("OIDC issuer and client id must be configured")
    if settings.is_production and not settings.oidc_issuer_url.startswith("https://"):
        raise AuthenticationError("production OIDC issuer must use HTTPS")
    return await _oidc_metadata(settings.oidc_issuer_url)


def _token_claim_fields(payload: dict[str, Any]) -> dict[str, Any]:
    names = {"sub", "iss", "aud", "iat", "exp", "token_use", "active_workspace_id"}
    return {name: payload[name] for name in names if name in payload}


async def _cached_json(url: str, *, ttl_seconds: int) -> dict[str, Any]:
    cached = _OIDC_CACHE.get(url)
    if cached is not None and cached[0] > monotonic():
        return cached[1]
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get(url)
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict):
        raise AuthenticationError("OIDC endpoint did not return an object")
    _OIDC_CACHE[url] = (monotonic() + ttl_seconds, payload)
    return payload


def issue_internal_token(
    *, subject: str, workspace_id: UUID, settings: Settings, invocation_id: UUID
) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": subject,
        "iss": settings.jwt_issuer,
        "aud": settings.internal_jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=settings.internal_jwt_ttl_seconds)).timestamp()),
        "token_use": "internal_invocation",
        "workspace_id": str(workspace_id),
        "invocation_id": str(invocation_id),
    }
    return jwt.encode(payload, settings.jwt_signing_key.get_secret_value(), algorithm="HS256")


def decode_internal_token(token: str, settings: Settings) -> InternalTokenClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_signing_key.get_secret_value(),
            algorithms=["HS256"],
            issuer=settings.jwt_issuer,
            audience=settings.internal_jwt_audience,
            options={
                "require": [
                    "sub",
                    "iss",
                    "aud",
                    "iat",
                    "exp",
                    "token_use",
                    "workspace_id",
                    "invocation_id",
                ]
            },
        )
        claims = InternalTokenClaims.model_validate(payload)
        if claims.token_use != "internal_invocation":  # noqa: S105 - token classification
            raise AuthenticationError("invalid internal token use")
        return claims
    except (jwt.PyJWTError, ValueError) as exc:
        raise AuthenticationError("invalid internal token") from exc


def issue_service_token(
    *,
    subject: str,
    audience: str,
    request_id: str,
    business_task_id: str,
    workspace_id: str,
    settings: Settings,
    actor_subject: str | None = None,
    actor_user_id: UUID | None = None,
    permissions: list[str] | None = None,
) -> str:
    now = datetime.now(UTC)
    private_key = settings.service_jwt_private_key.get_secret_value().strip()
    if settings.is_production and not private_key:
        raise AuthenticationError("production service authentication requires an RSA private key")
    key = private_key or settings.service_jwt_development_secret.get_secret_value()
    algorithm = "RS256" if private_key else "HS256"
    payload = {
        "sub": subject,
        "iss": settings.jwt_issuer,
        "aud": audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=settings.service_jwt_ttl_seconds)).timestamp()),
        "token_use": "service",
        "request_id": request_id,
        "business_task_id": business_task_id,
        "workspace_id": workspace_id,
    }
    if actor_subject is not None:
        payload["actor_subject"] = actor_subject
    if actor_user_id is not None:
        payload["actor_user_id"] = str(actor_user_id)
    if permissions:
        payload["permissions"] = permissions
    return jwt.encode(payload, key, algorithm=algorithm)


def decode_service_token(
    token: str,
    *,
    audience: str,
    public_key: str,
    settings: Settings,
) -> ServiceTokenClaims:
    configured_key = public_key.strip()
    if settings.is_production and not configured_key:
        raise AuthenticationError("production service authentication requires an RSA public key")
    key = configured_key or settings.service_jwt_development_secret.get_secret_value()
    algorithm = "RS256" if configured_key else "HS256"
    try:
        payload = jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            issuer=settings.jwt_issuer,
            audience=audience,
            options={
                "require": [
                    "sub",
                    "iss",
                    "aud",
                    "iat",
                    "exp",
                    "token_use",
                    "request_id",
                    "business_task_id",
                    "workspace_id",
                ]
            },
        )
        claims = ServiceTokenClaims.model_validate(payload)
        if claims.token_use != "service":  # noqa: S105 - token classification
            raise AuthenticationError("invalid service token use")
        return claims
    except (jwt.PyJWTError, ValueError) as exc:
        raise AuthenticationError("invalid service token") from exc
