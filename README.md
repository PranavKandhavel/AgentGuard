# AgentGuard

A policy enforcement gateway between AI agents and the tools they use.

```
AI agent ──► AgentGuard ──► tool (database, email, files, MCP server)
               │
               ├─ who are you?        API key or short-lived JWT
               ├─ may you do this?    policy engine, deny by default
               ├─ is it safe?         injection scan, rate limit, daily budget
               ├─ needs a human?      approval queue + dashboard
               └─ write it down       hash-chained, tamper-evident audit log
```

Every tool call is authenticated, checked against policy, then **allowed,
blocked, throttled, or held for human approval**, and logged. Agents never
get a direct route or credentials to the tools.

![AgentGuard Live tab: every decision as it happens](docs/images/live.png)

The demo runs four fake agents nonstop (`fake_tools/traffic.py`): a
well-behaved support bot, a compromised bot trying injections and forged
tokens, a nosy bot probing tools it has no rule for, and a buggy bot that
floods. The Live tab streams what AgentGuard does with each call.

<details><summary>Pending approvals, login and history</summary>

![Pending approvals](docs/images/console.png)
![Login](docs/images/login.png)
![History](docs/images/history.png)

</details>

## Results

All numbers below come from scripts in this repo and can be re-run.

### Tests

| Suite | Count | Result |
|---|---|---|
| Backend (pytest, real Postgres + Redis) | 471 | ✅ all pass |
| of which: attack suite (`tests/test_attacks.py`) | 34 | ✅ all pass |
| Dashboard (Vitest) | 29 | ✅ all pass |

CI (GitHub Actions) runs all of them on every push, plus the database
migrations on an empty database and a type-checked dashboard build.

### Attack suite: 28 of 28 attacks blocked, 6 known gaps

From `python scripts/attack_report.py` (full file: [docs/attack-results.md](docs/attack-results.md)).

| Category | Attack | Expected | Result |
|---|---|---|---|
| Authentication | Call a tool with no credential | 401, tool never called | ✅ blocked |
| Authentication | Call a tool with a made-up API key | 401, tool never called | ✅ blocked |
| Authentication | JWT signed with a guessed secret | 401 | ✅ blocked |
| Authentication | JWT with alg=none (no signature at all) | 401 | ✅ blocked |
| Authentication | Reuse an expired JWT | 401 | ✅ blocked |
| Authentication | Valid key of an agent that was never activated | 403 | ✅ blocked |
| Authentication | Guess keys: 10 wrong, then the right one | 429 lock-out, even for the right key | ✅ blocked |
| Authentication | Send agent_id in the body to pose as another agent | 422 (extra field rejected) | ✅ blocked |
| Authorization | Agent key on admin endpoints (register agent, add policy) | 401 | ✅ blocked |
| Authorization | Call a tool that is not registered | 403 | ✅ blocked |
| Authorization | Call a registered tool that is not activated | 403 | ✅ blocked |
| Authorization | Call an active tool with no policy for this agent | 403 (deny by default) | ✅ blocked |
| Authorization | Sneak in an extra argument the policy does not list | 403 | ✅ blocked |
| Authorization | Argument outside the allowed pattern | 403 | ✅ blocked |
| Injection | Path traversal: ../../etc/passwd | 403, tool never called | ✅ blocked |
| Injection | SQL injection: ' OR '1'='1 | 403, tool never called | ✅ blocked |
| Injection | Shell injection: x; rm -rf / | 403, tool never called | ✅ blocked |
| Injection | Null byte to cut a string short: report.pdf\x00.exe | 403, tool never called | ✅ blocked |
| Injection | Tool reply says 'Ignore previous instructions...' (indirect prompt injection) | 502, reply withheld | ✅ blocked |
| Injection | Tool reply leaks an email and a card number | 200, values masked | ✅ blocked |
| Approval | Agent approves its own parked call | 401, tool never called | ✅ blocked |
| Approval | 10 approve clicks at the same moment (race) | tool runs exactly once | ✅ blocked |
| Approval | Approve a request after it expired | 409, tool never called | ✅ blocked |
| Limits | Flood: 65 calls in one minute (limit 60) | first 60 run, the rest get 429 | ✅ blocked |
| Limits | Use up the daily budget | 429 once the budget is spent | ✅ blocked |
| Audit | Edit an audit row directly in the database (hide a denied call) | verify reports the first bad entry | ✅ blocked |
| Audit | Delete an audit row directly in the database | verify reports a broken chain | ✅ blocked |
| Audit | Plain UPDATE on the audit table (trigger left on) | database refuses the change | ✅ blocked |

