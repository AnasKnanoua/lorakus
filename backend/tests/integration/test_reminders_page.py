"""Page « Rappels » : /api/v1/reminders, de bout en bout (D-AF).

Sur PostgreSQL, en lorakus_app (RLS), horloge fixe : lundi 23 novembre 2026, Ankara (UTC+3).
"""

import asyncio
import json
import uuid
from datetime import date, datetime, timedelta
from typing import Any, cast

import pytest
from conftest import BASE_URL, migrator_sql
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_chat_tools import OTHER_EMAIL, OTHER_PASSWORD
from test_postpone import later
from test_reminder_replies import call, create_user
from test_revision import configure, done, tick
from test_signals import (
    MONDAY,
    TUESDAY,
    WEDNESDAY,
    FakePusher,
    add_device,
    at,
    cards,
    dispatch,
    fix_now,
    owner,
    run,
    sergent,
    signals,
    vapid,
)
from test_telegram import FakeBot, PollState, available, link, projects

from lorakus.api.routes import reminders as page
from lorakus.core.reminders.service import ReminderGoneError, add, move
from lorakus.core.signals.webpush import VapidKeys
from lorakus.core.tools.spec import MAX_RESULT_CHARS
from lorakus_modules.assistant.reminder_tools import REMARK_CHARS
from lorakus_modules.revision.reminder import remind_all

pytestmark = pytest.mark.integration
__all__ = ["available", "owner", "projects", "sergent", "vapid"]

URL = "/api/v1/reminders"
NOW = at(14)
GONE = "Ce rappel n'est plus à venir : il est déjà parti ou a été annulé."


def fix(client: TestClient, now: datetime) -> None:
    cast(FastAPI, client.app).dependency_overrides[page.get_now] = lambda: now


def shown(client: TestClient, now: datetime = NOW) -> dict[str, Any]:
    fix(client, now)
    response = client.get(URL)
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def ask(text: str, moment: datetime, now: datetime = NOW) -> str:
    """Un rappel demande dans le chat, une fois sa carte confirmee."""

    async def make(database: Any) -> str:
        [(found,)] = await migrator_sql("SELECT id FROM lorakus.core_users WHERE role = 'owner'")
        user = cast(uuid.UUID, found)
        async with database.transaction(user) as session:
            return str((await add(session, user, text, moment, now, "chat")).id)

    return run(make)


def patch(client: TestClient, reminder: str, day: str, hour: str, now: datetime = NOW) -> Any:
    fix(client, now)
    return client.patch(f"{URL}/{reminder}", json={"date": day, "time": hour})


def delete(client: TestClient, reminder: str, now: datetime = NOW) -> Any:
    fix(client, now)
    return client.delete(f"{URL}/{reminder}")


def texts(client: TestClient, now: datetime = NOW) -> list[tuple[str, str]]:
    return [(r["text"], r["when"]) for r in shown(client, now)["upcoming"]]


def stranger(owner: TestClient) -> TestClient:
    asyncio.run(create_user(OTHER_EMAIL, OTHER_PASSWORD))
    other = TestClient(cast(FastAPI, owner.app), base_url=BASE_URL)
    login = {"email": OTHER_EMAIL, "password": OTHER_PASSWORD}
    assert other.post("/api/v1/auth/login", json=login).status_code == 204
    return other


# ------------------------------------------------------------------ lire
def test_the_nearest_first_with_the_sentences_of_the_code(owner: TestClient) -> None:
    ask("Rendre les livres", at(9, 0, WEDNESDAY))
    first = ask("Appeler le dentiste", at(0, 30, TUESDAY))  # encore lundi en UTC
    found = shown(owner)
    assert found["upcoming"][0] == {
        "id": first,
        "text": "Appeler le dentiste",
        "at": "2026-11-23T21:30:00Z",
        "date": "2026-11-24",
        "time": "00:30",
        "when": "demain, mardi 24 novembre 2026, à 00:30",
    }
    assert texts(owner)[1] == ("Rendre les livres", "mercredi 25 novembre 2026 à 09:00")
    assert found["recurring"] == []


