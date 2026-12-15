# Phase 12: Evaluation and deployment

**Done when:** results are in the README. **Met 2026-12-15.**

## Key concepts

- **Attack test.** A normal test written from the attacker's side. For a
  blocked attack, the test *passes when the attack fails*. A **known-gap**
  test passes when the attack *still gets through*: it documents a limit,
  and if it ever fails, the defence got better.
- **Benchmark: p50 / p95.** p50 (the median) is a typical call. p95 means
  only 5 in 100 calls are slower. An average hides slow outliers, so we report
  percentiles. **Warm-up** calls are not counted, because the first calls are
  slower (connections, caches).
- **Profiling.** Don't guess where time goes: measure it. `cProfile`
  (built into Python) showed that 330 of 430 ms went to one function.
- **CI (Continuous Integration).** GitHub runs `.github/workflows/ci.yml`
  on every push: fresh Postgres + Redis containers, migrations on an empty
  database, all tests, then the dashboard tests and build. A red ❌ means
  something broke.
- **Docker image vs container.** The `Dockerfile` is the recipe, the image
  is the packed result, and a container is a running copy of the image.
  **Layer caching:** copy `requirements.txt` and install *before* copying
  the code, so a code change does not re-run `pip install`.
- **Multi-stage build.** The dashboard image builds with Node, then copies
  only `dist/` into a small nginx image. Node is not in the final image.
- **Sidecar.** `network_mode: "service:app"` puts the fake tools in the
  app container's network, so `127.0.0.1:8001` still means "the tool".
- **Fixed vs sliding window.** Our limits count per calendar minute. Hits
  just before and just after the boundary land in two counters, so an
  attacker gets almost twice the limit. A sliding window (for example, Redis
  sorted sets holding timestamps) fixes this, at more cost per request.

## What was built

| File | What it does |
|---|---|
| `tests/test_attacks.py` | 28 attacks + 6 known gaps through the real API. `@attack(...)` tags each test with category, attack and expected result |
| `scripts/attack_report.py` | Runs the attack file with `--junitxml`, joins pass/fail with the tags, writes `docs/attack-results.md` |
| `scripts/benchmark.py` | Direct vs through AgentGuard (allowed / blocked): p50, p95, mean. `AGENTGUARD_URL` picks which server to measure |
| `app/forwarder.py` | **Fix found by the benchmark:** one shared `httpx.Client` instead of one per request |
| `app/approvals.py` | Docstring made raw (`r"""`): `\-` in the diagram was an invalid escape (Docker showed the warning) |
| `.github/workflows/ci.yml` | Backend job (services: Postgres, Redis; fake secrets) + dashboard job (`npm ci`, test, build) |
| `Dockerfile`, `.dockerignore` | AgentGuard image: python:3.12-slim, non-root user, runs migrations on start, `.env` never copied in |
| `dashboard/Dockerfile`, `nginx.conf` | Dashboard image: Node build stage, then nginx serving the page and proxying `/api` with a CSP header |
| `docker-compose.yml` | Healthchecks for db/redis; `app`, `orders_tool`, `notes_tool`, `dashboard` under profile `app` |
| `README.md` | What it is, results (tests, attacks, latency), how to run, limits |

## Decisions (with one alternative each)

- **Attack metadata in a decorator, report from JUnit XML.**
  *Alternative:* a pytest plugin that writes the table directly. A plugin is
  more "pytest-native", but the decorator + XML version is about 80 lines,
  and JUnit XML is the format CI tools already read.
- **Frozen clock in limit tests.** The brute-force test failed once, at
  random, because it ran across a minute boundary. `FrozenClock` replaces
  `time` inside `app.main`. *Alternative:* the `freezegun` library, which is
  a new dependency for one small class.
- **Benchmark against a separate server on :8010 with high limits** (set by
  environment variables), so the normal dev server keeps normal limits.
  *Alternative:* temporarily raising the limits in `.env`, which is easy to forget to undo.
- **`percentile` uses the nearest-rank method.** It is simple and always
  returns a value that was really measured. *Alternative:*
  `statistics.quantiles` interpolates between values, which is more standard
  for big samples but harder to explain.
- **Shared HTTP client via `@lru_cache`.** *Alternative:* create it in a
  FastAPI `lifespan` handler and close it on shutdown. That is cleaner for
  closing, but adds more moving parts. Tests still override `get_http_client`
  as before.
- **Fake tools as sidecars** instead of making the tool host allowlist a
  setting. This needed no security code change. *Alternative:* a
  `TOOL_HOSTS` setting, which is the right thing for real deployments (listed as a limit).
- **Redis without a password in CI only.** GitHub service containers cannot
  take a start command. The container lives for one run and only that job
  can reach it.

## Added after the phase: new UI + hosting

- **Dashboard redesign.** Dark console theme, plain CSS. `Cursor.tsx` draws
  a dot + trailing ring (it changes over Approve/Reject/inputs), a click
  ripple, a background spotlight, card border glow and magnetic buttons.
  It moves elements with `requestAnimationFrame` and refs, **not React
  state**, so moving the mouse never re-renders the page. It is off on touch
  screens and with reduced motion. *Alternative:* a library like Framer
  Motion, which is nicer to write but a new dependency (~50 kB) for effects
  CSS can do.
  Checked in headless Edge: the XSS probe is shown as text, no `<img>` is
  created, and 0 alert boxes open.
- **Host-ready.** `render.yaml` (Render Blueprint), `dashboard/vercel.json`,
  `deploy/start.sh` (`$PORT`, optional in-container fake tools),
  `.gitattributes` (LF endings for the script), a `postgres://` → psycopg
  URL fix in `app/config.py`, and env overrides in the demo scripts. See
  [hosting.md](hosting.md), including the limits of a free public demo.
  *Alternative:* serve the dashboard from FastAPI itself (one service, one
  URL). That would move every API route under `/api`, a bigger change for agents.

## Results (copied to the README)

- 462 backend tests + 12 dashboard tests pass.
- Attack suite: 28/28 blocked, 6 known gaps documented.
- Latency: +41 ms p50 per allowed call (was +282 ms before the fix).

## Limits

- The benchmark ran on one laptop, on localhost, one request at a time. It
  is not a load test, and there is no real network.
- The attack suite covers attacks we thought of. It cannot prove there are
  no others.
- The Docker setup has no TLS, and AgentGuard was tested as a single instance.
- The dev server started before the fix still runs the old forwarder until
  it is restarted.

## Self-study (optional, no quiz)

- Why does a known-gap test assert that the attack *succeeds*?
- Why report p95 and not only the average?
- Why did blocked calls become *cheaper* than allowed ones after the fix?
- Why is `.env` in `.dockerignore`, and how do secrets reach the container?
- Why must uvicorn listen on 0.0.0.0 inside the container, and why is that still safe here?

## My notes
