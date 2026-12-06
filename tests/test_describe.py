"""Tests for describe_tool_call (the function you write)."""

import pytest

from app.validation import describe_tool_call


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (0, "demo_agent -> send_email (0 arguments)"),
        (1, "demo_agent -> send_email (1 argument)"),
        (2, "demo_agent -> send_email (2 arguments)"),
    ],
)
def test_describe_tool_call(count: int, expected: str) -> None:
    assert describe_tool_call("demo_agent", "send_email", count) == expected
