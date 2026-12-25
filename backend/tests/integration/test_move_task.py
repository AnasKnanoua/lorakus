"""Decaler une echeance depuis le chat (PR 64b, ADR 0040 et 0044).

La carte dit l'ancienne date, la nouvelle et ce qui la suit ; un rappel de l'ancienne date ne
part plus ; une etape datee n'est jamais deplacee en silence. Sur PostgreSQL, en lorakus_app
(RLS), horloge fixe. Repere : lundi 23 novembre 2026, Ankara (UTC+3).
"""

import asyncio
import json
import uuid
from datetime import date, datetime, timedelta
from typing import Any, cast

import pytest
import test_chat_tools
from conftest import migrator_sql
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_chat_tools import OTHER_EMAIL, OTHER_PASSWORD, of, requests, send, use_model
from test_postpone import later, shown
from test_reminder_replies import create_user
from test_signals import (
    MONDAY,
    THURSDAY,
    TUESDAY,
    WEDNESDAY,
    FakePusher,
    add_device,
    at,
    cards,
    dispatch,
    owner,
    run,
    sergent,
    signals,
    task,
    vapid,
    watch,
)
from test_task_tools import confirm, fix_clock, owner_id, seed

from lorakus.ai.testing import FakeReply
from lorakus.core.planning.models import Task
from lorakus.core.planning.service import (
    MoveRefusedError,
    NewTask,
    TaskNotFoundError,
    TaskStateError,
    add_task,
    complete_task,
    get_task,
    hold_due_dates,
    list_tasks,
    move_task,
)
from lorakus.core.signals.webpush import VapidKeys
from lorakus.core.tools.spec import MAX_SUMMARY_CHARS
from lorakus.db.database import Database
from lorakus_modules.focus.watch import reconcile

pytestmark = pytest.mark.integration
__all__ = ["owner", "sergent", "vapid"]
conversation = test_chat_tools.conversation

MOVE = "assistant__move_task"
NEXT_MONDAY = MONDAY + timedelta(days=7)


def ask(client: TestClient, conversation: str, task_id: object, due: date) -> Any:
    """Le modele demande le decalage ; rend (cartes, ce que le modele a recu)."""
    provider = use_model(
        client,
        FakeReply("", tool_calls=((MOVE, {"task_id": str(task_id), "due_on": due.isoformat()}),)),
        "Regarde ci-dessous.",
    )
    found = of(send(client, conversation, "Décale-la"), "card")
    return found, requests(provider)[1].messages[-1].tool_results[0].content


def due_dates() -> dict[str, date | None]:
    rows = asyncio.run(migrator_sql("SELECT title, due_on FROM lorakus.core_tasks"))
    return {str(title): cast(date | None, due) for title, due in rows}


def only_task() -> uuid.UUID:
    [(ident,)] = asyncio.run(migrator_sql("SELECT id FROM lorakus.core_tasks"))
    return cast(uuid.UUID, ident)


def move(task_id: uuid.UUID, due: date) -> None:
    async def make(session: Any, user: uuid.UUID) -> None:
        await move_task(session, user, task_id, due)

    seed(make)


def step(parent: uuid.UUID, title: str, number: int, due: date | None = None) -> uuid.UUID:
    async def make(session: Any, user: uuid.UUID) -> uuid.UUID:
        new = NewTask(title, due_on=due, parent_id=parent, step_number=number)
        return (await add_task(session, user, new)).id

    return seed(make)


# ------------------------------------------------------------------ la carte
def test_the_card_says_before_and_after_and_nothing_moves_before_the_click(
    owner: TestClient, conversation: str
) -> None:
    fix_clock(owner, at(9))
    ident = task("Exposé d'anglais", WEDNESDAY)
    [card], told = ask(owner, conversation, ident, NEXT_MONDAY)
    assert card["risk"] == "write"
    assert card["summary"] == (
        "Changer l'échéance : « Exposé d'anglais »\n"
        "Avant : mercredi 25 novembre 2026 (dans 2 jours)\n"
        "Après : lundi 30 novembre 2026 (dans 7 jours)"
    )
    assert card["confirmation_id"] not in told
    assert due_dates() == {"Exposé d'anglais": WEDNESDAY}
    assert confirm(owner, card) == 200
    assert due_dates() == {"Exposé d'anglais": NEXT_MONDAY}
    assert confirm(owner, card) == 409  # une seule fois
    journal = asyncio.run(
        migrator_sql(
            "SELECT details FROM lorakus.core_audit_events WHERE action = 'planning.task_move'"
        )
    )
    assert journal == [({"task_id": str(ident)},)]  # jamais le titre
    # Tache personnelle : aucun module a prevenir.
    assert asyncio.run(migrator_sql("SELECT count(*) FROM lorakus.core_outbox")) == [(0,)]


