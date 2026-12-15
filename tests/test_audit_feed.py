"""GET /audit?after_id=N: the dashboard's live feed asks only for NEW entries."""

from fastapi.testclient import TestClient

from tests.conftest import ADMIN
from tests.test_forwarding import setup_active


def ids(entries: list[dict]) -> list[int]:
    return [e["id"] for e in entries]


def test_after_id_returns_only_newer_entries_oldest_first(client: TestClient) -> None:
    setup_active(client)  # writes several admin entries
    everything = ids(client.get("/audit?limit=1000", headers=ADMIN).json())
    middle = everything[len(everything) // 2]
    newer = ids(client.get(f"/audit?after_id={middle}", headers=ADMIN).json())
    assert newer == [i for i in everything if i > middle]


def test_after_the_last_id_there_is_nothing_new(client: TestClient) -> None:
    setup_active(client)
    last = ids(client.get("/audit", headers=ADMIN).json())[-1]
    assert client.get(f"/audit?after_id={last}", headers=ADMIN).json() == []


def test_after_id_respects_the_limit(client: TestClient) -> None:
    setup_active(client)
    first_two = ids(client.get("/audit?after_id=0&limit=2", headers=ADMIN).json())
    assert len(first_two) == 2 and first_two == sorted(first_two)


def test_after_id_still_needs_the_admin_key(client: TestClient) -> None:
    assert client.get("/audit?after_id=0").status_code == 401


def test_negative_after_id_is_rejected(client: TestClient) -> None:
    assert client.get("/audit?after_id=-1", headers=ADMIN).status_code == 422
