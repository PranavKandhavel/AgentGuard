"""Tests for the HTTP endpoints in app/main.py."""

from fastapi.testclient import TestClient

from app.main import app

# TestClient sends fake HTTP requests straight to our app (no real server needed).
client = TestClient(app)

VALID_CALL = {
    "agent_id": "demo_agent",
    "tool": "send_email",
    "arguments": {"to": "test@example.com"},
}


def test_root_returns_greeting() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"message": "Hello from AgentGuard"}


def test_health_returns_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_valid_tool_call_is_received() -> None:
    response = client.post("/tool-calls", json=VALID_CALL)
    assert response.status_code == 200
    assert response.json() == {
        "status": "received",
        "agent_id": "demo_agent",
        "tool": "send_email",
    }


def test_missing_field_is_rejected() -> None:
    body = {"agent_id": "demo_agent"}  # no "tool"
    response = client.post("/tool-calls", json=body)
    assert response.status_code == 422


def test_wrong_type_is_rejected() -> None:
    body = {**VALID_CALL, "tool": ["send_email"]}  # list, not str
    response = client.post("/tool-calls", json=body)
    assert response.status_code == 422


def test_extra_field_is_rejected() -> None:
    body = {**VALID_CALL, "admin": True}  # field we never declared
    response = client.post("/tool-calls", json=body)
    assert response.status_code == 422


def test_empty_agent_id_is_rejected() -> None:
    body = {**VALID_CALL, "agent_id": ""}
    response = client.post("/tool-calls", json=body)
    assert response.status_code == 422


def test_bad_tool_name_is_rejected() -> None:
    body = {**VALID_CALL, "tool": "../etc/passwd"}
    response = client.post("/tool-calls", json=body)
    assert response.status_code == 422
