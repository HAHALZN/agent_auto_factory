"""Deployment-level Authoring model route resolution.

The MVP pins a single deployment-wide provider/model route from runtime
settings.  Secret material is never persisted: only opaque references and
content hashes of the locked route are stored on the session.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from model_gateway import ModelProfile

from algorithm_api.settings import AlgorithmSettings

AUTHORING_SECRET_REF = "authoring.llm.api_key"  # noqa: S105 - reference, not a secret
AUTHORING_PROFILE_ID = "authoring-default"
AUTHORING_PROFILE_VERSION = "1.0.0"


@dataclass(frozen=True)
class AuthoringModelRoute:
    provider_ref: str
    model_route_ref: str
    model_route_version: str
    provider_ref_hash: str
    model_route_ref_hash: str
    profile: ModelProfile


@dataclass(frozen=True)
class DeploymentSecretResolver:
    reference: str
    value: str

    async def resolve(self, reference: str) -> str:
        if reference != self.reference:
            raise PermissionError("model profile requested an undeclared deployment secret")
        return self.value


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class AuthoringModelRouteResolver:
    def __init__(self, settings: AlgorithmSettings) -> None:
        self.settings = settings

    def resolve(self) -> AuthoringModelRoute:
        base_url = self.settings.llm_base_url.strip()
        model = self.settings.llm_model.strip()
        api_key = self.settings.llm_api_key.get_secret_value()
        if not base_url or not model or not api_key:
            raise ValueError(
                "authoring model routing requires "
                "LLM_BASE_URL, LLM_MODEL and LLM_API_KEY"
            )
        profile = ModelProfile(
            id=AUTHORING_PROFILE_ID,
            version=AUTHORING_PROFILE_VERSION,
            provider_protocol="openai-compatible",
            base_url=base_url,
            model=model,
            api_key_secret_ref=AUTHORING_SECRET_REF,
            api_style=self.settings.llm_api_style,
            timeout_seconds=float(self.settings.llm_timeout_seconds),
            max_retries=1,
            supports_json_schema=True,
            data_policy="restricted_allowed",
        )
        provider_ref = f"deployment:{profile.id}"
        model_route_ref = f"{profile.id}:{profile.model}"
        return AuthoringModelRoute(
            provider_ref=provider_ref,
            model_route_ref=model_route_ref,
            model_route_version=profile.version,
            provider_ref_hash=_sha256(provider_ref),
            model_route_ref_hash=_sha256(model_route_ref),
            profile=profile,
        )
