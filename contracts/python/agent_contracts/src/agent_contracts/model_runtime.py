from __future__ import annotations

from typing import Literal

from pydantic import model_validator

from agent_contracts.base import StrictModel


class ModelRuntimeStatus(StrictModel):
    configured: bool
    mode: Literal["llm", "deterministic"]
    model: str | None = None

    @model_validator(mode="after")
    def validate_mode(self) -> ModelRuntimeStatus:
        if self.configured and (self.mode != "llm" or not self.model):
            raise ValueError("configured model runtime requires llm mode and model")
        if not self.configured and (self.mode != "deterministic" or self.model is not None):
            raise ValueError(
                "unconfigured model runtime requires deterministic mode without model"
            )
        return self
