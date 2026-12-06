# Checkpoint 1: Phases 0, 1 and 2

A full walk-through of everything built so far, in the order it was built,
with the reasons behind each choice. Use it to revise before interviews.

**Where we are:** AgentGuard is a FastAPI app that validates tool-call
requests and keeps a registry of agents and tools in PostgreSQL. It does
**not** yet forward calls, authenticate agents or apply policy.

```
Today:      AI agent -> AgentGuard (shape check + registry)        (no tool yet)
Goal:       AI agent -> AgentGuard (auth, policy, approval, log) -> tool
```

---

## Contents
1. [The big picture](#1-the-big-picture)
2. [Phase 0: setup and repo](#2-phase-0-setup-and-repo)
3. [Phase 1: a simple REST API](#3-phase-1-a-simple-rest-api)
4. [Phase 2: the registry and the database](#4-phase-2-the-registry-and-the-database)
5. [Tracing a request through the whole system](#5-tracing-a-request-through-the-whole-system)
6. [Every file in the project](#6-every-file-in-the-project)
7. [Commands cheat sheet](#7-commands-cheat-sheet)
8. [Security ideas so far, and their limits](#8-security-ideas-so-far-and-their-limits)
9. [Problems met and what they taught](#9-problems-met-and-what-they-taught)
10. [Honest status: what was skipped or is open](#10-honest-status-what-was-skipped-or-is-open)
11. [Interview questions to practise](#11-interview-questions-to-practise)
12. [What comes next](#12-what-comes-next)

---

## 1. The big picture

AI agents can use tools: send email, query a database, read files. If an
agent talks to a tool directly, nothing stops a confused or hijacked agent
from doing damage. AgentGuard sits in the middle. Every call goes through
it, so it can check who is asking, whether they are allowed, and record
what happened.

The guiding rule is **deny by default**: anything unknown is blocked.
Every phase so far adds a small piece of that idea:

| Phase | Deny-by-default in small form |
|---|---|
| 0 | Paths that were never registered return 404 |
| 1 | Bad or unexpected request data returns 422 before our code runs |
| 2 | Duplicate names are refused by the database; new agents and tools start inactive |

---

## 2. Phase 0: setup and repo

**Done when:** a hello-world app runs. ✅

### What was done, step by step
1. **Installed Python 3.12** (3.12.10 from python.org). Run with `py -3.12`.
   An old Anaconda install had registered a Python 3.12 whose files were
   deleted, so `py -3.12` failed with "file not found". Reinstalling fixed it.
2. **Created the Git repository** (`git init`) and linked it to GitHub
   (`origin`).
3. **Wrote `.gitignore`** so these never reach Git:
   - `.env` (secrets)
   - `.venv/` (rebuilt from requirements.txt)
   - `__pycache__/`, `*.pyc`, `.pytest_cache/` (generated files)
   - `claude.md`, `CLAUDE.md`, `.claude/` (private assistant files)
   - `.vscode/` (editor settings)
4. **Wrote `.env.example`**: a template listing every setting with fake
   values. It is committed; the real `.env` is not.
5. **Created a virtual environment** (`.venv`) and `requirements.txt`
   with exact versions (`==`).
6. **Wrote the first FastAPI app** in `app/main.py`:
   - `GET /` returns `{"message": "Hello from AgentGuard"}`
   - `GET /health` returns `{"status": "ok"}`. **Written by me.**
7. First commit: `Set up repo with gitignore and env template`.

### Concepts
- **Git** records snapshots (commits). History is permanent: a secret
  committed once stays in history even after it is deleted, so it must be
  changed (rotated).
- **Staging area**: `git add` chooses what goes into the next commit;
  `git commit` saves it locally; `git push` uploads it. `push` sends
  commits, not files, so without a commit it says "Everything up-to-date".
- **Virtual environment**: a private Python and package folder per project.
  Activating it puts `.venv\Scripts` first in PATH, so `python` and `pip`
  mean the project's copies. It only affects Python, not `git` or `docker`.
- **Pinning versions** makes installs repeatable. Every package is code we
  trust from a stranger (supply-chain risk), so each one must earn its place.
- **HTTP**: a client sends a request (method + path + optional body); the
  server returns a status code and a body, usually JSON.
- **uvicorn vs FastAPI**: uvicorn is the server that speaks HTTP on a port.
  FastAPI maps each method + path to a Python function.
- **127.0.0.1** means "this computer only".
- **Docker** (theory only in Phase 0): an image is a template, a container
  is a running copy of it, Compose starts several containers from one file.

---

## 3. Phase 1: a simple REST API

**Done when:** I can trace a request. ✅

### What was done, step by step
1. **Learned type hints**: `name: str`, `-> bool`. Python itself ignores
   them at run time; FastAPI and Pydantic read them and enforce them.
2. **Learned Pydantic models**: a class that describes the shape of data.
3. **Learned async basics**: `async def` lets the server work on other
   requests while one is waiting on the network.
4. **Wrote `app/schemas.py`**:
   ```python
   class ToolCallRequest(BaseModel):
       model_config = ConfigDict(extra="forbid")      # unknown fields -> 422
       agent_id: str = Field(min_length=1, max_length=64)
       tool: str = Field(min_length=1, max_length=64)
       arguments: dict[str, Any] = Field(default_factory=dict)  # optional

       @field_validator("tool")                       # our own extra check
       ...
   ```
5. **Wrote `app/validation.py`**:
   - `is_valid_tool_name(name)`: 1-64 characters, only `a-z`, `0-9`, `_`.
     It uses an **allowlist** (`ALLOWED_TOOL_NAME_CHARS`) and `all(...)`,
     which stops at the first bad character (short-circuiting).
   - `describe_tool_call(agent_id, tool, count)`: a one-line log-safe
     summary. It takes only a **count** of arguments, never their values,
     because values may hold secrets.
6. **Added `POST /tool-calls`** in `app/main.py`. It only acknowledges the
   call: `{"status": "received", "agent_id": ..., "tool": ...}`.
7. **Added pytest and httpx** and wrote the first 24 tests. FastAPI's
   `TestClient` sends fake requests straight to the app with no server.
8. **Traced requests by hand** in `/docs` (the automatic test page).
9. Commit: `Request - shape check`.

### Tracing results
| Request | Result | Stopped at | Why |
|---|---|---|---|
| valid body, no `arguments` | 200 | finishes | `arguments` defaults to `{}` |
| `tool: "Send-Email"` | 422 | Pydantic | `is_valid_tool_name` fails at `S` |
| `GET /tool-calls` | 405 | router | path exists, only for POST |
| extra field `role` | 422 | Pydantic | `extra="forbid"` |
| `GET /banana` | 404 | router | path does not exist |

### Status codes learned
| Code | Meaning |
|---|---|
| 200 | OK |
| 201 | Created (a new row was stored) |
| 404 | Path not found |
| 405 | Path found, method not allowed |
| 409 | Conflict (name already taken) |
| 422 | Body failed validation |

---

## 4. Phase 2: the registry and the database

**Done when:** data persists. ✅ Rows created at 17:08 survived deleting
the database container and creating a new one.

### Step 1: why a database
A Python list lives in RAM and disappears when the program stops (crash,
restart, or `--reload` after saving). A database writes to disk, handles
many requests at once safely, and can be shared by several copies of the app.

### Step 2: SQL by hand
Tables have typed columns, one row per record, and a **primary key**
(`id`) that uniquely names each row.

```sql
CREATE TABLE agents (id SERIAL PRIMARY KEY, name TEXT UNIQUE NOT NULL, is_active BOOLEAN);
INSERT INTO agents (name, is_active) VALUES ('demo_agent', true);   -- id 1
INSERT INTO agents (name, is_active) VALUES ('demo_agent', true);   -- ERROR: duplicate key
INSERT INTO agents (name, is_active) VALUES ('email_bot', false);   -- id 3, not 2!
UPDATE agents SET is_active = true WHERE name = 'email_bot';        -- UPDATE 1
SELECT * FROM agents;
```
Lessons:
- `UNIQUE` is enforced by the **database**, so a bug in our code cannot
  break it. Postgres names the rule automatically: `agents_name_key`.
- `SERIAL` hands out a number before checking the row. The failed insert
  used up id 2 and it is never given back. **Ids can have gaps**: never use
  them to count rows.
- Text values need single quotes. `WHERE name = email_bot` made Postgres
  look for a **column** called `email_bot`.
- `UPDATE 0` means the `WHERE` matched nothing; a prompt ending `-#`
  means a missing `;`.

### Step 3: Docker and PostgreSQL
- Installed WSL2 and Docker Desktop. Tested with `docker run hello-world`.
- Wrote `docker-compose.yml`:
  ```yaml
  services:
    db:
      image: postgres:17                        # pinned major version
      environment:
        POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}
      ports:
        - "127.0.0.1:5432:5432"                 # this computer only
      volumes:
        - pgdata:/var/lib/postgresql/data      # data outside the container
  ```
  - `${...:?...}`: Compose refuses to start if the value is missing, rather
    than starting a database with an empty password.
  - The password lives only in `.env`.
- Started it with `docker compose up -d`, checked with `docker compose ps`,
  and opened SQL with `docker compose exec db psql -U agentguard -d agentguard`.

**Container vs volume:**
| Command | Container | Volume (data) |
|---|---|---|
| `docker compose down` | deleted | **kept** |
| `docker compose down -v` | deleted | **deleted** |

### Step 4: Python connects to the database
New packages, each pinned and commented in `requirements.txt`:
| Package | Job |
|---|---|
| `sqlalchemy` | ORM: tables as Python classes, queries without hand-written SQL |
| `psycopg[binary]` | Driver: actually sends SQL to Postgres (`[binary]` = prebuilt) |
| `pydantic-settings` | Reads `.env` and refuses to start if a setting is missing |
| `alembic` | Migrations (step 5) |

```
FastAPI endpoint -> SQLAlchemy (Python objects) -> psycopg (driver) -> Postgres
```

- **`app/config.py`**: `Settings` with `database_url: str` and no default,
  so a missing `DATABASE_URL` stops startup (fail closed). `@lru_cache`
  reads `.env` once.
- **`app/db.py`**:
  - **engine**: one pool of open connections shared by the whole app.
    Reusing connections avoids paying the setup cost on every request.
    `pool_pre_ping=True` checks a connection still works before using it.
  - **session**: one unit of work for one request.
  - `get_session()` yields a session and closes it in `finally`, which
    runs **even if the endpoint crashes**. Without it, leaked connections
    pile up until Postgres refuses new ones.
- **`app/models.py`**: `Agent` and `Tool` tables. `name` is unique and up
  to 64 chars; `is_active` defaults to `False`; `created_at` is filled by
  Postgres (`server_default=func.now()`), so every copy of the app shares
  one clock.
- Tested with `SELECT 1`, which printed `1`.

**Schemas vs models:**
| | `schemas.py` (Pydantic) | `models.py` (SQLAlchemy) |
|---|---|---|
| Describes | data going in and out over HTTP | data stored in Postgres |
| Used by | FastAPI validation | database reads and writes |

### Step 5: Alembic migrations
A **migration** is a script that moves the database from one version to
the next without losing data. Alembic keeps them in order, like commits.

- `alembic init migrations` created `alembic.ini` and `migrations/`.
- `alembic.ini`: `sqlalchemy.url` is left **empty**, because the file is
  committed and the URL contains the password.
- `migrations/env.py`: reads the URL from our `Settings`, and sets
  `target_metadata = Base.metadata`. It must `import app.models`;
  otherwise `Base` knows no tables, and autogenerate would write
  `drop_table` for every existing table **without any error**.
- `alembic revision --autogenerate -m "create agents and tools"` wrote
  `migrations/versions/96bea3838874_create_agents_and_tools.py`. We read it
  before running it.
- `alembic upgrade head` created the tables. Postgres now has **3** tables:
  `agents`, `tools` and `alembic_version` (which stores `96bea3838874`,
  the version the database is at).
- `downgrade()` undoes `upgrade()` in **reverse order**, like taking off
  shoes before socks. Later, when one table points at another (a foreign
  key), Postgres refuses to drop the table being pointed at first.
- Alternative rejected: `Base.metadata.create_all()` cannot change tables
  that already exist and keeps no history.

### Step 6: registry endpoints
| Endpoint | Does | Success | Errors |
|---|---|---|---|
| `POST /agents` | register an agent | 201 | 409 duplicate, 422 bad name or extra field |
| `GET /agents` | list agents | 200 | |
| `POST /tools` | register a tool | 201 | 409 duplicate, 422 bad name |
| `GET /tools` | list tools | 200 | |

Design choices:
- **Separate `Create` and `Read` schemas.** `AgentCreate` has only `name`
  (with `extra="forbid"`). Clients cannot send `id` or `is_active`, so an
  agent cannot register itself as already active.
- **409 by catching `IntegrityError`**, not by `SELECT` then `INSERT`.
  Two requests could both see "free" and both insert (a race condition).
  Only the database sees both, so its `UNIQUE` rule is the reliable guard.
  After the error we `rollback()` to undo the failed transaction.
- **Plain `def`, not `async def`.** The session blocks while it waits for
  Postgres. FastAPI runs plain `def` endpoints in a thread, so a slow query
  does not freeze other requests.
- **`Depends(get_session)`** is dependency injection: FastAPI creates the
  session for each request, and tests can swap it for a test session.
- `ToolCallRequest.agent_id` now also uses `is_valid_agent_id`.

### Step 7: my own function, `is_valid_agent_id`
Rule: 3-64 characters, first character `a-z`, the rest `a-z`, `0-9`, `_`, `-`.

```python
def is_valid_agent_id(agent_id: str) -> bool:
    if not 3 <= len(agent_id) <= 64:          # first, so "" never reaches [0]
        return False
    if not 'a' <= agent_id[0] <= 'z':         # characters compare by number
        return False
    allowed = "abcdefghijklmnopqrstuvwxyz0123456789_-"
    return all(char in allowed for char in agent_id[1:])
```
Review notes:
- Length check first avoids `IndexError` on an empty string. Good.
- It blocks newlines, which stops an agent from forging fake log lines
  (log injection) once we add logging.
- Open: the empty stub is still in the file above it. Python uses the last
  `def` with a given name, so the tests pass, but it must be removed.
- Minor: a `set` checks membership faster than a string.

### Step 8: tests with a separate database
- `tests/conftest.py` creates `agentguard_test` if missing, then before
  **each** test runs `drop_all` + `create_all` for empty tables.
- `app.dependency_overrides[get_session]` swaps in a test session, so the
  endpoints talk to the test database.
- Why: `drop_all` would wipe the real data, and each test must start from
  a known state so tests cannot affect each other.
- Total: **49 tests pass**.

### Step 9: proving persistence
1. Registered an agent and a tool through `/docs`.
2. Stopped uvicorn, ran `docker compose down` (container deleted).
3. Ran `docker compose up -d` and started uvicorn again.
4. `GET /agents` still returned the row created before the restart.

---

## 5. Tracing a request through the whole system

`POST /agents` with `{"name": "demo_agent"}`:

```
1. Client       builds the HTTP request (POST, /agents, JSON body)
2. uvicorn      receives it on 127.0.0.1:8000
3. Router       matches POST + /agents -> register_agent       (404 / 405 if not)
4. Pydantic     builds AgentCreate: extra="forbid", is_valid_agent_id   (422 if not)
5. Depends      get_session() opens a session from the engine's pool
6. Endpoint     Agent(name=...) -> session.add -> session.commit
7. SQLAlchemy   writes: INSERT INTO agents (name, is_active) VALUES (...)
8. psycopg      sends it to Postgres in the Docker container
9. Postgres     checks UNIQUE, fills id and created_at, writes to the volume
                (duplicate -> IntegrityError -> rollback -> 409)
10. Endpoint    session.refresh loads id and created_at; returns AgentRead
11. FastAPI     turns it into JSON, status 201
12. get_session's finally closes the session (connection back to the pool)
13. uvicorn     sends the response
```

---

## 6. Every file in the project

| File | Committed? | Purpose |
|---|---|---|
| `.gitignore` | yes | keeps secrets and generated files out of Git |
| `.env.example` | yes | template of settings with fake values |
| `.env` | **no** | real settings, including the database password |
| `requirements.txt` | yes | pinned packages, each with a comment |
| `docker-compose.yml` | yes | runs Postgres in a container |
| `alembic.ini` | yes | Alembic settings (no URL) |
| `migrations/env.py` | yes | connects Alembic to our settings and models |
| `migrations/versions/96bea...py` | yes | migration: create agents and tools |
| `app/main.py` | yes | all endpoints |
| `app/schemas.py` | yes | Pydantic shapes for HTTP |
| `app/validation.py` | yes | name checks and log-safe summary |
| `app/config.py` | yes | reads settings from `.env` |
| `app/db.py` | yes | engine, session, `Base` |
| `app/models.py` | yes | `Agent` and `Tool` tables |
| `tests/conftest.py` | yes | test database setup |
| `tests/test_main.py` | yes | `/`, `/health`, `/tool-calls` |
| `tests/test_validation.py` | yes | `is_valid_tool_name` |
| `tests/test_describe.py` | yes | `describe_tool_call` |
| `tests/test_agent_id.py` | yes | `is_valid_agent_id` |
| `tests/test_registry.py` | yes | `/agents` and `/tools` |
| `PROGRESS.md` | yes | current phase and checklist |
| `docs/phase-0.md`, `phase-1.md`, `phase-2.md` | yes | per-phase notes |

---

## 7. Commands cheat sheet

```powershell
# Python environment
.\.venv\Scripts\Activate.ps1        # turn on the venv: (.venv) shows in the prompt
pip install -r requirements.txt     # rebuild packages

# Run the app
uvicorn app.main:app --reload       # then open http://127.0.0.1:8000/docs

# Tests
pytest                              # all tests
pytest tests/test_agent_id.py -v    # one file, one line per test

# Database container
docker compose up -d                # start Postgres in the background
docker compose ps                   # is it Up?
docker compose down                 # stop and delete container (data kept)
docker compose exec db psql -U agentguard -d agentguard   # SQL prompt

# Inside psql
\dt                                 # list tables
\d agents                           # columns of a table
\q                                  # quit

# Migrations
alembic revision --autogenerate -m "message"   # write a migration (READ IT)
alembic upgrade head                           # apply pending migrations

# Git
git status
git add <files>                     # name files; avoid "git add ."
git commit -m "message"
git push
git log --oneline
```

---

## 8. Security ideas so far, and their limits

| Defence | Where | What it stops | What it does NOT stop |
|---|---|---|---|
| `extra="forbid"` | all request schemas | sneaking in fields like `is_active` or `role` | wrong values in allowed fields |
| Name allowlists | `validation.py` | path tricks, injection characters, newlines in names | a valid-looking name used by the wrong caller |
| Validation before code | Pydantic | bad input never reaches our logic | well-formed malicious requests |
| `UNIQUE` in the database | `models.py` | duplicate or look-alike identical names, even with races | similar names like `demo_agent` vs `demo-agent` |
| `is_active = False` by default | `models.py` | new agents being usable at once | nothing reads `is_active` yet |
| Password in `.env` only | `.env`, `config.py`, `alembic.ini` | secrets in Git | someone with access to this computer |
| Port on 127.0.0.1 | `docker-compose.yml` | other machines reaching Postgres | programs running on this computer |
| Separate test database | `conftest.py` | tests wiping real data | |

**The big open hole:** there is no authentication. Anyone who can reach
the API can register agents and tools, and can call `/tool-calls` claiming
to be any agent. Nothing links agents to the tools they may use, and
`is_active` is not checked anywhere. Phases 4 and 5 fix this.

---

## 9. Problems met and what they taught

| Problem | Cause | Lesson |
|---|---|---|
| `py -3.12` "file not found" | broken Anaconda registration | check a tool runs, not just that it is listed |
| Missing colon on a `def` line | syntax error | read the first error first |
| `git push` "Everything up-to-date" | `git commit` never ran | push sends commits, not files |
| `docker` not recognized in VS Code | VS Code started before Docker was installed, old PATH | programs read settings at startup; restart them |
| `No module named 'sqlalchemy'` | venv not activated after restart | `python` needs the venv; `docker` and `git` do not |
| `column "email_bot" does not exist` | no quotes around a text value | quotes = value, no quotes = column name |
| Duplicate error on `email_bot` | insert ran twice | the constraint did its job |
| Function defined twice | stub left in place | the last `def` wins silently |

---

## 10. Honest status: what was skipped or is open

- The Phase 1 own function was written by Claude; made up for in Phase 2
  with `is_valid_agent_id`.
- The Phase 0 quiz answers were given to me; the Phase 1 quiz was folded
  into the Phase 2 quiz.
- Several concept questions (database basics, the id gap, the
  `ModuleNotFoundError` cause) had their answers given to me.
- Phase 2 quiz: 6 right, 2 half right (why `finally`, registry limits).
- **Open:** remove the duplicate stub of `is_valid_agent_id` in
  `app/validation.py`.
- **Open:** the `/health` docstring is still a placeholder (`"""."""`).
- Warning in tests: Starlette prefers `httpx2`. Harmless for now.

---

## 11. Interview questions to practise

Answer these out loud without notes.

1. What does AgentGuard do, and why should an agent not talk to tools directly?
2. Trace `POST /agents` from the client to Postgres and back.
3. What is the difference between 404, 405, 409 and 422?
4. Why is an allowlist safer than a blocklist?
5. What does `extra="forbid"` protect against? Give an example.
6. Why do `schemas.py` and `models.py` both exist?
7. What is an ORM? What does the driver do?
8. What are an engine and a session? Why a pool?
9. Why is `session.close()` in `finally`?
10. What is a migration? Why not just `create_all`?
11. What could go wrong if a generated migration is run without reading it?
12. Why catch `IntegrityError` instead of checking first? What is a race condition?
13. Why do endpoints that use the database use `def` and not `async def`?
14. Why might ids have gaps?
15. Container vs volume: what survives `down`, and what survives `down -v`?
16. Where is the database password, and why is it nowhere else?
17. Why are the tests run against a separate database?
18. What can an attacker still do against AgentGuard today?

---

## 12. What comes next

**Phase 3: forward one tool call.** AgentGuard receives a call, sends it
on to a fake tool with `httpx`, waits with a timeout, and returns the
tool's answer. Concepts: proxy design, HTTP clients, timeouts, what to do
when the tool is slow or down.

Before starting: remove the duplicate stub, commit, and fill in the
"My notes" sections in `docs/phase-0.md`, `phase-1.md` and `phase-2.md`.

## My notes
(Your own summary of checkpoint 1.)
