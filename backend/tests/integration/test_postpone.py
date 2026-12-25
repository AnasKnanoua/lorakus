"""« Plus tard » (ADR 0044, D-Y) : l'heure choisie, une nouvelle notification, une promesse
tenue. Sur PostgreSQL, avec le vrai job de dispatch et un faux envoi.

Repere : lundi 23 novembre 2026, Ankara (UTC+3).
"""

import asyncio
import uuid
from datetime import date, datetime, timedelta
from typing import Any, cast

import pytest
import test_chat_tools
import test_signals
import test_telegram
from conftest import migrator_sql
from fastapi.testclient import TestClient
from test_signals import (
    BASE,
    MONDAY,
    THURSDAY,
    TUESDAY,
    WEDNESDAY,
    FakePusher,
    add_device,
    at,
    cards,
    dispatch,
    fix_now,
    interventions,
    lesson,
    run,
    signals,
    task,
    watch,
    work,
)
from test_task_tools import seed, set_timezone
from test_telegram import FakeBot, link

from lorakus.core.planning.service import complete_task
from lorakus.core.signals.dispatch import process
from lorakus.core.signals.postpone import postpone_card
from lorakus.core.signals.webpush import VapidKeys
from lorakus.core.telegram.inbox import PollState
from lorakus.db.database import Database

pytestmark = pytest.mark.integration

owner = test_chat_tools.owner
sergent = test_signals.sergent
vapid = test_signals.vapid
available = test_telegram.available


def shown(client: TestClient, title: str, due: date, minutes: int | None = 60) -> str:
    """Une tache et la carte de son rappel, creee lundi a 8 h 01."""
    before = {c["id"] for c in cards(client, at(8))}
    task(title, due, minutes)
    watch(at(8))
    dispatch(at(8, 1), None)
    [card] = [c for c in cards(client, at(8, 2)) if c["id"] not in before]
    return cast(str, card["id"])


def later(client: TestClient, card: str, now: datetime, hour: str | None = None) -> dict[str, Any]:
    fix_now(client, now)
    body = None if hour is None else {"hour": hour}
    response = client.post(f"{BASE}/cards/{card}/later", json=body)
    assert response.status_code == 200, response.text
    found = cast(dict[str, Any], response.json())
    for key in ("returns_at", "notify_at"):
        found[key] = None if found[key] is None else datetime.fromisoformat(found[key])
    return found


def account(signal: uuid.UUID) -> uuid.UUID:
    sql = "SELECT user_id FROM lorakus.core_signals WHERE id = :id"
    [(user_id,)] = asyncio.run(migrator_sql(sql, {"id": signal}))
    return cast(uuid.UUID, user_id)


def tags(pusher: FakePusher) -> list[str]:
    return [sent[1]["tag"] for sent in pusher.sent]


def spend(client: TestClient, pusher: FakePusher, count: int) -> None:
    """`count` notifications critiques (des retards) deja parties lundi a 7 h."""
    for number in range(count):
        task(f"Retard {number}", MONDAY - timedelta(days=1))
    watch(at(7))
    dispatch(at(7), pusher)
    assert len(pusher.sent) == count
    pusher.sent.clear()
    for card in cards(client, at(7, 1)):
        assert client.post(f"{BASE}/cards/{card['id']}/close").status_code == 204


