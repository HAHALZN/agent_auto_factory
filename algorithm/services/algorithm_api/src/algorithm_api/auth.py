from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
from agent_contracts import AlgorithmTaskCallback
from pydantic import BaseModel

from algorithm_api.settings import AlgorithmSettings


class ServiceAuthenticationError(ValueError):
    pass


class ServiceClaims(BaseModel):
    sub: str
    iss: str
    aud: str | list[str]
    iat: int
    exp: int
    token_use: str
    request_id: str
    business_task_id: str
    workspace_id: str


def decode_business_token(token: str, settings: AlgorithmSettings) -> ServiceClaims:
    public_key = settings.business_jwt_public_key.strip()
    if settings.is_production and not public_key:
        raise ServiceAuthenticationError(
            "production service authentication requires an RSA public key"
        )
    key = public_key or settings.service_jwt_development_secret.get_secret_value()
    algorithm = "RS256" if public_key else "HS256"
    try:
        payload = jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.algorithm_service_audience,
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
        claims = ServiceClaims.model_validate(payload)
        if claims.token_use != "service":  # noqa: S105 - token classification
            raise ServiceAuthenticationError("invalid service token use")
        if claims.sub != settings.business_service_name:
            raise ServiceAuthenticationError("unexpected calling service")
        return claims
    except (jwt.PyJWTError, ValueError) as exc:
        raise ServiceAuthenticationError("invalid service token") from exc


def issue_callback_token(
    callback: AlgorithmTaskCallback,
    settings: AlgorithmSettings,
) -> str:
    private_key = settings.service_jwt_private_key.get_secret_value().strip()
    if settings.is_production and not private_key:
        raise ServiceAuthenticationError(
            "production service authentication requires an RSA private key"
        )
    key = private_key or settings.service_jwt_development_secret.get_secret_value()
    algorithm = "RS256" if private_key else "HS256"
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": "algorithm-api",
            "iss": settings.jwt_issuer,
            "aud": settings.business_callback_audience,
            "iat": int(now.timestamp()),
            "exp": int(
                (now + timedelta(seconds=settings.service_jwt_ttl_seconds)).timestamp()
            ),
            "token_use": "service",
            "request_id": callback.request_id,
            "business_task_id": callback.business_task_id,
            "workspace_id": callback.workspace_id,
        },
        key,
        algorithm=algorithm,
    )
