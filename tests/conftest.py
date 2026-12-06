"""Shared test setup. pytest loads this file automatically.

Endpoint tests use a SEPARATE database (agentguard_test), so running the
tests can never touch the real data in the agentguard database.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db import Base, get_session
from app.main import app

REAL_URL = make_url(get_settings().database_url)
TEST_URL = REAL_URL.set(database=f"{REAL_URL.database}_test")


def _create_test_database_if_missing() -> None:
    """CREATE DATABASE cannot run inside a transaction, hence AUTOCOMMIT."""
    admin = create_engine(REAL_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": TEST_URL.database},
        )
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{TEST_URL.database}"'))
    admin.dispose()


@pytest.fixture(scope="session")
def test_engine():
    """One engine for the whole test run, pointing at the test database."""
    _create_test_database_if_missing()
    engine = create_engine(TEST_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def client(test_engine) -> Iterator[TestClient]:
    """A TestClient whose endpoints talk to a fresh, empty test database."""
    # Start every test from empty tables, so tests cannot affect each other.
    Base.metadata.drop_all(test_engine)
    Base.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    def get_test_session() -> Iterator[Session]:
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    # Swap the real get_session for the test one, only during this test.
    app.dependency_overrides[get_session] = get_test_session
    yield TestClient(app)
    app.dependency_overrides.clear()
