"""Tests for app/limits.py: fixed-window counters in Redis (no HTTP here).

`now` is passed in by hand, so a test can jump to "the next minute"
without waiting 60 seconds.
"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from redis import Redis

from tests.conftest import TEST_REDIS_URL

from app.limits import (
    DAY,
    MINUTE,
    LimitUnavailable,
    count_hit,
    current_count,
    is_locked_out,
    count_failed_auth,
    redis_client,
    seconds_left,
    spend_daily_budget,
    window_key,
)

NOW = 1_000_000.0  # any fixed moment; 1_000_000 % 60 == 40, so 20 s are left in its minute


@pytest.fixture
def r() -> Iterator[Redis]:
    client = redis_client(TEST_REDIS_URL)
    client.flushdb()
    yield client
    client.flushdb()


# --- Pure helpers ---


def test_seconds_left_in_window() -> None:
    assert seconds_left(125, 60) == 55
    assert seconds_left(120, 60) == 60  # a window just started: a full minute left


def test_window_key_changes_with_the_window() -> None:
    assert window_key("rate:agent:bob", 60, 125) == "rate:agent:bob:60:2"
    assert window_key("rate:agent:bob", 60, 179) == "rate:agent:bob:60:2"  # same minute
    assert window_key("rate:agent:bob", 60, 180) == "rate:agent:bob:60:3"  # next minute


def test_day_windows_start_at_midnight_utc() -> None:
    midnight = 20_000 * DAY  # some day, 00:00:00 UTC
    assert window_key("b", DAY, midnight - 1) != window_key("b", DAY, midnight)
    assert window_key("b", DAY, midnight) == window_key("b", DAY, midnight + DAY - 1)


# --- Counting ---


def test_allows_up_to_the_limit_then_refuses(r: Redis) -> None:
    results = [count_hit(r, "t", 3, MINUTE, NOW) for _ in range(5)]
    assert [x.allowed for x in results] == [True, True, True, False, False]
    assert [x.count for x in results] == [1, 2, 3, 4, 5]


def test_only_the_first_refusal_is_marked(r: Redis) -> None:
    results = [count_hit(r, "t", 2, MINUTE, NOW) for _ in range(5)]
    assert [x.first_refusal for x in results] == [False, False, True, False, False]


def test_next_window_starts_from_zero(r: Redis) -> None:
    for _ in range(3):
        count_hit(r, "t", 3, MINUTE, NOW)
    assert not count_hit(r, "t", 3, MINUTE, NOW).allowed
    next_minute = NOW + MINUTE
    assert count_hit(r, "t", 3, MINUTE, next_minute).count == 1


def test_retry_after_is_time_until_the_window_ends(r: Redis) -> None:
    result = count_hit(r, "t", 1, MINUTE, 125)
    assert result.retry_after == 55


def test_counters_expire_by_themselves(r: Redis) -> None:
    count_hit(r, "t", 3, MINUTE, NOW)
    ttl = r.ttl(window_key("t", MINUTE, NOW))
    assert 0 < ttl <= MINUTE  # Redis will delete it; no clean-up job needed


def test_counters_are_separate_per_name(r: Redis) -> None:
    count_hit(r, "rate:agent:a", 1, MINUTE, NOW)
    assert count_hit(r, "rate:agent:b", 1, MINUTE, NOW).allowed


def test_current_count_does_not_add(r: Redis) -> None:
    assert current_count(r, "t", MINUTE, NOW) == 0
    count_hit(r, "t", 5, MINUTE, NOW)
    assert current_count(r, "t", MINUTE, NOW) == 1
    assert current_count(r, "t", MINUTE, NOW) == 1


def test_lock_out_after_limit_failures(r: Redis) -> None:
    for _ in range(2):
        assert not is_locked_out(r, "10.0.0.1", 3, NOW)
        count_failed_auth(r, "10.0.0.1", 3, NOW)
    count_failed_auth(r, "10.0.0.1", 3, NOW)
    assert is_locked_out(r, "10.0.0.1", 3, NOW)
    assert not is_locked_out(r, "10.0.0.2", 3, NOW)  # another IP is not affected


def test_daily_budget(r: Redis) -> None:
    assert spend_daily_budget(r, "bob", 2, NOW).allowed
    assert spend_daily_budget(r, "bob", 2, NOW).allowed
    assert not spend_daily_budget(r, "bob", 2, NOW).allowed
    assert spend_daily_budget(r, "bob", 2, NOW + DAY).allowed  # tomorrow


def test_parallel_hits_never_exceed_the_limit(r: Redis) -> None:
    """50 requests at once, limit 10: exactly 10 get through.

    This is what "INCR is atomic" buys us. A read-then-write counter
    (GET, add 1 in Python, SET) would let several threads read the same
    number and all think they were under the limit.
    """
    with ThreadPoolExecutor(max_workers=25) as pool:
        results = list(pool.map(lambda _: count_hit(r, "race", 10, MINUTE, NOW), range(50)))
    assert sum(x.allowed for x in results) == 10
    assert sorted(x.count for x in results) == list(range(1, 51))  # every number handed out once


def test_redis_down_raises_limit_unavailable() -> None:
    nowhere = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    with pytest.raises(LimitUnavailable):
        count_hit(nowhere, "t", 1, MINUTE, NOW)
    with pytest.raises(LimitUnavailable):
        current_count(nowhere, "t", MINUTE, NOW)
