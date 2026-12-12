"""Tests for the /policies endpoints, and for policy checks on POST /tool-calls."""

from fastapi.testclient import TestClient
from sqlalchemy import update

from app.models import Policy
from tests.conftest import ADMIN
from tests.test_forwarding import ALLOW_LOOKUP_ORDER, CALL, ok_tool, setup_active, use_fake_tool


def setup_without_policy(client: TestClient) -> dict[str, str]:
    """Like setup_active, then remove the allow rule again: no rules at all."""
    headers = setup_active(client)
    for rule in client.get("/policies", headers=ADMIN).json():
        client.delete(f"/policies/{rule['id']}", headers=ADMIN)
    return headers


# --- Tool calls: allowed ---


def test_call_allowed_by_policy_is_forwarded(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 200
    assert len(received) == 1


# --- Tool calls: blocked (and NEVER forwarded) ---


def test_no_policy_means_blocked(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_without_policy(client)
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 403
    assert response.json() == {"detail": "no policy allows this call"}
    assert received == []


def test_deny_rule_blocks_even_with_allow_rule(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    client.post("/policies", json={**ALLOW_LOOKUP_ORDER, "effect": "deny"}, headers=ADMIN)
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 403
    assert response.json() == {"detail": "denied by policy"}
    assert received == []


def test_bad_argument_value_is_blocked(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    body = {"tool": "lookup_order", "arguments": {"order_id": "a100"}}  # lowercase: fails the policy pattern
    response = client.post("/tool-calls", json=body, headers=headers)
    assert response.status_code == 403
    assert response.json() == {"detail": "argument 'order_id' has a value that is not allowed"}
    assert received == []


def test_extra_argument_is_blocked(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    body = {"tool": "lookup_order", "arguments": {"order_id": "A100", "include_card_number": True}}
    response = client.post("/tool-calls", json=body, headers=headers)
    assert response.status_code == 403
    assert received == []


def test_rule_for_another_agent_does_not_help(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_without_policy(client)
    client.post("/agents", json={"name": "other_agent"}, headers=ADMIN)
    client.post("/policies", json={**ALLOW_LOOKUP_ORDER, "agent": "other_agent"}, headers=ADMIN)
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 403
    assert received == []


def test_deleting_the_rule_blocks_again(client: TestClient) -> None:
    use_fake_tool(ok_tool)
    headers = setup_active(client)
    assert client.post("/tool-calls", json=CALL, headers=headers).status_code == 200
    rule_id = client.get("/policies", headers=ADMIN).json()[0]["id"]
    assert client.delete(f"/policies/{rule_id}", headers=ADMIN).status_code == 204
    assert client.post("/tool-calls", json=CALL, headers=headers).status_code == 403


def test_damaged_stored_rule_fails_closed(client: TestClient, test_engine) -> None:
    # Someone edits the database by hand and breaks the rule's JSON shape.
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    with test_engine.begin() as conn:
        conn.execute(update(Policy).values(arguments={"order_id": {"type": "banana"}}))
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 403
    assert response.json() == {"detail": "policy check failed"}
    assert received == []


# --- /policies endpoints ---


def test_create_and_list_policy(client: TestClient) -> None:
    setup_active(client)
    rules = client.get("/policies", headers=ADMIN).json()
    assert len(rules) == 1
    assert rules[0]["agent"] == "demo_agent"
    assert rules[0]["effect"] == "allow"
    assert rules[0]["arguments"]["order_id"]["pattern"] == "[A-Z][0-9]{1,9}"


def test_policies_need_the_admin_key(client: TestClient) -> None:
    headers = setup_active(client)  # an AGENT's key, not the admin's
    assert client.get("/policies", headers=headers).status_code == 401
    assert client.post("/policies", json=ALLOW_LOOKUP_ORDER, headers=headers).status_code == 401
    assert client.delete("/policies/1", headers=headers).status_code == 401
    assert client.get("/policies").status_code == 401


def test_policy_for_unknown_agent_or_tool_is_404(client: TestClient) -> None:
    setup_active(client)
    ghost_agent = {**ALLOW_LOOKUP_ORDER, "agent": "ghost_agent"}
    ghost_tool = {**ALLOW_LOOKUP_ORDER, "tool": "ghost_tool"}
    assert client.post("/policies", json=ghost_agent, headers=ADMIN).status_code == 404
    assert client.post("/policies", json=ghost_tool, headers=ADMIN).status_code == 404


def test_malformed_policy_is_422(client: TestClient) -> None:
    setup_active(client)
    bad_effect = {**ALLOW_LOOKUP_ORDER, "effect": "maybe"}
    bad_regex = {**ALLOW_LOOKUP_ORDER, "arguments": {"order_id": {"type": "string", "pattern": "[A-Z"}}}
    typo = {**ALLOW_LOOKUP_ORDER, "arguments": {"order_id": {"type": "string", "max_lenght": 5}}}
    for body in (bad_effect, bad_regex, typo):
        assert client.post("/policies", json=body, headers=ADMIN).status_code == 422


def test_delete_unknown_policy_is_404(client: TestClient) -> None:
    assert client.delete("/policies/999", headers=ADMIN).status_code == 404
