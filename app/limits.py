"""Rate limits and budgets (Phase 8), counted in Redis.

This file knows nothing about HTTP or FastAPI. It only does:
    (redis, counter name, limit, window, time) -> LimitResult(allowed, ...)

The idea: a FIXED WINDOW COUNTER.
    Time is cut into windows (e.g. minutes). Each window has its own key:
        "rate:agent:bob:60:29384712"   (29384712 = which minute since 1970)
    Every request does INCR on that key: 1, 2, 3, ...
    Count above the limit -> refuse. The key deletes itself (EXPIRE) when its
    window is over, and the next window starts again from a new key.

Why Redis and not Postgres or a Python dict?
  - A dict lives inside ONE process. Run two copies of AgentGuard and each
    would count separately: the agent gets double the limit.
  - Postgres would work, but every request would write a row: slow, and it
    is exactly the load a flood is trying to create.
  - Redis keeps counters in memory, shared by every process, INCR is atomic,
    and keys can expire on their own.
"""

from dataclasses import dataclass
from functools import lru_cache

from redis import Redis
from redis.exceptions import RedisError

MINUTE = 60
DAY = 24 * 60 * 60


class LimitUnavailable(Exception):
    """Redis could not be reached. The request is blocked (fail closed -> 503)."""


@dataclass(frozen=True)
class LimitResult:
    """The answer of one counter check."""

    allowed: bool
    count: int        # hits in this window, INCLUDING this one
    limit: int
    retry_after: int  # seconds until this window ends and the count resets

    @property
    def first_refusal(self) -> bool:
        """True only for the first refused hit in a window.

        Used to write ONE audit entry per flood instead of thousands
        (each audit write takes the global audit lock).
        """
        return self.count == self.limit + 1


@lru_cache
def redis_client(url: str) -> Redis:
    """One client per URL, reused by every request (it keeps a connection pool).

    Short timeouts: if Redis hangs, requests fail fast with 503 instead of
    hanging too. decode_responses=True: we get str back, not bytes.
    """
    return Redis.from_url(url, socket_timeout=1.0, socket_connect_timeout=1.0, decode_responses=True)


def seconds_left(now: float, window: int) -> int:
    """Seconds until the current window ends. now=125, window=60 -> 55."""
    return window - int(now) % window


def window_key(name: str, window: int, now: float) -> str:
    """The Redis key for the window `now` falls in.

    window_key("rate:agent:bob", 60, 125) -> "rate:agent:bob:60:2"
    (125 // 60 = 2: the third minute since time 0.) Windows start at fixed
    times, so a DAY window always starts at midnight UTC.
    """
    return f"{name}:{window}:{int(now) // window}"


def count_hit(r: Redis, name: str, limit: int, window: int, now: float) -> LimitResult:
    """Add one hit to the counter and say whether it is still within the limit.

    INCR is atomic: 50 requests at the same moment get 50 DIFFERENT numbers
    (1..50), so no two of them can both think they were "number 60".
    That is the same idea as "check and change in one step" in Phase 6.
    """
    key = window_key(name, window, now)
    try:
        # transaction=True = MULTI ... EXEC: INCR and EXPIRE run together, so a
        # crash cannot leave a counter that never expires.
        pipe = r.pipeline(transaction=True)
        pipe.incr(key)
        pipe.expire(key, window)
        count, _ = pipe.execute()
    except RedisError as exc:
        raise LimitUnavailable("rate limiter unavailable") from exc
    return LimitResult(allowed=count <= limit, count=count, limit=limit, retry_after=seconds_left(now, window))


def current_count(r: Redis, name: str, window: int, now: float) -> int:
    """Read a counter WITHOUT adding to it (0 if it does not exist yet)."""
    try:
        value = r.get(window_key(name, window, now))
    except RedisError as exc:
        raise LimitUnavailable("rate limiter unavailable") from exc
    return int(value) if value else 0


# --- The three limits AgentGuard uses ---


def hit_rate_limit(r: Redis, agent: str, limit: int, now: float) -> LimitResult:
    """Calls per agent per minute. Counts EVERY call, even ones that get denied:
    it protects AgentGuard itself from being flooded."""
    return count_hit(r, f"rate:agent:{agent}", limit, MINUTE, now)


def spend_daily_budget(r: Redis, agent: str, limit: int, now: float) -> LimitResult:
    """Forwarded calls per agent per day (UTC). Counted only right before a call
    really goes to a tool: it protects the TOOLS (and money) behind us."""
    return count_hit(r, f"budget:agent:{agent}", limit, DAY, now)


def failed_auth_name(client_ip: str) -> str:
    """Counter name for failed logins from one IP address."""
    return f"authfail:ip:{client_ip}"


def is_locked_out(r: Redis, client_ip: str, limit: int, now: float) -> bool:
    """True if this IP already failed `limit` times this minute."""
    return current_count(r, failed_auth_name(client_ip), MINUTE, now) >= limit


def count_failed_auth(r: Redis, client_ip: str, limit: int, now: float) -> LimitResult:
    """Record one failed login from this IP."""
    return count_hit(r, failed_auth_name(client_ip), limit, MINUTE, now)
