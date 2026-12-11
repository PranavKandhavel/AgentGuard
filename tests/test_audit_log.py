"""Tests for the audit log in Postgres (app/audit.py + the append-only trigger)."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.audit import append_event, load_chain, record_event, verify_log
from app.audit_chain import GENESIS_HASH
from app.db import Base
from tests.conftest import TEST_AUDIT_KEY

KEY = TEST_AUDIT_KEY


@pytest.fixture
def make_session(test_engine) -> Iterator[sessionmaker[Session]]:
    """Fresh, empty tables (trigger included), and a way to open sessions."""
    Base.metadata.drop_all(test_engine)
    Base.metadata.create_all(test_engine)
    yield sessionmaker(bind=test_engine)


def add_events(session: Session, count: int) -> None:
    for n in range(count):
        record_event(session, KEY, "agent:support_bot", "tool_call.forwarding", "refund", "intent", {"n": n})


def attacker_sql(session: Session, sql: str) -> None:
    """Someone with full database rights: switch the trigger off, change data, switch it on."""
    session.execute(text("ALTER TABLE audit_log DISABLE TRIGGER USER"))
    session.execute(text(sql))
    session.execute(text("ALTER TABLE audit_log ENABLE TRIGGER USER"))
    session.commit()


# --- Honest entries survive the trip through Postgres ---


def test_entries_read_back_from_postgres_verify(make_session) -> None:
    # The real test of canonical_time and canonical_json: time zones and
    # JSONB key order coming back from Postgres must not break the hashes.
    with make_session() as session:
        add_events(session, 5)
        session.execute(text("SET TIME ZONE 'Asia/Kolkata'"))  # times now come back as +05:30
        assert verify_log(session, KEY) is None


def test_empty_log_verifies(make_session) -> None:
    with make_session() as session:
        assert verify_log(session, KEY) is None


def test_entries_are_linked(make_session) -> None:
    with make_session() as session:
        add_events(session, 3)
        chain = load_chain(session)
        assert chain[0].prev_hash == GENESIS_HASH
        assert chain[1].prev_hash == chain[0].hash
        assert chain[2].prev_hash == chain[1].hash


def test_rolled_back_entry_disappears_and_chain_stays_valid(make_session) -> None:
    # Same transaction as the change: if the change is undone, so is its entry.
    with make_session() as session:
        add_events(session, 2)
        append_event(session, KEY, "admin", "tool.activate", "refund", "succeeded")
        session.rollback()
        add_events(session, 1)  # the next entry links to entry 2, not the rolled-back one
        assert len(load_chain(session)) == 3
        assert verify_log(session, KEY) is None


# --- The trigger: Postgres itself refuses changes ---


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE audit_log SET outcome = 'denied'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
    ],
)
def test_trigger_blocks_changes(make_session, sql: str) -> None:
    with make_session() as session:
        add_events(session, 2)
        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(text(sql))
        session.rollback()
        assert len(load_chain(session)) == 2


# --- Attacker with database rights: the trigger is off, the chain still catches it ---


def test_tampered_outcome_is_detected(make_session) -> None:
    with make_session() as session:
        add_events(session, 4)
        second = load_chain(session)[1].id
        attacker_sql(session, f"UPDATE audit_log SET outcome = 'denied' WHERE id = {second}")
        assert verify_log(session, KEY) == second


def test_tampered_details_are_detected(make_session) -> None:
    with make_session() as session:
        add_events(session, 4)
        third = load_chain(session)[2].id
        attacker_sql(session, f"""UPDATE audit_log SET details = '{{"n": 99}}' WHERE id = {third}""")
        assert verify_log(session, KEY) == third


def test_deleted_entry_is_detected(make_session) -> None:
    with make_session() as session:
        add_events(session, 4)
        ids = [e.id for e in load_chain(session)]
        attacker_sql(session, f"DELETE FROM audit_log WHERE id = {ids[1]}")
        assert verify_log(session, KEY) == ids[2]


def test_wrong_key_reports_the_first_entry(make_session) -> None:
    with make_session() as session:
        add_events(session, 2)
        assert verify_log(session, "some_other_key") == load_chain(session)[0].id


# --- The lock: parallel appends never split the chain ---


def test_parallel_appends_keep_one_unbroken_chain(make_session) -> None:
    def append_one(n: int) -> None:
        with make_session() as session:  # each thread = its own request, own connection
            record_event(session, KEY, f"agent:bot_{n}", "tool_call.forwarding", "refund", "intent")

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(append_one, range(20)))

    with make_session() as session:
        chain = load_chain(session)
        assert len(chain) == 20
        # Without the lock, two entries would share the same prev_hash (a fork).
        assert len({e.prev_hash for e in chain}) == 20
        assert verify_log(session, KEY) is None
