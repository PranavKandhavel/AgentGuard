"""Phase 10 demo: an MCP tool works through the guard.

Needs Docker (Postgres + Redis) and two servers, each in its own terminal:
    python -m fake_tools.notes_mcp                (fake MCP server, port 8002)
    uvicorn app.main:app --port 8000              (AgentGuard)
Then run:
    python scripts/demo_mcp.py

The fake notes live in memory: restart notes_mcp to get deleted notes back.
"""

import secrets
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_agent import GUARD_URL, read_admin_key  # noqa: E402  (same folder)

MCP_URL = "http://127.0.0.1:8002/mcp"


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def setup(client: httpx.Client, admin: dict[str, str]) -> dict[str, str]:
    """Register the two MCP tools and a fresh agent with one rule for each."""
    for tool in ("search_notes", "delete_note"):
        # 409 if it already exists from an earlier run: fine.
        client.post("/tools", json={"name": tool, "url": MCP_URL, "kind": "mcp"}, headers=admin)
        client.post(f"/tools/{tool}/activate", headers=admin)

    name = "mcp_agent_" + secrets.token_hex(3)
    api_key = client.post("/agents", json={"name": name}, headers=admin).json()["api_key"]
    client.post(f"/agents/{name}/activate", headers=admin)
    client.post("/policies", headers=admin, json={
        "agent": name, "tool": "search_notes", "effect": "allow",
        "arguments": {"query": {"type": "string", "max_length": 40}},
    })
    client.post("/policies", headers=admin, json={
        "agent": name, "tool": "delete_note", "effect": "require_approval",
        "arguments": {"note_id": {"type": "string", "pattern": "n[0-9]{1,3}"}},
    })
    print(f"Registered {name}: search_notes allowed, delete_note needs a human")
    return bearer(api_key)


def call(client: httpx.Client, agent: dict[str, str], tool: str, **arguments: str) -> httpx.Response:
    return client.post("/tool-calls", json={"tool": tool, "arguments": arguments}, headers=agent)


def show(label: str, r: httpx.Response) -> None:
    print(f"{label:34} -> {r.status_code} {r.json()}")


def main() -> None:
    admin = bearer(read_admin_key())
    with httpx.Client(base_url=GUARD_URL, timeout=30.0) as client:
        agent = setup(client, admin)

        print("\n--- Allowed MCP calls ---")
        show("search_notes('shipping')", call(client, agent, "search_notes", query="shipping"))
        show("search_notes('escalation') masked", call(client, agent, "search_notes", query="escalation"))

        print("\n--- Phase 9 checks still apply to MCP ---")
        show("search_notes('refund') poisoned", call(client, agent, "search_notes", query="refund"))
        show("search_notes(SQL injection)", call(client, agent, "search_notes", query="x' OR 1=1 --"))

        print("\n--- Deny by default ---")
        show("unregistered MCP tool", call(client, agent, "format_disk"))
        show("delete_note('all') bad argument", call(client, agent, "delete_note", note_id="all"))

        print("\n--- Approval: delete_note waits for a human ---")
        parked = call(client, agent, "delete_note", note_id="n2")
        show("delete_note('n2')", parked)
        approval_id = parked.json()["approval_id"]
        first = client.post(f"/approvals/{approval_id}/approve", headers=admin)
        print(f"{'admin approves':34} -> {first.status_code} status={first.json()['status']} result={first.json()['result']}")
        second = client.post(f"/approvals/{approval_id}/approve", headers=admin)
        print(f"{'admin approves AGAIN':34} -> {second.status_code} {second.json()}")
        show("search_notes('shipping') again", call(client, agent, "search_notes", query="shipping"))

        verify = client.get("/audit/verify", headers=admin).json()
        print(f"\nAudit chain intact: {verify['intact']} ({verify['entries']} entries)")


if __name__ == "__main__":
    main()
