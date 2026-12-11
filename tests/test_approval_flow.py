"""Tests for the approval workflow: 202 -> human decides -> runs at most once.

The example everywhere: demo_agent may refund up to 100 on its own;
a refund of 101 or more needs a human.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.conftest import ADMIN
from tests.test_forwarding import auth, use_fake_tool

REFUND_URL = "http://127.0.0.1:8001/refund"
SMALL = {"tool": "refund", "arguments": {"amount": 50}}
LARGE = {"tool": "refund", "arguments": {"amount": 500}}


def refund_tool(request: httpx.Request) -> httpx.Response:
    """The fake refund tool: always succeeds."""
    return httpx.Response(200, json={"refunded": True})


def setup_refunds(client: TestClient, name: str = "demo_agent") -> dict[str, str]:
    """Agent + refund tool + two rules: allow 1-100, approval for 101+."""
    api_key = client.post("/agents", json={"name": name}, headers=ADMIN).json()["api_key"]
    client.post(f"/agents/{name}/activate", headers=ADMIN)
    if client.get("/tools", headers=ADMIN).json() == []:
        client.post("/tools", json={"name": "refund", "url": REFUND_URL}, headers=ADMIN)
        client.post("/tools/refund/activate", headers=ADMIN)
    client.post("/policies", headers=ADMIN, json={
        "agent": name, "tool": "refund", "effect": "allow",
        "arguments": {"amount": {"type": "integer", "min_value": 1, "max_value": 100}},
    })
    client.post("/policies", headers=ADMIN, json={
        "agent": name, "tool": "refund", "effect": "require_approval",
        "arguments": {"amount": {"type": "integer", "min_value": 101}},
    })
    return auth(api_key)


def request_large_refund(client: TestClient, agent: dict[str, str]) -> int:
    """Send a refund that needs approval; return the approval id."""
    response = client.post("/tool-calls", json=LARGE, headers=agent)
    assert response.status_code == 202
    return response.json()["approval_id"]


# --- Asking ---


def test_small_refund_runs_without_a_human(client: TestClient) -> None:
    received = use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    response = client.post("/tool-calls", json=SMALL, headers=agent)
    assert response.status_code == 200
    assert len(received) == 1


def test_large_refund_is_parked_not_run(client: TestClient) -> None:
    received = use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    response = client.post("/tool-calls", json=LARGE, headers=agent)
    assert response.status_code == 202
    assert response.json()["status"] == "pending_approval"
    assert received == []  # the tool was NOT called


def test_bad_arguments_are_blocked_not_parked(client: TestClient) -> None:
    agent = setup_refunds(client)
    response = client.post("/tool-calls", json={"tool": "refund", "arguments": {"amount": -1}}, headers=agent)
    assert response.status_code == 403
    assert client.get("/approvals", headers=ADMIN).json() == []


def test_admin_sees_pending_approvals(client: TestClient) -> None:
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)
    pending = client.get("/approvals?status=pending", headers=ADMIN).json()
    assert [a["id"] for a in pending] == [approval_id]
    assert pending[0]["arguments"] == {"amount": 500}


def test_unknown_status_filter_is_rejected(client: TestClient) -> None:
    assert client.get("/approvals?status=banana", headers=ADMIN).status_code == 422


# --- Deciding ---


def test_approve_runs_the_call_once_with_the_exact_arguments(client: TestClient) -> None:
    received = use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)

    response = client.post(f"/approvals/{approval_id}/approve", headers=ADMIN)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "executed"
    assert body["result"] == {"refunded": True}
    assert len(received) == 1
    assert received[0].read() == b'{"amount":500}'


def test_second_approve_is_refused_and_tool_not_called_again(client: TestClient) -> None:
    received = use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)
    client.post(f"/approvals/{approval_id}/approve", headers=ADMIN)

    again = client.post(f"/approvals/{approval_id}/approve", headers=ADMIN)
    assert again.status_code == 409
    assert again.json()["detail"] == "approval is executed, not pending"
    assert len(received) == 1


def test_reject_means_never_run(client: TestClient) -> None:
    received = use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)

    assert client.post(f"/approvals/{approval_id}/reject", headers=ADMIN).json()["status"] == "rejected"
    assert client.post(f"/approvals/{approval_id}/approve", headers=ADMIN).status_code == 409
    assert received == []


def test_cannot_reject_after_it_ran(client: TestClient) -> None:
    use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)
    client.post(f"/approvals/{approval_id}/approve", headers=ADMIN)
    assert client.post(f"/approvals/{approval_id}/reject", headers=ADMIN).status_code == 409


def test_unknown_approval_is_404(client: TestClient) -> None:
    assert client.post("/approvals/9999/approve", headers=ADMIN).status_code == 404
    assert client.post("/approvals/9999/reject", headers=ADMIN).status_code == 404


def test_agent_cannot_approve_its_own_request(client: TestClient) -> None:
    received = use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)
    assert client.post(f"/approvals/{approval_id}/approve", headers=agent).status_code == 401
    assert client.get("/approvals", headers=agent).status_code == 401
    assert received == []


# --- Time limit ---


def test_expired_request_cannot_be_approved(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    received = use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    # Born already expired: its expires_at is 1 second in the past.
    monkeypatch.setattr("app.main.APPROVAL_LIFETIME", timedelta(seconds=-1))
    approval_id = request_large_refund(client, agent)

    response = client.post(f"/approvals/{approval_id}/approve", headers=ADMIN)
    assert response.status_code == 409
    assert response.json()["detail"] == "approval is expired, not pending"
    assert received == []


# --- Running: re-checked at run time, failures recorded, never retried ---


def test_call_fails_if_policy_changed_before_approval(client: TestClient) -> None:
    received = use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)
    # The admin removes the approval rule while the request waits.
    rule = next(p for p in client.get("/policies", headers=ADMIN).json() if p["effect"] == "require_approval")
    client.delete(f"/policies/{rule['id']}", headers=ADMIN)

    body = client.post(f"/approvals/{approval_id}/approve", headers=ADMIN).json()
    assert body["status"] == "failed"
    assert body["error"] == "call is no longer allowed"
    assert received == []


def test_tool_error_is_recorded_as_failed_and_not_retried(client: TestClient) -> None:
    received = use_fake_tool(lambda request: httpx.Response(500))
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)

    body = client.post(f"/approvals/{approval_id}/approve", headers=ADMIN).json()
    assert body["status"] == "failed"
    assert body["error"] == "tool replied with status 500"
    assert client.post(f"/approvals/{approval_id}/approve", headers=ADMIN).status_code == 409
    assert len(received) == 1


# --- The agent checks on its request ---


def test_agent_sees_its_own_result(client: TestClient) -> None:
    use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)
    assert client.get(f"/approvals/{approval_id}", headers=agent).json()["status"] == "pending"

    client.post(f"/approvals/{approval_id}/approve", headers=ADMIN)
    body = client.get(f"/approvals/{approval_id}", headers=agent).json()
    assert body["status"] == "executed"
    assert body["result"] == {"refunded": True}


def test_agent_cannot_see_another_agents_approval(client: TestClient) -> None:
    agent = setup_refunds(client)
    other = setup_refunds(client, name="other_agent")
    approval_id = request_large_refund(client, agent)
    assert client.get(f"/approvals/{approval_id}", headers=other).status_code == 404


# --- THE Phase 6 test: "an approved call runs only once" ---


def test_ten_parallel_approves_run_the_tool_exactly_once(client: TestClient) -> None:
    def slow_refund_tool(request: httpx.Request) -> httpx.Response:
        time.sleep(0.2)  # a slow tool widens the window for a race
        return httpx.Response(200, json={"refunded": True})

    received = use_fake_tool(slow_refund_tool)
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)

    def click_approve(_: int) -> int:
        return client.post(f"/approvals/{approval_id}/approve", headers=ADMIN).status_code

    # 10 threads = 10 admins clicking "Approve" at the same moment.
    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(pool.map(click_approve, range(10)))

    assert sorted(codes) == [200] + [409] * 9
    assert len(received) == 1  # the refund happened exactly once
