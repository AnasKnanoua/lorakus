"""« Quoi faire ? » (PR 65b) sur PostgreSQL : GET /api/v1/planning/next.

Memes reperes que test_signals.py : lundi 23 novembre 2026, Ankara.
"""

import asyncio
import uuid
from datetime import date, timedelta
from typing import Any, cast

import pytest
import test_chat_tools
import test_notification_arrival
import test_signals
from conftest import migrator_sql
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from test_notification_arrival import finish, reminded, set_now
from test_signals import (
    BASE,
    MONDAY,
    THURSDAY,
    TUESDAY,
    FakePusher,
    at,
    dispatch,
    lesson,
    run,
    task,
    watch,
)
from test_task_tools import seed

from lorakus.api.routes import planning as planning_route
from lorakus.core.planning.service import NewTask, add_task
from lorakus.core.signals.models import SignalRow
from lorakus.core.signals.replies import task_urgency
from lorakus.core.signals.suggestions import MAX_SUGGESTIONS, suggest
from lorakus.db.database import Database

pytestmark = pytest.mark.integration

owner = test_chat_tools.owner
sergent = test_signals.sergent
other = test_notification_arrival.other
NEXT = "/api/v1/planning/next"


def suggested(client: TestClient) -> list[dict[str, Any]]:
    response = client.get(NEXT)
    assert response.status_code == 200, response.text
    return cast(list[dict[str, Any]], response.json())


def test_a_session_is_required(api: TestClient) -> None:
    assert api.get(NEXT).status_code == 401


def test_no_open_task_gives_an_empty_list(owner: TestClient) -> None:
    set_now(owner, at(8))
    assert suggested(owner) == []


def test_five_at_most_the_most_pressing_first(owner: TestClient) -> None:
    set_now(owner, at(8))
    for n in (6, 5, 4, 3, 2, -1):
        task(f"T{n}", MONDAY + timedelta(days=n), 60)
    found = suggested(owner)
    assert MAX_SUGGESTIONS == 5
    assert [t["title"] for t in found] == ["T-1", "T2", "T3", "T4", "T5"]
    assert found[0] == {
        "id": found[0]["id"],
        "title": "T-1",
        "part_of": None,
        "reason": "En retard : c'était à rendre hier (dimanche 22 novembre 2026).",
        "overdue": True,
        "estimate_minutes": 60,
        "open_steps": 0,
        "signal_id": None,
    }


def test_starting_silences_the_reminder_of_the_task(owner: TestClient) -> None:
    """Le rappel rendu est celui de la tache ; ferme, plus aucune notification ne part."""
    ident, card = reminded(owner)
    [found] = suggested(owner)
    assert (found["id"], found["signal_id"]) == (str(ident), card["id"])
    assert owner.post(f"{BASE}/cards/{found['signal_id']}/close").status_code == 204
    [again] = suggested(owner)
    assert (again["id"], again["signal_id"]) == (str(ident), None)  # toujours a faire
    pusher = FakePusher()
    dispatch(at(9, 0, TUESDAY), pusher)
    assert pusher.sent == []


def test_a_reminder_counts_before_its_card_and_after_later(owner: TestClient) -> None:
    task("Rapport", THURSDAY, 180)
    watch(at(8))  # signal emis, carte pas encore creee
    set_now(owner, at(8))
    [found] = suggested(owner)
    assert found["signal_id"] is not None
    url = f"{BASE}/cards/{found['signal_id']}/later"
    assert owner.post(url).json()["returns_at"] is None  # pas encore de carte a repousser
    dispatch(at(8, 1), None)
    assert owner.post(url).json()["returns_at"] is not None
    assert suggested(owner)[0]["signal_id"] == found["signal_id"]
    # Expire (jeudi passe) : le rappel n'est plus en cours.
    set_now(owner, at(0, 0, THURSDAY + timedelta(days=1)))
    assert suggested(owner)[0]["signal_id"] is None


def test_a_step_carries_the_reminder_of_its_task(owner: TestClient) -> None:
    async def make(session: Any, user: uuid.UUID) -> None:
        whole = await add_task(session, user, NewTask("Rapport", due_on=THURSDAY))
        for n in (1, 2):
            step = NewTask(f"Étape {n}", estimate_minutes=30, parent_id=whole.id, step_number=n)
            await add_task(session, user, step)

    seed(make)
    watch(at(8))
    set_now(owner, at(8))
    [found] = suggested(owner)
    assert (found["title"], found["part_of"]) == ("Étape 1", "Rapport")
    assert found["signal_id"] is not None
    assert finish(owner, uuid.UUID(found["id"])).status_code == 204
    assert suggested(owner)[0]["title"] == "Étape 2"


@pytest.mark.parametrize("due", [MONDAY - timedelta(days=1), TUESDAY, THURSDAY])
@pytest.mark.parametrize("minutes", [None, 30, 1200])
def test_the_urgency_is_the_one_of_the_reminder(
    owner: TestClient, due: date, minutes: int | None
) -> None:
    task("Rapport", due, minutes)
    lesson(at(10), at(18))
    lesson(at(8, 0, TUESDAY), at(20, 0, TUESDAY))
    watch(at(8))
    [(ident,)] = asyncio.run(migrator_sql("SELECT id FROM lorakus.core_users WHERE role = 'owner'"))
    user = cast(uuid.UUID, ident)

    async def both(db: Database) -> None:
        async with db.transaction(user) as session:
            row = await session.scalar(select(SignalRow))
            assert row is not None
            [(found, signal)] = await suggest(session, at(8))
            assert signal == row.id
            assert found.urgency == (await task_urgency(session, row, at(8))).urgency

    run(both)


def test_another_account_sees_nothing(owner: TestClient, other: TestClient) -> None:
    reminded(owner)
    assert len(suggested(owner)) == 1
    assert suggested(other) == []


def test_a_withdrawn_reminder_is_not_returned(owner: TestClient) -> None:
    """Echeance repoussee de dix jours : le Sergent retire le rappel."""
    reminded(owner)
    asyncio.run(migrator_sql("UPDATE lorakus.core_tasks SET due_on = due_on + 10", {}))
    assert watch(at(8, 10))["withdrawn"] == 1
    assert suggested(owner)[0]["signal_id"] is None


def test_the_route_cannot_write_even_if_the_code_tried(
    owner: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La transaction est en lecture seule : PostgreSQL refuse l'ecriture."""
    reminded(owner)

    async def _writes(session: Any, now: Any) -> Any:
        await session.execute(update(SignalRow).values(closed_at=now))

    monkeypatch.setattr(planning_route, "suggest", _writes)
    with pytest.raises(DBAPIError, match="read-only transaction"):
        owner.get(NEXT)
