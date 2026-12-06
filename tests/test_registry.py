"""Tests for the agent and tool registry endpoints (uses the test database)."""

from fastapi.testclient import TestClient


# --- Agents ---

def test_register_agent_returns_201_and_starts_inactive(client: TestClient) -> None:
    response = client.post("/agents", json={"name": "demo_agent"})
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "demo_agent"
    assert body["is_active"] is False  # deny by default
    assert isinstance(body["id"], int)


def test_registered_agent_appears_in_list(client: TestClient) -> None:
    client.post("/agents", json={"name": "demo_agent"})
    client.post("/agents", json={"name": "email_bot"})
    names = [a["name"] for a in client.get("/agents").json()]
    assert names == ["demo_agent", "email_bot"]


def test_duplicate_agent_is_rejected_with_409(client: TestClient) -> None:
    client.post("/agents", json={"name": "demo_agent"})
    response = client.post("/agents", json={"name": "demo_agent"})
    assert response.status_code == 409


def test_agent_cannot_register_itself_as_active(client: TestClient) -> None:
    response = client.post("/agents", json={"name": "sneaky", "is_active": True})
    assert response.status_code == 422  # extra field forbidden


def test_bad_agent_name_is_rejected(client: TestClient) -> None:
    response = client.post("/agents", json={"name": "bot\nFAKE LOG"})
    assert response.status_code == 422


# --- Tools ---

def test_register_tool_returns_201_and_starts_inactive(client: TestClient) -> None:
    response = client.post("/tools", json={"name": "send_email", "description": "Fake email"})
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "send_email"
    assert body["description"] == "Fake email"
    assert body["is_active"] is False


def test_registered_tool_appears_in_list(client: TestClient) -> None:
    client.post("/tools", json={"name": "send_email"})
    names = [t["name"] for t in client.get("/tools").json()]
    assert names == ["send_email"]


def test_duplicate_tool_is_rejected_with_409(client: TestClient) -> None:
    client.post("/tools", json={"name": "send_email"})
    response = client.post("/tools", json={"name": "send_email"})
    assert response.status_code == 409


def test_bad_tool_name_is_rejected(client: TestClient) -> None:
    response = client.post("/tools", json={"name": "Send-Email"})
    assert response.status_code == 422
