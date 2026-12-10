"""Tests for parse_bearer_token (the function YOU write in app/auth.py)."""

import pytest

from app.auth import parse_bearer_token


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Bearer ag_abc123", "ag_abc123"),
        ("bearer ag_abc123", "ag_abc123"),  # scheme name is case-insensitive
        ("BEARER ag_abc123", "ag_abc123"),
    ],
)
def test_valid_headers(header: str, expected: str) -> None:
    assert parse_bearer_token(header) == expected


@pytest.mark.parametrize(
    "header",
    [
        None,                    # no header sent at all
        "",                      # empty
        "Bearer",                # no key
        "Bearer ",               # space but no key
        "Basic ag_abc123",       # a different auth scheme
        "ag_abc123",             # key without the scheme
        "Bearer ag_abc extra",   # three parts
        "Bearerag_abc123",       # missing space
    ],
)
def test_malformed_headers(header: str | None) -> None:
    assert parse_bearer_token(header) is None