def test_once_gone_it_leaves_the_page_and_comes_back_when_postponed(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    target = ask("Sortir le linge", at(15))
    dispatch(at(15), FakePusher())
    assert texts(owner, at(15, 1)) == []
    for refused in (
        patch(owner, target, "2026-11-23", "18:00", at(15, 1)),
        delete(owner, target, at(15, 1)),
    ):
        assert (refused.status_code, refused.json()["detail"]) == (404, GONE)
    [card] = cards(owner, at(15, 1))
    later(owner, card["id"], at(15, 1), "17:00")
    assert texts(owner, at(15, 2)) == [
        ("Sortir le linge", "aujourd'hui, lundi 23 novembre 2026, à 17:00")
    ]


def test_postponed_without_any_notification_it_never_disappears(owner: TestClient) -> None:
    """Aucun appareil : rien ne sera notifie, mais la carte revient. Entre les deux, le rappel
    reste visible, et se change ou s'annule."""
    ask("Sortir le linge", at(15))
    ask("Appeler le dentiste", at(16))
    dispatch(at(15), None)
    [card] = cards(owner, at(15, 1))
    later(owner, card["id"], at(15, 1), "17:00")
    assert texts(owner, at(15, 2)) == [
        ("Appeler le dentiste", "aujourd'hui, lundi 23 novembre 2026, à 16:00"),
        ("Sortir le linge", "aujourd'hui, lundi 23 novembre 2026, à 17:00, sans notification"),
    ]
    listed = in_chat(owner, at(15, 2))
    assert listed["rappels"] == []
    assert listed["à venir"][1]["notification"].startswith("aucune : aucun appareil")
    assert "notification" not in listed["à venir"][0]

    moved = patch(owner, card["id"], "2026-11-23", "18:00", at(15, 2))
    assert moved.status_code == 200, moved.text
    assert moved.json()["when"] == "aujourd'hui, lundi 23 novembre 2026, à 18:00"
    assert cards(owner, at(17, 1)) == []  # l'ancienne carte ne revient pas


def test_a_silent_return_can_be_cancelled_and_ends_when_the_card_is_back(owner: TestClient) -> None:
    for text in ("Sortir le linge", "Appeler le dentiste"):
        ask(text, at(15))
    dispatch(at(15), None)
    for card in cards(owner, at(15, 1)):
        later(owner, card["id"], at(15, 1), "17:00")
    [first, second] = shown(owner, at(15, 2))["upcoming"]
    assert delete(owner, first["id"], at(15, 2)).status_code == 204
    assert [c["id"] for c in cards(owner, at(17))] == [second["id"]]
    assert texts(owner, at(17)) == []


# ------------------------------------------------------------------ changer l'heure
def test_a_new_hour_gives_a_new_reminder_and_removes_the_old_one(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    old = ask("Appeler le dentiste", at(15))
    response = patch(owner, old, "2026-11-24", "09:30")
    assert response.status_code == 200, response.text
    moved = response.json()
    assert moved["id"] != old
    assert (moved["at"], moved["date"], moved["time"]) == (
        "2026-11-24T06:30:00Z",
        "2026-11-24",
        "09:30",
    )
    assert moved == shown(owner)["upcoming"][0]
    assert len(shown(owner)["upcoming"]) == 1
    assert patch(owner, old, "2026-11-24", "10:00").status_code == 404

    pusher = FakePusher()
    dispatch(at(15), pusher)
    assert pusher.sent == []  # l'ancienne heure ne donne plus rien
    dispatch(at(9, 30, TUESDAY), pusher)
    assert [payload["title"] for _, payload, _ in pusher.sent] == ["Appeler le dentiste"]


def test_two_changes_at_once_leave_one_reminder(owner: TestClient) -> None:
    target = uuid.UUID(ask("Appeler le dentiste", at(15)))
    [(found,)] = asyncio.run(migrator_sql("SELECT id FROM lorakus.core_users WHERE role = 'owner'"))
    user = cast(uuid.UUID, found)

    async def race(database: Any) -> None:
        async def second() -> None:
            async with database.transaction(user) as session:
                await move(session, user, target, at(17), NOW, "page")

        async with database.transaction(user) as session:
            await move(session, user, target, at(16), NOW, "page")
            waiting = asyncio.create_task(second())
            await asyncio.sleep(0.3)
            assert not waiting.done()
        with pytest.raises(ReminderGoneError):
            await waiting

    run(race)
    assert [r["time"] for r in shown(owner)["upcoming"]] == ["16:00"]


@pytest.mark.parametrize(
    ("day", "hour", "detail"),
    [
        ("2026-11-23", "14:00", page.PAST),  # l'heure qu'il est
        ("2026-11-22", "18:00", page.PAST),
        ("0001-01-01", "00:00", page.PAST),
        ("2027-11-25", "09:00", page.TOO_FAR),
        ("9999-12-31", "23:59", page.TOO_FAR),
    ],
)
def test_a_past_or_far_hour_is_refused_and_changes_nothing(
    owner: TestClient, day: str, hour: str, detail: str
) -> None:
    target = ask("Appeler le dentiste", at(15))
    before = shown(owner)["upcoming"]
    refused = patch(owner, target, day, hour)
    assert (refused.status_code, refused.json()["detail"]) == (422, detail)
    assert shown(owner)["upcoming"] == before


def test_the_last_day_allowed_is_one_year_ahead(owner: TestClient) -> None:
    target = ask("Vaccin", at(15))
    assert patch(owner, target, "2027-11-24", "09:00").status_code == 200


def test_a_duplicate_is_refused_and_both_reminders_stay(owner: TestClient) -> None:
    ask("Appeler le dentiste", at(9, 0, TUESDAY))
    target = ask("Appeler le dentiste", at(15))
    before = shown(owner)["upcoming"]
    refused = patch(owner, target, "2026-11-24", "09:00")
    assert refused.status_code == 422
    assert refused.json()["detail"] == "Ce rappel existe déjà, à la même heure."
    assert shown(owner)["upcoming"] == before


@pytest.mark.parametrize(
    "body",
    [
        {"date": "2026-11-24"},
        {"time": "09:00"},
        {"date": "2026-11-24", "time": "9h"},
        {"date": "24/11/2026", "time": "09:00"},
        {"date": "2026-11-24", "time": "09:00", "text": "Autre chose"},
    ],
)
def test_a_malformed_request_changes_nothing(owner: TestClient, body: dict[str, str]) -> None:
    target = ask("Appeler le dentiste", at(15))
    fix(owner, NOW)
    assert owner.patch(f"{URL}/{target}", json=body).status_code == 422
    assert shown(owner)["upcoming"][0]["id"] == target


# ------------------------------------------------------------------ annuler
def test_a_cancelled_reminder_never_comes(owner: TestClient, vapid: VapidKeys) -> None:
    add_device(owner)
    target = ask("Appeler le dentiste", at(15))
    kept = ask("Sortir le linge", at(15))
    assert delete(owner, target).status_code == 204
    again = delete(owner, target)
    assert (again.status_code, again.json()["detail"]) == (404, GONE)
    assert [r["id"] for r in shown(owner)["upcoming"]] == [kept]
    pusher = FakePusher()
    dispatch(at(15), pusher)
    assert [payload["title"] for _, payload, _ in pusher.sent] == ["Sortir le linge"]


def test_the_journal_says_the_page_and_never_the_text(owner: TestClient) -> None:
    moved = patch(owner, ask("Appeler le dentiste", at(15)), "2026-11-24", "09:30").json()
    delete(owner, moved["id"])
    rows = asyncio.run(
        migrator_sql(
            "SELECT action, details FROM lorakus.core_audit_events "
            "WHERE action LIKE 'reminder.%' ORDER BY occurred_at"
        )
    )
    assert rows == [
        ("reminder.add", {"source": "chat"}),
        ("reminder.add", {"source": "page"}),
        ("reminder.cancel", {"source": "page"}),
    ]


# ------------------------------------------------------------------ a qui
def test_another_account_sees_moves_and_cancels_nothing(owner: TestClient) -> None:
    target = ask("Appeler le dentiste", at(15))
    other = stranger(owner)
    assert shown(other)["upcoming"] == []
    for refused in (patch(other, target, "2026-11-24", "09:00"), delete(other, target)):
        assert (refused.status_code, refused.json()["detail"]) == (404, GONE)
    assert [r["id"] for r in shown(owner)["upcoming"]] == [target]


def test_another_signal_is_never_touched(owner: TestClient, vapid: VapidKeys) -> None:
    """Seuls les rappels demandes : un signal d'un module, ou un autre du Core, est inconnu, meme
    avant que le worker ne l'ait pris."""
    owner.put("/api/v1/modules/revision", json={"enabled": True})
    configure(owner, at(9))
    assert run(lambda db: remind_all(db, at(18)))["emitted"] == 1
    fix_now(owner, at(18))
    add_device(owner)
    assert owner.post("/api/v1/notifications/push/test").status_code in (202, 204)
    waiting = asyncio.run(
        migrator_sql("SELECT id, name FROM lorakus.core_signals WHERE status = 'active'")
    )
    assert sorted(cast(str, name) for _, name in waiting) == [
        "core.push_test",
        "revision.daily_session",
    ]
    assert texts(owner, at(18)) == []
    for signal, _ in waiting:
        assert delete(owner, str(signal), at(18)).status_code == 404
        assert patch(owner, str(signal), "2026-11-24", "09:00", at(18)).status_code == 404


def test_nothing_without_a_session(owner: TestClient) -> None:
    target = ask("Appeler le dentiste", at(15))
    nobody = TestClient(cast(FastAPI, owner.app), base_url=BASE_URL)
    assert nobody.get(URL).status_code == 401
    body = {"date": "2026-11-24", "time": "09:00"}
    assert nobody.patch(f"{URL}/{target}", json=body).status_code == 401
    assert nobody.delete(f"{URL}/{target}").status_code == 401
    assert nobody.get(f"{URL}/{uuid.uuid4()}").status_code in (401, 405)


# ------------------------------------------------------------------ notifications
def test_the_notice_without_any_notification(owner: TestClient) -> None:
    assert shown(owner)["notice"] == page.NOTICE


def test_no_notice_with_a_device(owner: TestClient, vapid: VapidKeys) -> None:
    add_device(owner)
    assert shown(owner)["notice"] is None


def test_no_notice_when_telegram_takes_the_reminders(projects: TestClient, available: None) -> None:
    link(projects, FakeBot(), PollState(), NOW)
    assert projects.put("/api/v1/telegram", json={"notify": False}).status_code == 200
    assert shown(projects)["notice"] == page.NOTICE  # lie, mais sans les rappels
    assert projects.put("/api/v1/telegram", json={"notify": True}).status_code == 200
    assert shown(projects)["notice"] is None


# ------------------------------------------------------------------ rappels reguliers
@pytest.fixture
def revision(owner: TestClient) -> TestClient:
    assert owner.put("/api/v1/modules/revision", json={"enabled": True}).status_code == 200
    return owner


def regular(client: TestClient, now: datetime = NOW) -> list[tuple[str, str | None]]:
    return [(r["when"], r["next_when"]) for r in shown(client, now)["recurring"]]


def in_chat(client: TestClient, now: datetime = NOW) -> Any:
    return call(client, "assistant.list_reminders", {}, now).json()["result"]


def test_the_revision_reminder_is_read_only_and_leads_to_its_page(revision: TestClient) -> None:
    assert shown(revision)["recurring"] == []  # jamais regle
    configure(revision, at(9))
    found = shown(revision)
    assert found["upcoming"] == [] and signals() == []  # lire n'emet rien
    assert found["recurring"] == [
        {
            "key": "revision.daily",
            "text": "Session de révision",
            "when": "tous les jours, à 18:00",
            "next_when": "aujourd'hui, lundi 23 novembre 2026, à 18:00",
            "url": "/revisions",
        }
    ]


def test_its_next_time_follows_what_really_happens(revision: TestClient) -> None:
    configure(revision, at(9), days=(1, 3))
    assert regular(revision) == [
        ("lundi, mercredi, à 18:00", "aujourd'hui, lundi 23 novembre 2026, à 18:00")
    ]
    wednesday = ("lundi, mercredi, à 18:00", "mercredi 25 novembre 2026 à 18:00")
    done(revision, at(15))
    assert regular(revision, at(15)) == [wednesday]
    assert regular(revision, at(18, 1)) == [wednesday]


@pytest.mark.parametrize("device", [True, False])
def test_postponed_today_its_next_time_is_today(
    revision: TestClient, vapid: VapidKeys, device: bool
) -> None:
    if device:
        add_device(revision)
    configure(revision, at(9))
    assert tick(at(18)) == 1
    dispatch(at(18), FakePusher())
    [card] = cards(revision, at(18, 1))
    later(revision, card["id"], at(18, 1), "20:00")
    [(_, coming)] = regular(revision, at(18, 2))
    assert coming == "aujourd'hui, lundi 23 novembre 2026, à 20:00"
    done(revision, at(19))
    [(_, coming)] = regular(revision, at(19, 1))
    assert coming == "demain, mardi 24 novembre 2026, à 18:00"


def test_already_sent_today_it_comes_back_tomorrow_even_at_a_later_hour(
    revision: TestClient,
) -> None:
    configure(revision, at(9))
    assert tick(at(18)) == 1
    configure(revision, at(18, 30), remind_at="20:00")
    [(_, coming)] = regular(revision, at(18, 31))
    assert coming == "demain, mardi 24 novembre 2026, à 20:00"


def test_turned_off_or_without_its_module_it_disappears(revision: TestClient) -> None:
    configure(revision, at(9))
    assert len(regular(revision)) == 1 and "réguliers" in in_chat(revision)
    module = "/api/v1/modules/revision"
    assert revision.put(module, json={"enabled": False}).status_code == 200
    assert regular(revision) == [] and "réguliers" not in in_chat(revision)
    assert revision.put(module, json={"enabled": True}).status_code == 200
    configure(revision, at(9), enabled=False)
    assert regular(revision) == [] and "réguliers" not in in_chat(revision)


def test_another_account_never_sees_my_revision_reminder(revision: TestClient) -> None:
    configure(revision, at(9))
    other = stranger(revision)
    assert other.put("/api/v1/modules/revision", json={"enabled": True}).status_code == 200
    assert shown(other)["recurring"] == []


def test_the_chat_lists_both_kinds(revision: TestClient) -> None:
    configure(revision, at(9))
    alone = in_chat(revision)
    assert alone == {
        "réguliers": [
            {
                "texte": "Session de révision",
                "quand": "tous les jours, à 18:00",
                "prochain": "aujourd'hui, lundi 23 novembre 2026, à 18:00",
                "page": "/revisions",
            }
        ],
        "rappels": [],
    }
    ask("Appeler le dentiste", at(15))
    both = in_chat(revision)
    assert both["réguliers"] == alone["réguliers"]
    assert [r["texte"] for r in both["à venir"]] == ["Appeler le dentiste"]


def test_open_cards_leave_room_for_the_regular_reminders(revision: TestClient) -> None:
    configure(revision, at(9), days=(1, 2, 3, 4, 5, 6))
    for n in range(20):
        ask(f"Rappel {n}", at(15))
    dispatch(at(15), None)
    found = in_chat(revision, at(15, 1))
    assert len(found["réguliers"]) == 1 and 1 < len(found["rappels"]) < 20
    assert "premiers sont là" in found.pop("remarque")
    assert len(json.dumps(found, default=str)) <= MAX_RESULT_CHARS - REMARK_CHARS


def test_the_chat_list_still_fits_with_long_texts(revision: TestClient) -> None:
    configure(revision, at(9), days=(1, 2, 3, 4, 5, 6))
    for n in range(12):
        ask(f"{n:02d}" + "é" * 118, at(15) + timedelta(days=n))
    found = in_chat(revision)
    assert len(found["réguliers"]) == 1 and found["à venir"]
    assert "12 à venir" in found["remarque"]
    assert date.fromisoformat(shown(revision)["upcoming"][0]["date"]) == MONDAY
