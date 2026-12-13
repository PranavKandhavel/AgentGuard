"""Database tables, written as Python classes (SQLAlchemy models).

These are NOT the same as the Pydantic schemas in schemas.py:
  schemas.py -> shape of data going in and out over HTTP
  models.py  -> shape of data stored in the database
"""

from datetime import datetime
from typing import Any

from sqlalchemy import DDL, CheckConstraint, DateTime, ForeignKey, String, event, func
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
    # Phase 10: HOW to talk to the tool at that url.
    #   "http" -> our own simple format: POST the arguments as JSON (app/forwarder.py)
    #   "mcp"  -> the MCP protocol; the tool's name here must equal its MCP name
    # server_default "http": every tool registered before Phase 10 keeps working.
    kind: Mapped[str] = mapped_column(String(16), default="http", server_default="http")
    is_active: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Postgres itself refuses any other kind, even from code that skips our schemas.
    # (Same values as ToolKind in app/schemas.py.)
    __table_args__ = (CheckConstraint("kind IN ('http', 'mcp')", name="ck_tools_kind"),)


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


class Approval(Base):
    """One tool call that is waiting for (or got) a human decision.

    The life of a row is a state machine (see app/approvals.py):
        pending -> approved -> executed / failed
        pending -> rejected
        pending -> expired
    """

    __tablename__ = "approvals"
    # Defence in depth: even if Python code has a bug, Postgres itself
    # refuses a status that is not one of these. (Kept in step with
    # ApprovalStatus in app/approvals.py; a test checks they match.)
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired', 'executed', 'failed')",
            name="ck_approvals_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    agent_name: Mapped[str] = mapped_column(
        String(64), ForeignKey("agents.name", ondelete="CASCADE"), index=True
    )
    tool_name: Mapped[str] = mapped_column(
        String(64), ForeignKey("tools.name", ondelete="CASCADE")
    )
    # Exactly the arguments the agent sent. The human approves THESE values;
    # they are never changed afterwards.
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # index=True: the admin's list asks "WHERE status = 'pending'" all the time.
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    # Filled in once the call has run: the tool's reply, or why it failed.
    result: Mapped[Any | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # A pending request nobody looked at must not stay approvable forever.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # When a human approved or rejected it (None while pending).
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    """One entry in the append-only, hash-chained audit log.

    Rows are only ever INSERTed. A trigger in Postgres (below) refuses
    UPDATE, DELETE and TRUNCATE, and app/audit_chain.py can prove whether
    any row was changed anyway (by someone who switched the trigger off).

    No foreign keys on purpose: the log must keep "agent X did Y" even after
    agent X is deleted, and it must log attempts by agents that never existed.
    """

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Set by Python, NOT by Postgres (no server_default): the time is part of
    # the hashed data, so we must know it BEFORE we compute the hash.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actor: Mapped[str] = mapped_column(String(100))    # "agent:support_bot", "admin", "unknown"
    action: Mapped[str] = mapped_column(String(64))    # "tool_call.forwarding", "tool.activate"
    target: Mapped[str] = mapped_column(String(200))   # "refund", "approval:7"
    outcome: Mapped[str] = mapped_column(String(32))   # "ok", "denied", "failed", "intent"
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


# --- Append-only, enforced by Postgres itself (defence in depth) ---
# The SAME SQL is copied into the Alembic migration. Migrations are history:
# they must not change when this file changes later, so they keep their own copy.
# Here it is attached to the table so test databases (made with create_all) get it too.
# "%%" below: DDL() runs the text through Python's % formatting first, so a
# single % (Postgres's placeholder in RAISE) must be written twice.

AUDIT_BLOCK_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION audit_log_block_changes() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only: %% is not allowed', TG_OP;
END;
$$ LANGUAGE plpgsql
"""
# FOR EACH ROW triggers do not fire on TRUNCATE (it empties the table without
# visiting rows), so TRUNCATE gets its own statement-level trigger.
AUDIT_BLOCK_ROWS_TRIGGER_SQL = """
CREATE TRIGGER audit_log_no_update_delete
BEFORE UPDATE OR DELETE ON audit_log
FOR EACH ROW EXECUTE FUNCTION audit_log_block_changes()
"""
AUDIT_BLOCK_TRUNCATE_TRIGGER_SQL = """
CREATE TRIGGER audit_log_no_truncate
BEFORE TRUNCATE ON audit_log
FOR EACH STATEMENT EXECUTE FUNCTION audit_log_block_changes()
"""

for _sql in (AUDIT_BLOCK_FUNCTION_SQL, AUDIT_BLOCK_ROWS_TRIGGER_SQL, AUDIT_BLOCK_TRUNCATE_TRIGGER_SQL):
    event.listen(AuditLog.__table__, "after_create", DDL(_sql).execute_if(dialect="postgresql"))
