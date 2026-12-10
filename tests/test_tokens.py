"""Tests for JWT access tokens: the helper functions and POST /token."""

import base64
import json
from datetime import timedelta

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.models import Agent
from app.tokens import create_access_token, read_access_token
from tests.conftest import ADMIN, TEST_JWT_SECRET
from tests.test_forwarding import CALL, auth, ok_tool, setup_active, use_fake_tool

SECRET = TEST_JWT_SECRET


def b64(data: dict) -> str:
    """Base64url-encode a dict the way JWT parts are encoded (no "=" padding)."""
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


# --- The helper functions ---

def test_valid_token_gives_back_the_agent_name() -> None:
    token = create_access_token("demo_agent", SECRET)
    assert read_access_token(token, SECRET) == "demo_agent"


def test_token_is_readable_by_anyone_so_holds_no_secrets() -> None:
    token = create_access_token("demo_agent", SECRET)
    payload_part = token.split(".")[1]
    padded = payload_part + "=" * (-len(payload_part) % 4)
    assert json.loads(base64.urlsafe_b64decode(padded))["sub"] == "demo_agent"


def test_expired_token_is_rejected() -> None:
    token = create_access_token("demo_agent", SECRET, lifetime=timedelta(seconds=-1))
    assert read_access_token(token, SECRET) is None


def test_token_signed_with_another_secret_is_rejected() -> None:
    token = create_access_token("demo_agent", "someone_elses_secret_0123456789abcdef")
    assert read_access_token(token, SECRET) is None


def test_tampered_payload_is_rejected() -> None:
    header, _payload, signature = create_access_token("demo_agent", SECRET).split(".")
    forged_payload = b64({"sub": "admin_agent", "iat": 0, "exp": 9999999999})
    assert read_access_token(f"{header}.{forged_payload}.{signature}", SECRET) is None


def test_alg_none_token_is_rejected() -> None:
    # The classic attack: a token that says "no signature needed".
    header = b64({"alg": "none", "typ": "JWT"})
    payload = b64({"sub": "demo_agent", "iat": 0, "exp": 9999999999})
    assert read_access_token(f"{header}.{payload}.", SECRET) is None


def test_garbage_is_rejected() -> None:
    assert read_access_token("not.a.jwt", SECRET) is None
    assert read_access_token("", SECRET) is None


# --- POST /token ---

def test_api_key_can_be_swapped_for_a_token(client: TestClient) -> None:
    headers = setup_active(client)
    response = client.post("/token", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900  # 15 minutes
    assert read_access_token(body["access_token"], SECRET) == "demo_agent"


def test_token_endpoint_needs_a_key(client: TestClient) -> None:
    assert client.post("/token").status_code == 401
    assert client.post("/token", headers=auth("ag_made_up")).status_code == 401


def test_token_cannot_be_swapped_for_a_new_token(client: TestClient) -> None:
    # Otherwise a stolen token could be refreshed forever and never expire.
    headers = setup_active(client)
    token = client.post("/token", headers=headers).json()["access_token"]
    assert client.post("/token", headers=auth(token)).status_code == 401


def test_admin_key_cannot_get_a_token(client: TestClient) -> None:
    assert client.post("/token", headers=ADMIN).status_code == 401


def test_inactive_agent_cannot_get_a_token(client: TestClient) -> None:
    key = client.post("/agents", json={"name": "sleepy_agent"}, headers=ADMIN).json()["api_key"]
    assert client.post("/token", headers=auth(key)).status_code == 403


# --- Calling tools with a token ---

def test_tool_call_works_with_a_token(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    token = client.post("/token", headers=headers).json()["access_token"]
    response = client.post("/tool-calls", json=CALL, headers=auth(token))
    assert response.status_code == 200
    assert response.json()["agent_id"] == "demo_agent"
    assert len(received) == 1


def test_expired_token_cannot_call_tools(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    setup_active(client)
    expired = create_access_token("demo_agent", SECRET, lifetime=timedelta(seconds=-1))
    response = client.post("/tool-calls", json=CALL, headers=auth(expired))
    assert response.status_code == 401
    assert received == []


def test_forged_token_cannot_call_tools(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    setup_active(client)
    forged = create_access_token("demo_agent", "attacker_guessed_secret_0123456789ab")
    response = client.post("/tool-calls", json=CALL, headers=auth(forged))
    assert response.status_code == 401
    assert received == []


def test_token_for_unknown_agent_cannot_call_tools(client: TestClient) -> None:
    # Validly signed, but the agent does not exist (e.g. it was deleted).
    received = use_fake_tool(ok_tool)
    setup_active(client)
    ghost = create_access_token("ghost_agent", SECRET)
    response = client.post("/tool-calls", json=CALL, headers=auth(ghost))
    assert response.status_code == 401
    assert received == []


def test_deactivating_an_agent_stops_its_token_at_once(client: TestClient, test_engine) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    token = client.post("/token", headers=headers).json()["access_token"]
    # Switch the agent off directly in the database (no deactivate endpoint yet).
    with test_engine.begin() as conn:
        conn.execute(update(Agent).where(Agent.name == "demo_agent").values(is_active=False))
    response = client.post("/tool-calls", json=CALL, headers=auth(token))
    assert response.status_code == 403
    assert received == []
