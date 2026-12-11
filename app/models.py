"""Database tables, written as Python classes (SQLAlchemy models).

These are NOT the same as the Pydantic schemas in schemas.py:
  schemas.py -> shape of data going in and out over HTTP
  models.py  -> shape of data stored in the database
"""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Agent(Base):
    """An AI agent that is allowed to exist in AgentGuard (registered)."""

    __tablename__ = "agents"

    id: Mapped[int] = mapped_column(primary_key=True)
    # unique: two agents can never share a name (enforced by Postgres itself).
    name: Mapped[str] = mapped_column(String(64), unique=True)
    # SHA-256 of the agent's API key (never the key itself). NULL = no key,
    # so the agent cannot authenticate. unique: one key belongs to one agent.
    # (Postgres allows many NULLs in a unique column, so old rows are fine.)
    key_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    # New agents start disabled: someone must switch them on (deny by default).
    is_active: Mapped[bool] = mapped_column(default=False)
    # server_default: Postgres fills in the time, not Python.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Tool(Base):
    """A tool that agents may call through AgentGuard (database, email, ...)."""

    __tablename__ = "tools"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    description: Mapped[str] = mapped_column(String(500), default="")
    # Where AgentGuard forwards calls for this tool. "" = no address yet, so it
    # can never be called. server_default fills "" into rows that already exist.
    url: Mapped[str] = mapped_column(String(500), default="", server_default="")
    is_active: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Policy(Base):
    """One policy rule: may this agent call this tool, and with which arguments?

    The engine (app/policy.py) never sees this class: main.py turns rows
    into PolicyRule objects first, so the engine stays free of database code.
    """

    __tablename__ = "policies"

    id: Mapped[int] = mapped_column(primary_key=True)
    # ForeignKey: Postgres refuses a rule for an agent or tool that does not
    # exist. ondelete=CASCADE: deleting the agent deletes its rules too.
    # index=True: every tool call looks rules up by agent and tool.
    agent_name: Mapped[str] = mapped_column(
        String(64), ForeignKey("agents.name", ondelete="CASCADE"), index=True
    )
    tool_name: Mapped[str] = mapped_column(
        String(64), ForeignKey("tools.name", ondelete="CASCADE"), index=True
    )
    effect: Mapped[str] = mapped_column(String(16))  # "allow" or "deny"
    # The argument rules, stored as JSON: {"order_id": {"type": "string", ...}}.
    # JSONB = Postgres's binary JSON type. Each tool has different arguments,
    # so one flexible column beats one table column per possible argument.
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
