"""A pretend AI agent that calls a tool THROUGH AgentGuard.

Needs two servers running first, each in its own terminal:
    uvicorn fake_tools.orders:app --port 8001     (the fake tool)
    uvicorn app.main:app --port 8000              (AgentGuard)
Then run:
    python scripts/demo_agent.py

The agent only ever talks to AgentGuard (port 8000). It never contacts the
tool directly: AgentGuard decides whether to forward the call.
"""

import secrets
from pathlib import Path
from typing import Any

import httpx

GUARD_URL = "http://127.0.0.1:8000"
TOOL_URL = "http://127.0.0.1:8001/lookup_order"
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def read_admin_key() -> str:
    """Read ADMIN_API_KEY from the project's .env file (never hardcoded here).

    In real life the ADMIN does setup, and the agent only ever gets its own
    key. This demo plays both roles to keep things to one script.
    """
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith("ADMIN_API_KEY="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("ADMIN_API_KEY is missing from .env")


def setup(client: httpx.Client, admin_key: str) -> str:
    """Register a fresh demo agent, activate it and the tool. Return its API key.

    A NEW agent each run (demo_agent_ab12...) because a key is shown only once,
    at registration. A 409 for the tool means "already registered": fine.
    """
    name = "demo_agent_" + secrets.token_hex(3)
    admin = {"Authorization": f"Bearer {admin_key}"}
    api_key = client.post("/agents", json={"name": name}, headers=admin).json()["api_key"]
    client.post(f"/agents/{name}/activate", headers=admin)
    client.post("/tools", json={"name": "lookup_order", "url": TOOL_URL}, headers=admin)
    client.post("/tools/lookup_order/activate", headers=admin)
    # Phase 5: deny by default, so the admin must allow this agent explicitly:
    # lookup_order only, with exactly one argument shaped like "A100".
    rule = {
        "agent": name,
        "tool": "lookup_order",
        "effect": "allow",
        "arguments": {"order_id": {"type": "string", "pattern": "[A-Z][0-9]{1,9}"}},
    }
    client.post("/policies", json=rule, headers=admin)
    # Never print the key, not even part of it: terminals and logs get shared.
    print(f"Registered {name} and received its API key (kept in memory, not printed).")
    return api_key


def call_tool(client: httpx.Client, label: str, api_key: str, tool: str, arguments: dict[str, Any]) -> None:
    """Send one tool call to AgentGuard and print what came back."""
    body = {"tool": tool, "arguments": arguments}
    headers = {"Authorization": f"Bearer {api_key}"}
    response = client.post("/tool-calls", json=body, headers=headers)
    print()
    print(label)
    print(f"  {tool} {arguments}")
    print(f"  {response.status_code}  {response.json()}")


def main() -> None:
    with httpx.Client(base_url=GUARD_URL, timeout=10.0) as client:
        api_key = setup(client, read_admin_key())
        call_tool(client, "1. Allowed call", api_key, "lookup_order", {"order_id": "A100"})
        call_tool(client, "2. Tool says 'not found' (tool replied 404)", api_key, "lookup_order", {"order_id": "Z999"})
        call_tool(client, "3. Made-up key (unknown agent)", "ag_i_am_not_real", "lookup_order", {"order_id": "A100"})
        call_tool(client, "4. Unknown tool", api_key, "delete_everything", {})
        call_tool(client, "5. Blocked by policy: bad argument value", api_key, "lookup_order", {"order_id": "A100' OR '1'='1"})
        call_tool(client, "6. Blocked by policy: extra argument", api_key, "lookup_order", {"order_id": "A100", "show_card": True})

        # Swap the long-lived API key for a 15-minute token, then use the token.
        token_reply = client.post("/token", headers={"Authorization": f"Bearer {api_key}"}).json()
        print(f"\n(Got a JWT that expires in {token_reply['expires_in']} seconds)")
        call_tool(client, "7. Same call, using the JWT instead of the key", token_reply["access_token"], "lookup_order", {"order_id": "A101"})
        stranger = client.post("/agents", json={"name": "intruder"})
        print()
        print("8. Stranger tries to register itself (no admin key)")
        print(f"  {stranger.status_code}  {stranger.json()}")
    print()
    print("Now stop the fake tool (Ctrl+C in its terminal) and run this again: call 1 becomes 502.")


if __name__ == "__main__":
    main()
