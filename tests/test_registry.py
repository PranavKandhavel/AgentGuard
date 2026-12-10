"""Tests for the agent and tool registry endpoints (uses the test database)."""

from fastapi.testclient import TestClient

from tests.conftest import ADMIN


# --- Agents ---

def test_register_agent_returns_201_and_starts_inactive(client: TestClient) -> None:
    response = client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN)
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "demo_agent"
    assert body["is_active"] is False  # deny by default
    assert isinstance(body["id"], int)


def test_registered_agent_appears_in_list(client: TestClient) -> None:
    client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN)
    client.post("/agents", json={"name": "email_bot"}, headers=ADMIN)
    names = [a["name"] for a in client.get("/agents", headers=ADMIN).json()]
    assert names == ["demo_agent", "email_bot"]


def test_duplicate_agent_is_rejected_with_409(client: TestClient) -> None:
    client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN)
    response = client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN)
    assert response.status_code == 409


def test_agent_cannot_register_itself_as_active(client: TestClient) -> None:
    response = client.post("/agents", json={"name": "sneaky", "is_active": True}, headers=ADMIN)
    assert response.status_code == 422  # extra field forbidden


def test_bad_agent_name_is_rejected(client: TestClient) -> None:
    response = client.post("/agents", json={"name": "bot\nFAKE LOG"}, headers=ADMIN)
    assert response.status_code == 422


# --- Tools ---

def test_register_tool_returns_201_and_starts_inactive(client: TestClient) -> None:
    response = client.post("/tools", json={"name": "send_email", "description": "Fake email"}, headers=ADMIN)
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "send_email"
    assert body["description"] == "Fake email"
    assert body["is_active"] is False


def test_registered_tool_appears_in_list(client: TestClient) -> None:
    client.post("/tools", json={"name": "send_email"}, headers=ADMIN)
    names = [t["name"] for t in client.get("/tools", headers=ADMIN).json()]
    assert names == ["send_email"]


def test_duplicate_tool_is_rejected_with_409(client: TestClient) -> None:
    client.post("/tools", json={"name": "send_email"}, headers=ADMIN)
    response = client.post("/tools", json={"name": "send_email"}, headers=ADMIN)
    assert response.status_code == 409


def test_bad_tool_name_is_rejected(client: TestClient) -> None:
    response = client.post("/tools", json={"name": "Send-Email"}, headers=ADMIN)
    assert response.status_code == 422


# --- Tool url ---

def test_tool_url_is_saved_and_returned(client: TestClient) -> None:
    url = "http://127.0.0.1:8001/lookup_order"
    response = client.post("/tools", json={"name": "lookup_order", "url": url}, headers=ADMIN)
    assert response.status_code == 201
    assert response.json()["url"] == url


def test_tool_url_defaults_to_empty(client: TestClient) -> None:
    response = client.post("/tools", json={"name": "send_email"}, headers=ADMIN)
    assert response.json()["url"] == ""


# --- Activation ---

def test_activate_agent_switches_it_on(client: TestClient) -> None:
    client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN)
    response = client.post("/agents/demo_agent/activate", headers=ADMIN)
    assert response.status_code == 200
    assert response.json()["is_active"] is True
    # It stays on: the change was saved, not just returned.
    assert client.get("/agents", headers=ADMIN).json()[0]["is_active"] is True


def test_activate_unknown_agent_returns_404(client: TestClient) -> None:
    response = client.post("/agents/ghost/activate", headers=ADMIN)
    assert response.status_code == 404


def test_activate_tool_with_url_switches_it_on(client: TestClient) -> None:
    client.post("/tools", json={"name": "lookup_order", "url": "http://127.0.0.1:8001/lookup_order"}, headers=ADMIN)
    response = client.post("/tools/lookup_order/activate", headers=ADMIN)
    assert response.status_code == 200
    assert response.json()["is_active"] is True


def test_activate_tool_without_url_is_refused(client: TestClient) -> None:
    client.post("/tools", json={"name": "send_email"}, headers=ADMIN)
    response = client.post("/tools/send_email/activate", headers=ADMIN)
    assert response.status_code == 409
    assert client.get("/tools", headers=ADMIN).json()[0]["is_active"] is False


def test_activate_unknown_tool_returns_404(client: TestClient) -> None:
    response = client.post("/tools/ghost/activate", headers=ADMIN)
    assert response.status_code == 404
