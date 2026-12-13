"""Data shapes (schemas) for AgentGuard requests and responses.

Pydantic checks every incoming request against these models.
If the data does not match, FastAPI replies 422 and our code never runs.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.policy import PolicyRule
from app.validation import is_safe_tool_url, is_valid_agent_id, is_valid_tool_name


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

    # No agent_id here on purpose: who is calling comes from the API key.
    # extra="forbid" means a body that still sends agent_id is rejected (422).
    tool: str = Field(min_length=1, max_length=64)
    # Arguments differ per tool (an email needs "to", a query needs "sql"),
    # so values can be any JSON type for now. The policy engine checks them later.
    arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("tool")
    @classmethod
    def check_tool_name(cls, value: str) -> str:
        return _check_tool_name(value)


class ToolCallResponse(BaseModel):
    """What AgentGuard sends back to the agent."""

    status: str
    agent_id: str
    tool: str
    # Whatever JSON the tool replied with (a dict, a list, a number...),
    # with sensitive data replaced by [EMAIL], [CARD], ... (Phase 9).
    result: Any = None
    # How many items of each kind were hidden, e.g. {"EMAIL": 1}. Never WHAT they were.
    masked: dict[str, int] = {}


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


class AgentCreated(AgentRead):
    """Reply to POST /agents only: an AgentRead plus the plain API key.

    This is the ONLY time the key is ever sent. AgentRead (used by GET /agents)
    has no key field, so listing agents can never reveal one.
    """

    api_key: str


# Phase 10: how AgentGuard talks to a tool. Literal = only these exact strings.
ToolKind = Literal["http", "mcp"]


class ToolCreate(BaseModel):
    """Body of POST /tools."""

    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = Field(default="", max_length=500)
    # Optional at registration, but a tool without a url cannot be activated.
    url: str = Field(default="", max_length=500)
    # Phase 10: "http" (our own format) or "mcp". Anything else -> 422.
    kind: ToolKind = "http"

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        return _check_tool_name(value)

    @field_validator("url")
    @classmethod
    def check_url(cls, value: str) -> str:
        # "" is allowed (no address yet). Anything else must pass the SSRF check.
        if value and not is_safe_tool_url(value):
            raise ValueError("tool url must be http(s) on an allowed host")
        return value


class ToolRead(BaseModel):
    """A tool as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str
    url: str
    kind: str
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    """Reply to POST /token (the standard OAuth2 field names)."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds until the token stops working


# --- Policies: the body of POST /policies is exactly a PolicyRule ---
# (agent, tool, effect, arguments), already validated by app/policy.py.


class PolicyRead(PolicyRule):
    """A stored policy rule as returned by the API: the rule plus its id."""

    id: int
    created_at: datetime


# --- Approvals (Phase 6) ---


class ApprovalPending(BaseModel):
    """Reply to POST /tool-calls (status 202) when a human must decide first.

    The call has NOT run. The agent keeps approval_id and asks
    GET /approvals/{approval_id} later to see what happened.
    """

    status: str = "pending_approval"
    approval_id: int
    expires_at: datetime


class ApprovalRead(BaseModel):
    """One approval as returned by the API (to the admin, or to its own agent)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    agent_name: str
    tool_name: str
    arguments: dict[str, Any]
    status: str
    result: Any = None
    error: str | None = None
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None = None


# --- Audit log (Phase 7) ---


class AuditRead(BaseModel):
    """One audit entry as returned to the admin."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    actor: str
    action: str
    target: str
    outcome: str
    details: dict[str, Any]
    prev_hash: str
    hash: str


class AuditVerifyResult(BaseModel):
    """Reply to GET /audit/verify.

    Save last_hash somewhere OUTSIDE this database (a note, an email to
    yourself). Pass it back later as ?known_hash=... to catch deleted
    newest entries, which the chain alone cannot see.
    """

    intact: bool
    entries: int
    first_bad_id: int | None
    last_hash: str
    problem: str | None
