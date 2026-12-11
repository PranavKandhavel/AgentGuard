"""Phase 6 demo: a large refund waits for a human, and runs only once.

Needs two servers running first, each in its own terminal:
    uvicorn fake_tools.orders:app --port 8001     (the fake tool)
    uvicorn app.main:app --port 8000              (AgentGuard)
Then run:
    python scripts/demo_approval.py

Plays three roles to keep it to one script: the admin (sets rules, approves),
the agent (asks for refunds) and "five admins clicking Approve at once".
"""

import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_agent import GUARD_URL, read_admin_key  # noqa: E402  (same folder)

REFUND_URL = "http://127.0.0.1:8001/refund"


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def setup(client: httpx.Client, admin: dict[str, str]) -> tuple[str, str]:
    """A fresh agent that may refund up to 100 alone, and 101+ only with approval."""
    name = "refund_agent_" + secrets.token_hex(3)
    api_key = client.post("/agents", json={"name": name}, headers=admin).json()["api_key"]
    client.post(f"/agents/{name}/activate", headers=admin)
    client.post("/tools", json={"name": "refund", "url": REFUND_URL}, headers=admin)  # 409 if it exists: fine
    client.post("/tools/refund/activate", headers=admin)
    order_id = {"type": "string", "pattern": "[A-Z][0-9]{1,9}"}
    for effect, amount in [
        ("allow", {"type": "integer", "min_value": 1, "max_value": 100}),
        ("require_approval", {"type": "integer", "min_value": 101, "max_value": 10000}),
    ]:
        rule = {"agent": name, "tool": "refund", "effect": effect,
                "arguments": {"order_id": order_id, "amount": amount}}
        client.post("/policies", json=rule, headers=admin)
    print(f"Registered {name}: refunds 1-100 allowed, 101-10000 need approval.")
    return name, api_key


def show(label: str, response: httpx.Response) -> Any:
    print(f"\n{label}\n  {response.status_code}  {response.json()}")
    return response.json()


def main() -> None:
    admin = bearer(read_admin_key())
    with httpx.Client(base_url=GUARD_URL, timeout=10.0) as client:
        _, api_key = setup(client, admin)
        agent = bearer(api_key)

        show("1. Small refund (50): runs at once", client.post(
            "/tool-calls", json={"tool": "refund", "arguments": {"order_id": "A100", "amount": 50}}, headers=agent))

        reply = show("2. Large refund (500): parked for a human (202)", client.post(
            "/tool-calls", json={"tool": "refund", "arguments": {"order_id": "A101", "amount": 500}}, headers=agent))
        approval_id = reply["approval_id"]

        show("3. Agent checks on it: still pending", client.get(f"/approvals/{approval_id}", headers=agent))
        show("4. Agent tries to approve itself: refused", client.post(f"/approvals/{approval_id}/approve", headers=agent))

        pending = client.get("/approvals?status=pending", headers=admin).json()
        print(f"\n5. Admin's pending list: {[(a['id'], a['tool_name'], a['arguments']) for a in pending]}")

        def click(_: int) -> int:
            return client.post(f"/approvals/{approval_id}/approve", headers=admin).status_code

        with ThreadPoolExecutor(max_workers=5) as pool:
            codes = list(pool.map(click, range(5)))
        print(f"\n6. Five admins click Approve at the same moment: {codes}")

        show("7. Agent checks again: executed, with the tool's result",
             client.get(f"/approvals/{approval_id}", headers=agent))

        reply = client.post("/tool-calls", json={"tool": "refund", "arguments": {"order_id": "A102", "amount": 900}},
                            headers=agent).json()
        client.post(f"/approvals/{reply['approval_id']}/reject", headers=admin)
        show("8. Another large refund (900), rejected by the admin: never runs",
             client.get(f"/approvals/{reply['approval_id']}", headers=agent))

        show("9. Huge refund (50000): matches no rule, blocked outright", client.post(
            "/tool-calls", json={"tool": "refund", "arguments": {"order_id": "A100", "amount": 50000}}, headers=agent))
    print("\nLook at 'refunds_done_by_tool' in 1 and 7: the counter rose by exactly 1 per refund.")


if __name__ == "__main__":
    main()
