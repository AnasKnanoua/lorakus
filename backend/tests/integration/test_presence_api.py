"""Eveil estime par l'API (PR 60, ADR 0044) : lecture, declarations, isolation, audit."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
import test_chat_tools
from conftest import BASE_URL, migrator_sql
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_chat_tools import OTHER_EMAIL, OTHER_PASSWORD

from lorakus.api.routes import account as account_route
from lorakus.core.identity.passwords import HASHER

pytestmark = pytest.mark.integration

owner = test_chat_tools.owner
URL = "/api/v1/account/presence"


def at(client: TestClient, now: datetime) -> None:
    cast(FastAPI, client.app).dependency_overrides[account_route.get_now] = lambda: now


def test_reading_and_declaring(owner: TestClient) -> None:
    now = datetime.now(UTC)
    at(owner, now)
    found = owner.get(URL).json()
    # La session du test vient d'appeler l'API : eveille.
    assert found["state"] == "awake" and found["awake_window_minutes"] == 180
    asleep = owner.put(URL, json={"state": "asleep"}).json()
    assert asleep["state"] == "asleep"
    # Toujours endormi pendant la grace, malgre les appels de l'application.
    at(owner, now + timedelta(minutes=10))
    assert owner.get(URL).json()["state"] == "asleep"
    at(owner, now + timedelta(minutes=11))
    assert owner.put(URL, json={"state": "awake"}).json()["state"] == "awake"
    assert owner.put(URL, json={"state": "silent"}).status_code == 422
    assert owner.put(URL, json={"state": "asleep", "extra": 1}).status_code == 422
    rows = asyncio.run(migrator_sql("SELECT state, source FROM lorakus.core_presence"))
    assert rows == [("awake", "app")]
    events = asyncio.run(
        migrator_sql(
            "SELECT details FROM lorakus.core_audit_events WHERE action = 'presence.declare' "
            "ORDER BY occurred_at"
        )
    )
    assert [cast(dict[str, Any], e[0])["state"] for e in events] == ["asleep", "awake"]


def test_a_declaration_belongs_to_its_user(owner: TestClient) -> None:
    assert owner.put(URL, json={"state": "asleep"}).status_code == 200
    asyncio.run(
        migrator_sql(
            "INSERT INTO lorakus.core_users (id, email, password_hash, role) "
            "VALUES (:id, :email, :hash, 'user')",
            {"id": uuid.uuid4(), "email": OTHER_EMAIL, "hash": HASHER.hash(OTHER_PASSWORD)},
        )
    )
    other = TestClient(cast(FastAPI, owner.app), base_url=BASE_URL)
    login = {"email": OTHER_EMAIL, "password": OTHER_PASSWORD}
    assert other.post("/api/v1/auth/login", json=login).status_code == 204
    # Il ne voit pas la declaration du proprietaire : lui vient d'appeler l'API, il est eveille.
    assert other.get(URL).json()["state"] == "awake"
    assert other.put(URL, json={"state": "awake"}).status_code == 200
    assert owner.get(URL).json()["state"] == "asleep"
    rows: list[tuple[Any, ...]] = asyncio.run(
        migrator_sql(
            "SELECT u.email, p.state FROM lorakus.core_presence p "
            "JOIN lorakus.core_users u ON u.id = p.user_id ORDER BY 1"
        )
    )
    assert rows == [("anas@example.com", "asleep"), (OTHER_EMAIL, "awake")]


def test_presence_needs_a_session(owner: TestClient) -> None:
    anonymous = TestClient(cast(FastAPI, owner.app), base_url=BASE_URL)
    assert anonymous.get(URL).status_code == 401
    assert anonymous.put(URL, json={"state": "asleep"}).status_code == 401
