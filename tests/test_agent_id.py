"""Tests for is_valid_agent_id (the function YOU write in app/validation.py)."""

import pytest

from app.validation import is_valid_agent_id


@pytest.mark.parametrize(
    "agent_id",
    [
        "demo_agent",
        "bot-2",
        "abc",          # shortest allowed (3)
        "a" * 64,       # longest allowed (64)
        "email_bot-v2",
    ],
)
def test_valid_agent_ids_are_allowed(agent_id: str) -> None:
    assert is_valid_agent_id(agent_id) is True


@pytest.mark.parametrize(
    "agent_id",
    [
        "",                 # empty
        "ab",               # too short
        "a" * 65,           # too long
        "2bot",             # starts with a digit
        "_bot",             # starts with underscore
        "-bot",             # starts with hyphen
        "Bot",              # uppercase
        "demo agent",       # space
        "bot\nFAKE LOG",    # newline (log injection)
        "bot;drop",         # semicolon
        "bötchen",          # non-ASCII letter
    ],
)
def test_invalid_agent_ids_are_blocked(agent_id: str) -> None:
    assert is_valid_agent_id(agent_id) is False
