"""Phase 7 demo: every decision is logged, and tampering is detected.

Needs two servers running first, each in its own terminal:
    uvicorn fake_tools.orders:app --port 8001     (the fake tool)
    uvicorn app.main:app --port 8000              (AgentGuard)
Then run:
    python scripts/demo_audit.py

Plays the admin, an agent, and an ATTACKER who has the database password
(but not AUDIT_KEY). The attacker's change is undone at the end, so your
local log stays intact.
"""

import sys
from pathlib import Path

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from app.config import get_settings  # noqa: E402
from demo_agent import GUARD_URL, read_admin_key, setup  # noqa: E402


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def show_tail(client: httpx.Client, admin: dict[str, str], count: int) -> None:
    for e in client.get(f"/audit?limit={count}", headers=admin).json():
        print(f"  #{e['id']:<4} {e['actor']:<26} {e['action']:<22} {e['target']:<16} {e['outcome']:<9} {e['details']}")


def show_verify(client: httpx.Client, admin: dict[str, str], label: str) -> dict:
    result = client.get("/audit/verify", headers=admin).json()
    print(f"\n{label}\n  intact={result['intact']}  entries={result['entries']}  "
          f"first_bad_id={result['first_bad_id']}  problem={result['problem']}")
    return result


def main() -> None:
    admin = bearer(read_admin_key())
    # The attacker connects straight to Postgres with the database password.
    attacker_db = create_engine(get_settings().database_url)

    with httpx.Client(base_url=GUARD_URL, timeout=10.0) as client:
        print("1. Some activity: setup, one allowed call, one blocked call, one fake key")
        agent = bearer(setup(client, read_admin_key()))
        client.post("/tool-calls", json={"tool": "lookup_order", "arguments": {"order_id": "A100"}}, headers=agent)
        client.post("/tool-calls", json={"tool": "lookup_order", "arguments": {"order_id": "A100' OR '1'='1"}}, headers=agent)
        client.post("/tool-calls", json={"tool": "lookup_order", "arguments": {}}, headers=bearer("ag_stolen_guess"))

        print("\n2. The newest audit entries (argument names only, never values or keys):")
        show_tail(client, admin, 9)
        show_verify(client, admin, "3. Verify the log")

        denied = [e for e in client.get("/audit?limit=20", headers=admin).json() if e["action"] == "tool_call.denied"][-1]
        print(f"\n4. Attacker tries to hide the blocked injection attempt (entry #{denied['id']}) with a plain UPDATE:")
        with attacker_db.begin() as conn:
            try:
                conn.execute(text("UPDATE audit_log SET outcome = 'ok' WHERE id = :i"), {"i": denied["id"]})
            except DBAPIError as exc:
                print(f"  refused by Postgres: {str(exc.orig).splitlines()[0]}")

        print("\n5. Attacker has owner rights: switches the trigger off, edits, switches it back on")
        with attacker_db.begin() as conn:
            conn.execute(text("ALTER TABLE audit_log DISABLE TRIGGER USER"))
            conn.execute(text("UPDATE audit_log SET outcome = 'ok', details = '{}' WHERE id = :i"), {"i": denied["id"]})
            conn.execute(text("ALTER TABLE audit_log ENABLE TRIGGER USER"))
        show_verify(client, admin, "6. Verify again: the chain points at the edited entry")

        print("\n7. (Demo clean-up) putting the original values back, as a backup restore would")
        with attacker_db.begin() as conn:
            conn.execute(text("ALTER TABLE audit_log DISABLE TRIGGER USER"))
            conn.execute(
                text("UPDATE audit_log SET outcome = :o, details = CAST(:d AS jsonb) WHERE id = :i"),
                {"o": denied["outcome"], "d": __import__("json").dumps(denied["details"]), "i": denied["id"]},
            )
            conn.execute(text("ALTER TABLE audit_log ENABLE TRIGGER USER"))
        show_verify(client, admin, "8. Verify after the restore")
    attacker_db.dispose()


if __name__ == "__main__":
    main()
