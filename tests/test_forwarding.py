"""Tests for POST /tool-calls: the checks, and forwarding to a (fake) tool.

No real tool server runs here. httpx.MockTransport lets a test supply a plain
function that plays the tool: httpx calls it instead of using the network.
"""

from collections.abc import Callable, Iterator

import httpx
from fastapi.testclient import TestClient

from tests.conftest import ADMIN

from app.auth import hash_api_key
from app.forwarder import get_http_client
from app.main import app

TOOL_URL = "http://127.0.0.1:8001/lookup_order"
CALL = {"tool": "lookup_order", "arguments": {"order_id": "A100"}}

Handler = Callable[[httpx.Request], httpx.Response]


def use_fake_tool(handler: Handler) -> list[httpx.Request]:
    """Make AgentGuard's HTTP client talk to `handler` instead of the network.

    Returns a list that fills up with every request the "tool" received,
    so a test can check what was (or was not) forwarded.
    """
    received: list[httpx.Request] = []

    def recording_handler(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return handler(request)

    def fake_client() -> Iterator[httpx.Client]:
        with httpx.Client(transport=httpx.MockTransport(recording_handler)) as client:
            yield client

    app.dependency_overrides[get_http_client] = fake_client
    return received


def setup_active(client: TestClient) -> dict[str, str]:
    """Register and switch on demo_agent and the lookup_order tool.

    Returns the request headers that authenticate as demo_agent.
    """
    api_key = client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN).json()["api_key"]
    client.post("/agents/demo_agent/activate", headers=ADMIN)
    client.post("/tools", json={"name": "lookup_order", "url": TOOL_URL}, headers=ADMIN)
    client.post("/tools/lookup_order/activate", headers=ADMIN)
    # Phase 5: without a rule every call is denied, so allow this one.
    client.post("/policies", json=ALLOW_LOOKUP_ORDER, headers=ADMIN)
    return auth(api_key)


# demo_agent may call lookup_order with one argument: an order id like "A100".
ALLOW_LOOKUP_ORDER = {
    "agent": "demo_agent",
    "tool": "lookup_order",
    "effect": "allow",
    "arguments": {"order_id": {"type": "string", "pattern": "[A-Z][0-9]{1,9}"}},
}


def auth(api_key: str) -> dict[str, str]:
    """Headers that send api_key the standard way."""
    return {"Authorization": f"Bearer {api_key}"}


def ok_tool(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"order_id": "A100", "status": "shipped"})


# --- Allowed: the call goes through ---

def test_allowed_call_is_forwarded_and_result_returned(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)

    response = client.post("/tool-calls", json=CALL, headers=headers)

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "agent_id": "demo_agent",  # taken from the key, not from the body
        "tool": "lookup_order",
        "result": {"order_id": "A100", "status": "shipped"},
        "masked": {},  # Phase 9: nothing sensitive in this reply
    }
    # The tool got exactly one call, at the registered url, with the arguments.
    assert len(received) == 1
    assert str(received[0].url) == TOOL_URL
    assert received[0].read() == b'{"order_id":"A100"}'


# --- Blocked: nothing reaches the tool ---

