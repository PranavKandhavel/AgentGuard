"""Hosting: database URLs from Render / Neon must be switched to our driver."""

import pytest

from app.config import use_psycopg_driver


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgres://u:p@host:5432/db", "postgresql+psycopg://u:p@host:5432/db"),
        ("postgresql://u:p@host/db?sslmode=require", "postgresql+psycopg://u:p@host/db?sslmode=require"),
        ("postgresql+psycopg://u:p@127.0.0.1/db", "postgresql+psycopg://u:p@127.0.0.1/db"),  # already right
        ("sqlite:///x.db", "sqlite:///x.db"),  # not Postgres: left alone
    ],
)
def test_database_url_uses_psycopg(given: str, expected: str) -> None:
    assert use_psycopg_driver(given) == expected
