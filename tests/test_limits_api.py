"""Phase 8 through the API: rate limit, daily budget, failed-login lock-out.

Limits are set tiny here (e.g. 3 per minute) so a test can hit them quickly.
"""

import pytest
from fastapi.testclient import TestClient
from redis import Redis

from tests.conftest import ADMIN, TEST_REDIS_URL, get_test_settings
from tests.test_approval_flow import refund_tool, request_large_refund, setup_refunds
from tests.test_forwarding import CALL, ok_tool, setup_active, use_fake_tool

import app.main as app_main
from app.config import get_settings
from app.limits import LimitUnavailable, redis_client
from app.main import app, get_redis

BAD_KEY = {"Authorization": "Bearer ag_this_key_does_not_exist"}


def set_limits(**limits: int) -> None:
    """Use the test settings, with some limits changed, for the rest of this test."""
    app.dependency_overrides[get_settings] = lambda: get_test_settings().model_copy(update=limits)


def audit_actions(client: TestClient) -> list[str]:
    return [e["action"] for e in client.get("/audit?limit=1000", headers=ADMIN).json()]


# --- Rate limit (calls per agent per minute) ---


def test_calls_over_the_rate_limit_get_429(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    set_limits(rate_limit_per_minute=3)
    codes = [client.post("/tool-calls", json=CALL, headers=headers).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    assert len(received) == 3  # refused calls never reach the tool


def test_429_says_when_to_retry(client: TestClient) -> None:
    use_fake_tool(ok_tool)
    headers = setup_active(client)
    set_limits(rate_limit_per_minute=1)
    client.post("/tool-calls", json=CALL, headers=headers)
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 429
    assert 1 <= int(response.headers["Retry-After"]) <= 60


def test_only_first_throttled_call_is_audited(client: TestClient) -> None:
    use_fake_tool(ok_tool)
    headers = setup_active(client)
    set_limits(rate_limit_per_minute=1)
    for _ in range(6):
        client.post("/tool-calls", json=CALL, headers=headers)
    assert audit_actions(client).count("tool_call.throttled") == 1


def test_denied_calls_also_count_toward_the_rate_limit(client: TestClient) -> None:
    """The rate limit protects AgentGuard, so even calls it refuses are counted."""
    headers = setup_active(client)
    set_limits(rate_limit_per_minute=2)
    unknown = {"tool": "no_such_tool", "arguments": {}}
    codes = [client.post("/tool-calls", json=unknown, headers=headers).status_code for _ in range(3)]
    assert codes == [403, 403, 429]


def test_each_agent_has_its_own_rate_limit(client: TestClient) -> None:
    use_fake_tool(refund_tool)
    first = setup_refunds(client, "agent_one")
    second = setup_refunds(client, "agent_two")
    set_limits(rate_limit_per_minute=1)
    small = {"tool": "refund", "arguments": {"amount": 5}}
    assert client.post("/tool-calls", json=small, headers=first).status_code == 200
    assert client.post("/tool-calls", json=small, headers=first).status_code == 429
    assert client.post("/tool-calls", json=small, headers=second).status_code == 200


# --- Daily budget (forwarded calls per agent per day) ---


def test_calls_over_the_daily_budget_get_429(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    set_limits(daily_call_budget=2)
    codes = [client.post("/tool-calls", json=CALL, headers=headers).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert len(received) == 2
    assert "tool_call.throttled" in audit_actions(client)


def test_denied_calls_do_not_spend_the_budget(client: TestClient) -> None:
    use_fake_tool(ok_tool)
    headers = setup_active(client)
    set_limits(daily_call_budget=1)
    bad = {"tool": "lookup_order", "arguments": {"order_id": "lowercase"}}
    for _ in range(3):
        assert client.post("/tool-calls", json=bad, headers=headers).status_code == 403
    assert client.post("/tool-calls", json=CALL, headers=headers).status_code == 200


def test_parked_calls_do_not_spend_the_budget_until_approved(client: TestClient) -> None:
    received = use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    set_limits(daily_call_budget=1)
    approval_id = request_large_refund(client, agent)          # parked: no budget used
    small = {"tool": "refund", "arguments": {"amount": 5}}
    assert client.post("/tool-calls", json=small, headers=agent).status_code == 200  # uses the 1
    approved = client.post(f"/approvals/{approval_id}/approve", headers=ADMIN).json()
    assert approved["status"] == "failed"
    assert approved["error"] == "daily call budget used up"
    assert len(received) == 1  # the approved refund did NOT run


# --- Failed-login lock-out (per IP) ---


def test_ip_is_locked_out_after_too_many_bad_keys(client: TestClient) -> None:
    set_limits(failed_auth_per_minute=3)
    codes = [client.post("/tool-calls", json=CALL, headers=BAD_KEY).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]


def test_locked_out_ip_is_refused_even_with_a_correct_key(client: TestClient) -> None:
    use_fake_tool(ok_tool)
    headers = setup_active(client)
    set_limits(failed_auth_per_minute=2)
    client.post("/tool-calls", json=CALL, headers=BAD_KEY)
    client.post("/tool-calls", json=CALL, headers=BAD_KEY)
    assert client.post("/tool-calls", json=CALL, headers=headers).status_code == 429


def test_lock_out_bounds_the_audit_writes(client: TestClient) -> None:
    """The Phase 7 open question: a flood of bad keys must not write a row each."""
    set_limits(failed_auth_per_minute=3)
    for _ in range(20):
        client.post("/tool-calls", json=CALL, headers=BAD_KEY)
    redis_client(TEST_REDIS_URL).flushdb()  # forget the lock-out, so the admin can read the log
    entries = [e for e in client.get("/audit?limit=1000", headers=ADMIN).json() if e["action"] == "auth.failed"]
    assert len(entries) == 3
    assert entries[-1]["details"].get("locked_out") is True


def test_bad_admin_keys_count_too(client: TestClient) -> None:
    set_limits(failed_auth_per_minute=2)
    wrong = {"Authorization": "Bearer wrong_admin_key"}
    codes = [client.get("/agents", headers=wrong).status_code for _ in range(3)]
    assert codes == [401, 401, 429]


def test_inactive_agent_is_not_counted_as_a_guess(client: TestClient) -> None:
    api_key = client.post("/agents", json={"name": "sleepy"}, headers=ADMIN).json()["api_key"]
    set_limits(failed_auth_per_minute=2)
    headers = {"Authorization": f"Bearer {api_key}"}
    codes = [client.post("/tool-calls", json=CALL, headers=headers).status_code for _ in range(4)]
    assert codes == [403, 403, 403, 403]  # a right key for a switched-off agent: never 429


# --- Fail closed ---


def test_redis_down_blocks_tool_calls(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    app.dependency_overrides[get_redis] = lambda: Redis.from_url(
        "redis://127.0.0.1:1/0", socket_connect_timeout=0.2, socket_timeout=0.2)
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 503
    assert response.json() == {"detail": "rate limiter unavailable; request blocked"}
    assert received == []


def test_redis_down_during_approval_fails_it_instead_of_sticking(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The approval is already "approved" when the budget is checked. A 503 here
    would leave it stuck in "approved" forever, so it becomes "failed" instead."""
    received = use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)

    def budget_down(*args: object) -> None:
        raise LimitUnavailable("down")

    # Break ONLY the budget call (admin login still needs a working Redis).
    monkeypatch.setattr(app_main, "spend_daily_budget", budget_down)
    approved = client.post(f"/approvals/{approval_id}/approve", headers=ADMIN).json()
    assert approved["status"] == "failed"
    assert approved["error"] == "rate limiter unavailable"
    assert received == []
