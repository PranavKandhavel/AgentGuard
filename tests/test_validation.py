"""Tests for is_valid_tool_name (the function you write)."""

import pytest

from app.validation import is_valid_tool_name


@pytest.mark.parametrize("name", ["send_email", "db_query", "tool2", "a", "x" * 64])
def test_valid_names_are_allowed(name: str) -> None:
    assert is_valid_tool_name(name) is True


@pytest.mark.parametrize(
    "name",
    [
        "",                 # empty
        "x" * 65,           # too long
        "Send_Email",       # uppercase
        "send-email",       # hyphen
        "send email",       # space
        "../etc/passwd",    # path trick
        "send_email;rm",    # injection-style
        "émail",            # non-ASCII letter
    ],
)
def test_invalid_names_are_blocked(name: str) -> None:
    assert is_valid_tool_name(name) is False
