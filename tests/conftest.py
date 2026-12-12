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

from app.config import Settings, get_settings
from app.db import Base, get_session
from app.limits import redis_client
from app.main import app

REAL_URL = make_url(get_settings().database_url)
TEST_URL = REAL_URL.set(database=f"{REAL_URL.database}_test")

# A FAKE admin key used only in tests (never the real one from .env).
TEST_ADMIN_KEY = "test_admin_key_not_secret"
# A FAKE JWT secret used only in tests (32+ chars, as HS256 needs).
TEST_JWT_SECRET = "test_jwt_secret_not_secret_0123456789"
# A FAKE audit HMAC key used only in tests.
TEST_AUDIT_KEY = "test_audit_key_not_secret_0123456789"
# Headers to send on admin endpoints: client.post("/agents", ..., headers=ADMIN)
ADMIN = {"Authorization": f"Bearer {TEST_ADMIN_KEY}"}
# Redis has 16 numbered databases (0-15). The app uses 0, tests use 15,
# so emptying the test counters can never touch real ones.
TEST_REDIS_URL = get_settings().redis_url.rsplit("/", 1)[0] + "/15"


def get_test_settings() -> Settings:
    """The real settings, but with the fake secrets swapped in."""
    return get_settings().model_copy(
        update={
            "admin_api_key": TEST_ADMIN_KEY,
            "jwt_secret": TEST_JWT_SECRET,
            "audit_key": TEST_AUDIT_KEY,
            "redis_url": TEST_REDIS_URL,
        }
    )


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
    # Same for Redis: no rate-limit counters left over from another test.
    redis_client(TEST_REDIS_URL).flushdb()
    TestSession = sessionmaker(bind=test_engine)

    def get_test_session() -> Iterator[Session]:
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    # Swap the real get_session for the test one, only during this test.
    app.dependency_overrides[get_session] = get_test_session
    app.dependency_overrides[get_settings] = get_test_settings
    yield TestClient(app)
    app.dependency_overrides.clear()