def test_a_task_without_a_date_can_get_one(owner: TestClient, conversation: str) -> None:
    fix_clock(owner, at(9))

    async def make(session: Any, user: uuid.UUID) -> uuid.UUID:
        return (await add_task(session, user, NewTask("Ranger"))).id

    [card], _ = ask(owner, conversation, seed(make), MONDAY)  # aujourd'hui est permis
    assert card["summary"].split("\n")[1:] == [
        "Avant : aucune échéance",
        "Après : lundi 23 novembre 2026 (aujourd'hui)",
    ]
    assert confirm(owner, card) == 200
    assert due_dates() == {"Ranger": MONDAY}


@pytest.mark.parametrize(
    ("due", "why"),
    [
        (MONDAY - timedelta(days=1), "est déjà passée"),
        (date(2036, 1, 1), "Échéance trop lointaine"),
        (WEDNESDAY, "C'est déjà son échéance."),
        (THURSDAY, "Tu as déjà la même tâche pour cette date."),
    ],
)
def test_an_impossible_date_is_refused_before_any_card(
    owner: TestClient, conversation: str, due: date, why: str
) -> None:
    fix_clock(owner, at(9))
    ident = task("Exposé", WEDNESDAY)
    task("EXPOSÉ", THURSDAY)
    found, told = ask(owner, conversation, ident, due)
    assert found == []
    assert why in json.loads(told)["erreur"]
    assert due_dates()["Exposé"] == WEDNESDAY


def test_a_finished_or_unknown_task_does_not_move(owner: TestClient, conversation: str) -> None:
    fix_clock(owner, at(9))
    ident = task("Exposé", WEDNESDAY)

    async def finish(session: Any, user: uuid.UUID) -> None:
        await complete_task(session, user, ident, at(9))
        with pytest.raises(TaskStateError):
            await move_task(session, user, ident, THURSDAY)
        with pytest.raises(TaskNotFoundError):
            await move_task(session, user, uuid.uuid4(), THURSDAY)

    seed(finish)
    found, told = ask(owner, conversation, ident, THURSDAY)
    assert found == [] and "déjà terminée" in told
    found, told = ask(owner, conversation, uuid.uuid4(), THURSDAY)
    assert found == [] and "n'existe plus" in told


def test_everything_is_checked_again_at_the_click(owner: TestClient, conversation: str) -> None:
    fix_clock(owner, at(23, 58))
    ident = task("Exposé", WEDNESDAY)
    [today], _ = ask(owner, conversation, ident, MONDAY)
    [thursday], _ = ask(owner, conversation, ident, THURSDAY)
    fix_clock(owner, at(0, 2, TUESDAY))  # minuit est passe : lundi, c'etait hier
    assert confirm(owner, today) == 409
    task("Exposé", THURSDAY)  # ajoutee entre la carte et le clic
    assert confirm(owner, thursday) == 409
    rows = asyncio.run(migrator_sql("SELECT due_on FROM lorakus.core_tasks ORDER BY due_on"))
    assert rows == [(WEDNESDAY,), (THURSDAY,)]


def test_another_account_cannot_move_it(owner: TestClient) -> None:
    ident = task("Exposé", WEDNESDAY)
    asyncio.run(create_user(OTHER_EMAIL, OTHER_PASSWORD))
    [(found,)] = asyncio.run(
        migrator_sql(
            "SELECT id FROM lorakus.core_users WHERE id <> :owner", {"owner": str(owner_id())}
        )
    )

    stranger = cast(uuid.UUID, found)

    async def attempt(db: Database) -> None:
        async with db.transaction(stranger) as session:
            assert await hold_due_dates(session, [ident]) == {}
            with pytest.raises(TaskNotFoundError):
                await move_task(session, stranger, ident, THURSDAY)

    run(attempt)
    assert due_dates() == {"Exposé": WEDNESDAY}


# ---------------------------------------------------------------- les etapes
def test_steps_are_told_on_the_card_and_never_moved(owner: TestClient, conversation: str) -> None:
    fix_clock(owner, at(9))
    ident = task("Rapport", NEXT_MONDAY)
    step(ident, "Lire", 1)
    step(ident, "Plan", 2)
    step(ident, "Rédiger", 3, WEDNESDAY)
    step(ident, "Corriger", 4, THURSDAY)  # le jour meme : rien a signaler
    step(ident, "Relire", 5, NEXT_MONDAY - timedelta(days=1))
    before = due_dates()
    [card], _ = ask(owner, conversation, ident, THURSDAY)
    assert card["summary"].split("\n")[3:] == [
        "Ses 2 étapes sans date suivent la nouvelle échéance",
        "Attention, 1 étape garde sa date, après la nouvelle échéance : "
        "« Relire » (dimanche 29 novembre 2026)",
    ]
    assert confirm(owner, card) == 200
    assert due_dates() == before | {"Rapport": THURSDAY}


