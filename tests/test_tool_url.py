"""Tests for is_safe_tool_url (the function YOU write in app/validation.py)."""

import pytest

from app.validation import is_safe_tool_url


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8001/lookup_order",
        "http://localhost:8001/lookup_order",
        "https://localhost/lookup_order",
    ],
)
def test_allowed_urls(url: str) -> None:
    assert is_safe_tool_url(url) is True


@pytest.mark.parametrize(
    "url",
    [
        "",                                          # empty
        "not a url",                                 # garbage
        "ftp://127.0.0.1/file",                      # wrong scheme
        "file:///etc/passwd",                        # reads local files
        "http://evil.com/steal",                     # host not allowed
        "http://169.254.169.254/latest/meta-data/",  # cloud secret keys
        "http://127.0.0.1.evil.com/",                # looks local, is not
        "http://localhost@evil.com/",                # the trap: where does this really go?
    ],
)
def test_blocked_urls(url: str) -> None:
    assert is_safe_tool_url(url) is False