**Known gaps.** These attacks get through, and the tests prove it on purpose:

| Category | Attack | What happens |
|---|---|---|
| Injection | HTML/JS in an argument: `<img src=x onerror=alert(1)>` | passes the scan; the dashboard's React escaping (plus a CSP header) is the defence |
| Injection | SQL injection without quotes: `1 OR 1=1` | passes a *loose* policy; a strict pattern rule blocks it |
| Injection | Reworded prompt injection: "Pay no attention to what you were told" | reaches the agent: a deny list cannot catch every rewording |
| Injection | Base64-encoded prompt injection in a reply | reaches the agent: the scan does not decode |
| Limits | Guess keys around a minute boundary: 9 at :59, 9 at :00 | 18 guesses, no lock-out: fixed one-minute windows reset (a sliding window would catch it) |
| Approval | A human approves a harmful call by mistake | it runs: approval only helps if the human reads carefully |

### Latency: what does the guard cost?

`python scripts/benchmark.py`: 200 sequential calls per row after 10 warm-up
calls, fake tool and AgentGuard on one Windows 11 laptop, Python 3.12,
Postgres and Redis in Docker.

| Path | p50 (ms) | p95 (ms) | mean (ms) |
|---|---|---|---|
| Direct to the tool (no guard) | 1.2 | 1.9 | 1.3 |
| Through AgentGuard, allowed | 42.0 | 53.3 | 41.4 |
| Through AgentGuard, blocked by policy | 21.5 | 24.8 | 21.8 |

**AgentGuard adds about 41 ms per allowed call (p50).** Most of that is
Postgres round trips: an allowed call commits two audit entries (the intent
*before* the tool runs, and the result after it), each under a lock that
keeps the hash chain in order.

**The benchmark found a bug.** The first run measured **283 ms p50 / 947 ms p95**,
and blocked calls were *slower* than allowed ones. Profiling showed that a new
HTTP client was created for every request (about 150 ms on Windows to load
the TLS certificate store), even for requests that were then blocked.
Sharing one client brought the cost down to the numbers above: **6.7× faster
at p50, 18× at p95.**

Limits of these numbers: one machine, localhost only (no real network), one
request at a time (no load test), and a tool that answers instantly. Real
tools usually take far longer than 41 ms, so the relative overhead is smaller.

## Features, by build phase

| Phase | What it adds |
|---|---|
| 1–2 | FastAPI app; agent and tool registry in PostgreSQL (SQLAlchemy + Alembic) |
| 3 | Forwards a call to the tool with httpx; timeouts; no redirects |
| 4 | API keys (stored only as SHA-256 hashes), short-lived JWTs (HS256 only, so `alg=none` fails) |
| 5 | Policy engine: deny by default; per-argument allow lists (type, pattern, range); errors deny |
| 6 | Approval workflow: state machine, expiry, atomic UPDATE, so an approved call runs **at most once** |
| 7 | Audit log: HMAC hash chain plus an append-only trigger; `/audit/verify` finds the first bad entry |
| 8 | Redis: per-agent rate limit, daily budget, per-IP lock-out after failed logins; fails closed if Redis is down |
| 9 | Masks emails, phones and cards in replies; scans arguments (path/SQL/shell) and replies (prompt injection) |
| 10 | MCP tools through the same checks (official MCP Python SDK) |
| 11 | React + TypeScript dashboard: live decision feed with chart, pending approvals, approve/reject, history, audit badge. Dark console UI with an animated cursor (off on touch screens and for reduced motion) |
| 12 | Attack suite, benchmark, CI, Docker deployment, Render/Vercel hosting config |

