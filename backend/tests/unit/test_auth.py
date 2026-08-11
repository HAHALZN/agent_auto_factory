from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from time import monotonic
from uuid import uuid4

import jwt
import pytest
from agent_contracts import Permission, Role
from agent_sdk.auth import (
    _OIDC_CACHE,
    AuthenticationError,
    AuthorizationError,
    Principal,
    decode_internal_token,
    decode_local_token,
    decode_oidc_token,
    issue_local_token,
)
from agent_sdk.settings import Settings
from cryptography.hazmat.primitives.asymmetric import rsa


def settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        jwt_signing_key="a-development-signing-key-with-32-bytes",
        **overrides,
    )


def test_local_token_round_trip() -> None:
    workspace_id = uuid4()
    token = issue_local_token(
        subject="designer@example.test",
        workspace_id=workspace_id,
        settings=settings(),
    )
    claims = decode_local_token(token, settings())
    assert claims.sub == "designer@example.test"
    assert claims.active_workspace_id == workspace_id


def test_human_task_permissions_are_role_derived() -> None:
    member = Principal(
        subject="maintainer@example.test",
        user_id=uuid4(),
        workspace_id=uuid4(),
        roles=frozenset({Role.CAPABILITY_MAINTAINER}),
    )
    member.require_permission(Permission.HUMAN_TASK_CLAIM)
    member.require_permission(Permission.HUMAN_TASK_SUBMIT)

    viewer = member.model_copy(update={"roles": frozenset({Role.VIEWER})})
    viewer.require_permission(Permission.HUMAN_TASK_VIEW)
    with pytest.raises(AuthorizationError, match=r"human_task\.claim"):
        viewer.require_permission(Permission.HUMAN_TASK_CLAIM)


def test_local_token_issuance_is_disabled_in_production() -> None:
    with pytest.raises(AuthenticationError, match="disabled"):
        issue_local_token(
            subject="designer@example.test",
            workspace_id=uuid4(),
            settings=settings(app_env="production"),
        )


def test_expired_internal_token_is_rejected() -> None:
    configured = settings()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": "runtime-runner",
            "iss": configured.jwt_issuer,
            "aud": configured.internal_jwt_audience,
            "iat": int((now - timedelta(minutes=2)).timestamp()),
            "exp": int((now - timedelta(minutes=1)).timestamp()),
            "token_use": "internal_invocation",
            "workspace_id": str(uuid4()),
            "invocation_id": str(uuid4()),
        },
        configured.jwt_signing_key.get_secret_value(),
        algorithm="HS256",
    )
    with pytest.raises(AuthenticationError, match="invalid internal token"):
        decode_internal_token(token, configured)


@pytest.mark.asyncio
async def test_oidc_token_uses_discovery_and_jwks() -> None:
    issuer = "https://identity.example.test"
    jwks_uri = f"{issuer}/keys"
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk["kid"] = "test-key"
    _OIDC_CACHE.clear()
    expires = monotonic() + 300
    _OIDC_CACHE[f"{issuer}/.well-known/openid-configuration"] = (
        expires,
        {"issuer": issuer, "jwks_uri": jwks_uri},
    )
    _OIDC_CACHE[jwks_uri] = (expires, {"keys": [public_jwk]})
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": "oidc-user",
            "iss": issuer,
            "aud": "agent-console",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
            "name": "OIDC Test User",
            "nonce": "browser-flow-nonce",
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    claims = await decode_oidc_token(
        token,
        settings(
            auth_mode="oidc",
            oidc_issuer_url=issuer,
            oidc_client_id="agent-console",
        ),
    )
    assert claims.sub == "oidc-user"
