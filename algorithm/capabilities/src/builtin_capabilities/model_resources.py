"""Versioned model resources shared by built-in capabilities."""

from model_gateway import ModelProfile

DEFAULT_MODEL_PROFILE = ModelProfile(
    id="builtin-capabilities-default",
    version="1.0.0",
    base_url="settings://LLM_BASE_URL",
    model="settings://LLM_MODEL",
    api_key_secret_ref="settings://LLM_API_KEY",  # noqa: S106 - reference, not a secret
    api_style="responses",
    timeout_seconds=120,
    max_retries=1,
    data_policy="restricted_allowed",
)
