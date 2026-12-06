"""Data shapes (schemas) for AgentGuard requests and responses.

Pydantic checks every incoming request against these models.
If the data does not match, FastAPI replies 422 and our code never runs.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.validation import is_valid_agent_id, is_valid_tool_name


def _check_agent_id(value: str) -> str:
    """Shared validator body: reject agent ids that break our naming rule."""
    if not is_valid_agent_id(value):
        raise ValueError("agent id must be 3-64 chars, start with a-z, then a-z, 0-9, _ or -")
    return value


def _check_tool_name(value: str) -> str:
    """Shared validator body: reject tool names outside our allowed set."""
    if not is_valid_tool_name(value):
        raise ValueError("tool name must use only a-z, 0-9 and _")
    return value


class ToolCallRequest(BaseModel):
    """What an AI agent sends when it wants to use a tool."""

    # extra="forbid": reject any field we did not declare (deny by default).
    model_config = ConfigDict(extra="forbid")

    agent_id: str = Field(min_length=1, max_length=64)
    tool: str = Field(min_length=1, max_length=64)
    # Arguments differ per tool (an email needs "to", a query needs "sql"),
    # so values can be any JSON type for now. The policy engine checks them later.
    arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("agent_id")
    @classmethod
    def check_agent_id(cls, value: str) -> str:
        return _check_agent_id(value)

    @field_validator("tool")
    @classmethod
    def check_tool_name(cls, value: str) -> str:
        return _check_tool_name(value)


class ToolCallResponse(BaseModel):
    """What AgentGuard sends back to the agent."""

    status: str
    agent_id: str
    tool: str


# --- Registry: Create = what a client may send, Read = what we send back ---
# Create schemas deliberately have NO id or is_active: only the server sets those,
# so nobody can register an agent that is already switched on.


class AgentCreate(BaseModel):
    """Body of POST /agents."""

    model_config = ConfigDict(extra="forbid")

    name: str

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return _check_agent_id(value)


class AgentRead(BaseModel):
    """An agent as returned by the API."""

    # from_attributes: allow building this from a SQLAlchemy object (agent.name, ...).
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    is_active: bool
    created_at: datetime


class ToolCreate(BaseModel):
    """Body of POST /tools."""

    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = Field(default="", max_length=500)

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return _check_tool_name(value)


class ToolRead(BaseModel):
    """A tool as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str
    is_active: bool
    created_at: datetime
