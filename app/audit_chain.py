"""The audit log's hash chain: make entries tamper-EVIDENT.

This file knows nothing about HTTP or the database. It only does:
    entry fields + previous hash + secret key -> this entry's hash
    list of entries + key -> "all fine" or "entry N is broken"

How the chain works:
    entry 1: hash1 = HMAC(key, {fields1, prev_hash: GENESIS})
    entry 2: hash2 = HMAC(key, {fields2, prev_hash: hash1})
    entry 3: hash3 = HMAC(key, {fields3, prev_hash: hash2})
Change anything in entry 1 and hash1 no longer matches; remove entry 2 and
entry 3's prev_hash points at nothing. HMAC (a hash that needs a secret key)
means someone with database access but WITHOUT the key cannot recompute
valid hashes to cover their tracks.

Limits (tests in tests/test_audit_chain.py prove each one):
  - Someone with the key AND the database can rebuild the whole chain.
  - Deleting the NEWEST entries leaves a shorter chain that still verifies.
    Catching that needs the latest hash stored somewhere else too.
"""

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

# The "previous hash" of the very first entry: 64 zeros. Like the first
# commit in Git, the first entry has no parent, so it points at a fixed value.
GENESIS_HASH = "0" * 64


@dataclass(frozen=True)
class ChainEntry:
    """One audit entry, as the chain sees it (no database types)."""

    id: int
    created_at: datetime
    actor: str        # who: "agent:support_bot", "admin", "unknown"
    action: str       # what: "tool_call.forwarding", "tool.activate", ...
    target: str       # on what: "refund", "approval:7", ...
    outcome: str      # result: "ok", "denied", "failed", "intent", ...
    details: dict[str, Any]
    prev_hash: str
    hash: str


def canonical_json(data: Any) -> str:
    """The SAME data must always give the SAME text, or its hash changes.

    {"b": 2, "a": 1} and {"a":1,"b":2} mean the same thing, so we sort the
    keys and fix the spacing. allow_nan=False: NaN is not real JSON; fail loudly.
    """
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def canonical_time(moment: datetime) -> str:
    """One fixed text form for a moment in time: UTC, with microseconds.

    Postgres may return the same instant as 10:00+00:00 or 15:30+05:30.
    Same moment, different text, different hash: so always convert to UTC.
    """
    if moment.tzinfo is None:
        raise ValueError("audit times must have a timezone")
    return moment.astimezone(timezone.utc).isoformat(timespec="microseconds")


def entry_fields(entry: ChainEntry) -> dict[str, Any]:
    """Everything about an entry that its hash protects.

    NOT the id: ids come from a Postgres sequence and can have gaps (a rolled
    back transaction uses up a number). The order is protected by prev_hash.
    """
    return {
        "created_at": canonical_time(entry.created_at),
        "actor": entry.actor,
        "action": entry.action,
        "target": entry.target,
        "outcome": entry.outcome,
        "details": entry.details,
    }


def compute_entry_hash(key: bytes, prev_hash: str, fields: dict[str, Any]) -> str:
    """HMAC-SHA256 over the entry's fields AND the previous entry's hash.

    prev_hash goes INSIDE the hashed data: that is what links the chain.
    """
    message = canonical_json({**fields, "prev_hash": prev_hash})
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest()



def verify_chain(entries: list[ChainEntry], key: bytes) -> int | None:
    """Verify the hash chain and return the first broken entry's ID."""

    expected_prev = GENESIS_HASH

    for entry in entries:
        # Check whether the entry points to the correct previous entry.
        if entry.prev_hash != expected_prev:
            return entry.id

        # Recalculate the hash using the current entry data.
        expected_hash = compute_entry_hash(
            key,
            entry.prev_hash,
            entry_fields(entry)
        )

        # Compare hashes as bytes to handle non-ASCII garbage safely.
        if not hmac.compare_digest(
            entry.hash.encode("utf-8"),
            expected_hash.encode("utf-8")
        ):
            return entry.id

        # Current entry is valid. Move to the next entry.
        expected_prev = entry.hash

    return None