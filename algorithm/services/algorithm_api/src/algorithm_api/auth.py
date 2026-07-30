from __future__ import annotations

import jwt
from pydantic import BaseModel, Field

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
    actor_subject: str | None = None
    permissions: list[str] = Field(default_factory=list)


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
        if claims.token_use != "service":  # noqa: S105
            raise ServiceAuthenticationError("invalid service token use")
        if claims.sub != settings.control_service_name:
            raise ServiceAuthenticationError("unexpected calling service")
        return claims
    except (jwt.PyJWTError, ValueError) as exc:
        raise ServiceAuthenticationError("invalid service token") from exc
