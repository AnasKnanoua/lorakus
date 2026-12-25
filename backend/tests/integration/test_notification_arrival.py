"""Arriver d'une notification (PR 65a) : lire un seul rappel et sa tache, terminer la tache.

Memes reperes que test_signals.py : lundi 23 novembre 2026, Ankara, un devoir pour jeudi 26.
"""

import asyncio
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, cast

import pytest
import test_chat_tools
import test_signals
from conftest import BASE_URL, migrator_sql
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_chat_tools import OTHER_EMAIL, OTHER_PASSWORD
from test_signals import (
    BASE,
    MONDAY,
    THURSDAY,
    TUESDAY,
    at,
    cards,
    dispatch,
    fix_now,
    run,
    task,
    watch,
)
from test_task_tools import seed

from lorakus.api.routes import planning as planning_route
from lorakus.core.identity.passwords import HASHER
from lorakus.core.planning.service import (
    ModuleTasks,
    NewTask,
    TaskStateError,
    add_task,
    complete_task,
    delete_task,
)
from lorakus.db.database import Database

pytestmark = pytest.mark.integration

owner = test_chat_tools.owner
sergent = test_signals.sergent


def set_now(client: TestClient, now: datetime) -> None:
    fix_now(client, now)
    cast(FastAPI, client.app).dependency_overrides[planning_route.get_now] = lambda: now


def reminded(client: TestClient, title: str = "Rapport", minutes: int | None = 180) -> Any:
    """Une tache pour jeudi et la carte de son rappel."""
    ident = task(title, THURSDAY, minutes)
    watch(at(8))
    dispatch(at(8, 1), None)
    [card] = cards(client, at(8, 2))
    set_now(client, at(8, 2))
    return ident, card


def read(client: TestClient, card_id: str) -> dict[str, Any]:
    response = client.get(f"{BASE}/cards/{card_id}")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def finish(client: TestClient, task_id: uuid.UUID, body: Any = None) -> Any:
    return client.post(f"/api/v1/planning/tasks/{task_id}/complete", json=body)


def tasks_in_base() -> list[tuple[Any, ...]]:
    return asyncio.run(
        migrator_sql(
            "SELECT title, status, actual_minutes FROM lorakus.core_tasks "
            "ORDER BY created_at, title"
        )
    )


def traces() -> tuple[int, int]:
    """Evenements publies et lignes d'audit de fin de tache."""
    [(events, audits)] = asyncio.run(
        migrator_sql(
            "SELECT (SELECT count(*) FROM lorakus.core_outbox "
            " WHERE event_type = 'planning.task_completed'), "
            "(SELECT count(*) FROM lorakus.core_audit_events "
            " WHERE action = 'planning.task_complete')"
        )
    )
    return cast(int, events), cast(int, audits)


@pytest.fixture
def other(owner: TestClient) -> TestClient:
    asyncio.run(
        migrator_sql(
            "INSERT INTO lorakus.core_users (id, email, password_hash, role) "
            "VALUES (:id, :email, :hash, 'user')",
            {"id": uuid.uuid4(), "email": OTHER_EMAIL, "hash": HASHER.hash(OTHER_PASSWORD)},
        )
    )
    client = TestClient(cast(FastAPI, owner.app), base_url=BASE_URL)
    login = {"email": OTHER_EMAIL, "password": OTHER_PASSWORD}
    assert client.post("/api/v1/auth/login", json=login).status_code == 204
    return client


# --------------------------------------------------------------------- lire un rappel
def test_a_session_is_required(api: TestClient) -> None:
    ident = uuid.uuid4()
    assert api.get(f"{BASE}/cards/{ident}").status_code == 401
    assert finish(api, ident).status_code == 401


def test_one_reminder_with_its_task_as_it_is_now(owner: TestClient) -> None:
    ident, card = reminded(owner)
    found = read(owner, card["id"])
    assert {k: found[k] for k in card} == card
    assert found["state"] == "open" and found["returns_at"] is None
    assert found["task"] == {
        "id": str(ident),
        "title": "Rapport",
        "due_on": "2026-11-26",
        "days_left": 3,
        "estimate_minutes": 180,
        "open_steps": 0,
    }
    # 0 h 30 jeudi a Ankara est encore mercredi en UTC : le jour est celui du compte.
    set_now(owner, at(0, 30, THURSDAY))
    assert read(owner, card["id"])["task"]["days_left"] == 0


def test_later_says_when_the_card_returns_only_if_it_does(owner: TestClient) -> None:
    _, card = reminded(owner)
    url = f"{BASE}/cards/{card['id']}/later"
    assert owner.post(url).json()["returns_at"] is not None
    found = read(owner, card["id"])
    assert found["state"] == "open"
    back = datetime.fromisoformat(found["returns_at"])
    assert at(9) <= back <= at(9, 10)  # agenda vide : dans une heure
    set_now(owner, back)
    assert read(owner, card["id"])["returns_at"] is None  # deja revenue
    # Repoussee a la derniere minute : le rappel expire a minuit, avant tout retour.
    set_now(owner, at(23, 50, THURSDAY))
    assert owner.post(url).json() == {"returns_at": None, "why": None, "notify_at": None}
    assert read(owner, card["id"])["returns_at"] is None


def _close(client: TestClient, card: Any, _ident: uuid.UUID) -> None:
    assert client.post(f"{BASE}/cards/{card['id']}/close").status_code == 204


def _expire(client: TestClient, _card: Any, _ident: uuid.UUID) -> None:
    set_now(client, at(0, 0, THURSDAY + timedelta(days=1)))


def _move(_client: TestClient, _card: Any, _ident: uuid.UUID) -> None:
    """Repoussee de dix jours : le Sergent retire le rappel."""
    asyncio.run(migrator_sql("UPDATE lorakus.core_tasks SET due_on = due_on + 10", {}))
    assert watch(at(8, 10))["withdrawn"] == 1


