"""Tests for app/masking.py (no database, no HTTP).

Card numbers used here are the well-known TEST numbers from card networks
(4111 1111 1111 1111 etc.): fake data only.
"""

import pytest

from app.masking import mask_data, mask_text, passes_luhn


# --- Luhn ---


@pytest.mark.parametrize("number", ["4111111111111111", "5555555555554444", "378282246310005", "79927398713"])
def test_luhn_accepts_valid_numbers(number: str) -> None:
    assert passes_luhn(number)


@pytest.mark.parametrize("number", ["4111111111111112", "1234567812345678", "79927398710", "", "41x1"])
def test_luhn_rejects_invalid_numbers(number: str) -> None:
    assert not passes_luhn(number)


# --- Masked (true positives) ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("mail bob@example.com now", "mail [EMAIL] now"),
        ("card 4111 1111 1111 1111.", "card [CARD]."),
        ("card 4111-1111-1111-1111", "card [CARD]"),
        ("card 5555555555554444", "card [CARD]"),
        ("ssn 123-45-6789", "ssn [SSN]"),
        ("call +919876543210", "call [PHONE]"),
        ("call +91 98765 43210", "call [PHONE]"),
        ("call (555) 123-4567", "call [PHONE]"),
        ("call 555-123-4567", "call [PHONE]"),
        ("key ag_abcdefghijklmnopqrstuvwxyz123", "key [SECRET]"),
        ("key sk-abcdefghijklmnopqrstuvwx", "key [SECRET]"),
        ("aws AKIAABCDEFGHIJKLMNOP", "aws [SECRET]"),
    ],
)
def test_sensitive_data_is_masked(text: str, expected: str) -> None:
    masked, _ = mask_text(text)
    assert masked == expected


# --- Left alone (no false positives) ---


@pytest.mark.parametrize(
    "text",
    [
        "order A100 shipped",
        "amount 1234567890",            # plain number, no separators: not a phone
        "card 4111 1111 1111 1112",      # fails Luhn: not a real card number
        "date 2026-12-12T10:00:00Z",
        "version 1.2.3",
        "price 49.99 USD",
        "bob at example dot com",        # (also a LIMIT: disguised data gets through)
    ],
)
def test_normal_text_is_not_masked(text: str) -> None:
    masked, found = mask_text(text)
    assert masked == text
    assert not found


def test_counts_are_returned() -> None:
    _, found = mask_text("a@x.com, b@y.org, 4111111111111111")
    assert found == {"EMAIL": 2, "CARD": 1}


# --- Whole JSON replies ---


def test_nested_json_is_masked_and_keys_are_kept() -> None:
    reply = {
        "order_id": "A100",
        "customer": {"email": "bob@example.com", "phones": ["+919876543210"]},
        "card_on_file": 4111111111111111,  # a card number sent as a JSON number
        "count": 3,
        "paid": True,
        "note": None,
    }
    masked, found = mask_data(reply)
    assert masked == {
        "order_id": "A100",
        "customer": {"email": "[EMAIL]", "phones": ["[PHONE]"]},
        "card_on_file": "[CARD]",
        "count": 3,
        "paid": True,
        "note": None,
    }
    assert found == {"EMAIL": 1, "PHONE": 1, "CARD": 1}


def test_original_reply_is_not_changed() -> None:
    reply = {"email": "bob@example.com"}
    mask_data(reply)
    assert reply == {"email": "bob@example.com"}


def test_nothing_to_mask_gives_empty_counts() -> None:
    assert mask_data({"status": "shipped"}) == ({"status": "shipped"}, {})
