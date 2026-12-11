# Phase 7: Audit log

Done when: tampering is detected. (Met: in `scripts/demo_audit.py` a plain
UPDATE was refused by Postgres, and an edit made with the trigger switched
off was reported as `first_bad_id=8`, the exact entry. 282 tests pass.)

## What was built

- `app/audit_chain.py`: the hash chain, with no database or HTTP code.
  `canonical_json`, `canonical_time`, `entry_fields`, `compute_entry_hash`
  (HMAC-SHA256 over the fields + the previous hash), `GENESIS_HASH`.
- `verify_chain` (written by me): walks the chain and returns the id of the
  first broken entry, or None. Review found a crash on non-ASCII garbage
  (`compare_digest` needs ASCII `str`); I fixed it by comparing bytes, and
  using `!=` for `prev_hash`, which is not secret.
- `audit_log` table + migration `694a4f9f062d`. Two Postgres triggers make it
  append-only: one refuses UPDATE and DELETE, one refuses TRUNCATE. I added
  the trigger SQL to the migration by hand, because autogenerate cannot see
  triggers.
- `AUDIT_KEY` in `.env`: the HMAC key. Required, with no default.
- `app/audit.py`: `append_event` (takes the advisory lock, links to the last
  hash, does not commit), `record_event`, `verify_report`, and `Auditor`
  (one per request; database errors become `AuditError`).
- Every important event is logged (see the table below).
- `GET /audit?limit=N` and `GET /audit/verify?known_hash=...` (admin only).
- `scripts/demo_audit.py`: the tamper demo.
- Tests: `test_audit_chain.py` (22, no database), `test_audit_log.py` (12),
  `test_audit_events.py` (18).

### What is logged

| Action | When | Outcome |
|---|---|---|
| `auth.failed` | 401, or 403 for an inactive agent, on any endpoint | failed / denied |
| `token.issued` | before the JWT is handed out | ok |
| `tool_call.denied` | the tool check or the policy check says no | denied (+ reason) |
| `tool_call.parked` | needs approval; saved together with the approval row | pending |
| `tool_call.forwarding` | **before** forwarding, committed first | intent |
| `tool_call.completed` | after forwarding, with `intent_id` | ok / error (+ status code) |
| `agent.register`, `tool.register`, `agent.activate`, `tool.activate`, `policy.create`, `policy.delete` | admin actions; saved together with the change | succeeded / failed (+ reason) |
| `approval.approve`, `approval.reject` | the human decision, saved together with the status change | succeeded / failed |
| `approval.executed`, `approval.failed` | after an approved call runs (actor `system`) | ok / error / failed |
| `approval.expired` | lazy expiry (actor `system`) | expired |

Never logged: API keys, the admin key, JWTs, argument **values**.

## Key concepts

- **Audit log vs debug log**: an audit log proves *who did what, when, with
  what result*. It is append-only and is kept forever.
- **Hash chain**: each entry's hash covers its own data **and the previous
  entry's hash**. Edit one entry and its hash no longer matches. Delete one
  and the next entry points at a parent that is not there.
- **HMAC instead of a plain hash**: an attacker who edits an entry could
  recompute every later plain hash. Without `AUDIT_KEY` they cannot make
  valid HMACs.
- **Canonical forms**: the same meaning must give the same bytes. JSON keys
  are sorted with fixed spacing; times are converted to UTC with
  microseconds. Otherwise an honest log would "fail". The test switches
  Postgres to `Asia/Kolkata` time to prove this works.
- **Tamper-evident, not tamper-proof**: the trigger *prevents* edits by
  anyone who cannot switch it off; the chain *detects* edits by those who can.
- **Advisory lock**: a lock on a *name* (7001), not on a row, so it works even
  on an empty table. The `xact` version is released at commit. Without it,
  20 parallel writes gave only 6-10 different `prev_hash` values (the chain
  split into a tree).
- **Intent vs result** (my improvement 1): a tool is outside our database and
  cannot be rolled back, so the intent is committed **before** the call and
  the result after. An intent with no result = "we don't know how it ended".
- **Same transaction for our own changes** (my improvement 2, refined): an
  admin change and its audit entry are committed together, so the log cannot
  claim a change that failed, and a change cannot exist without its entry.
  Failed attempts get their own `failed` entry.
- **Fail closed on logging**: if the intent (or an admin action's entry)
  cannot be written → 503, and nothing happens.
- **Lock ordering**: the audit write is always the last statement before a
  commit, so every transaction takes row locks first and the audit lock last.
  The same order everywhere means two transactions never deadlock.

## Decisions

- HMAC-SHA256 from the standard library, so no new dependency.
- The id is not hashed: Postgres ids can have gaps. Order is protected by `prev_hash`.
- No foreign keys on `audit_log`: entries must survive deleted agents and
  must also record callers that never existed.
- An advisory lock instead of `SELECT ... FOR UPDATE` on the newest row:
  there is no row to lock when the table is empty.
- The migration keeps its own copy of the trigger SQL: migrations are history.
- `DDL()` needs `%%` for a literal `%` (it runs Python formatting first).
- If writing the RESULT fails after the tool already acted: still answer the
  agent and log an error to the console. Failing the request would not undo
  the tool, and the agent might retry (a second refund).
- `GET /audit/verify` is not logged itself, otherwise `last_hash` would change
  every time you check.
- `known_hash`: save `last_hash` OUTSIDE the database. Passing it back later
  catches deleted newest entries, which the chain alone cannot see.

## Limits

- Someone with `AUDIT_KEY` **and** database owner rights can rebuild the whole
  chain undetected (`test_limit_attacker_with_the_key_can_rebuild_the_chain`).
- Deleting the newest entries is only caught if a `known_hash` was saved
  elsewhere (`test_limit_deleting_the_newest_entries_is_not_detected`).
- The key and the database live on the same machine. Real systems send the
  log or its latest hash to a separate system (another server, write-once storage).
- One shared admin key: the log says `admin`, not which person.
- Every audited write waits for one global lock. Fine at our scale, but a bottleneck under load.
- **New risk**: each failed login writes a row and takes the lock, so a flood
  of bad keys slows everyone down. Rate limits come in Phase 8.
- Verification loads the whole log into memory; a big log needs checking in chunks.
- Argument values are not logged, so the log cannot answer "refund of how much?"
  for allowed calls. The approvals table keeps the values for approved calls.
- If the server crashes between the intent and the result, the intent stays
  without a result. That is the honest answer, but nothing alerts anyone yet.

## Problems met

- `DDL()` read `%` in `RAISE EXCEPTION '... % ...'` as a Python format code
  (`TypeError: %i format`). Fixed by writing `%%`.
- `verify_chain` crashed on non-ASCII text in the hash column (fixed by me, see above).
- Autogenerate left the triggers out of the migration: always read migrations.

## Owed (speedrun, to do later)

- Step 2 questions (append vs record, trigger vs chain, lock until commit).
- Step 3 questions and the Phase 7 quiz.
- My review of the Step 3 code.

## My notes

