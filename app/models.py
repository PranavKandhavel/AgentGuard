"""Database tables, written as Python classes (SQLAlchemy models).

These are NOT the same as the Pydantic schemas in schemas.py:
  schemas.py -> shape of data going in and out over HTTP
  models.py  -> shape of data stored in the database
"""

from datetime import datetime

from sqlalchemy import DateTime, String, func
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
