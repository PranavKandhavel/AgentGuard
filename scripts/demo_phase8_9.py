"""Phase 8 + 9 demo: floods are throttled, sensitive data is masked,
injection is blocked.

Needs Docker (Postgres + Redis) and two servers, each in its own terminal:
    uvicorn fake_tools.orders:app --port 8001     (the fake tool)
    uvicorn app.main:app --port 8000              (AgentGuard)
Then run:
    python scripts/demo_phase8_9.py

The bad-key flood comes LAST: it locks out this computer's IP for up to a
minute, admin key included (that is the point of a lock-out).
"""

import secrets
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_agent import GUARD_URL, read_admin_key  # noqa: E402  (same folder)

TOOL_URL = "http://127.0.0.1:8001/lookup_order"


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def setup(client: httpx.Client, admin: dict[str, str]) -> dict[str, str]:
    """A fresh agent that may look up orders (by id like A100)."""
    name = "flood_agent_" + secrets.token_hex(3)
    api_key = client.post("/agents", json={"name": name}, headers=admin).json()["api_key"]
    client.post(f"/agents/{name}/activate", headers=admin)
    client.post("/tools", json={"name": "lookup_order", "url": TOOL_URL}, headers=admin)  # 409 if it exists: fine
    client.post("/tools/lookup_order/activate", headers=admin)
    client.post("/policies", headers=admin, json={
        "agent": name, "tool": "lookup_order", "effect": "allow",
        # A deliberately LOOSE rule (any short string), so the injection scan
        # has something to do. A tight pattern like [A-Z][0-9]{1,9} would
        # already block every attack below: that is the stronger defence.
        "arguments": {"order_id": {"type": "string", "max_length": 40}},
    })
    print(f"Registered {name} (allowed: lookup_order with any order_id up to 40 chars)")
    return bearer(api_key)


def lookup(client: httpx.Client, agent: dict[str, str], order_id: str) -> httpx.Response:
    return client.post("/tool-calls", json={"tool": "lookup_order", "arguments": {"order_id": order_id}}, headers=agent)


def main() -> None:
    admin = bearer(read_admin_key())
    # Long timeout: during the flood, requests queue on the audit lock (Phase 7)
    # and the database pool, so the last ones wait several seconds.
    with httpx.Client(base_url=GUARD_URL, timeout=60.0) as client:
        agent = setup(client, admin)

        print("\n--- Phase 9: masking ---")
        r = lookup(client, agent, "A100")
        print(f"A100 -> {r.status_code} {r.json()['result']}\n        masked: {r.json()['masked']}")

        print("\n--- Phase 9: prompt injection in the tool's reply ---")
        r = lookup(client, agent, "A103")
        print(f"A103 -> {r.status_code} {r.json()}")

        print("\n--- Phase 9: injection in the arguments ---")
        for attack in ["../../etc/passwd", "A100' OR '1'='1", "A100; rm -rf /"]:
            r = lookup(client, agent, attack)
            print(f"{attack!r:22} -> {r.status_code} {r.json()['detail']}")

        print("\n--- Phase 8: an agent floods 100 calls at once (limit 60/minute) ---")
        start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=20) as pool:
            codes = list(pool.map(lambda _: lookup(client, agent, "A101").status_code, range(100)))
        print(f"Status codes: {dict(Counter(codes))}  ({time.perf_counter() - start:.1f} s)")
        r = lookup(client, agent, "A101")
        print(f"Next call -> {r.status_code}, Retry-After: {r.headers.get('Retry-After')} s")

        print("\n--- Phase 8: someone guesses keys (limit 10 failures/minute per IP) ---")
        codes = [lookup(client, bearer("ag_guess_" + secrets.token_hex(8)), "A100").status_code for _ in range(15)]
        print(f"Status codes: {dict(Counter(codes))}")
        print(f"Admin key from the same IP now -> {client.get('/agents', headers=admin).status_code} (locked out)")
        print("\nWait a minute, then check GET /audit: only 10 auth.failed rows and 1 tool_call.throttled row.")


if __name__ == "__main__":
    main()
