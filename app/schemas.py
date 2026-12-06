"""Data shapes (schemas) for AgentGuard requests and responses.

Pydantic checks every incoming request against these models.
If the data does not match, FastAPI replies 422 and our code never runs.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.validation import is_valid_tool_name


class ToolCallRequest(BaseModel):
    """What an AI agent sends when it wants to use a tool."""

    # extra="forbid": reject any field we did not declare (deny by default).
    model_config = ConfigDict(extra="forbid")

    agent_id: str = Field(min_length=1, max_length=64)
    tool: str = Field(min_length=1, max_length=64)
    # Arguments differ per tool (an email needs "to", a query needs "sql"),
    # so values can be any JSON type for now. The policy engine checks them later.
    arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("tool")
    @classmethod
    def check_tool_name(cls, value: str) -> str:
        """Reject tool names with characters outside our allowed set."""
        if not is_valid_tool_name(value):
            raise ValueError("tool name must use only a-z, 0-9 and _")
        return value


class ToolCallResponse(BaseModel):
    """What AgentGuard sends back to the agent."""

    status: str
    agent_id: str
    tool: str
