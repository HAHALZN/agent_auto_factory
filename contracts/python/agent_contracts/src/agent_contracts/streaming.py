from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from agent_contracts.base import JsonObject, StrictModel


class ConversationStreamDisplay(StrictModel):
    """Business-safe metadata used by the console's generic event cards."""

    title: str = Field(min_length=1, max_length=300)
    summary: str | None = Field(default=None, max_length=2000)
    status: str | None = Field(default=None, max_length=100)
    node_id: str | None = Field(default=None, max_length=200)
    capability_id: str | None = Field(default=None, max_length=200)


class ConversationStreamEvent(StrictModel):
    """A transport-neutral event for incremental conversation and task updates."""

    schema_version: Literal["conversation-stream.event.v1"] = "conversation-stream.event.v1"
    event_id: str
    seq: int = Field(ge=1)
    event_type: Literal[
        "assistant.delta",
        "assistant.completed",
        "task.lifecycle",
        "workflow.step",
        "artifact.available",
        "operation.error",
    ]
    occurred_at: datetime
    correlation_id: str | None = None
    display: ConversationStreamDisplay
    payload: JsonObject = Field(default_factory=dict)