def test_only_open_steps_count_and_the_card_is_never_cut(
    owner: TestClient, conversation: str
) -> None:
    fix_clock(owner, at(9))
    ident = task("R" * 200, NEXT_MONDAY)
    done = step(ident, "Finie", 1, NEXT_MONDAY)
    step(ident, "Seule sans date", 2)
    for number in range(3, 7):
        step(ident, f"{number} " + "é" * 190, number, NEXT_MONDAY)

    async def finish(session: Any, user: uuid.UUID) -> None:
        await complete_task(session, user, done, at(8))

    seed(finish)
    [card], _ = ask(owner, conversation, ident, WEDNESDAY)
    assert "Son étape sans date suit la nouvelle échéance" in card["summary"].split("\n")
    assert "Attention, 4 étapes gardent leur date" in card["summary"]
    assert "Finie" not in card["summary"]
    assert card["summary"].endswith("(lundi 30 novembre 2026) et 2 de plus")
    assert len(card["summary"]) < MAX_SUMMARY_CHARS


def test_a_step_never_goes_past_its_task(owner: TestClient, conversation: str) -> None:
    fix_clock(owner, at(9))
    parent = task("Rapport", THURSDAY)
    ident = step(parent, "Relire", 1)
    found, told = ask(owner, conversation, ident, THURSDAY + timedelta(days=1))
    assert found == []
    assert "à rendre le jeudi 26 novembre 2026 : décale d'abord la tâche" in told
    [card], _ = ask(owner, conversation, ident, THURSDAY)  # le meme jour va
    assert "Avant : celle de sa tâche, jeudi 26 novembre 2026" in card["summary"]
    assert confirm(owner, card) == 200
    assert due_dates() == {"Rapport": THURSDAY, "Relire": THURSDAY}


def test_a_step_of_a_task_without_a_date(owner: TestClient, conversation: str) -> None:
    fix_clock(owner, at(9))

    async def make(session: Any, user: uuid.UUID) -> uuid.UUID:
        return (await add_task(session, user, NewTask("Ranger"))).id

    ident = step(seed(make), "Trier", 1)
    [card], _ = ask(owner, conversation, ident, THURSDAY)
    assert "Avant : aucune échéance" in card["summary"].split("\n")


# --------------------------------------------------------------- les rappels
def test_the_reminder_of_the_old_date_leaves_at_once(
    owner: TestClient, conversation: str, vapid: VapidKeys
) -> None:
    add_device(owner)
    shown(owner, "Exposé", THURSDAY)
    ident = only_task()
    fix_clock(owner, at(9))
    [card], _ = ask(owner, conversation, ident, THURSDAY + timedelta(days=7))
    assert card["summary"].split("\n")[3:] == [
        "Son rappel dans Ma journée : retiré (ancienne échéance)"
    ]
    assert len(cards(owner, at(9))) == 1  # rien avant le clic
    assert confirm(owner, card) == 200
    # Sans attendre la veille du Sergent (toutes les 10 minutes).
    assert cards(owner, at(9, 1)) == []
    assert [s[1:3] for s in signals()] == [("withdrawn", "deadline_moved")]
    pusher = FakePusher()
    for moment in (at(9, 1), at(8, 1, TUESDAY), at(9, 0, WEDNESDAY)):
        dispatch(moment, pusher)
    assert pusher.sent == []


def test_an_announced_notification_is_cancelled_and_the_card_says_it(
    owner: TestClient, conversation: str, vapid: VapidKeys
) -> None:
    add_device(owner)
    reminder = shown(owner, "Exposé", THURSDAY)
    ident = only_task()
    assert later(owner, reminder, at(8, 10), "18:00")["notify_at"] == at(18)
    fix_clock(owner, at(9))
    [card], _ = ask(owner, conversation, ident, THURSDAY + timedelta(days=7))
    assert card["summary"].split("\n")[3:] == [
        "Rappel annoncé aujourd'hui à 18:00 : annulé (ancienne échéance)"
    ]
    assert confirm(owner, card) == 200
    pusher = FakePusher()
    dispatch(at(18), pusher)
    dispatch(at(18, 1), pusher)
    assert pusher.sent == []


