"""Data masking (Phase 9): hide sensitive data in tool replies before the agent sees it.

Why: the agent is an LLM. Whatever it reads may end up in its answer to a
user, in its logs, or (through prompt injection) sent somewhere else. If the
agent never sees the full card number, it cannot leak it.

    "Card 4111 1111 1111 1111, mail bob@example.com"
 -> "Card [CARD], mail [EMAIL]"

This file knows nothing about HTTP or the database.

LIMITS (say these in an interview):
  - Only finds data with a fixed SHAPE (emails, card numbers, ...).
    It cannot find names, addresses or medical details in free text.
    That needs NLP (e.g. Microsoft Presidio + a spaCy model): a big
    dependency, and still not perfect.
  - Data split up or disguised ("bob at example dot com", "4111-1111 1111 1111"
    with odd spacing) can get through.
  - Some false positives: a 16-digit order number that happens to pass the
    Luhn check is masked as a card.
"""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


def passes_luhn(digits: str) -> bool:
    """The Luhn checksum that every real card number passes.

    From the RIGHT: double every second digit; if that gives more than 9,
    subtract 9. Add everything up. Valid if the total ends in 0.
    "4111111111111111" -> True, "4111111111111112" -> False.
    Random 16-digit numbers pass only 1 time in 10, so this removes most
    false alarms from the card pattern.
    """
    if not digits.isdigit():
        return False
    total = 0
    for position, char in enumerate(reversed(digits)):
        digit = int(char)
        if position % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _is_card(match_text: str) -> bool:
    digits = re.sub(r"[ -]", "", match_text)
    return 13 <= len(digits) <= 19 and passes_luhn(digits)


@dataclass(frozen=True)
class Detector:
    """One kind of sensitive data: a pattern, and optionally an extra check."""

    label: str
    pattern: re.Pattern[str]
    # Extra check on each match (e.g. Luhn). None = every match counts.
    confirm: Callable[[str], bool] | None = None


# ORDER MATTERS: earlier detectors run first and their [LABEL] text cannot be
# matched again. Secrets first, phone last (its pattern is the loosest).
DETECTORS: list[Detector] = [
    Detector(
        "SECRET",
        # Our own agent keys, OpenAI-style keys, AWS access key ids.
        re.compile(r"\b(?:ag_[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16})"),
    ),
    Detector("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    # 13-19 digits, optionally split by spaces or dashes, then Luhn-checked.
    Detector("CARD", re.compile(r"\b(?:\d[ -]?){12,18}\d\b"), confirm=_is_card),
    # US social security number: 123-45-6789.
    Detector("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    Detector(
        "PHONE",
        # Either +<8-15 digits>, or groups split by space/dot/dash:
        # "+91 98765 43210", "(555) 123-4567", "555-123-4567".
        # Separators are REQUIRED in the second form, so plain numbers like
        # amounts or ids are not masked.
        # The look-arounds at both ends refuse a match that is only PART of a
        # longer digit group run, e.g. 3 of the 4 groups in "4111 1111 1111 1112"
        # (a non-card that failed Luhn must not be half-masked as a phone).
        re.compile(
            r"(?<![\w+])(?<!\d[ .-])"
            r"(?:\+\d{8,15}"                                          # +919876543210
            r"|\+\d{1,3}[ .-]?\d{2,5}[ .-]\d{3,5}(?:[ .-]\d{3,5})?"   # +91 98765 43210
            r"|(?:\(\d{2,5}\)|\d{2,5})[ .-]\d{3,5}[ .-]\d{3,5})"      # (555) 123-4567"
            r"(?!\w)(?![ .-]\d)"
        ),
    ),
]


def mask_text(text: str) -> tuple[str, Counter[str]]:
    """Replace every sensitive match in text with [LABEL]. Also return the counts."""
    found: Counter[str] = Counter()
    for detector in DETECTORS:

        def replace(match: re.Match[str], detector: Detector = detector) -> str:
            if detector.confirm is not None and not detector.confirm(match.group()):
                return match.group()  # looked like one, but is not: keep it
            found[detector.label] += 1
            return f"[{detector.label}]"

        text = detector.pattern.sub(replace, text)
    return text, found


def _mask(value: Any, found: Counter[str]) -> Any:
    """Walk any JSON value (dicts, lists, strings, numbers) and mask its strings."""
    if isinstance(value, str):
        masked, counts = mask_text(value)
        found.update(counts)
        return masked
    if isinstance(value, dict):
        # Only values are masked. Keys are field NAMES chosen by the tool ("email").
        return {key: _mask(item, found) for key, item in value.items()}
    if isinstance(value, list):
        return [_mask(item, found) for item in value]
    if isinstance(value, int) and not isinstance(value, bool) and _is_card(str(value)):
        # A card number sent as a JSON number, not a string.
        found["CARD"] += 1
        return "[CARD]"
    return value  # other numbers, true/false, null: nothing to hide


def mask_data(value: Any) -> tuple[Any, dict[str, int]]:
    """Mask a whole tool reply. Returns (masked copy, {"EMAIL": 2, ...}).

    The original is not changed. The counts go in the audit log and the reply,
    so everyone can see THAT something was hidden, but not WHAT.
    """
    found: Counter[str] = Counter()
    masked = _mask(value, found)
    return masked, dict(found)
