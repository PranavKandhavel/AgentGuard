# Phase 5: Policy engine

Done when: allow and block work. (Met: the demo shows one allowed call and
two calls blocked by policy; 187 tests pass.)

## What was built

- `app/policy.py`: the engine. A pure function
  `decide(agent, tool, arguments, rules) -> Decision(allowed, reason)`
  with no database or HTTP code in it.
- Rule shapes as Pydantic models: `PolicyRule` (agent, tool, effect,
  arguments) and `ArgumentRule` (type, required, max_length, pattern,
  min_value, max_value, allowed_values). Bad rules are rejected when created.
- `check_argument` (written by me): checks one value against one
  `ArgumentRule`.
- `policies` table (Alembic migration `0a477ad1d761`): agent_name and
  tool_name are foreign keys with ON DELETE CASCADE; argument rules are JSONB.
- Admin-only endpoints: `POST /policies`, `GET /policies`,
  `DELETE /policies/{id}`.
- `POST /tool-calls` now runs: authenticate -> tool exists and is active ->
  **policy check** -> forward. A denied call gets 403 with the reason and is
  never sent to the tool.
- Tests: `tests/test_policy.py` (engine, no database) and
  `tests/test_policies_api.py` (endpoints and blocked calls).
- Demo: calls 5 and 6 in `scripts/demo_agent.py` are blocked by policy.

## Key concepts

- **Deny by default**: no matching allow rule -> blocked. We list what is
  allowed, because nobody can list every bad thing in advance. Proof: after
  adding the policy check, 7 old tests failed with 403 until they got an
  allow rule.
- **Deny overrides allow**: one matching deny rule blocks the call, whatever
  the allow rules say, and whatever order the rules are in.
- **Fail closed**: `decide` catches every exception and returns deny.
  Loading a damaged rule from the database is also a deny
  (`test_damaged_stored_rule_fails_closed`).
- **Argument allowlist**: every argument must be named in the allow rule;
  an unknown argument blocks the call.
- **Shape checks**: `re.fullmatch` checks the WHOLE value
  (`re.match("[0-9]+", "123abc")` matches!). `True` is an `int` in Python,
  so integer checks must exclude `bool`.
- **Pydantic validators** turn `ValueError` (and `AssertionError`) into a
  `ValidationError` (422). Other exceptions, like `re.error`, escape as a
  crash, so they must be converted to `ValueError`.
- **Pure engine, thin wiring**: `policy.py` never imports the database;
  `main.py` turns rows into `PolicyRule` objects. The engine is tested
  without Postgres, in milliseconds.

## Decisions

- Rules in Postgres, not a YAML file: the dashboard (Phase 11) will edit
  them, and no new dependency (PyYAML) was needed.
- Exact agent and tool names, no wildcards: one careless `*` would allow
  every agent. Can be added later if needed.
- Foreign keys on names: Postgres itself refuses a rule for an agent or
  tool that does not exist (the API also answers 404 first).
- Argument rules as JSONB in one column: every tool has different
  arguments, so a fixed table column per argument does not fit.
- Reasons name the argument, never its value (values may be personal data).
- Stored rules are re-validated with `PolicyRule` on every call, so a row
  changed by hand in the database cannot sneak past the shape checks.
- Effects are only allow and deny for now; Phase 6 adds "require approval".

## Limits

- Shape is not meaning: `order_id="A101"` passes the pattern even if that
  order belongs to another customer. Ownership checks need the tool's data.
- Rules are only as good as the admin who writes them. An allow rule with
  no limits on a string argument allows any string.
- Patterns are regexes written by the admin. A badly written regex can be
  very slow on some inputs (ReDoS). Only the admin can create them.
- Only top-level arguments are checked: types are string and integer, so
  nested objects and lists are always blocked (safe, but limiting).
- Rules are read from the database on every call (simple, always fresh,
  but one extra query per call).
- No record yet of who created or deleted a rule (Phase 7).
- A tool that is "not found" still becomes 502 (open question from Phase 3).

## Problems met

- 71 test errors at the start: Docker Desktop was not running, so Postgres
  was not either. ERROR (setup failed) vs FAILED (assert was wrong).
- `re.error` from a bad regex escaped the Pydantic validator as a crash.
  Fixed by catching it and raising `ValueError`.
- The demo's "not found" call used `ZZZ`, which the new rule blocks before
  it reaches the tool. Changed to `Z999` (right shape, no such order).

## My notes
