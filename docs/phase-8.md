# Phase 8: Rate limits and budgets

Done when: floods are throttled. (Met: in `scripts/demo_phase8_9.py`, 100
parallel calls with a limit of 60/minute gave exactly 55 × 200 + 45 × 429,
since the agent had already used 5 calls that minute. 15 guessed keys gave
10 × 401, then 429, and the audit log got only 10 `auth.failed` rows and
1 `tool_call.throttled` row. 403 tests pass.)

Built by Claude in one go at my request; I am studying it afterwards (see
the checklist at the end).

## What was built

- **Redis** in `docker-compose.yml` (`redis:7.4`, password from
  `REDIS_PASSWORD`, port only on 127.0.0.1). `REDIS_URL` in `.env`.
- **`redis==8.1.0`** in `requirements.txt`, the Python client for Redis.
- **`app/limits.py`**: fixed-window counters. It has no HTTP code.
  - `count_hit(r, name, limit, window, now)` adds one hit and returns a
    `LimitResult(allowed, count, limit, retry_after)`.
  - `current_count` reads a counter without adding to it.
  - `hit_rate_limit`, `spend_daily_budget`, `is_locked_out`, `count_failed_auth`.
- **`app/config.py`**: `redis_url` (required), plus `rate_limit_per_minute=60`,
  `daily_call_budget=1000` and `failed_auth_per_minute=10`. All three can be
  changed in `.env`.
- **`app/main.py`**:
  - `get_redis` dependency.
  - 429 replies carry a `Retry-After` header.
  - If Redis is down, requests get 503 (fail closed).
  - Lock-out checks in `get_current_agent`, `get_agent_from_api_key` and `require_admin`.
  - Rate limit and budget checks in `POST /tool-calls`; the budget is also checked in `_run_approved`.
- **Tests**: `tests/test_limits.py` (14 tests, counters only) and
  `tests/test_limits_api.py` (15 tests, through the API). Tests use Redis
  database 15, emptied before every test.

### The three limits

| Limit | Counts | Key | Protects | When exceeded |
|---|---|---|---|---|
| Rate limit | every tool call, even denied ones | `rate:agent:<name>:60:<minute>` | AgentGuard itself | 429 + Retry-After |
| Daily budget | only calls really forwarded to a tool | `budget:agent:<name>:86400:<day>` | the tools behind us (cost, damage) | 429; an approved call becomes `failed` |
| Failed logins | 401s per client IP | `authfail:ip:<ip>:60:<minute>` | against key guessing, and the audit lock | 429 for the rest of the minute, **even with a correct key** |

### Order of checks in POST /tool-calls

    lock-out? -> authenticate -> RATE LIMIT -> tool known? -> injection scan
    -> policy -> BUDGET -> audit intent -> forward -> scan reply -> mask -> reply

Cheapest and broadest checks first. The budget comes after the policy, so
calls that get denied do not use up an agent's budget.

## Key concepts

- **Fixed window counter.** Time is cut into windows that start at fixed
  moments (every minute, every midnight UTC). Each window gets its own key,
  for example `...:60:2` for the window `125 // 60 = 2`. `INCR` counts the
  hits, and `EXPIRE` deletes the key when the window is over. Tiny example
  with limit 3:

      12:00:10  INCR -> 1  ok
      12:00:20  INCR -> 2  ok
      12:00:30  INCR -> 3  ok
      12:00:40  INCR -> 4  refused (429, Retry-After: 20)
      12:01:00  new key -> 1  ok

- **Why the count must be atomic.** If you do GET, then add 1 in Python,
  then SET, two requests can both read 59 and both think they are request
  60. `INCR` is a single Redis command: 50 parallel requests get 50
  *different* numbers. `test_parallel_hits_never_exceed_the_limit` proves
  it: exactly 10 out of 50 get through. This is the same idea as Phase 6's
  "check and change in ONE statement".
- **MULTI/EXEC (pipeline with transaction=True)** sends INCR and EXPIRE
  together, so a crash between them cannot leave a counter with no expiry.
