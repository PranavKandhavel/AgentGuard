"""Phase 12: how much time does AgentGuard ADD to a tool call?

Calls the fake orders tool N times DIRECTLY, then N times THROUGH AgentGuard,
and compares p50 / p95. Also times a call AgentGuard BLOCKS (policy deny),
which shows the cost of the checks alone, without the tool.

Needs, each in its own terminal (plus Docker for Postgres + Redis):
    uvicorn fake_tools.orders:app --port 8001
    $env:RATE_LIMIT_PER_MINUTE=100000; $env:DAILY_CALL_BUDGET=100000; uvicorn app.main:app --port 8000
(The normal limit is 60 calls a minute: a benchmark would just measure 429s.
Environment variables win over .env, so this changes the limits for that run only.)
Then:
    python scripts/benchmark.py            (or: python scripts/benchmark.py 500)

Limits of these numbers: one laptop, everything on localhost (no network),
one request at a time, a tool that answers instantly. A real tool usually
takes far longer than AgentGuard's checks, so the overhead matters less there.
"""

import math
import platform
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_agent import GUARD_URL, TOOL_URL, read_admin_key, setup  # noqa: E402  (same folder)

# Which AgentGuard to measure: AGENTGUARD_URL if set (see demo_agent.py), else port 8000.
GUARD = GUARD_URL
WARMUP = 10  # first calls are slower (connections, caches): not counted


def percentile(values: list[float], p: float) -> float:
    """The value that p percent of the measurements are at or below.

    Nearest-rank method: sort, then take the item at position ceil(p/100 * n).
    p50 = the median (a typical call); p95 = only 5 in 100 calls are slower.
    Example: 20 timings, p95 -> position ceil(0.95 * 20) = 19 -> the 19th smallest.
    """
    if not values:
        raise ValueError("no measurements")
    ordered = sorted(values)
    rank = math.ceil(p / 100 * len(ordered))   # 1-based position
    return ordered[max(rank, 1) - 1]           # p=0 would give rank 0: use the smallest


def time_calls(send: Callable[[], httpx.Response], count: int, expected_status: int) -> list[float]:
    """Run send() WARMUP + count times; return the counted durations in milliseconds."""
    timings = []
    for n in range(WARMUP + count):
        start = time.perf_counter()  # perf_counter: the most precise clock, for measuring durations
        response = send()
        elapsed_ms = (time.perf_counter() - start) * 1000
        if response.status_code == 429:
            raise SystemExit("Got 429: start AgentGuard with higher limits (see the top of this file).")
        if response.status_code != expected_status:
            raise SystemExit(f"Expected {expected_status}, got {response.status_code}: {response.text}")
        if n >= WARMUP:
            timings.append(elapsed_ms)
    return timings


def summary_row(label: str, timings: list[float]) -> str:
    return (f"| {label} | {percentile(timings, 50):.1f} | {percentile(timings, 95):.1f} "
            f"| {statistics.mean(timings):.1f} |")


def main() -> None:
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    with httpx.Client(timeout=10.0) as client, httpx.Client(base_url=GUARD, timeout=10.0) as admin_client:
        api_key = setup(admin_client, read_admin_key())
        agent = {"Authorization": f"Bearer {api_key}"}

        direct = time_calls(lambda: client.post(TOOL_URL, json={"order_id": "A101"}), count, 200)
        guarded = time_calls(lambda: client.post(f"{GUARD}/tool-calls", headers=agent,
                                                 json={"tool": "lookup_order", "arguments": {"order_id": "A101"}}), count, 200)
        blocked = time_calls(lambda: client.post(f"{GUARD}/tool-calls", headers=agent,
                                                 json={"tool": "lookup_order", "arguments": {"order_id": "bad id"}}), count, 403)

    overhead = percentile(guarded, 50) - percentile(direct, 50)
    print(f"\n{count} calls each, after {WARMUP} warm-up calls. {platform.system()} {platform.release()}, Python {platform.python_version()}.\n")
    print("| Path | p50 (ms) | p95 (ms) | mean (ms) |")
    print("|---|---|---|---|")
    print(summary_row("Direct to the tool (no guard)", direct))
    print(summary_row("Through AgentGuard, allowed", guarded))
    print(summary_row("Through AgentGuard, blocked by policy", blocked))
    print(f"\nAgentGuard adds about {overhead:.1f} ms per allowed call (p50 difference).")


if __name__ == "__main__":
    main()
