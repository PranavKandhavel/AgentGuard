"""Writing to and checking the audit log (the database side).

app/audit_chain.py does the hashing and knows nothing about the database.
This file connects it to the audit_log table:
    append_event()  add one entry to the chain (inside the caller's transaction)
    record_event()  append_event() + commit, for events with no other change
    verify_log()    load the whole chain and check it
    Auditor         the above, bound to one request; turns DB errors into AuditError

The rule everywhere: an audit write is the LAST statement before a commit.
So every transaction takes row locks first and the audit lock last, in the
same order, and two transactions can never wait for each other forever.
"""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit_chain import GENESIS_HASH, ChainEntry, compute_entry_hash, entry_fields, verify_chain
from app.models import AuditLog

# Any fixed number works: it names "the audit log lock". Every append asks
# Postgres for lock 7001, so appends happen strictly one at a time.
AUDIT_LOCK_ID = 7001


def _to_chain_entry(row: AuditLog) -> ChainEntry:
    """Database row -> the plain object the chain code understands."""
    return ChainEntry(
        id=row.id,
        created_at=row.created_at,
        actor=row.actor,
        action=row.action,
        target=row.target,
        outcome=row.outcome,
        details=row.details,
        prev_hash=row.prev_hash,
        hash=row.hash,
    )


def append_event(
    session: Session,
    key: str,
    actor: str,
    action: str,
    target: str,
    outcome: str,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Add one entry to the end of the chain. Does NOT commit.

    The caller commits, so the entry is saved together with the change it
    describes (both or neither). A rollback also removes the entry.

    Never put secrets or argument VALUES in details: the log is kept forever.
    """
    # 1. Take the audit lock. A second append WAITS here until we commit or
    #    roll back, so two appends can never read the same "last hash" and
    #    split the chain in two. xact = released automatically at commit/rollback.
    session.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": AUDIT_LOCK_ID})

    # 2. The newest entry's hash is our prev_hash (64 zeros for the first entry).
    last_hash = session.scalars(select(AuditLog.hash).order_by(AuditLog.id.desc()).limit(1)).first()
    prev_hash = last_hash or GENESIS_HASH

    # 3. Build the row, hash it, add it.
    row = AuditLog(
        created_at=datetime.now(timezone.utc),
        actor=actor,
        action=action,
        target=target,
        outcome=outcome,
        details=details or {},
        prev_hash=prev_hash,
        hash="",
    )
    row.hash = compute_entry_hash(key.encode("utf-8"), prev_hash, entry_fields(_to_chain_entry(row)))
    session.add(row)
    session.flush()  # send the INSERT now (still inside the transaction): fills in row.id
    return row


def record_event(session: Session, key: str, actor: str, action: str, target: str, outcome: str,
                 details: dict[str, Any] | None = None) -> AuditLog:
    """append_event() and commit at once: for events that change nothing else
    (a failed login, a denied call)."""
    row = append_event(session, key, actor, action, target, outcome, details)
    session.commit()
    return row


def load_chain(session: Session) -> list[ChainEntry]:
    """Every entry, oldest first (ids grow in chain order: appends are locked)."""
    rows = session.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    return [_to_chain_entry(r) for r in rows]


def verify_log(session: Session, key: str) -> int | None:
    """None if the whole log is intact, else the id of the first bad entry."""
    return verify_chain(load_chain(session), key.encode("utf-8"))


def verify_report(session: Session, key: str, known_hash: str | None = None) -> dict[str, Any]:
    """Check the log and explain the result in words.

    known_hash: a hash the admin saved EARLIER (from last_hash). If it is gone,
    the newest entries were deleted: the one attack the chain alone cannot see.
    """
    chain = load_chain(session)
    first_bad_id = verify_chain(chain, key.encode("utf-8"))
    problem = None
    if first_bad_id is not None:
        problem = f"entry {first_bad_id} was changed, removed or inserted"
    elif known_hash is not None and known_hash != GENESIS_HASH and all(e.hash != known_hash for e in chain):
        problem = "a hash saved earlier is missing: the log was cut short or replaced"
    return {
        "intact": problem is None,
        "entries": len(chain),
        "first_bad_id": first_bad_id,
        "last_hash": chain[-1].hash if chain else GENESIS_HASH,
        "problem": problem,
    }


class AuditError(Exception):
    """The audit log could not be written. The action must not go ahead (503)."""


class Auditor:
    """The audit log for ONE request: its session and the HMAC key.

    add()    = append, do not commit (the caller commits it with its change)
    record() = append and commit (an event with no other change)
    Any database error becomes AuditError, after a rollback.
    """

    def __init__(self, session: Session, key: str) -> None:
        self.session = session
        self.key = key

    def add(self, actor: str, action: str, target: str, outcome: str,
            details: dict[str, Any] | None = None) -> AuditLog:
        try:
            return append_event(self.session, self.key, actor, action, target, outcome, details)
        except SQLAlchemyError as exc:
            self.session.rollback()
            raise AuditError("audit log unavailable") from exc

    def record(self, actor: str, action: str, target: str, outcome: str,
               details: dict[str, Any] | None = None) -> AuditLog:
        row = self.add(actor, action, target, outcome, details)
        try:
            self.session.commit()
        except SQLAlchemyError as exc:
            self.session.rollback()
            raise AuditError("audit log unavailable") from exc
        return row