def _finish(client: TestClient, card: Any, ident: uuid.UUID) -> None:
    _close(client, card, ident)  # finie l'emporte sur arretee
    assert finish(client, ident).status_code == 204


def _delete(client: TestClient, card: Any, ident: uuid.UUID) -> None:
    _close(client, card, ident)

    async def make(session: Any, user: uuid.UUID) -> None:
        await delete_task(session, user, ident)

    seed(make)


@pytest.mark.parametrize(
    ("change", "state", "has_task"),
    [
        (_close, "closed", True),
        (_expire, "over", True),
        (_move, "over", True),
        (_finish, "done", True),
        (_delete, "gone", False),
    ],
)
def test_an_old_notification_says_where_things_are(
    owner: TestClient,
    change: Callable[[TestClient, Any, uuid.UUID], None],
    state: str,
    has_task: bool,
) -> None:
    ident, card = reminded(owner)
    change(owner, card, ident)
    found = read(owner, card["id"])
    assert found["state"] == state
    assert (found["task"] is not None) == has_task


def test_unknown_reminders_and_the_test_notification_are_not_found(owner: TestClient) -> None:
    assert owner.get(f"{BASE}/cards/{uuid.uuid4()}").status_code == 404
    assert owner.get(f"{BASE}/cards/nimporte").status_code == 422
    _, card = reminded(owner)
    asyncio.run(
        migrator_sql("UPDATE lorakus.core_signals SET name = 'core.push_test', module = 'core'")
    )
    assert owner.get(f"{BASE}/cards/{card['id']}").status_code == 404


# ------------------------------------------------------------------ terminer une tache
def test_finishing_a_task_closes_its_steps_and_its_card(owner: TestClient) -> None:
    ident, card = reminded(owner)

    async def steps(session: Any, user: uuid.UUID) -> None:
        for number in (1, 2):
            step = NewTask(f"Étape {number}", parent_id=ident, step_number=number)
            await add_task(session, user, step)

    seed(steps)
    assert read(owner, card["id"])["task"]["open_steps"] == 2
    response = finish(owner, ident, {"actual_minutes": 90})
    assert response.status_code == 204 and response.content == b""
    assert tasks_in_base() == [
        ("Rapport", "done", 90),
        ("Étape 1", "done", None),
        ("Étape 2", "done", None),
    ]
    assert cards(owner, at(8, 3)) == []
    assert traces() == (0, 1)  # tache personnelle : aucun module a prevenir


def test_finishing_twice_changes_nothing(owner: TestClient) -> None:
    """Tache d'un module : prevenu une fois, meme si l'appel est rejoue."""

    async def make(session: Any, user: uuid.UUID) -> uuid.UUID:
        await ModuleTasks("academic").upsert(
            session, user, str(uuid.uuid4()), "Rapport", due_on=THURSDAY
        )
        found = await session.scalar(text("SELECT id FROM lorakus.core_tasks"))
        return cast(uuid.UUID, found)

    ident = cast(uuid.UUID, seed(make))
    set_now(owner, at(9))
    assert finish(owner, ident, {"actual_minutes": 90}).status_code == 204
    first = asyncio.run(migrator_sql("SELECT completed_at, updated_at FROM lorakus.core_tasks"))
    assert first[0][0] == at(9) and traces() == (1, 1)
    set_now(owner, at(10, 0, TUESDAY))
    assert finish(owner, ident, {"actual_minutes": 10}).status_code == 204
    assert finish(owner, ident).status_code == 204
    again = asyncio.run(migrator_sql("SELECT completed_at, updated_at FROM lorakus.core_tasks"))
    assert again == first and traces() == (1, 1)
    assert tasks_in_base() == [("Rapport", "done", 90)]


def test_two_calls_at_once_finish_only_once(owner: TestClient) -> None:
    """Le second appel attend la fin du premier, puis voit la tache terminee."""

    async def make(session: Any, user: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
        view = await ModuleTasks("academic").upsert(
            session, user, str(uuid.uuid4()), "Rapport", due_on=THURSDAY
        )
        return user, view.id

    user, ident = cast(tuple[uuid.UUID, uuid.UUID], seed(make))

    async def both(db: Database) -> None:
        async def second() -> None:
            async with db.transaction(user) as session:
                await complete_task(session, user, ident, at(9, 1))

        async with db.transaction(user) as session:
            await complete_task(session, user, ident, at(9))
            late = asyncio.create_task(second())
            await asyncio.sleep(0.5)
            assert not late.done()
        with pytest.raises(TaskStateError):
            await late

    run(both)
    assert traces() == (1, 1)


@pytest.mark.parametrize(
    "body", [{"actual_minutes": 0}, {"actual_minutes": 10081}, {"title": "Autre"}]
)
def test_a_wrong_duration_finishes_nothing(owner: TestClient, body: dict[str, Any]) -> None:
    ident = task("Rapport", MONDAY)
    assert finish(owner, ident, body).status_code == 422
    assert tasks_in_base() == [("Rapport", "open", None)]


def test_another_account_reads_and_finishes_nothing(owner: TestClient, other: TestClient) -> None:
    ident, card = reminded(owner)
    assert other.get(f"{BASE}/cards/{card['id']}").status_code == 404
    refused = finish(other, ident)
    unknown = finish(other, uuid.uuid4())
    # Meme reponse que pour une tache qui n'existe pas : rien ne dit qu'elle existe ailleurs.
    assert refused.status_code == unknown.status_code == 404
    assert refused.json() == unknown.json()
    assert tasks_in_base() == [("Rapport", "open", None)] and traces() == (0, 0)
    assert read(owner, card["id"])["state"] == "open"
