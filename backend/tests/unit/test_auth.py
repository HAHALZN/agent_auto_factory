from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from time import monotonic
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import jwt
import pytest
import runtime_api.main as runtime_main
from agent_sdk.auth import (
    _OIDC_CACHE,
    AuthenticationError,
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


@pytest.mark.asyncio
async def test_oidc_login_persists_one_time_state_and_uses_pkce_s256(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class StateRedis:
        def __init__(self) -> None:
            self.values: dict[str, str] = {}

        async def set(
            self,
            key: str,
            value: str,
            *,
            ex: int,
            nx: bool,
        ) -> bool:
            assert ex == 600
            assert nx is True
            self.values[key] = value
            return True

    async def metadata(_: Settings) -> dict[str, str]:
        return {"authorization_endpoint": "https://identity.example.test/authorize"}

    state_redis = StateRedis()
    monkeypatch.setattr(
        runtime_main,
        "settings",
        settings(
            auth_mode="oidc",
            oidc_issuer_url="https://identity.example.test",
            oidc_client_id="agent-console",
        ),
    )
    monkeypatch.setattr(runtime_main, "redis", state_redis)
    monkeypatch.setattr(runtime_main, "oidc_metadata", metadata)

    response = await runtime_main.oidc_login(uuid4())
    location = response.headers["location"]
    query = parse_qs(urlparse(location).query)
    state = query["state"][0]
    state_data = json.loads(state_redis.values[f"agent-factory:oidc-state:{state}"])
    expected_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(state_data["verifier"].encode()).digest())
        .rstrip(b"=")
        .decode()
    )

    assert query["response_type"] == ["code"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["code_challenge"] == [expected_challenge]
    assert query["nonce"] == [state_data["nonce"]]