def test_unknown_tool_is_blocked(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    response = client.post("/tool-calls", json={**CALL, "tool": "delete_everything"}, headers=headers)
    assert response.status_code == 403
    assert received == []


def test_inactive_tool_is_blocked(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    client.post("/tools", json={"name": "send_email", "url": TOOL_URL}, headers=ADMIN)  # never activated
    response = client.post("/tool-calls", json={**CALL, "tool": "send_email"}, headers=headers)
    assert response.status_code == 403
    assert received == []


# --- The tool misbehaves ---

def test_tool_timeout_returns_504(client: TestClient) -> None:
    def slow_tool(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    use_fake_tool(slow_tool)
    headers = setup_active(client)
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 504


def test_tool_unreachable_returns_502(client: TestClient) -> None:
    def down_tool(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    use_fake_tool(down_tool)
    headers = setup_active(client)
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 502


def test_tool_error_returns_502_without_leaking_its_body(client: TestClient) -> None:
    def broken_tool(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Traceback: password=hunter2 in /srv/secret.py")

    use_fake_tool(broken_tool)
    headers = setup_active(client)
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 502
    assert "hunter2" not in response.text


def test_tool_redirect_is_not_followed(client: TestClient) -> None:
    def redirecting_tool(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/"})

    received = use_fake_tool(redirecting_tool)
    headers = setup_active(client)
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 502
    assert len(received) == 1  # only the first request; the redirect was not followed


def test_tool_reply_that_is_not_json_returns_502(client: TestClient) -> None:
    use_fake_tool(lambda request: httpx.Response(200, text="<html>not json</html>"))
    headers = setup_active(client)
    response = client.post("/tool-calls", json=CALL, headers=headers)
    assert response.status_code == 502


# --- Registration uses is_safe_tool_url ---

def test_tool_with_unsafe_url_cannot_be_registered(client: TestClient) -> None:
    response = client.post(
        "/tools", json={"name": "metadata", "url": "http://169.254.169.254/latest/meta-data/"}, headers=ADMIN
    )
    assert response.status_code == 422


# --- Authentication: nothing reaches the tool without a valid key ---

def test_no_key_returns_401(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    setup_active(client)
    response = client.post("/tool-calls", json=CALL)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert received == []


def test_wrong_key_returns_401(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    setup_active(client)
    response = client.post("/tool-calls", json=CALL, headers=auth("ag_made_up_key"))
    assert response.status_code == 401
    assert received == []


def test_malformed_header_returns_401(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    api_key = headers["Authorization"].split(" ")[1]
    response = client.post("/tool-calls", json=CALL, headers={"Authorization": f"Basic {api_key}"})
    assert response.status_code == 401
    assert received == []


def test_stolen_hash_does_not_work_as_a_key(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    api_key = headers["Authorization"].split(" ")[1]
    response = client.post("/tool-calls", json=CALL, headers=auth(hash_api_key(api_key)))
    assert response.status_code == 401
    assert received == []


def test_inactive_agent_with_valid_key_returns_403(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    setup_active(client)
    sleepy_key = client.post("/agents", json={"name": "sleepy_agent"}, headers=ADMIN).json()["api_key"]
    response = client.post("/tool-calls", json=CALL, headers=auth(sleepy_key))
    assert response.status_code == 403
    assert received == []


def test_body_cannot_claim_another_identity(client: TestClient) -> None:
    received = use_fake_tool(ok_tool)
    headers = setup_active(client)
    response = client.post("/tool-calls", json={**CALL, "agent_id": "admin_agent"}, headers=headers)
    assert response.status_code == 422  # agent_id is no longer an allowed field
    assert received == []


def test_no_key_and_bad_body_returns_401_not_422(client: TestClient) -> None:
    # Strangers are rejected before we even look at the body: they learn nothing.
    response = client.post("/tool-calls", json={"nonsense": True})
    assert response.status_code == 401


# --- Body validation (moved from test_main.py; needs a valid key now) ---

def test_missing_tool_field_is_rejected(client: TestClient) -> None:
    headers = setup_active(client)
    response = client.post("/tool-calls", json={"arguments": {}}, headers=headers)
    assert response.status_code == 422


def test_wrong_type_is_rejected(client: TestClient) -> None:
    headers = setup_active(client)
    response = client.post("/tool-calls", json={**CALL, "tool": ["lookup_order"]}, headers=headers)
    assert response.status_code == 422


def test_extra_field_is_rejected(client: TestClient) -> None:
    headers = setup_active(client)
    response = client.post("/tool-calls", json={**CALL, "admin": True}, headers=headers)
    assert response.status_code == 422


def test_bad_tool_name_is_rejected(client: TestClient) -> None:
    headers = setup_active(client)
    response = client.post("/tool-calls", json={**CALL, "tool": "../etc/passwd"}, headers=headers)
    assert response.status_code == 422
