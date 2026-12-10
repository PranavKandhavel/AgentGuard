"""Tests for API keys: generation, hashing, and the one-time reply."""

import hashlib

from fastapi.testclient import TestClient

from tests.conftest import ADMIN
from sqlalchemy import select

from app.auth import generate_api_key, hash_api_key
from app.models import Agent


# --- The helper functions ---

def test_generated_keys_have_prefix_and_are_long() -> None:
    key = generate_api_key()
    assert key.startswith("ag_")
    assert len(key) >= 40


def test_generated_keys_are_different_every_time() -> None:
    keys = {generate_api_key() for _ in range(100)}
    assert len(keys) == 100


def test_hash_is_sha256_hex_and_not_the_key() -> None:
    key = "ag_example"
    assert hash_api_key(key) == hashlib.sha256(b"ag_example").hexdigest()
    assert len(hash_api_key(key)) == 64
    assert key not in hash_api_key(key)


def test_same_key_gives_same_hash() -> None:
    assert hash_api_key("ag_x") == hash_api_key("ag_x")
    assert hash_api_key("ag_x") != hash_api_key("ag_y")


# --- Registration ---

def test_register_agent_returns_api_key_once(client: TestClient) -> None:
    response = client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN)
    assert response.status_code == 201
    assert response.json()["api_key"].startswith("ag_")


def test_database_stores_only_the_hash(client: TestClient, test_engine) -> None:
    api_key = client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN).json()["api_key"]
    with test_engine.connect() as conn:
        stored = conn.execute(select(Agent.key_hash)).scalar_one()
    assert stored == hash_api_key(api_key)
    assert stored != api_key


def test_listing_agents_never_shows_a_key(client: TestClient) -> None:
    client.post("/agents", json={"name": "demo_agent"}, headers=ADMIN)
    agent = client.get("/agents", headers=ADMIN).json()[0]
    assert "api_key" not in agent
    assert "key_hash" not in agent


def test_two_agents_get_different_keys(client: TestClient) -> None:
    key1 = client.post("/agents", json={"name": "agent_one"}, headers=ADMIN).json()["api_key"]
    key2 = client.post("/agents", json={"name": "agent_two"}, headers=ADMIN).json()["api_key"]
    assert key1 != key2
