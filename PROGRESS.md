# Progress

## Current phase
Phase 2: Tool and agent registry
Done when: data persists.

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
- [ ] Remove the duplicate stub of is_valid_agent_id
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
- Debugged: broken Anaconda Python registration; missing colon on a def line.

## Decisions
- claude.md is kept out of Git (listed in .gitignore).
- Python 3.12.10 from python.org (last 3.12 with a Windows installer).
  A broken Anaconda install had registered a missing 3.12; reinstalling fixed it.
- Dependencies pinned to exact versions in requirements.txt.

## Open questions
(none yet)
