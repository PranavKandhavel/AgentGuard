# Progress

## Current phase
Phase 7: Audit log (built, speedrun; review + quiz owed)
Done when: tampering is detected. (met: demo_audit.py names the edited entry; 282 tests)

## Phase 7 checklist
- [x] Plan agreed. My improvements: (1) separate intent and result entries -> adopted for
      tool calls and approved calls; (2) requested/succeeded/failed for admin actions ->
      replaced by one entry in the SAME transaction as the change, plus logged failures
- [x] Step 1: app/audit_chain.py (canonical_json, canonical_time, HMAC compute_entry_hash)
- [x] My own function: verify_chain (written by me, 22 tests pass). Review found a crash on
      non-ASCII garbage (compare_digest needs ASCII str); I fixed it with bytes, and == for prev_hash
- [x] Step 1 questions (all 4 right, with the WHY)
- [x] Step 2: audit_log table + migration 694a4f9f062d (triggers added by hand: autogenerate
      cannot see them), app/audit.py (advisory lock, append in caller's transaction), AUDIT_KEY
- [x] Proved the lock matters: without it 20 parallel appends had only 6-10 distinct prev_hash
- [x] Step 3: every event logged (intent/result for tool calls, same-transaction admin
      actions + failed attempts, auth failures, approvals, expiry); audit failure -> 503;
      GET /audit, GET /audit/verify (?known_hash catches deleted newest entries); 18 tests
- [x] Step 4: scripts/demo_audit.py run live (trigger refused UPDATE; edit with trigger off
      reported as entry 8; restored -> intact); docs/phase-7.md written
- [ ] OWED: Step 2 questions (append vs record, trigger vs chain, lock held until commit)
- [ ] OWED: my review of Step 3 code (app/main.py, app/audit.py)
- [ ] OWED: Phase 7 quiz

## Phase 6 checklist (complete: an approved call runs only once)

- [x] Started Docker Desktop (was off again)
- [x] Step 1: engine has require_approval; Decision has a 3-way Outcome (deny > approval > allow)
- [x] Step 1 questions (1 half right: no WHY; 2 right; 3 wrong: extra="forbid" checks RULES, check_arguments checks CALLS)
- [x] Step 2: approvals table + migration (CHECK constraint on status), app/approvals.py state machine
- [x] My own function: can_transition (written by me, 17 cases pass; type hint should say str)
- [x] Step 2 questions (1 mostly right; 2 right incl. why set() is not enough; 3 right)
- [x] Step 3: 202 + approval id, admin list/approve/reject, agent GET own, atomic UPDATE (_move),
      lazy expiry, re-check at run time, no retries. 17 flow tests, 230 passing
- [x] Proved the concurrency test can fail: without "status = current" all 10 approves ran the tool
- [ ] Fix can_transition type hints (str, not ApprovalStatus) and add a docstring
- [x] Step 3 questions: skipped, moved into the Phase 6 quiz
- [x] Step 4: fake /refund tool, scripts/demo_approval.py run live (5 parallel approves -> one 200, refund ran once)
- [x] docs/phase-6.md written
- [x] Checkpoint 2 written: docs/checkpoint-2.md (Phases 3-6)
- [x] Phase 6 quiz passed (3 right, 4 mostly right, 1 half right: 202 vs 200/403, said WHAT not WHY;
      Q1/Q7 missed the row lock as the reason the others see 0 rows)

## Phase 5 checklist (complete: allow and block work)
- [x] Fixed 71 test errors (Docker Desktop was not running, again)
- [x] Engine: app/policy.py, decide() with deny by default, deny overrides allow, fail closed
- [x] Argument rules: type, required, max_length, pattern, min/max, allowed_values
- [x] My own function: check_argument (written by me, 20 cases pass)
- [x] Fixed by me: re.error -> ValueError in the pattern validator
- [x] policies table + Alembic migration (upgrade/downgrade/upgrade tested)
- [x] Admin endpoints: POST, GET, DELETE /policies
- [x] /tool-calls checks policy before forwarding (403 + reason)
- [x] Tests: 187 passing
- [x] Demo: allowed call works, bad value and extra argument blocked (Done when met)
- [x] docs/phase-5.md written
- [x] Phase 5 quiz passed (2 right, 1 mostly right, 5 half right: gave the WHAT, not the WHY; both follow-ups right)

## Phase 4 checklist
- [x] API keys: generated with secrets, only SHA-256 hash stored, shown once
- [x] agents.key_hash column + Alembic migration (named unique constraint)
- [x] My own function: parse_bearer_token (written by me, 11 tests pass)
- [x] /tool-calls authenticates the caller; agent_id removed from the body
- [x] Admin key (ADMIN_API_KEY in .env) protects register, list, activate
- [x] JWT: POST /token swaps an API key for a 15-minute token (PyJWT)
- [x] Tests: 138 passing
- [x] Demo: key works, JWT works, made-up key 401, stranger cannot register
- [x] docs/phase-4.md written
- [x] Phase 4 quiz passed (5 right, 3 half right: key lifecycle, why no compare_digest for agents, fail closed)
- [x] Step 3 questions answered (in the Phase 4 quiz)

## Phase 3 checklist
- [x] Fixed 9 test errors (Docker Desktop was not running)
- [x] Removed the duplicate is_valid_agent_id stub
- [x] Fake tool: fake_tools/orders.py (lookup_order on port 8001)
- [x] tools.url column + Alembic migration (existing rows kept)
- [x] Activate endpoints for agents and tools
- [x] My own function: is_safe_tool_url (written by me, 11 tests pass)
- [x] Forwarder: check agent and tool, forward with httpx, 5 s timeout, 502/504
- [x] Tests: 78 passing (forwarding tests use httpx.MockTransport)
- [x] Demo: scripts/demo_agent.py calls through the guard (Done when met)
- [x] docs/phase-3.md written
- [x] Phase 3 quiz passed (5 right, 3 half right: request path, error body, SSRF limits)
- [x] Step 2 and 3 questions answered (in the Phase 3 quiz)

## Phase 2 checklist
- [x] Install Docker Desktop (29.10.1, hello-world runs)
- [x] Learn: what a database, table and SQL are (answers given to me)
- [x] Postgres runs in Docker Compose (password in .env, port on 127.0.0.1)
- [x] First SQL by hand: CREATE, INSERT, UNIQUE error, UPDATE
- [x] Python connects: config.py, db.py, models.py (Agent, Tool); SELECT 1 works
- [x] Alembic migration creates the tables
- [x] Endpoints: register and list agents and tools (49 tests pass)
- [x] Prove data persists: rows survived recreating the container (Done when met)
- [x] docs/phase-2.md written
- [x] Phase 2 quiz passed (6 right, 2 half right: finally, registry limits)
- [x] Checkpoint 1 written: docs/checkpoint-1.md (Phases 0-2)
- [x] My own function: is_valid_agent_id (written by me, tests pass)
- [x] Remove the duplicate stub of is_valid_agent_id (done in Phase 3)
- [x] Phase 1 quiz questions answered (in the Phase 2 quiz)

## Phase 1 checklist (complete: traced a request)
- [x] Learn: Python type hints
- [x] Learn: Pydantic models
- [x] Learn: async basics
- [x] ToolCallRequest model + POST /tool-calls endpoint
- [x] First pytest tests (24 passing)
- [ ] My own function: NOT done by me. Moved to Phase 2.
- [x] Trace a request end to end (200, 405, 422 cases correct)
- [x] docs/phase-1.md written
- [ ] Phase 1 quiz passed (skipped at my request; owed in Phase 2)

## Phase 0 checklist (complete: hello-world app runs)
- [x] Learn: Git basics
- [x] Learn: virtual environments
- [x] Learn: Docker basics
- [x] Install Python 3.12 (already installed; use `py -3.12`)
- [ ] Install Docker Desktop (needed by Phase 2)
- [x] git init + .gitignore + .env.example
- [x] Virtual environment + requirements.txt
- [x] Hello-world FastAPI app runs (GET / returns 200, unknown path returns 404)
- [x] My own function: GET /health (works; docstring and spacing still to add)
- [x] docs/phase-0.md written
- [ ] Phase 0 quiz passed (answers were given to me instead; re-test in the Phase 1 quiz)
- [ ] /health docstring is a placeholder ("""."""), spacing still to fix

## Finished work
- Repo set up and pushed to GitHub.
- Python 3.12.10 venv with pinned fastapi and uvicorn.
- FastAPI app with GET / and GET /health (health written by me).
- POST /tool-calls with Pydantic validation (422 on bad input), 24 tests.
- Phase 2: agent/tool registry in Postgres with Alembic.
- Phase 4: API keys (hashed), admin key, JWT access tokens.
- Phase 3: AgentGuard forwards tool calls to a fake tool (checks, timeout, 502/504).
- Phase 5: policy engine (deny by default, argument rules), rules stored in Postgres.
- Phase 6: approval workflow (202 + pending, admin approve/reject, runs at most once).
- Phase 7: hash-chained (HMAC) append-only audit log, tamper detection endpoint.
- Debugged: broken Anaconda Python registration; missing colon on a def line.

## Decisions
- claude.md is kept out of Git (listed in .gitignore).
- Python 3.12.10 from python.org (last 3.12 with a Windows installer).
  A broken Anaconda install had registered a missing 3.12; reinstalling fixed it.
- Dependencies pinned to exact versions in requirements.txt.

## Open questions
- Failed logins write audit rows and take the global lock: a flood of bad keys slows everyone (Phase 8).
- Where should last_hash be kept outside the database? (anchoring)
- An approval stuck in "approved" after a crash: who notices? (alerting, later phase)
- Which human approved? Needs per-admin identities (Phase 7 audit).
- A tool's normal 404 ("order not found") becomes a 502. Should AgentGuard
  pass tool 4xx answers through to the agent instead?
- Tool replies have no size limit yet.
- is_safe_tool_url allows ANY port on localhost, e.g. AgentGuard's own
  /agents/x/activate (8000) or Postgres (5432). Fix: allowlist host AND port,
  (registering tools now needs the admin key, so only the admin can do this).
- Tools are still reachable directly; when do we put them on a private network?
