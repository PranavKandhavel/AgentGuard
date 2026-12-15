r"""The approval state machine: which status changes are legal.

This file knows nothing about HTTP or the database. It only answers:
    "may an approval go from status A to status B?"

    pending --approve--> approved --run ok--> executed
       |                         \--run err-> failed
       |--reject--> rejected
       \--timeout-> expired

rejected, expired, executed and failed are FINAL: nothing leaves them.
That is what makes "an approved call runs only once" possible: once a
row has left "approved", no code path can put it back.
"""

from datetime import timedelta
from enum import StrEnum


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    EXECUTED = "executed"
    FAILED = "failed"


# The legal moves, written as DATA, not as if-statements scattered around.
# Anything not listed here is illegal (deny by default, again).
ALLOWED_TRANSITIONS: dict[ApprovalStatus, set[ApprovalStatus]] = {
    ApprovalStatus.PENDING: {ApprovalStatus.APPROVED, ApprovalStatus.REJECTED, ApprovalStatus.EXPIRED},
    ApprovalStatus.APPROVED: {ApprovalStatus.EXECUTED, ApprovalStatus.FAILED},
    # Final states: nowhere to go.
    ApprovalStatus.REJECTED: set(),
    ApprovalStatus.EXPIRED: set(),
    ApprovalStatus.EXECUTED: set(),
    ApprovalStatus.FAILED: set(),
}

# How long a human has to decide before the request expires.
APPROVAL_LIFETIME = timedelta(hours=1)



def can_transition(current: ApprovalStatus, new: ApprovalStatus) -> bool:
    try:
        current_status = ApprovalStatus(current)
        new_status = ApprovalStatus(new)
    except (ValueError, TypeError):
        return False

    return new_status in ALLOWED_TRANSITIONS[current_status]
