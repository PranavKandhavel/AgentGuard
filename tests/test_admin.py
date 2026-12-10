"""Tests for require_admin: only the admin key may manage agents and tools."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import ADMIN

# Every admin endpoint, with a valid body where one is needed.
ADMIN_ENDPOINTS = [
    ("POST", "/agents", {"name": "demo_agent"}),
    ("GET", "/agents", None),
    ("POST", "/tools", {"name": "lookup_order"}),
    ("GET", "/tools", None),
    ("POST", "/agents/demo_agent/activate", None),
    ("POST", "/tools/lookup_order/activate", None),
]


def send(client: TestClient, method: str, path: str, body: dict | None, headers: dict[str, str]):
    return client.request(method, path, json=body, headers=headers)


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ENDPOINTS)
def test_no_key_is_rejected(client: TestClient, method: str, path: str, body: dict | None) -> None:
    response = send(client, method, path, body, headers={})
    assert response.status_code == 401


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ENDPOINTS)
def test_wrong_key_is_rejected(client: TestClient, method: str, path: str, body: dict | None) -> None:
    response = send(client, method, path, body, headers={"Authorization": "Bearer guess"})
    assert response.status_code == 401


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ENDPOINTS)
def test_agent_key_is_not_an_admin_key(
    client: TestClient, method: str, path: str, body: dict | None
) -> None:
    agent_key = client.post("/agents", json={"name": "some_agent"}, headers=ADMIN).json()["api_key"]
    client.post("/agents/some_agent/activate", headers=ADMIN)
    response = send(client, method, path, body, headers={"Authorization": f"Bearer {agent_key}"})
    assert response.status_code == 401


def test_admin_key_works(client: TestClient) -> None:
    assert client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN).status_code == 201
    assert client.get("/agents", headers=ADMIN).status_code == 200


def test_rejected_register_creates_nothing(client: TestClient) -> None:
    client.post("/agents", json={"name": "intruder"})  # no admin key
    names = [a["name"] for a in client.get("/agents", headers=ADMIN).json()]
    assert "intruder" not in names


def test_stranger_cannot_self_register_and_call(client: TestClient) -> None:
    # The hole step 3 closes: register yourself, activate yourself, call a tool.
    register = client.post("/agents", json={"name": "intruder"})
    activate = client.post("/agents/intruder/activate")
    assert register.status_code == 401
    assert activate.status_code == 401
