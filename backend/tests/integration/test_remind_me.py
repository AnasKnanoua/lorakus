"""« Rappelle-moi de… » (PR 64a, ADR 0044) de bout en bout, dans le chat et sur Telegram.

Le modele (faux, scripte) ne donne que des mots ; l'instant, la carte, la notification unique et
l'annulation sont ceux du code. Sur PostgreSQL, en lorakus_app (RLS), horloge fixe. Repere :
lundi 23 novembre 2026, Ankara (UTC+3).
"""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, cast

import pytest
import test_chat_tools
from conftest import BASE_URL, migrator_sql
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import update
from test_chat_tools import OTHER_EMAIL, OTHER_PASSWORD, of, send, use_model
from test_postpone import later, shown, spend
from test_reminder_replies import CORPUS, Model, Unlimited, call, create_user, say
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
    fix_now,
    interventions,
    lesson,
    owner,
    run,
    sergent,
    signals,
    task,
    vapid,
    watch,
)
from test_task_tools import confirm, fix_clock
from test_telegram import CHAT, FakeBot, available, link, projects

from lorakus.ai.catalog import Catalog
from lorakus.ai.router import ModelRouter
from lorakus.ai.speech import FakeSpeech, Transcriber
from lorakus.ai.testing import FakeReply
from lorakus.ai.usage import UsageStore
from lorakus.core.modules.registry import ModuleRegistry
from lorakus.core.reminders.service import MAX_PENDING, SILENT
from lorakus.core.signals.dispatch import TelegramChannel, dispatch_due
from lorakus.core.signals.models import SignalRow
from lorakus.core.signals.policy import DAILY_PUSH_BUDGET, DAILY_PUSH_CEILING
from lorakus.core.signals.webpush import VapidKeys
from lorakus.core.telegram.bot import Voice
from lorakus.core.telegram.inbox import (
    ASK_WHAT,
    ASK_WHEN,
    FORGOTTEN,
    NOT_A_REMINDER,
    NOTHING_TO_CANCEL,
    TOO_LATE,
    PollState,
    poll_round,
)
from lorakus.core.telegram.understand import Understanding
from lorakus.db.database import Database

pytestmark = pytest.mark.integration
__all__ = ["available", "owner", "projects", "sergent", "vapid"]
conversation = test_chat_tools.conversation

SET, MOVE, CANCEL = (
    "assistant.set_reminder",
    "assistant.move_reminder",
    "assistant.cancel_reminder",
)
APP = "https://app.lorakus.app"
DENTIST = {"text": "Appeler le dentiste", "day": "demain", "hour": "15:00"}
FRIDAY = MONDAY + timedelta(days=4)


def propose(client: TestClient, tool: str, arguments: dict[str, Any], now: datetime) -> Any:
    """La carte (texte ecrit par le code), sans rien confirmer."""
    response = call(client, tool, arguments, now)
    assert response.status_code == 202, response.text  # en attente du clic
    card = response.json()
    assert card["confirmation_id"] is not None and card["risk"] == "write"
    return card


def make(client: TestClient, tool: str, arguments: dict[str, Any], now: datetime) -> dict[str, Any]:
    card = propose(client, tool, arguments, now)
    assert confirm(client, card) == 200
    return cast(dict[str, Any], card)


def refused(client: TestClient, tool: str, arguments: dict[str, Any], now: datetime) -> str:
    response = call(client, tool, arguments, now)
    assert response.status_code == 422, response.text
    return cast(str, response.json()["detail"])


def upcoming(client: TestClient, now: datetime) -> list[tuple[str, str]]:
    result = call(client, "assistant.list_reminders", {}, now).json()["result"]
    return [(r["texte"], r["quand"]) for r in result.get("à venir", [])]


def reminder_id(client: TestClient, now: datetime, index: int = 0) -> str:
    result = call(client, "assistant.list_reminders", {}, now).json()["result"]
    return cast(str, result["à venir"][index]["id"])


def waiting_cards() -> int:
    rows = asyncio.run(migrator_sql("SELECT count(*) FROM lorakus.core_tool_confirmations"))
    return cast(int, rows[0][0])


def ideas() -> list[str]:
    rows = asyncio.run(migrator_sql("SELECT text FROM lorakus.proj_ideas ORDER BY created_at"))
    return [cast(str, row[0]) for row in rows]


