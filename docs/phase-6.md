# Phase 6: Approval workflow

Done when: an approved call runs only once. (Met: `test_ten_parallel_approves_run_the_tool_exactly_once`
passes. In the live demo, five simultaneous approves gave `[409, 409, 409, 200, 409]` and the
fake tool's refund counter rose by exactly 1. 230 tests pass.)

## What was built

- **Engine** (`app/policy.py`): a third rule effect, `require_approval`. `Decision`
  now holds a 3-way `Outcome` (`allow`, `deny`, `needs_approval`) instead of
  `allowed: bool`. Order: deny > require_approval > allow > deny by default.
- **State machine** (`app/approvals.py`): `ApprovalStatus` (6 statuses) and
  `ALLOWED_TRANSITIONS`, the legal moves written as data.
- `can_transition` (written by me): is a move from status A to status B legal?
- **`approvals` table** (Alembic migration `ae423cebb45c`): agent, tool, the exact
  arguments, status, result, error, created_at, expires_at, decided_at. A Postgres
  CHECK constraint allows only the 6 statuses.
- **Endpoints**:
  - `POST /tool-calls`: if a human must decide, save a pending approval and reply
    **202** with `approval_id`. The tool is not called.
  - `GET /approvals?status=pending` (admin): the waiting list.
  - `POST /approvals/{id}/approve` (admin): run the call now, once; reply with the result.
  - `POST /approvals/{id}/reject` (admin): it never runs.
  - `GET /approvals/{id}` (agent): check on your OWN request; someone else's gives 404.
- **Fake refund tool**: `POST /refund` in `fake_tools/orders.py`, with a counter
  of refunds actually done.
- **Demo**: `scripts/demo_approval.py`.
- **Tests**: `tests/test_approvals.py` (state machine) and
  `tests/test_approval_flow.py` (17 tests, including the concurrency test).

```
pending --approve--> approved --run ok--> executed
   |                         \--run err-> failed
   |--reject--> rejected
   \--timeout-> expired        (rejected/expired/executed/failed are final)
```

## Key concepts

- **State machine**: a request is in exactly one state, and only listed moves
  are legal. Final states map to `set()`, so nothing can leave them. That is
  deny by default applied to state changes.
- **Race condition**: two requests read "pending" at the same moment, both
  decide to run, and the tool runs twice. Reading first and changing later
  leaves a gap between the check and the change.
- **Atomic conditional update** (`_move` in `app/main.py`):
  `UPDATE approvals SET status='approved' WHERE id=? AND status='pending'`.
  The check and the change are one statement. Postgres locks the row while
  updating it, so the second request waits, then finds 0 matching rows.
  `rowcount == 1` means "I won". I proved the test can fail: without
  `AND status = current`, all 10 parallel approves got 200 and the tool ran 10 times.
- **Idempotency**: repeating "approve" never repeats the refund. Retries are safe.
- **At most once vs at least once**: if the tool fails after approval, we mark
  the row `failed` and do NOT retry, because we cannot know whether the refund
  already happened. A human decides. For money and email, "maybe not at all"
  is better than "maybe twice".
- **Check at run time, not only at request time**: approval may come an hour
  later. The agent, the tool and the policy are checked again just before the
  call runs; if a deny rule was added meanwhile, the call fails.
- **202 Accepted**: "I received it, but it has not happened yet." The agent
  asks again later (this is called polling).
- **Defence in depth**: the Python state machine AND a Postgres CHECK constraint.
  A bug in one is caught by the other.

## Decisions

- **Approve runs the call immediately**, instead of the agent calling a separate
  `/execute` endpoint. That is simpler for the agent and leaves one race to guard, not two.
- **A second approve gets 409**, not a replay of the result. An admin who sees
  409 knows someone else already decided. The result can be read with GET.
- **3-way Outcome enum**, not two booleans: two booleans could say
  "allowed AND needs approval", which makes no sense.
- **Conditional UPDATE instead of `SELECT ... FOR UPDATE`**: both are correct;
  one statement leaves less to get wrong than holding a lock across Python code.
- **CHECK constraint instead of a Postgres ENUM type**: adding a status later
  is a simple migration.
- **Lazy expiry**: pending rows past `expires_at` are marked expired whenever
  approvals are read or decided. No background job needed. The approve UPDATE
  also checks `expires_at > now`, so a request cannot expire between two checks.
- **404, not 403, for another agent's approval**: a 403 would confirm that the id exists.

## Limits

- Approval is only as good as the human. If humans are flooded with requests,
  they click "approve" without reading (approval fatigue).
- If AgentGuard crashes while the tool is running, the row stays `approved`
  forever. A human must check the tool to see whether the call happened.
- One admin key, so we cannot record WHICH human approved (Phase 7: audit).
- The approver sees only the arguments, not context (for example whether
  order A101 really belongs to the customer).
- Expiry is lazy: an old row only shows `expired` once someone reads approvals.
- The agent must poll; there is no push notification when a decision is made.
- `refunds_done` in the fake tool is in memory and resets when the tool restarts.

## Problems met

- Docker Desktop was off again. It is installed under
  `%LOCALAPPDATA%\Programs\DockerDesktop`, not `C:\Program Files`.
- Step 1 quiz: I mixed up `extra="forbid"` (checks the RULES an admin writes)
  with `check_arguments` (checks the CALLS an agent sends).

## My notes

