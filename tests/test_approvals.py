"""Tests for the approval state machine (app/approvals.py). No database needed."""

import pytest

from app.approvals import ALLOWED_TRANSITIONS, ApprovalStatus, can_transition
from app.models import Approval


# --- can_transition: YOUR FUNCTION. Allowed and blocked cases. ---


@pytest.mark.parametrize(
    ("current", "new", "expected"),
    [
        # the legal moves
        ("pending", "approved", True),
        ("pending", "rejected", True),
        ("pending", "expired", True),
        ("approved", "executed", True),
        ("approved", "failed", True),
        # skipping the human
        ("pending", "executed", False),
        # running twice: the core of Phase 6
        ("executed", "approved", False),
        ("executed", "executed", False),
        ("approved", "approved", False),
        # going backwards
        ("approved", "pending", False),
        # final states stay final
        ("rejected", "approved", False),
        ("expired", "approved", False),
        ("failed", "approved", False),
        # same state is not a move
        ("pending", "pending", False),
        # unknown statuses: False, not an exception
        ("banana", "approved", False),
        ("pending", "banana", False),
        ("", "", False),
    ],
)
def test_can_transition(current: str, new: str, expected: bool) -> None:
    assert can_transition(current, new) is expected


# --- The map itself ---


def test_every_status_is_in_the_map() -> None:
    # A status missing from the map would be a hole in the state machine.
    assert set(ALLOWED_TRANSITIONS) == set(ApprovalStatus)


def test_database_check_matches_the_enum() -> None:
    # The CHECK constraint in models.py must list exactly the enum's values.
    check = next(c for c in Approval.__table__.constraints if c.name == "ck_approvals_status")
    for status in ApprovalStatus:
        assert f"'{status.value}'" in str(check.sqltext)
    assert str(check.sqltext).count("'") == 2 * len(ApprovalStatus)