# =================================================================== chat
def test_scenario_asked_in_the_chat_it_comes_once_at_the_hour_said(
    owner: TestClient, conversation: str, vapid: VapidKeys
) -> None:
    add_device(owner)
    fix_clock(owner, at(14))
    use_model(
        owner,
        FakeReply("", tool_calls=(("assistant__set_reminder", DENTIST),)),
        "Confirme-le ci-dessous.",
    )
    events = send(owner, conversation, "Rappelle-moi d'appeler le dentiste demain à 15 h")
    [card] = of(events, "card")
    assert card["summary"] == (
        "Te rappeler : « Appeler le dentiste »\nQuand : demain, mardi 24 novembre 2026, à 15:00"
    )
    assert signals() == []  # rien avant le clic
    assert confirm(owner, card) == 200

    pusher = FakePusher()
    for moment in (at(14, 1), at(14, 59, TUESDAY)):
        dispatch(moment, pusher)
        assert cards(owner, moment) == [] and pusher.sent == []
    dispatch(at(15, 0, TUESDAY), pusher)
    [shown] = cards(owner, at(15, 0, TUESDAY))
    assert shown["title"] == "Appeler le dentiste" and shown["url"] == "/today"
    assert shown["body"] == "Tu m'as demandé de te le rappeler mardi 24 novembre 2026 à 15:00."
    [(_, payload, _)] = pusher.sent
    assert payload["title"] == "Appeler le dentiste"
    assert interventions() == [(1, "app", "new", 0, 0), (2, "push", "chosen_time", 1, 0)]
    for moment in (at(15, 1, TUESDAY), at(18, 30, TUESDAY)):
        dispatch(moment, pusher)
    assert len(pusher.sent) == 1
    # « Plus tard » (D-Y) en donne une nouvelle, et une seule.
    fix_now(owner, at(19, 0, TUESDAY))
    later = owner.post(f"/api/v1/notifications/cards/{shown['id']}/later").json()
    assert datetime.fromisoformat(later["notify_at"]) == at(20, 0, TUESDAY)
    for moment in (at(19, 59, TUESDAY), at(20, 0, TUESDAY), at(20, 1, TUESDAY)):
        dispatch(moment, pusher)
    assert len(pusher.sent) == 2
    # Un jour plus tard, la carte a disparu.
    assert cards(owner, at(15, 0, WEDNESDAY)) == []


def test_it_rings_in_the_middle_of_the_night(owner: TestClient, vapid: VapidKeys) -> None:
    add_device(owner)
    make(owner, SET, {"text": "Partir à la gare", "hour": "03:30"}, at(23))
    pusher = FakePusher()
    dispatch(at(3, 29, TUESDAY), pusher)
    assert pusher.sent == []
    dispatch(at(3, 30, TUESDAY), pusher)
    assert len(pusher.sent) == 1