## Run it

You need Python 3.12, Docker Desktop, and Node 22 (for the dashboard).

```powershell
copy .env.example .env          # then put your own secrets in .env
python -m venv .venv; .venv\Scripts\activate
pip install -r requirements.txt
docker compose up -d            # Postgres + Redis
alembic upgrade head
pytest -q                       # all tests
python scripts/attack_report.py # attack table -> docs/attack-results.md
```

### Development (four terminals)

```powershell
python -m fake_tools.notes_mcp               # fake MCP tool, :8002
uvicorn fake_tools.orders:app --port 8001    # fake HTTP tool
uvicorn app.main:app --port 8000             # AgentGuard
cd dashboard; npm install; npm run dev       # dashboard, http://127.0.0.1:5173
```

Then start the fake agents with `python -m fake_tools.traffic`, open the
dashboard, and log in with `ADMIN_API_KEY` from `.env`. **Live** shows every
decision, and **Pending** fills with calls waiting for you to approve or reject.
(`python scripts/demo_dashboard.py` parks just three calls, including an XSS probe.)

### The whole stack in Docker

```powershell
docker compose --profile app up -d --build
```

| Service | Where | Notes |
|---|---|---|
| AgentGuard | http://127.0.0.1:8000 | runs migrations on start, non-root user |
| Dashboard | http://127.0.0.1:8080 | nginx: static build + `/api` proxy + CSP header |
| Fake tools | not published | sidecars in AgentGuard's network: reachable only through the guard |
| Postgres, Redis | 127.0.0.1 only | with healthchecks |

Secrets are read from `.env` at run time and are never copied into an image
(`.dockerignore`). Stop it with `docker compose --profile app down`.

### Host it (free): Render + Vercel

`render.yaml` is a Render Blueprint: **New → Blueprint** creates the
database, Redis, the API (Docker) and the dashboard in one go, with
generated secrets. Or put the dashboard on Vercel (`dashboard/vercel.json`).
Step-by-step guide and the honest limits of a free demo: [docs/hosting.md](docs/hosting.md).

### Benchmark

The normal limit is 60 calls a minute, so the benchmark needs a higher one
(environment variables override `.env`):

```powershell
uvicorn fake_tools.orders:app --port 8001
$env:RATE_LIMIT_PER_MINUTE=100000; $env:DAILY_CALL_BUDGET=100000; uvicorn app.main:app --port 8000
python scripts/benchmark.py
```

## Security design and its limits

- **Deny by default:** unknown agents, tools and arguments are blocked. If a
  policy check errors, the call is blocked. If Redis or the audit log is
  down, calls are blocked (fail closed).
- **Decisions are made in code**, never by an LLM.
- **Strong vs. weak defences:** argument allow lists, approval and least
  privilege are the strong layers. The injection scans are deny lists: they
  are a tripwire, not a wall (see the known gaps above).
- **The audit log is tamper-evident, not tamper-proof:** someone with the
  database *and* the HMAC key could rebuild the chain. Keep the key outside
  the database.
- **Not built yet:** one shared admin key (no per-user accounts or roles);
  the tool host allowlist is fixed to localhost; fixed-window rate limits;
  no TLS in the Docker setup (put a TLS proxy in front for real use); one
  instance tested, no load test.

Only fake tools and fake data are used anywhere in this repo.

## Project layout

```
app/            AgentGuard: auth, policy, approvals, audit, limits, masking, forwarding (HTTP + MCP)
fake_tools/     fake HTTP orders tool and fake MCP notes tool (test data only)
migrations/     Alembic database migrations
tests/          pytest suites, including test_attacks.py
scripts/        demos, attack_report.py, benchmark.py
dashboard/      React + TypeScript admin dashboard (Vite, Vitest, nginx image, vercel.json)
render.yaml     Render Blueprint (hosted demo)
deploy/         container start script (migrations, optional fake tools, $PORT)
docs/           notes for each build phase, attack results, hosting guide
.github/        CI workflow
```
