"""Tests for WHAT gets logged, and for /audit and /audit/verify.

Every test reads the log back through GET /audit, the way an admin would.
"""

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.conftest import ADMIN
from tests.test_approval_flow import refund_tool, request_large_refund, setup_refunds
from tests.test_forwarding import CALL, auth, setup_active, use_fake_tool


def audit(client: TestClient) -> list[dict[str, Any]]:
    return client.get("/audit?limit=1000", headers=ADMIN).json()


def actions(client: TestClient) -> list[str]:
    return [e["action"] for e in audit(client)]


def find(client: TestClient, action: str) -> list[dict[str, Any]]:
    return [e for e in audit(client) if e["action"] == action]


def verify(client: TestClient, known_hash: str | None = None) -> dict[str, Any]:
    url = "/audit/verify" + (f"?known_hash={known_hash}" if known_hash else "")
    return client.get(url, headers=ADMIN).json()


def attacker_sql(engine, sql: str) -> None:
    """Someone with full database rights: trigger off, change, trigger on."""
    with Session(engine) as session:
        session.execute(text("ALTER TABLE audit_log DISABLE TRIGGER USER"))
        session.execute(text(sql))
        session.execute(text("ALTER TABLE audit_log ENABLE TRIGGER USER"))
        session.commit()


def break_the_audit_log(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every audit write fail, as if the database refused it."""
    def broken(*args: object, **kwargs: object) -> None:
        raise OperationalError("INSERT INTO audit_log", {}, Exception("disk full"))

    monkeypatch.setattr("app.audit.append_event", broken)


# --- Failed logins are logged, the credential never is ---


def test_unknown_agent_key_is_logged_without_the_key(client: TestClient) -> None:
    response = client.post("/tool-calls", json=CALL, headers=auth("ag_made_up_key_12345"))
    assert response.status_code == 401
    entry = find(client, "auth.failed")[-1]
    assert entry["actor"] == "unknown"
    assert entry["target"] == "/tool-calls"
    assert "ag_made_up_key_12345" not in json.dumps(audit(client))


def test_wrong_admin_key_is_logged_without_the_key(client: TestClient) -> None:
    client.get("/agents", headers=auth("wrong_admin_key_999"))
    entry = find(client, "auth.failed")[-1]
    assert entry["details"]["reason"] == "admin key required"
    assert "wrong_admin_key_999" not in json.dumps(audit(client))


# --- Admin actions: one entry, same transaction; failures logged too ---


def test_register_agent_is_logged_and_its_key_is_not(client: TestClient) -> None:
    api_key = client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN).json()["api_key"]
    entry = find(client, "agent.register")[-1]
    assert (entry["actor"], entry["target"], entry["outcome"]) == ("admin", "demo_agent", "succeeded")
    assert api_key not in json.dumps(audit(client))


def test_duplicate_register_is_logged_as_failed(client: TestClient) -> None:
    client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN)
    assert client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN).status_code == 409
    outcomes = [e["outcome"] for e in find(client, "agent.register")]
    assert outcomes == ["succeeded", "failed"]


def test_failed_activation_is_logged_as_failed(client: TestClient) -> None:
    client.post("/tools", json={"name": "no_url_tool"}, headers=ADMIN)
    assert client.post("/tools/no_url_tool/activate", headers=ADMIN).status_code == 409
    entry = find(client, "tool.activate")[-1]
    assert entry["outcome"] == "failed"
    assert entry["details"]["reason"] == "tool has no url; cannot activate"


def test_policy_create_and_delete_are_logged(client: TestClient) -> None:
    setup_active(client)
    policy_id = client.get("/policies", headers=ADMIN).json()[0]["id"]
    client.delete(f"/policies/{policy_id}", headers=ADMIN)
    created = find(client, "policy.create")[-1]
    deleted = find(client, "policy.delete")[-1]
    assert created["target"] == deleted["target"] == f"policy:{policy_id}"
    assert deleted["details"]["effect"] == "allow"  # what the deleted rule said


def test_change_and_entry_are_saved_together(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    client.post("/tools", json={"name": "lookup_order", "url": "http://127.0.0.1:8001/x"}, headers=ADMIN)
    break_the_audit_log(monkeypatch)
    assert client.post("/tools/lookup_order/activate", headers=ADMIN).status_code == 503
    monkeypatch.undo()
    # The log could not be written, so the change was rolled back too.
    assert client.get("/tools", headers=ADMIN).json()[0]["is_active"] is False


# --- Tool calls: intent before, result after; names but never values ---


def test_allowed_call_logs_intent_then_result(client: TestClient) -> None:
    use_fake_tool(lambda request: httpx.Response(200, json={"ok": True}))
    agent = setup_active(client)
    client.post("/tool-calls", json=CALL, headers=agent)
    log = audit(client)
    intent = next(e for e in log if e["action"] == "tool_call.forwarding")
    result = next(e for e in log if e["action"] == "tool_call.completed")
    assert intent["id"] < result["id"]
    assert intent["outcome"] == "intent"
    assert intent["details"]["arguments"] == ["order_id"]
    assert result["details"] == {"intent_id": intent["id"], "status_code": 200}


def test_argument_values_are_never_logged(client: TestClient) -> None:
    use_fake_tool(lambda request: httpx.Response(200, json={"ok": True}))
    agent = setup_active(client)
    client.post("/tool-calls", json={"tool": "lookup_order", "arguments": {"order_id": "Q4242"}}, headers=agent)
    assert "Q4242" not in json.dumps(audit(client))


def test_tool_error_is_logged_as_result(client: TestClient) -> None:
    use_fake_tool(lambda request: httpx.Response(500))
    agent = setup_active(client)
    client.post("/tool-calls", json=CALL, headers=agent)
    result = find(client, "tool_call.completed")[-1]
    assert (result["outcome"], result["details"]["status_code"]) == ("error", 502)


def test_denied_call_is_logged_with_reason(client: TestClient) -> None:
    received = use_fake_tool(lambda request: httpx.Response(200, json={}))
    agent = setup_active(client)
    client.post("/tool-calls", json={"tool": "lookup_order", "arguments": {"order_id": "bad!"}}, headers=agent)
    entry = find(client, "tool_call.denied")[-1]
    assert entry["details"]["reason"] == "argument 'order_id' has a value that is not allowed"
    assert "tool_call.forwarding" not in actions(client)
    assert received == []


def test_no_audit_log_means_no_tool_call(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    received = use_fake_tool(lambda request: httpx.Response(200, json={}))
    agent = setup_active(client)
    break_the_audit_log(monkeypatch)
    response = client.post("/tool-calls", json=CALL, headers=agent)
    assert response.status_code == 503
    assert received == []  # fail closed: could not log the intent, so never forwarded


# --- Approvals ---


def test_approval_flow_is_logged_end_to_end(client: TestClient) -> None:
    use_fake_tool(refund_tool)
    agent = setup_refunds(client)
    approval_id = request_large_refund(client, agent)
    client.post(f"/approvals/{approval_id}/approve", headers=ADMIN)
    client.post(f"/approvals/{approval_id}/approve", headers=ADMIN)  # second click
    target = f"approval:{approval_id}"
    flow = [(e["action"], e["outcome"]) for e in audit(client)
            if e["target"] == target or e["details"].get("approval_id") == approval_id]
    assert flow == [
        ("tool_call.parked", "pending"),
        ("approval.approve", "succeeded"),
        ("approval.executed", "ok"),
        ("approval.approve", "failed"),
    ]
    assert verify(client)["intact"] is True


def test_expiry_is_logged_by_system(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    agent = setup_refunds(client)
    monkeypatch.setattr("app.main.APPROVAL_LIFETIME", __import__("datetime").timedelta(seconds=-1))
    approval_id = request_large_refund(client, agent)
    client.get("/approvals", headers=ADMIN)
    entry = find(client, "approval.expired")[-1]
    assert (entry["actor"], entry["target"]) == ("system", f"approval:{approval_id}")


# --- /audit and /audit/verify ---


def test_audit_endpoints_need_the_admin_key(client: TestClient) -> None:
    agent = setup_active(client)
    assert client.get("/audit", headers=agent).status_code == 401
    assert client.get("/audit/verify", headers=agent).status_code == 401


def test_honest_log_verifies(client: TestClient) -> None:
    use_fake_tool(lambda request: httpx.Response(200, json={}))
    agent = setup_active(client)
    client.post("/tool-calls", json=CALL, headers=agent)
    result = verify(client)
    assert result["intact"] is True
    assert result["entries"] == len(audit(client))
    assert result["problem"] is None


def test_verify_finds_the_edited_entry(client: TestClient, test_engine) -> None:
    setup_active(client)
    target = find(client, "tool.activate")[-1]["id"]
    attacker_sql(test_engine, f"UPDATE audit_log SET outcome = 'failed' WHERE id = {target}")
    result = verify(client)
    assert result["intact"] is False
    assert result["first_bad_id"] == target


def test_known_hash_catches_deleted_newest_entries(client: TestClient, test_engine) -> None:
    setup_active(client)
    saved = verify(client)["last_hash"]  # the admin writes this down somewhere else
    client.post("/agents", json={"name": "later_agent"}, headers=ADMIN)
    newest_before = len(audit(client))
    # The attacker deletes everything from the saved point on.
    keep = find(client, "policy.create")[-1]["id"]
    attacker_sql(test_engine, f"DELETE FROM audit_log WHERE id >= {keep}")
    assert len(audit(client)) < newest_before
    plain = verify(client)
    assert plain["intact"] is True  # the chain alone cannot see it (the known limit)
    checked = verify(client, known_hash=saved)
    assert checked["intact"] is False
    assert "cut short" in checked["problem"]