# ------------------------------------------------------------------ l'heure
def test_one_new_notification_after_the_class_and_only_one(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    card = shown(owner, "Rapport", THURSDAY)
    lesson(at(9), at(17, 30))
    pusher = FakePusher()
    assert later(owner, card, at(8, 10)) == {
        "returns_at": at(17, 30),
        "why": "quand ton agenda se libère",
        "notify_at": at(17, 30),
    }
    assert cards(owner, at(17, 29)) == []
    dispatch(at(17, 29), pusher)
    assert pusher.sent == []
    dispatch(at(17, 30), pusher)
    assert tags(pusher) == [card]
    # Une seule : ni la minute suivante, ni 24 h apres.
    for moment in (at(17, 31), at(18, 30), at(18, 0, TUESDAY), at(18, 0, WEDNESDAY)):
        dispatch(moment, pusher)
    assert tags(pusher) == [card]
    assert signals()[0][1:3] == ("done", "postponed_due")
    # Un second « Plus tard » en donne une seconde.
    again = later(owner, card, at(18, 0, WEDNESDAY))
    assert again["notify_at"] == at(19, 0, WEDNESDAY)
    dispatch(at(19, 0, WEDNESDAY), pusher)
    dispatch(at(19, 1, WEDNESDAY), pusher)
    assert tags(pusher) == [card, card]
    assert [i[2] for i in interventions()] == ["new", "postponed_due", "postponed_due"]


def test_the_work_hours_of_the_day_are_read(owner: TestClient, vapid: VapidKeys) -> None:
    add_device(owner)
    card = shown(owner, "Rapport", THURSDAY)
    work(MONDAY, "15:00", "18:00")
    found = later(owner, card, at(8, 10))
    assert (found["returns_at"], found["why"]) == (at(15), "au début de ton temps de travail")


def test_the_hour_he_chooses_wins(owner: TestClient, vapid: VapidKeys) -> None:
    add_device(owner)
    card = shown(owner, "Rapport", THURSDAY)
    lesson(at(9), at(17, 30))
    # Meme en plein cours. Une heure deja passee est celle de demain.
    chosen = later(owner, card, at(8, 10), "10:15")
    assert chosen == {"returns_at": at(10, 15), "why": None, "notify_at": at(10, 15)}
    assert later(owner, card, at(8, 11), "07:00")["notify_at"] == at(7, 0, TUESDAY)
    # Changer d'heure ne laisse qu'une notification.
    pusher = FakePusher()
    dispatch(at(10, 15), pusher)
    assert pusher.sent == []
    dispatch(at(7, 0, TUESDAY), pusher)
    dispatch(at(7, 1, TUESDAY), pusher)
    assert tags(pusher) == [card]


def test_an_hour_after_the_end_of_the_reminder_is_refused(owner: TestClient) -> None:
    card = shown(owner, "Rapport", MONDAY)
    fix_now(owner, at(20))
    url = f"{BASE}/cards/{card}/later"
    refused = owner.post(url, json={"hour": "07:00"})
    assert refused.status_code == 422
    assert refused.json()["detail"] == "Ce rappel s'arrête avant cette heure."
    assert len(cards(owner, at(20, 1))) == 1  # rien n'a change
    for hour in ("25:00", "7h", ""):
        assert owner.post(url, json={"hour": hour}).status_code == 422


def test_an_hour_across_the_clock_change(owner: TestClient, vapid: VapidKeys) -> None:
    """Paris, samedi 24 octobre 2026 : 9 h demain est deja a l'heure d'hiver (UTC+1)."""
    set_timezone(owner, "Europe/Paris")
    add_device(owner)
    saturday = datetime.fromisoformat("2026-10-24T20:00:00+02:00")
    task("Rapport", date(2026, 10, 27), 60)
    watch(saturday)
    dispatch(saturday, None)
    [card] = cards(owner, saturday)
    found = later(owner, card["id"], saturday, "09:00")
    assert found["notify_at"] == datetime.fromisoformat("2026-10-25T08:00:00+00:00")


# --------------------------------------------------------------- la promesse
def test_an_urgent_reminder_in_between_does_not_break_the_promise(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """2 parties, 1 promise a 20 h, un retard notifie a 15 h : la promesse part quand meme."""
    add_device(owner)
    pusher = FakePusher()
    spend(owner, pusher, 2)
    card = shown(owner, "Rapport", MONDAY, 60)  # apres minuit, il serait trop tard
    assert later(owner, card, at(8, 10), "20:00")["notify_at"] == at(20)
    task("Retard de 15 h", MONDAY - timedelta(days=1))
    watch(at(15))
    dispatch(at(15), pusher)
    assert len(pusher.sent) == 1 and card not in tags(pusher)
    dispatch(at(20), pusher)
    assert tags(pusher)[1:] == [card]


def test_two_postponements_at_once_do_not_share_the_last_place(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Deux « Plus tard » en meme temps : le second attend le premier, et voit sa promesse."""
    add_device(owner)
    pusher = FakePusher()
    spend(owner, pusher, 2)
    ids = [uuid.UUID(shown(owner, title, THURSDAY)) for title in ("Un", "Deux")]
    user_id = account(ids[0])

    async def _race(db: Database) -> tuple[bool, list[datetime | None]]:
        async def _one(signal: uuid.UUID) -> datetime | None:
            async with db.transaction(user_id) as session:
                found = await postpone_card(session, user_id, signal, None, at(8, 10))
                return None if found is None else found.notify_at

        async with db.transaction(user_id) as session:
            first = await postpone_card(session, user_id, ids[0], None, at(8, 10))
            second = asyncio.create_task(_one(ids[1]))
            waited = not (await asyncio.wait({second}, timeout=1))[0]
        assert first is not None
        return waited, [first.notify_at, await second]

    assert run(_race) == (True, [at(9, 10), at(0, 0, TUESDAY)])


def test_postponed_while_the_worker_was_about_to_look(owner: TestClient, vapid: VapidKeys) -> None:
    """Reserve par le worker, puis repousse avant l'examen : l'heure annoncee n'est pas
    ecrasee."""
    add_device(owner)
    pusher = FakePusher()
    spend(owner, pusher, 3)
    card = shown(owner, "Rapport", THURSDAY)
    assert later(owner, card, at(8, 10), "10:00")["notify_at"] == at(0, 0, TUESDAY)
    user_id = account(uuid.UUID(card))
    looked = run(lambda db: process(db, pusher, uuid.UUID(card), user_id, at(10)))
    assert looked == "skipped" and pusher.sent == []
    dispatch(at(0, 0, TUESDAY), pusher)
    assert tags(pusher) == [card]


def test_postponed_before_this_version_stays_silent(owner: TestClient, vapid: VapidKeys) -> None:
    """L'ancien ecran avait dit « sans nouvelle notification » : aucun report compte."""
    add_device(owner)
    card = shown(owner, "Rapport", THURSDAY)
    later(owner, card, at(8, 10))
    asyncio.run(
        migrator_sql(
            "UPDATE lorakus.core_signals SET postponements = 0, seen_at = NULL WHERE id = :id",
            {"id": card},
        )
    )
    pusher = FakePusher()
    dispatch(at(9, 10), pusher)
    dispatch(at(12, 0, TUESDAY), pusher)
    assert pusher.sent == [] and signals()[0][1:3] == ("done", "seen")


def test_two_promised_notifications_keep_their_distance(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    first, second = (shown(owner, title, THURSDAY) for title in ("Un", "Deux"))
    assert later(owner, first, at(8, 10))["notify_at"] == at(9, 10)
    assert later(owner, second, at(8, 10))["notify_at"] == at(9, 25)


def test_telegram_alone_is_enough_and_a_sensitive_reminder_never_leaves(
    owner: TestClient, available: None
) -> None:
    card = shown(owner, "Rapport", THURSDAY)
    bot = FakeBot()
    link(owner, bot, PollState(), at(8, 5))
    assert owner.put("/api/v1/telegram", json={"notify": True}).status_code == 200
    assert later(owner, card, at(8, 10))["notify_at"] == at(9, 10)
    asyncio.run(migrator_sql("UPDATE lorakus.core_signals SET data_class = 'sensitive'"))
    found = later(owner, card, at(8, 11))
    assert found["returns_at"] is not None and found["notify_at"] is None


def test_a_full_day_never_promises_a_notification_today(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    pusher = FakePusher()
    spend(owner, pusher, 3)
    card = shown(owner, "Rapport", THURSDAY)
    found = later(owner, card, at(8, 10))
    assert (found["returns_at"], found["notify_at"]) == (at(9, 10), at(0, 0, TUESDAY))
    assert [c["id"] for c in cards(owner, at(9, 10))] == [card]  # la carte, elle, revient
    for moment in (at(9, 10), at(12), at(23, 59)):
        dispatch(moment, pusher)
    assert pusher.sent == []
    dispatch(at(0, 0, TUESDAY), pusher)
    assert tags(pusher) == [card]


def test_nothing_is_promised_when_no_day_has_room_before_the_end(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    pusher = FakePusher()
    spend(owner, pusher, 3)
    card = shown(owner, "Rapport", MONDAY, 60)
    found = later(owner, card, at(8, 10))
    assert found["returns_at"] == at(9, 10) and found["notify_at"] is None
    for moment in (at(9, 10), at(20), at(0, 0, TUESDAY)):
        dispatch(moment, pusher)
    assert card not in tags(pusher)


def test_a_critical_task_is_told_its_real_hour(owner: TestClient, vapid: VapidKeys) -> None:
    """Un retard passe au-dela des 3 du jour : l'ecran dit donc l'heure, pas minuit."""
    add_device(owner)
    pusher = FakePusher()
    spend(owner, pusher, 3)
    task("Autre retard", MONDAY - timedelta(days=1))
    watch(at(8))
    dispatch(at(8, 1), None)
    [card] = cards(owner, at(8, 2))
    assert later(owner, card["id"], at(8, 10))["notify_at"] == at(9, 10)
    dispatch(at(9, 10), pusher)
    assert tags(pusher) == [card["id"]]


def test_the_promised_place_is_kept(owner: TestClient, vapid: VapidKeys) -> None:
    """2 parties, 1 promise a 20 h : un rappel ordinaire du a 14 h attend demain."""
    add_device(owner)
    pusher = FakePusher()
    spend(owner, pusher, 2)
    promised = shown(owner, "Promis", THURSDAY)
    assert later(owner, promised, at(8, 10), "20:00")["notify_at"] == at(20)
    # Un second report trouve la journee complete, meme s'il revient plus tot.
    other = shown(owner, "Autre", THURSDAY)
    assert later(owner, other, at(8, 20), "12:00")["notify_at"] == at(0, 0, TUESDAY)
    ordinary = shown(owner, "Ordinaire", TUESDAY)  # moins de 24 h demain : haute, 3 h
    asyncio.run(
        migrator_sql(
            "UPDATE lorakus.core_interventions SET created_at = :old WHERE signal_id = :id",
            {"old": at(8) - timedelta(days=2), "id": uuid.UUID(ordinary)},
        )
    )
    for hour in (12, 14, 19):
        dispatch(at(hour), pusher)
    assert pusher.sent == []
    dispatch(at(20), pusher)
    assert tags(pusher) == [promised]
    dispatch(at(0, 0, TUESDAY), pusher)
    assert set(tags(pusher)) == {promised, other, ordinary}


def test_without_a_device_the_card_comes_back_alone(owner: TestClient, vapid: VapidKeys) -> None:
    card = shown(owner, "Rapport", THURSDAY)
    found = later(owner, card, at(8, 10))
    assert found["returns_at"] == at(9, 10) and found["notify_at"] is None
    assert [c["id"] for c in cards(owner, at(9, 10))] == [card]


# --------------------------------------------------------------- ce qui arrete
@pytest.mark.parametrize("how", ["close", "finish"])
def test_what_stops_a_reminder_still_stops_it(
    owner: TestClient, vapid: VapidKeys, how: str
) -> None:
    """Fermee ou terminee une minute avant l'heure : rien ne part."""
    add_device(owner)
    ident = task("Rapport", THURSDAY, 60)
    watch(at(8))
    dispatch(at(8, 1), None)
    [card] = cards(owner, at(8, 2))
    assert later(owner, card["id"], at(8, 10))["notify_at"] == at(9, 10)
    fix_now(owner, at(9, 9))
    if how == "close":
        assert owner.post(f"{BASE}/cards/{card['id']}/close").status_code == 204
    else:

        async def done(session: Any, user: uuid.UUID) -> None:
            await complete_task(session, user, ident, at(9, 9))

        seed(done)
    pusher = FakePusher()
    dispatch(at(9, 10), pusher)
    dispatch(at(9, 10, TUESDAY), pusher)
    assert pusher.sent == []


@pytest.mark.parametrize("change", ["close", "withdraw"])
def test_a_stopped_reminder_is_not_revived(
    owner: TestClient, vapid: VapidKeys, change: str
) -> None:
    add_device(owner)
    card = shown(owner, "Rapport", THURSDAY)
    if change == "close":
        assert owner.post(f"{BASE}/cards/{card}/close").status_code == 204
    else:
        asyncio.run(migrator_sql("UPDATE lorakus.core_tasks SET due_on = due_on + 10", {}))
        assert watch(at(8, 5))["withdrawn"] == 1
    before = signals()
    assert later(owner, card, at(8, 10)) == {"returns_at": None, "why": None, "notify_at": None}
    assert signals() == before
    pusher = FakePusher()
    dispatch(at(9, 10), pusher)
    assert pusher.sent == []


def test_the_reason_of_the_new_notification_is_explained(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    card = shown(owner, "Rapport", THURSDAY)
    later(owner, card, at(8, 10))
    dispatch(at(9, 10), FakePusher())
    why = owner.get(f"{BASE}/cards/{card}/why").json()
    assert [(i["level"], i["reason"]) for i in why["interventions"]] == [
        (1, "new"),
        (2, "postponed_due"),
    ]
