"""Tests for the hash chain (app/audit_chain.py). No database needed.

Each test plays an attacker who changes the log in one way, and checks that
verify_chain points at the right entry. The last tests DOCUMENT the limits:
they pass because the attack is NOT detected, so nobody overclaims.
"""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from app.audit_chain import (
    GENESIS_HASH,
    ChainEntry,
    canonical_json,
    canonical_time,
    compute_entry_hash,
    entry_fields,
    verify_chain,
)

KEY = b"test_audit_key_not_secret"
WRONG_KEY = b"attacker_guessed_key"
START = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)


def make_entry(entry_id: int, prev_hash: str, key: bytes = KEY, **changes: object) -> ChainEntry:
    """A correctly hashed entry that follows prev_hash."""
    fields = {
        "id": entry_id,
        "created_at": START + timedelta(seconds=entry_id),
        "actor": "agent:support_bot",
        "action": "tool_call.forwarding",
        "target": "refund",
        "outcome": "intent",
        "details": {"amount_field": "present", "n": entry_id},
        "prev_hash": prev_hash,
        "hash": "",
    }
    fields.update(changes)
    entry = ChainEntry(**fields)
    return replace(entry, hash=compute_entry_hash(key, prev_hash, entry_fields(entry)))


def build_chain(length: int, key: bytes = KEY) -> list[ChainEntry]:
    chain: list[ChainEntry] = []
    prev = GENESIS_HASH
    for entry_id in range(1, length + 1):
        entry = make_entry(entry_id, prev, key)
        chain.append(entry)
        prev = entry.hash
    return chain


def rebuild_from(chain: list[ChainEntry], start: int, key: bytes) -> list[ChainEntry]:
    """What a clever attacker does after an edit: recompute every later hash."""
    fixed = chain[:start]
    prev = fixed[-1].hash if fixed else GENESIS_HASH
    for entry in chain[start:]:
        entry = replace(entry, prev_hash=prev)
        entry = replace(entry, hash=compute_entry_hash(key, prev, entry_fields(entry)))
        fixed.append(entry)
        prev = entry.hash
    return fixed


# --- Honest logs verify ---


def test_valid_chain_is_fine() -> None:
    assert verify_chain(build_chain(5), KEY) is None


def test_empty_chain_is_fine() -> None:
    assert verify_chain([], KEY) is None


def test_single_entry_is_fine() -> None:
    assert verify_chain(build_chain(1), KEY) is None


# --- Tampering is detected, at the right entry ---


def test_edited_outcome_is_detected() -> None:
    chain = build_chain(5)
    chain[2] = replace(chain[2], outcome="denied")  # "that call was never allowed"
    assert verify_chain(chain, KEY) == 3


def test_edited_details_are_detected() -> None:
    chain = build_chain(5)
    chain[1] = replace(chain[1], details={"amount_field": "present", "n": 999})
    assert verify_chain(chain, KEY) == 2


def test_edited_time_is_detected() -> None:
    chain = build_chain(5)
    chain[0] = replace(chain[0], created_at=chain[0].created_at - timedelta(hours=1))
    assert verify_chain(chain, KEY) == 1


def test_deleted_middle_entry_is_detected() -> None:
    chain = build_chain(5)
    del chain[2]  # entry 3 is gone; entry 4 now points at a missing parent
    assert verify_chain(chain, KEY) == 4


def test_swapped_entries_are_detected() -> None:
    chain = build_chain(5)
    chain[1], chain[2] = chain[2], chain[1]
    assert verify_chain(chain, KEY) == 3  # entry 3 now comes first, wrong parent


def test_first_entry_must_point_at_genesis() -> None:
    chain = build_chain(3)
    del chain[0]  # the OLDEST entry removed
    assert verify_chain(chain, KEY) == 2


def test_inserted_fake_entry_is_detected() -> None:
    chain = build_chain(4)
    # The attacker links the fake entry correctly, but cannot make the HMAC.
    fake = make_entry(99, chain[1].hash, key=WRONG_KEY, outcome="ok")
    chain.insert(2, fake)
    assert verify_chain(chain, KEY) == 99


def test_rebuilt_chain_without_the_key_is_detected() -> None:
    chain = build_chain(5)
    chain[1] = replace(chain[1], outcome="denied")
    forged = rebuild_from(chain, 1, WRONG_KEY)  # clever attacker, but no key
    assert verify_chain(forged, KEY) == 2


def test_garbage_hash_is_reported_not_a_crash() -> None:
    # Anyone with database access can write ANY text into the hash column,
    # including non-ASCII. Verification must name the entry, not crash.
    chain = build_chain(3)
    chain[1] = replace(chain[1], hash="é" * 64)
    assert verify_chain(chain, KEY) == 2


def test_garbage_prev_hash_is_reported_not_a_crash() -> None:
    chain = build_chain(3)
    chain[1] = replace(chain[1], prev_hash="é" * 64)
    assert verify_chain(chain, KEY) == 2


def test_wrong_key_fails_an_honest_chain() -> None:
    assert verify_chain(build_chain(3), WRONG_KEY) == 1


# --- LIMITS: these attacks are NOT detected. Documented, not hidden. ---


def test_limit_attacker_with_the_key_can_rebuild_the_chain() -> None:
    chain = build_chain(5)
    chain[1] = replace(chain[1], outcome="denied")
    forged = rebuild_from(chain, 1, KEY)
    assert verify_chain(forged, KEY) is None  # undetected: guard the key


def test_limit_deleting_the_newest_entries_is_not_detected() -> None:
    chain = build_chain(5)
    assert verify_chain(chain[:3], KEY) is None  # needs the last hash kept elsewhere


# --- Canonical forms: same meaning -> same text ---


def test_canonical_json_ignores_key_order_and_spacing() -> None:
    assert canonical_json({"b": 2, "a": 1}) == canonical_json({"a": 1, "b": 2}) == '{"a":1,"b":2}'


def test_canonical_json_refuses_nan() -> None:
    with pytest.raises(ValueError):
        canonical_json({"x": float("nan")})


def test_canonical_time_ignores_timezone_of_the_same_moment() -> None:
    india = timezone(timedelta(hours=5, minutes=30))
    assert canonical_time(START) == canonical_time(START.astimezone(india))


def test_canonical_time_refuses_naive_times() -> None:
    with pytest.raises(ValueError):
        canonical_time(datetime(2026, 12, 11, 10, 0))  # no timezone: which 10:00?


def test_hash_depends_on_previous_hash() -> None:
    fields = entry_fields(build_chain(1)[0])
    assert compute_entry_hash(KEY, GENESIS_HASH, fields) != compute_entry_hash(KEY, "1" * 64, fields)


def test_hash_depends_on_key() -> None:
    fields = entry_fields(build_chain(1)[0])
    assert compute_entry_hash(KEY, GENESIS_HASH, fields) != compute_entry_hash(WRONG_KEY, GENESIS_HASH, fields)
