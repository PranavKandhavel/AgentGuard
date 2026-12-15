"""Phase 11 demo: park some calls, then approve / reject them IN THE BROWSER.

Needs Docker (Postgres + Redis) and three servers, each in its own terminal:
    python -m fake_tools.notes_mcp                (fake MCP server, port 8002)
    uvicorn app.main:app --port 8000              (AgentGuard)
    cd dashboard && npm run dev                   (dashboard, port 5173)
Then run:
    python scripts/demo_dashboard.py
and open http://127.0.0.1:5173 with the admin key from .env.

It parks three calls:
  - delete_note n1 and n2: approve one, reject the other
  - search_notes with an HTML/JavaScript "query": the dashboard must SHOW
    the text, not run it. If an alert box pops up, the page has an XSS hole.
"""

import secrets
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_agent import GUARD_URL, read_admin_key  # noqa: E402  (same folder)

MCP_URL = "http://127.0.0.1:8002/mcp"
XSS_PROBE = "<img src=x onerror=alert('XSS')>"


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def main() -> None:
    admin = bearer(read_admin_key())
    with httpx.Client(base_url=GUARD_URL, timeout=30.0) as client:
        for tool in ("search_notes", "delete_note"):
            client.post("/tools", json={"name": tool, "url": MCP_URL, "kind": "mcp"}, headers=admin)  # 409 = exists
            client.post(f"/tools/{tool}/activate", headers=admin)

        name = "ui_agent_" + secrets.token_hex(3)
        agent = bearer(client.post("/agents", json={"name": name}, headers=admin).json()["api_key"])
        client.post(f"/agents/{name}/activate", headers=admin)
        client.post("/policies", headers=admin, json={
            "agent": name, "tool": "delete_note", "effect": "require_approval",
            "arguments": {"note_id": {"type": "string", "pattern": "n[0-9]{1,3}"}},
        })
        # A deliberately LOOSE rule so the HTML probe gets through to the approval list.
        client.post("/policies", headers=admin, json={
            "agent": name, "tool": "search_notes", "effect": "require_approval",
            "arguments": {"query": {"type": "string", "max_length": 60}},
        })

        calls = [("delete_note", {"note_id": "n1"}), ("delete_note", {"note_id": "n2"}),
                 ("search_notes", {"query": XSS_PROBE})]
        for tool, arguments in calls:
            r = client.post("/tool-calls", json={"tool": tool, "arguments": arguments}, headers=agent)
            print(f"{tool} {arguments} -> {r.status_code} {r.json()}")
        print(f"\nAgent {name} is waiting. Open http://127.0.0.1:5173 and decide.")


if __name__ == "__main__":
    main()