- **Why Redis?** A Python dict lives in ONE process: two AgentGuard workers
  would each count separately. Postgres works, but writing a row per request
  is slow, and it is exactly the load a flood tries to create. Redis keeps
  counters in memory, is shared by all workers, and supports expiry.
- **429 Too Many Requests + Retry-After.** This is the standard reply. A
  well-behaved client waits that many seconds.
- **Fail closed (503).** If Redis is down we cannot count, so we block.
  The other choice, fail open, keeps the service up, but anyone who can
  crash Redis would then switch off every limit. One exception:
  inside `_run_approved` a Redis error makes the approval `failed`,
  because a 503 there would leave it stuck in `approved`.
- **Audit only the first refusal.** `LimitResult.first_refusal` is true for
  count == limit + 1. One flood writes one row, not thousands, and each
  write takes the global audit lock. This closes the Phase 7 open question.

## Decisions

- **Fixed window, not a sliding window or token bucket.** It is the simplest
  to explain and uses one key per window. Weakness: **boundary burst**. With
  a limit of 60, an agent can send 60 calls at 12:00:59 and 60 more at
  12:01:00, so 120 in two seconds.
  - Alternative 1: a *sliding window log* (a sorted set of timestamps)
    is exact, but stores one entry per request.
  - Alternative 2: a *token bucket* allows short bursts but a steady
    average rate. It needs a small Lua script to stay atomic.
- **The budget counts calls, not money.** A "spend" budget, such as total
  refund amount per day, would use `INCRBY amount` and is a small change
  later.
- **Limits are global settings, not per agent.** Per-agent limits would need
  new columns, a migration and admin endpoints. Left for later.
- **The lock-out applies even to a correct key.** Otherwise an attacker
  could keep guessing and the right guess would still work. The cost is
  that a legitimate agent on the same IP is locked out for up to a minute.
- **An inactive agent (403) is not counted as a guess.** Its key was right.
- **No Presidio and no other new libraries** except `redis`.

## Limits of this defence (say these in an interview)

- **Per IP is weak.** Behind a proxy or load balancer every caller has the
  proxy's IP, so all of them share one counter (one attacker locks everyone
  out). Many machines (a botnet) each get their own 10 tries. Fixing it
  means trusting `X-Forwarded-For` only from known proxies, and also
  limiting per key or per account.
- **The lock-out is also a denial-of-service tool.** An attacker who shares
  your IP can lock you out on purpose.
- **This is not DDoS protection.** Every request still reaches Python, and
  Redis is checked on every request. Real floods are stopped earlier, at a
  CDN, load balancer or firewall.
- **Boundary burst** (see above).
- **Redis restarts.** Counters in memory can be lost when Redis restarts (it
  saves snapshots now and then). An agent's daily budget might reset.
- **Throughput.** In the demo, 55 allowed calls took about 20 seconds. Every
  call writes two audit entries one after another (the global audit lock
  from Phase 7), and the database pool (15 connections) is smaller than the
  20 parallel callers. Rate limits do not make the guard faster; they only
  stop one agent from using all of it.

## How to run the demo

    docker compose up -d                          # Postgres + Redis
    uvicorn fake_tools.orders:app --port 8001     # terminal 1
    uvicorn app.main:app --port 8000              # terminal 2
    python scripts/demo_phase8_9.py               # terminal 3

The last part locks out your IP for up to a minute, admin key included.

## Study checklist (owed, because I skipped the teaching for this phase)

- [ ] Read `app/limits.py` top to bottom; explain `window_key` with now=125.
- [ ] Explain why `INCR` beats GET + SET, using `test_parallel_hits_never_exceed_the_limit`.
- [ ] Explain why the rate limit counts denied calls but the budget does not.
- [ ] Explain why a locked-out IP is refused even with a correct key, and the cost of that.
- [ ] Explain why a Redis error inside `_run_approved` gives `failed` and not 503.
- [ ] Explain the boundary burst and one alternative algorithm.
- [ ] My own function (owed): write `seconds_left(now, window)` from scratch and run `tests/test_limits.py`.

## My notes

(for me to write)
