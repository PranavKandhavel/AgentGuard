"""Tests for the HTTP endpoints in app/main.py."""

from fastapi.testclient import TestClient

from app.main import app

# TestClient sends fake HTTP requests straight to our app (no real server needed).
client = TestClient(app)

def test_root_returns_greeting() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"message": "Hello from AgentGuard"}


def test_health_returns_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


# The POST /tool-calls tests live in tests/test_forwarding.py: since Phase 4
# they need a registered agent with an API key, so they use the test database.
