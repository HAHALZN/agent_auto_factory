from pydantic import Field

from agent_contracts.base import StrictModel


class LocalTokenRequest(StrictModel):
    subject: str = Field(min_length=1, max_length=500)
    workspace_id: str


class LocalTokenResponse(StrictModel):
    access_token: str
    token_type: str = "Bearer"  # noqa: S105 - OAuth token classification
    expires_in: int