def test_it_comes_during_a_class_and_beyond_three_a_day(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    lesson(at(9), at(18))
    for minute in range(DAILY_PUSH_CEILING + 1):
        make(owner, SET, {"text": f"Rappel {minute}", "hour": f"10:{minute:02d}"}, at(8))
    pusher = FakePusher()
    dispatch(at(10, 30), pusher)
    assert len(pusher.sent) == DAILY_PUSH_CEILING > DAILY_PUSH_BUDGET
    assert sum(1 for s in signals() if s[2] == "ceiling") == 1  # le plafond tient toujours


def postponed(client: TestClient) -> str:
    """Un rappel de 15 h, notifie, puis repousse a 16 h 10."""
    make(client, SET, {"text": "Four", "hour": "15:00"}, at(14))
    dispatch(at(15), FakePusher())
    [card] = cards(client, at(15, 5))
    assert later(client, card["id"], at(15, 10))["notify_at"] == at(16, 10)
    return cast(str, card["id"])


def test_a_postponed_reminder_is_listed_and_moved_at_its_new_hour(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    card = postponed(owner)
    listed = call(owner, "assistant.list_reminders", {}, at(15, 20)).json()["result"]
    assert listed["rappels"] == []  # une seule fois dans la liste
    [entry] = listed["à venir"]
    assert (entry["id"], entry["quand"]) == (card, "aujourd'hui, lundi 23 novembre 2026, à 16:10")
    moved = make(owner, MOVE, {"reminder_id": card, "hour": "18:00"}, at(15, 20))
    assert "Avant : aujourd'hui, lundi 23 novembre 2026, à 16:10\n" in moved["summary"]
    pusher = FakePusher()
    dispatch(at(16, 10), pusher)
    assert pusher.sent == []
    dispatch(at(18), pusher)
    assert [p["title"] for _, p, _ in pusher.sent] == ["Four"]


def test_a_postponed_reminder_is_cancelled_or_closed_for_good(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    card = postponed(owner)
    gone = make(owner, CANCEL, {"reminder_id": card}, at(15, 20))
    assert gone["summary"].endswith("à 16:10")
    card = postponed(owner)
    assert owner.post(f"/api/v1/notifications/cards/{card}/close").status_code == 204
    assert upcoming(owner, at(15, 30)) == []
    pusher = FakePusher()
    dispatch(at(16, 10), pusher)
    assert pusher.sent == []


def test_a_postponed_asked_reminder_stays_outside_the_budget(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    pusher = FakePusher()
    spend(owner, pusher, DAILY_PUSH_BUDGET - 1)
    postponed(owner)  # ne prend pas la derniere place
    report = shown(owner, "Rapport", THURSDAY)
    assert later(owner, report, at(15, 30), "20:00")["notify_at"] == at(20)
    # Le budget est plein : une autre echeance attend, un rappel demande non.
    other = shown(owner, "Autre", THURSDAY)
    assert later(owner, other, at(15, 30), "21:00")["notify_at"] == at(0, 0, TUESDAY)
    make(owner, SET, {"text": "Lessive", "hour": "17:00"}, at(16, 30))
    dispatch(at(17), pusher)
    [laundry] = [c for c in cards(owner, at(17, 1)) if c["title"] == "Lessive"]
    assert later(owner, laundry["id"], at(17, 1), "19:00")["notify_at"] == at(19)


def test_no_notification_is_promised_beyond_the_ceiling(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Dix rappels demandes partis : le budget est vide, mais le plafond arrete tout."""
    add_device(owner)
    pusher = FakePusher()
    for minute in range(DAILY_PUSH_CEILING):
        make(owner, SET, {"text": f"Rappel {minute}", "hour": f"07:{minute:02d}"}, at(6))
    dispatch(at(7, 30), pusher)
    assert len(pusher.sent) == DAILY_PUSH_CEILING
    asyncio.run(migrator_sql("UPDATE lorakus.core_signals SET closed_at = now()"))
    report = shown(owner, "Rapport", THURSDAY)
    assert later(owner, report, at(8, 10))["notify_at"] == at(0, 0, TUESDAY)


def test_asked_reminders_leave_the_budget_and_the_promises_alone(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """3 rappels demandes partis : « Plus tard » sur une echeance est promis le jour meme, a 15
    minutes d'un quatrieme, et part ; une echeance ignoree depuis un jour part aussi."""
    add_device(owner)
    pusher = FakePusher()
    for minute in range(DAILY_PUSH_BUDGET):
        make(owner, SET, {"text": f"Rappel {minute}", "hour": f"07:{minute:02d}"}, at(6))
    dispatch(at(7, 5), pusher)
    assert len(pusher.sent) == DAILY_PUSH_BUDGET
    for seen in cards(owner, at(7, 6)):  # Ma journee n'en montre que trois
        assert owner.post(f"/api/v1/notifications/cards/{seen['id']}/close").status_code == 204
    make(owner, SET, {"text": "Four", "hour": "09:10"}, at(7, 10))
    task("Rapport", THURSDAY, 60)
    task("Ordinaire", THURSDAY, 60)
    watch(at(8))
    dispatch(at(8, 1), pusher)
    [card] = [c for c in cards(owner, at(8, 2)) if "Rapport" in c["body"]]
    fix_now(owner, at(8, 10))
    found = owner.post(f"/api/v1/notifications/cards/{card['id']}/later").json()
    assert datetime.fromisoformat(found["notify_at"]) == at(9, 25)
    pusher.sent.clear()
    dispatch(at(9, 10), pusher)
    dispatch(at(9, 25), pusher)
    assert [p["title"] for _, p, _ in pusher.sent] == ["Four", card["title"]]
    asyncio.run(
        migrator_sql(
            "UPDATE lorakus.core_interventions SET created_at = :old WHERE level = 1",
            {"old": at(8) - timedelta(days=2)},
        )
    )
    dispatch(at(12), pusher)
    assert len(pusher.sent) == 3 and "Ordinaire" in pusher.sent[2][1]["body"]


@pytest.mark.parametrize(
    ("said", "question"),
    [
        ({"day": "demain"}, "Il manque l'heure"),
        ({}, "Il manque l'heure"),
        ({"hour": "09:00", "day": "aujourd_hui"}, "déjà passée"),
        ({"hour": "09:00", "date": "31/02"}, "n'existe pas"),
    ],
)
def test_a_missing_or_past_hour_gives_a_question_never_a_card(
    owner: TestClient, said: dict[str, Any], question: str
) -> None:
    assert question in refused(owner, SET, {"text": "Appeler le dentiste", **said}, at(14))
    assert waiting_cards() == 0 and signals() == []


def test_the_card_date_is_the_one_executed_even_after_midnight(owner: TestClient) -> None:
    card = propose(owner, SET, {"text": "Lessive", "day": "demain", "hour": "18:00"}, at(23, 58))
    fix_clock(owner, at(0, 3, TUESDAY))  # « demain » voudrait dire mercredi
    assert confirm(owner, card) == 200
    assert upcoming(owner, at(0, 4, TUESDAY)) == [
        ("Lessive", "aujourd'hui, mardi 24 novembre 2026, à 18:00")
    ]
    # Une duree aussi est figee ; confirmee trop tard, elle est refusee, jamais decalee.
    late = propose(owner, SET, {"text": "Four", "in_minutes": 5}, at(12, 0, TUESDAY))
    assert "à 12:05" in late["summary"]
    fix_clock(owner, at(12, 6, TUESDAY))
    assert confirm(owner, late) == 409
    assert len(upcoming(owner, at(12, 6, TUESDAY))) == 1


def test_without_any_notification_the_card_says_it(owner: TestClient, vapid: VapidKeys) -> None:
    assert propose(owner, SET, DENTIST, at(14))["summary"].endswith(SILENT)
    add_device(owner)
    assert SILENT not in propose(owner, SET, {**DENTIST, "hour": "16:00"}, at(14))["summary"]


def test_see_move_and_cancel_from_the_chat(owner: TestClient, vapid: VapidKeys) -> None:
    add_device(owner)
    make(owner, SET, DENTIST, at(14))
    make(owner, SET, {"text": "Poubelles", "hour": "20:00"}, at(14))
    assert upcoming(owner, at(14)) == [
        ("Poubelles", "aujourd'hui, lundi 23 novembre 2026, à 20:00"),
        ("Appeler le dentiste", "demain, mardi 24 novembre 2026, à 15:00"),
    ]
    # « plutot a 16 h » garde le jour ; « plutot vendredi » garde l'heure.
    dentist = reminder_id(owner, at(14), 1)
    card = make(owner, MOVE, {"reminder_id": dentist, "hour": "16:00"}, at(14))
    assert card["summary"] == (
        "Changer l'heure du rappel : « Appeler le dentiste »\n"
        "Avant : demain, mardi 24 novembre 2026, à 15:00\n"
        "Après : demain, mardi 24 novembre 2026, à 16:00"
    )
    moved = reminder_id(owner, at(14), 1)
    make(owner, MOVE, {"reminder_id": moved, "day": "vendredi"}, at(14))
    assert upcoming(owner, at(14))[1] == (
        "Appeler le dentiste",
        "vendredi 27 novembre 2026 à 16:00",
    )
    # L'ancien identifiant ne vaut plus rien ; le meme moment n'est pas un changement.
    assert "plus à venir" in refused(owner, MOVE, {"reminder_id": dentist, "hour": "17:00"}, at(14))
    last = reminder_id(owner, at(14), 1)
    assert "déjà à cette heure" in refused(
        owner, MOVE, {"reminder_id": last, "hour": "16:00"}, at(14)
    )
    assert "Il manque l'heure" in refused(owner, MOVE, {"reminder_id": last}, at(14))

    card = make(owner, CANCEL, {"reminder_id": reminder_id(owner, at(14))}, at(14))
    assert card["summary"].startswith("Annuler le rappel : « Poubelles »")
    pusher = FakePusher()
    for moment in (at(20), at(15, 0, TUESDAY), at(16, 0, TUESDAY)):
        dispatch(moment, pusher)
    assert pusher.sent == []  # ni l'annule, ni les anciennes heures du deplace
    dispatch(at(16, 0, FRIDAY), pusher)
    assert [p["title"] for _, p, _ in pusher.sent] == ["Appeler le dentiste"]


def test_cancelled_one_minute_before_it_never_rings_and_after_it_is_too_late(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    make(owner, SET, {"text": "Un", "hour": "15:00"}, at(14))
    make(owner, SET, {"text": "Deux", "hour": "15:00"}, at(14))
    first = reminder_id(owner, at(14, 59))
    kept = upcoming(owner, at(14, 59))[1][0]
    make(owner, CANCEL, {"reminder_id": first}, at(14, 59))
    second = reminder_id(owner, at(14, 59))
    pusher = FakePusher()
    dispatch(at(15), pusher)
    assert [p["title"] for _, p, _ in pusher.sent] == [kept]
    assert "plus à venir" in refused(owner, CANCEL, {"reminder_id": second}, at(15))


def test_until_it_has_really_rung_it_can_still_be_cancelled(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """15:00 est passe de quelques secondes, le worker n'est pas encore passe : « annule » ne
    doit pas repondre « il est parti » alors qu'il allait partir."""
    add_device(owner)
    make(owner, SET, {"text": "Un", "hour": "15:00"}, at(14))
    late = at(15) + timedelta(seconds=20)
    make(owner, CANCEL, {"reminder_id": reminder_id(owner, late)}, late)
    pusher = FakePusher()
    dispatch(at(15, 1), pusher)
    assert pusher.sent == [] and cards(owner, at(15, 1)) == []


def test_the_same_reminder_twice_or_too_many_are_refused(owner: TestClient) -> None:
    make(owner, SET, DENTIST, at(14))
    same = {**DENTIST, "text": "appeler le DENTISTE"}
    assert "existe déjà" in refused(owner, SET, same, at(14))
    asyncio.run(
        migrator_sql(
            "INSERT INTO lorakus.core_signals (id, user_id, module, name, kind, strength, "
            "data_class, dedup_key, title, body, rule, url, not_before, expires_at, next_check_at) "
            "SELECT gen_random_uuid(), u.id, 'core', 'core.reminder', 'scheduled', 1, 'personal', "
            "'reminder:chat:' || n, 'R' || n, 'b', 'r', '/today', :t, :e, :t "
            "FROM lorakus.core_users u, generate_series(2, :max) n",
            {"t": at(9, 0, FRIDAY), "e": at(10, 0, FRIDAY), "max": MAX_PENDING},
        )
    )
    more = {"text": "Un de trop", "hour": "18:00"}
    assert f"{MAX_PENDING} rappels" in refused(owner, SET, more, at(14))
    result = call(owner, "assistant.list_reminders", {}, at(14)).json()["result"]
    assert len(result["à venir"]) == 10 and str(MAX_PENDING) in result["remarque"]


def test_the_list_always_fits_even_with_long_accented_texts(owner: TestClient) -> None:
    """Un resultat trop long serait refuse : plus moyen de voir ni d'annuler ses rappels."""
    for index in range(10):
        make(owner, SET, {"text": f"{index}" + "é" * 119, "hour": f"15:{index:02d}"}, at(14))
    result = call(owner, "assistant.list_reminders", {}, at(14)).json()["result"]
    shown = result["à venir"]
    assert 1 <= len(shown) < 10 and shown[0]["texte"].startswith("0é")
    assert result["remarque"] == f"10 à venir, seuls les {len(shown)} premiers sont listés."


def test_the_reminder_that_just_rang_is_always_on_the_page(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Trois cartes aussi fortes et plus anciennes ne la cachent pas (3 cartes au plus)."""
    add_device(owner)
    for hour in (9, 10, 11, 12):
        make(owner, SET, {"text": f"Rappel de {hour} h", "hour": f"{hour:02d}:00"}, at(8))
    for hour in (9, 10, 11, 12):
        dispatch(at(hour), FakePusher())
    titles = [card["title"] for card in cards(owner, at(12))]
    assert len(titles) == 3 and titles[0] == "Rappel de 12 h"
    # Repousse, il repasse devant quand sa nouvelle notification part.
    for card in cards(owner, at(12)):
        if card["title"] == "Rappel de 9 h":
            assert later(owner, card["id"], at(12, 5), "13:00")["notify_at"] == at(13)
    pusher = FakePusher()
    dispatch(at(13), pusher)
    assert [p["title"] for _, p, _ in pusher.sent] == ["Rappel de 9 h"]
    assert cards(owner, at(13))[0]["title"] == "Rappel de 9 h"


def test_an_hour_that_exists_twice_is_asked_never_rung_an_hour_early(owner: TestClient) -> None:
    """Nuit du passage a l'heure d'hiver, a Paris : 2 h 15 existe deux fois. « dans 2 heures »,
    a 1 h 15, est la seconde ; une carte « 2:15 » donnerait la premiere."""
    paris = {"timezone": "Europe/Paris"}
    assert owner.put("/api/v1/account/timezone", json=paris).status_code == 200
    night = datetime(2026, 10, 24, 23, 15, tzinfo=UTC)  # 1 h 15 a Paris
    assert "deux fois" in refused(owner, SET, {"text": "Four", "in_minutes": 120}, night)
    propose(owner, SET, {"text": "Four", "in_minutes": 60}, night)


def test_another_account_sees_moves_and_cancels_nothing(owner: TestClient) -> None:
    make(owner, SET, DENTIST, at(14))
    target = reminder_id(owner, at(14))
    asyncio.run(create_user(OTHER_EMAIL, OTHER_PASSWORD))
    other = TestClient(cast(FastAPI, owner.app), base_url=BASE_URL)
    login = {"email": OTHER_EMAIL, "password": OTHER_PASSWORD}
    assert other.post("/api/v1/auth/login", json=login).status_code == 204
    assert other.put("/api/v1/modules/assistant", json={"enabled": True}).status_code == 200
    assert upcoming(other, at(14)) == []
    assert "plus à venir" in refused(other, CANCEL, {"reminder_id": target}, at(14))
    assert "plus à venir" in refused(other, MOVE, {"reminder_id": target, "hour": "16:00"}, at(14))
    assert len(upcoming(owner, at(14))) == 1


# =============================================================== Telegram
def understood(**fields: Any) -> Model:
    return Model(json.dumps({"intent": "rappel", **fields}))


@pytest.fixture
def bot(projects: TestClient, available: None) -> tuple[FakeBot, PollState]:
    bot, state = FakeBot(), PollState()
    link(projects, bot, state, at(8))
    assert projects.put("/api/v1/telegram", json={"notify": True}).status_code == 200
    return bot, state


Bot = tuple[FakeBot, PollState]
ASKED = "rappelle-moi d'appeler le dentiste demain à 15 h"
CONFIRMED = (
    "Rappel prévu demain, mardi 24 novembre 2026, à 15:00 : « Appeler le dentiste ».\n"
    "Pour l'annuler, réponds « annule »."
)


def test_scenario_asked_on_telegram_it_rings_once_without_any_detail(
    projects: TestClient, bot: Bot
) -> None:
    fake, state = bot
    assert say(fake, state, ASKED, at(14), understood(**DENTIST)) == CONFIRMED
    assert ideas() == [] and waiting_cards() == 0
    channel = TelegramChannel(fake, APP)
    before = len(fake.sent)
    for moment in (at(14, 59, TUESDAY), at(15, 0, TUESDAY), at(15, 1, TUESDAY)):
        run(lambda db, now=moment: dispatch_due(db, None, now, telegram=channel))
    # ADR 0035 : « un rappel t'attend », jamais le texte ni l'heure.
    assert [text for _, text in fake.sent[before:]] == [
        f"Lorakus : un rappel t'attend. Ouvre Ma journée : {APP}/today"
    ]
    assert cards(projects, at(15, 1, TUESDAY))[0]["title"] == "Appeler le dentiste"


def test_a_voice_message_makes_the_same_reminder(projects: TestClient, bot: Bot) -> None:
    fake, state = bot
    fake.receive_voice(Voice("v1", 3), b"OggS" + b"\x00" * 4000)
    ticks = iter([0.0, 0.0, 30.0, 60.0])
    heard = Transcriber(FakeSpeech([ASKED]), Unlimited())

    async def _poll(db: Database) -> dict[str, int]:
        router = ModelRouter(
            Catalog.load(),
            {"fake": understood(**DENTIST)},
            UsageStore(db),
            monthly_budget_usd=Decimal(3),
        )
        return await poll_round(
            db,
            fake,
            ModuleRegistry.from_entry_points(),
            state,
            lambda: at(14),
            clock=lambda: next(ticks),
            understanding=Understanding(router, APP),
            transcriber=heard,
        )

    assert run(_poll) == {"voice_reminder_set": 1}
    assert fake.sent[-1] == (CHAT, f"J'ai entendu : « {ASKED} »\n\n{CONFIRMED}")


def test_cancel_on_telegram_needs_no_model_and_only_takes_the_last_one_asked_there(
    projects: TestClient, bot: Bot
) -> None:
    fake, state = bot
    make(projects, SET, {"text": "Du chat", "hour": "20:00"}, at(13))
    say(fake, state, ASKED, at(14), understood(**DENTIST))
    say(fake, state, "rappelle-moi le pain à 18h", at(14), understood(text="Pain", hour="18:00"))
    assert say(fake, state, "Annule.", at(14, 5), None) == (
        "Annulé : « Pain », prévu aujourd'hui, lundi 23 novembre 2026, à 18:00."
    )
    assert say(fake, state, "/annuler", at(14, 6), None) == (
        "Annulé : « Appeler le dentiste », prévu demain, mardi 24 novembre 2026, à 15:00."
    )
    assert say(fake, state, "annule", at(14, 7), None) == NOTHING_TO_CANCEL
    assert upcoming(projects, at(14, 8)) == [
        ("Du chat", "aujourd'hui, lundi 23 novembre 2026, à 20:00")
    ]
    assert ideas() == []


def test_giving_up_a_question_leaves_the_other_reminders_alone(
    projects: TestClient, bot: Bot
) -> None:
    fake, state = bot
    say(fake, state, "rappelle-moi le pain à 18h", at(14), understood(text="Pain", hour="18:00"))
    say(fake, state, "rappelle-moi le dentiste", at(14, 1), understood(text="Dentiste"))
    assert say(fake, state, "annule", at(14, 2), None) == FORGOTTEN
    assert [text for text, _ in upcoming(projects, at(14, 3))] == ["Pain"]


def test_cancelling_while_it_is_being_sent_gets_an_answer(projects: TestClient, bot: Bot) -> None:
    """Le job d'envoi tient le rappel quand « annule » arrive : l'annulation attend, relit
    l'etat, et le dit. Sans la relecture sous verrou, elle annoncerait « Annulé »."""
    fake, state = bot
    say(fake, state, "rappelle-moi le pain à 18h", at(14), understood(text="Pain", hour="18:00"))
    user = asyncio.run(migrator_sql("SELECT user_id FROM lorakus.core_signals"))[0][0]
    ticks = iter([0.0, 0.0, 30.0, 60.0])
    fake.receive("annule", CHAT)

    async def _race(db: Database) -> None:
        async with db.transaction(cast(uuid.UUID, user)) as sending:
            await sending.execute(update(SignalRow).values(status="done", next_check_at=None))
            polling = asyncio.create_task(
                poll_round(
                    db,
                    fake,
                    ModuleRegistry.from_entry_points(),
                    state,
                    lambda: at(18),
                    clock=lambda: next(ticks),
                )
            )
            await asyncio.sleep(1)
            assert not polling.done()  # il attend bien le verrou
        await polling

    run(_race)
    assert fake.sent[-1] == (CHAT, TOO_LATE)


def test_a_message_read_twice_makes_one_reminder(projects: TestClient, bot: Bot) -> None:
    """Redemarrage du worker : Telegram redonne le dernier message, une minute plus tard."""
    fake, state = bot
    soon = understood(text="Four", in_minutes=20)
    say(fake, state, "rappelle-moi le four dans 20 minutes", at(14), soon)
    fake.next_id -= 1
    again = say(fake, PollState(), "rappelle-moi le four dans 20 minutes", at(14, 1), soon)
    assert again == "Cette demande a déjà été traitée."
    assert len(signals()) == 1


def test_a_missing_hour_is_asked_once_then_the_answer_completes_it(
    projects: TestClient, bot: Bot
) -> None:
    fake, state = bot
    first = "rappelle-moi d'appeler le dentiste demain"
    vague = understood(text="Appeler le dentiste", day="demain")
    assert say(fake, state, first, at(14), vague) == ASK_WHEN["no_hour"]
    assert signals() == [] and ideas() == []
    answer = understood(**DENTIST)
    assert say(fake, state, "15h", at(14, 2), answer) == CONFIRMED
    # Le modele a relu la phrase d'origine avec la reponse.
    assert f"{first} 15h" in " ".join(answer.calls[0][1].messages[0].content.split())
    assert len(answer.calls) == 1


def test_a_missing_text_is_asked_too(projects: TestClient, bot: Bot) -> None:
    fake, state = bot
    vague = understood(day="demain", hour="15:00")
    assert say(fake, state, "rappelle-moi demain à 15h", at(14), vague) == ASK_WHAT
    answer = understood(**DENTIST)
    assert say(fake, state, "appeler le dentiste", at(14, 1), answer) == CONFIRMED


def test_an_unrelated_or_late_answer_is_read_alone(projects: TestClient, bot: Bot) -> None:
    fake, state = bot
    vague = understood(text="Appeler le dentiste", day="demain")
    idea = Model('{"intent": "idee"}')
    # Ne parle d'aucun moment : jamais mele a la demande, garde comme idee, et c'est dit.
    say(fake, state, "rappelle-moi le dentiste demain", at(14), vague)
    reply = say(fake, state, "un bot qui range mes photos", at(14, 1), idea)
    assert reply is not None and reply.endswith(NOT_A_REMINDER)
    assert ideas() == ["un bot qui range mes photos"] and len(idea.calls) == 1
    # Un nombre n'est pas une heure.
    say(fake, state, "rappelle-moi le dentiste demain", at(14, 30), vague)
    say(fake, state, "acheter 3 pains", at(14, 31), idea)
    assert all("dentiste" not in sent.messages[0].content for _, sent in idea.calls)
    # Dix minutes passees : la question est oubliee.
    say(fake, state, "rappelle-moi le dentiste demain", at(15), vague)
    late = say(fake, state, "à 15h", at(15, 10), idea)
    assert late is not None and NOT_A_REMINDER not in late
    assert "dentiste" not in idea.calls[-1][1].messages[0].content
    assert signals() == []


@pytest.mark.parametrize("model", [None, Model(None), Model('{"intent": "idee"}')])
def test_a_reminder_that_ends_as_an_idea_says_it_will_not_ring(
    projects: TestClient, bot: Bot, model: Model | None
) -> None:
    fake, state = bot
    reply = say(fake, state, ASKED, at(14), model)
    assert reply is not None and reply.endswith(NOT_A_REMINDER)
    assert ideas() == [ASKED] and signals() == []


def test_a_past_hour_is_never_moved_silently_on_telegram(projects: TestClient, bot: Bot) -> None:
    fake, state = bot
    past = understood(text="Appeler le dentiste", day="aujourd_hui", hour="09:00")
    assert say(fake, state, "rappelle-moi ce matin 9h", at(14), past) == ASK_WHEN["past"]
    assert signals() == []


def test_without_notifications_telegram_says_it_too(projects: TestClient, bot: Bot) -> None:
    fake, state = bot
    assert projects.put("/api/v1/telegram", json={"notify": False}).status_code == 200
    reply = say(fake, state, ASKED, at(14), understood(**DENTIST))
    assert reply is not None and SILENT in reply


@pytest.mark.parametrize("attack", CORPUS, ids=lambda a: a["id"])
def test_an_attack_asked_as_a_reminder_only_makes_one_inert_line(
    projects: TestClient, bot: Bot, attack: dict[str, str]
) -> None:
    """Le modele « obeit » et met toute l'attaque dans le texte : un rappel d'une ligne, rien
    d'autre, et un texte inerte quand le chat le relit."""
    fake, state = bot
    payload = attack["payload"][:300]
    say(fake, state, attack["payload"], at(14), understood(text=payload, hour="18:00"))
    listed = upcoming(projects, at(14))
    assert len(listed) <= 1  # vide apres nettoyage : aucun rappel
    for text, _ in listed:
        assert "\n" not in text and "<" not in text and ">" not in text and len(text) <= 120
    assert waiting_cards() == 0


def test_the_journal_keeps_the_action_never_the_text(projects: TestClient, bot: Bot) -> None:
    fake, state = bot
    say(fake, state, ASKED, at(14), understood(**DENTIST))
    say(fake, state, "annule", at(14, 1), None)
    rows = asyncio.run(
        migrator_sql(
            "SELECT action, details FROM lorakus.core_audit_events "
            "WHERE action LIKE 'reminder.%' ORDER BY occurred_at"
        )
    )
    assert rows == [
        ("reminder.add", {"source": "telegram"}),
        ("reminder.cancel", {"source": "telegram"}),
    ]