def test_an_overdue_reminder_does_not_ring_after_the_move(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    late = task("Exposé", MONDAY - timedelta(days=1))
    task("Autre retard", MONDAY - timedelta(days=1))
    watch(at(8))
    move(late, THURSDAY + timedelta(days=7))  # emis, pas encore examine
    pusher = FakePusher()
    dispatch(at(8, 1), pusher)
    # Celui de l'autre tache part toujours.
    [body] = [sent[1]["body"] for sent in pusher.sent]
    assert "Autre retard" in body


def test_the_new_date_and_a_return_to_the_old_one_give_their_own_reminder(
    owner: TestClient, vapid: VapidKeys
) -> None:
    shown(owner, "Exposé", THURSDAY)
    ident = only_task()
    move(ident, WEDNESDAY)
    assert watch(at(8, 10))["emitted"] == 1
    move(ident, THURSDAY)  # finalement non
    assert watch(at(8, 20)) == {"users": 1, "emitted": 1, "withdrawn": 0, "crashed": 0}
    assert watch(at(8, 30))["emitted"] == 0  # un seul
    dispatch(at(8, 31), None)
    [card] = cards(owner, at(8, 32))
    assert "jeudi 26 novembre 2026" in card["body"]


def test_a_card_already_dealt_with_is_not_announced(
    owner: TestClient, conversation: str, vapid: VapidKeys
) -> None:
    reminder = shown(owner, "Exposé", THURSDAY)
    ident = only_task()
    assert owner.post(f"/api/v1/notifications/cards/{reminder}/close").status_code == 204
    fix_clock(owner, at(9))
    [card], _ = ask(owner, conversation, ident, NEXT_MONDAY)
    assert "appel" not in card["summary"]


def test_the_watch_never_revives_the_old_date_during_a_move(owner: TestClient) -> None:
    """La veille lit les taches pendant que l'utilisateur confirme : elle saute celle-ci."""
    ident = task("Exposé", THURSDAY)
    user = owner_id()

    async def overlap(db: Database) -> None:
        async with db.transaction(user) as moving:
            await move_task(moving, user, ident, NEXT_MONDAY)
            async with db.transaction(user) as watching:
                # Le decalage n'est pas valide : elle voit encore jeudi.
                seen = await watching.scalar(select(Task.due_on).where(Task.id == ident))
                assert seen == THURSDAY
                counts = await asyncio.wait_for(reconcile(watching, user, at(9)), 5)
                assert counts == {"emitted": 0, "withdrawn": 0}

    run(overlap)
    assert signals() == []


@pytest.mark.parametrize(
    ("due", "asked"),
    [(THURSDAY, WEDNESDAY), (THURSDAY, NEXT_MONDAY), (MONDAY - timedelta(days=1), NEXT_MONDAY)],
)
def test_the_watch_ignores_a_date_changed_since_its_reading(
    owner: TestClient, monkeypatch: pytest.MonkeyPatch, due: date, asked: date
) -> None:
    """Decalage valide juste entre la lecture des taches et l'emission : ni l'ancienne date, ni
    une echeance qu'elle n'a pas encore lue ; le passage suivant s'en occupe."""
    ident = task("Exposé", due)
    user = owner_id()

    async def overlap(db: Database) -> None:
        async def read_then_moved(*args: Any) -> Any:
            found = await list_tasks(*args)
            async with db.transaction(user) as moving:
                await move_task(moving, user, ident, asked)
            return found

        monkeypatch.setattr("lorakus_modules.focus.watch.list_tasks", read_then_moved)
        async with db.transaction(user) as watching:
            counts = await reconcile(watching, user, at(9))
            assert counts == {"emitted": 0, "withdrawn": 0}

    run(overlap)
    monkeypatch.undo()
    assert signals() == []
    assert watch(at(9, 10))["emitted"] == (1 if asked == WEDNESDAY else 0)


def test_the_date_is_read_again_under_the_lock(owner: TestClient) -> None:
    """Changee ailleurs apres la premiere lecture : la date du moment fait foi."""
    ident = task("Exposé", THURSDAY)
    user = owner_id()

    async def twice(db: Database) -> None:
        async with db.transaction(user) as session:
            assert (await get_task(session, ident)).due_on == THURSDAY
            async with db.transaction(user) as other:
                await move_task(other, user, ident, NEXT_MONDAY)
            with pytest.raises(MoveRefusedError, match="déjà son échéance"):
                await move_task(session, user, ident, NEXT_MONDAY)

    run(twice)


def test_moving_twice_is_refused_by_the_service_too(owner: TestClient) -> None:
    ident = task("Exposé", THURSDAY)
    move(ident, NEXT_MONDAY)
    with pytest.raises(MoveRefusedError):
        move(ident, NEXT_MONDAY)


def test_the_hour_of_the_clock_decides_what_today_is(owner: TestClient, conversation: str) -> None:
    """Ankara, 00 h 30 mardi : a l'heure universelle c'est encore lundi."""
    moment: datetime = at(0, 30, TUESDAY)
    fix_clock(owner, moment)
    ident = task("Exposé", THURSDAY)
    found, told = ask(owner, conversation, ident, MONDAY)
    assert found == [] and "est déjà passée" in told
