# Phase 2: Tool and agent registry

**Done when:** data persists. ✅ (rows survived deleting and recreating the
database container)

## What was built
- `docker-compose.yml`: PostgreSQL 17 in a container, port bound to
  127.0.0.1, data in the named volume `pgdata`, credentials from `.env`.
- `app/config.py`: `Settings` reads `DATABASE_URL` from `.env`; the app
  refuses to start without it.
- `app/db.py`: one engine (connection pool) for the app, one session per
  request, always closed in `finally`.
- `app/models.py`: `Agent` and `Tool` tables. Names are unique; new rows
  start with `is_active = False`.
- `migrations/`: Alembic setup and the first migration (creates both tables).
- `app/main.py`: `POST /agents`, `GET /agents`, `POST /tools`, `GET /tools`.
  Duplicate name -> 409.
- `app/validation.py`: `is_valid_agent_id`, **written by me**.
- Tests: 49 passing. Endpoint tests use a separate `agentguard_test` database.

## Key concepts
- **Database vs Python variables**: variables live in RAM and vanish on
  restart; a database writes to disk.
- **Table, row, column, primary key**: a typed grid; `id` uniquely names a row.
- **SQL**: `CREATE TABLE`, `INSERT`, `SELECT ... WHERE`, `UPDATE ... SET ... WHERE`,
  `DELETE`. Text values use single quotes; without them Postgres reads a
  column name.
- **Constraints** (`UNIQUE`, `NOT NULL`): rules the database enforces even
  if our code has a bug.
- **SERIAL ids have gaps**: a failed insert still uses up a number.
- **Container vs volume**: a container is disposable; a volume keeps data
  outside it. `docker compose down` keeps the volume, `down -v` deletes it.
- **PATH**: programs read it once at startup. A terminal opened before an
  install cannot see the new program.
- **ORM (SQLAlchemy)**: tables written as Python classes. Models (database
  shape) are separate from schemas (HTTP shape).
- **Engine, session**: the engine is a shared pool of connections; a
  session is one unit of work for one request.
- **Migrations (Alembic)**: versioned scripts that change the database
  without losing data. `alembic_version` stores the current version.
  Autogenerate writes the script, but it must be read before running.
- **Dependency injection**: `Depends(get_session)` gives each request a
  session; tests swap it for a test session.

## Decisions
- Postgres in Docker rather than installed on Windows: one command to start,
  nothing left behind.
- `pydantic-settings` over `python-dotenv`: validates settings at startup.
- Alembic over `create_all`: `create_all` cannot change existing tables.
- Separate `Create` and `Read` schemas: clients cannot set `id` or
  `is_active`.
- Duplicate check by catching `IntegrityError`, not `SELECT` then `INSERT`:
  the second has a race condition.
- Sync `def` endpoints: the session is blocking, so FastAPI runs them in a
  thread.

## Limits
- Anyone can register an agent or tool: there is no authentication yet
  (Phase 4).
- Nothing switches `is_active` on yet, and nothing reads it yet.
- The database trusts connections from inside its container without a
  password; we rely on the port being bound to 127.0.0.1.

## Problems met
- `docker` not recognized in VS Code: VS Code started before Docker was
  installed, so it had an old PATH. Restarting VS Code fixed it.
- `No module named 'sqlalchemy'`: the venv was not activated after the restart.
- `column "email_bot" does not exist`: missing quotes around a text value.

## My notes
(Write your own explanation of Phase 2 here, in your own words.)
