"""« Plus tard » relu dans le chat (ADR 0044, D-Y) : tout rappel repousse dit quand part sa
prochaine notification, ou pourquoi il n'y en aura pas. Sur PostgreSQL, horloge fixe.

Defaut vu par Anas le 25 decembre 2026 : deux rappels repousses a la suite, puis le chat repond
que la revision « a deja ete envoyee ». Repere : lundi 23 novembre 2026, Ankara (UTC+3).
"""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import pytest
import test_chat_tools
import test_signals
from conftest import migrator_sql
from fastapi.testclient import TestClient
from test_postpone import later, shown, spend, tags
from test_remind_me import MOVE, SET, make
from test_reminder_replies import call, card_shown, reminders, reply
from test_revision import configure, tick
from test_signals import (
    MONDAY,
    THURSDAY,
    TUESDAY,
    FakePusher,
    add_device,
    at,
    cards,
    dispatch,
    task,
)

from lorakus.core.signals.policy import DAILY_PUSH_CEILING
from lorakus.core.signals.webpush import VapidKeys
from lorakus_modules.assistant.reminder_tools import MAX_UPCOMING

pytestmark = pytest.mark.integration

owner = test_chat_tools.owner
sergent = test_signals.sergent
vapid = test_signals.vapid
EVALS = Path(__file__).parents[1] / "evals"
REVISION = "Ta session de révision de 5 minutes t'attend"


def test_two_reminders_postponed_in_a_row_both_come_back(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Le cas exact : un rappel demande et la revision, notifies, repousses l'un apres l'autre."""
    assert owner.put("/api/v1/modules/revision", json={"enabled": True}).status_code == 200
    add_device(owner)
    pusher = FakePusher()
    configure(owner, at(9), "15:00")
    make(owner, SET, {"text": "Boire de l'eau", "hour": "15:00"}, at(14))
    tick(at(15), pusher)
    ids = {card["title"]: cast(str, card["id"]) for card in cards(owner, at(15, 1))}
    water, revision = ids["Boire de l'eau"], ids[REVISION]
    assert sorted(tags(pusher)) == sorted([water, revision])
    pusher.sent.clear()

    first = later(owner, water, at(15, 5))
    second = later(owner, revision, at(15, 5))
    assert (first["notify_at"], first["why"]) == (at(16, 5), "rien dans ton agenda à ce moment")
    assert (second["notify_at"], second["why"]) == (
        at(16, 20),
        "rien dans ton agenda à ce moment",
    )

    result = call(owner, "assistant.list_reminders", {}, at(15, 10)).json()["result"]
    [coming] = result["à venir"]
    assert coming == {
        "id": water,
        "texte": "Boire de l'eau",
        "quand": "aujourd'hui, lundi 23 novembre 2026, à 16:05",
        "repoussé": True,
        "prévu d'abord": "aujourd'hui, lundi 23 novembre 2026, à 15:00",
    }
    [other] = result["rappels"]
    assert other["id"] == revision and "notifié" not in other
    assert other["prochaine notification"] == "aujourd'hui, lundi 23 novembre 2026, à 16:20"
    # Le banc joue cette situation avec un outil simule : il rend les memes champs que le vrai.
    bench = json.loads((EVALS / "reply_behaviour.json").read_text("utf-8"))["cases"]
    [case] = [c for c in bench if c["id"] == "postponed_tells_next"]
    assert [r.keys() for r in case["upcoming"]] == [coming.keys()]
    assert [r.keys() for r in case["reminders"]] == [other.keys()]

    for moment in (at(16, 4), at(16, 5), at(16, 6), at(16, 20), at(16, 21), at(20)):
        tick(moment, pusher)
    assert tags(pusher) == [water, revision]


def test_only_a_reminder_he_postponed_is_said_to_be(owner: TestClient, vapid: VapidKeys) -> None:
    """Ni celui qui n'a pas encore sonne, ni celui que le plafond du jour retient a demain."""
    add_device(owner)
    for minute in range(DAILY_PUSH_CEILING + 1):
        make(owner, SET, {"text": f"Rappel {minute}", "hour": f"10:{minute:02d}"}, at(8))
    before = call(owner, "assistant.list_reminders", {}, at(9)).json()["result"]["à venir"]
    dispatch(at(10, 30), FakePusher())
    [held] = call(owner, "assistant.list_reminders", {}, at(10, 31)).json()["result"]["à venir"]
    assert held["quand"].startswith("demain, mardi 24 novembre 2026")
    for line in [*before, held]:
        assert line.keys() == {"id", "texte", "quand"}


def test_postponed_on_a_full_day_tells_the_hour_he_chose_too(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Plafond atteint : la carte revient a l'heure choisie, la notification attend demain."""
    add_device(owner)
    for minute in range(DAILY_PUSH_CEILING):
        make(owner, SET, {"text": f"Rappel {minute}", "hour": f"10:{minute:02d}"}, at(8))
    dispatch(at(10, 30), FakePusher())
    card = cards(owner, at(10, 31))[0]
    later(owner, card["id"], at(10, 35), "20:00")
    midnight = "demain, mardi 24 novembre 2026, à 00:00"
    [line] = call(owner, "assistant.list_reminders", {}, at(11)).json()["result"]["à venir"]
    assert (line["id"], line["quand"]) == (card["id"], midnight)
    assert line["prévu d'abord"].startswith("aujourd'hui, lundi 23 novembre 2026, à 10:0")
    back = "aujourd'hui, lundi 23 novembre 2026, à 20:00"
    assert line["revient dans Ma journée"] == back
    # Revenue dans Ma journee, elle attend toujours sa notification.
    [line] = call(owner, "assistant.list_reminders", {}, at(21)).json()["result"]["à venir"]
    assert line["quand"] == midnight and "revient dans Ma journée" not in line


def test_postponed_without_notification_or_twice_keeps_the_hour_asked(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Sans appareil, puis le lendemain : la premiere heure reste celle qu'il avait demandee.
    Deplace, le rappel repart de sa nouvelle heure : il n'est plus repousse."""
    make(owner, SET, {"text": "Four", "hour": "22:00"}, at(14))
    dispatch(at(22), FakePusher())
    [card] = cards(owner, at(22, 1))
    for now, hour in ((at(22, 5), "23:00"), (at(23, 5), "09:00")):
        later(owner, card["id"], now, hour)
    listed = call(owner, "assistant.list_reminders", {}, at(0, 30, TUESDAY)).json()["result"]
    [line] = listed["à venir"]
    assert line["quand"] == "aujourd'hui, mardi 24 novembre 2026, à 09:00"
    assert line["repoussé"] is True
    assert line["prévu d'abord"] == "lundi 23 novembre 2026 à 22:00"
    assert line["notification"].startswith("aucune : aucun appareil")
    make(owner, MOVE, {"reminder_id": card["id"], "hour": "18:00"}, at(0, 30, TUESDAY))
    listed = call(owner, "assistant.list_reminders", {}, at(0, 31, TUESDAY)).json()["result"]
    [line] = listed["à venir"]
    assert line.keys() == {"id", "texte", "quand"} and line["quand"].endswith("à 18:00")


def test_ten_long_postponed_reminders_fit_in_the_result(
    owner: TestClient, vapid: VapidKeys
) -> None:
    for number in range(MAX_UPCOMING):
        make(owner, SET, {"text": f"{number} " + "é" * 115, "hour": "09:00"}, at(8))
    dispatch(at(9), FakePusher())
    # Ma journée n'en montre que trois a la fois : tous repousses directement en base.
    asyncio.run(
        migrator_sql(
            "UPDATE lorakus.core_signals SET status = 'active', postponements = 1, "
            "snoozed_until = :at, next_check_at = :at WHERE name = 'core.reminder'",
            {"at": at(20)},
        )
    )
    result = call(owner, "assistant.list_reminders", {}, at(9, 10))
    assert result.status_code == 200, result.text
    body = result.json()["result"]
    assert 1 <= len(body["à venir"]) < MAX_UPCOMING
    assert all(line["repoussé"] for line in body["à venir"])
    assert f"seuls les {len(body['à venir'])} premiers sont listés" in body["remarque"]


def listed_state(client: TestClient, now: datetime) -> list[tuple[Any, ...]]:
    """Ce que le modele lit des notifications de chaque rappel ouvert."""
    keys = ("notifié", "repoussé", "prochaine notification", "revient dans Ma journée")
    return [tuple(r.get(key) for key in keys) for r in reminders(client, now)]


def test_a_postponed_reminder_tells_its_next_notification(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Defaut vu par Anas : deja notifie puis repousse, le chat disait seulement « envoyé »."""
    add_device(owner)
    task("Rapport", THURSDAY, 60)
    card_shown(at(8))
    pusher = FakePusher()
    dispatch(at(8, 1, TUESDAY), pusher)
    assert len(pusher.sent) == 1
    [listed] = reminders(owner, at(9, 0, TUESDAY))
    assert listed["notifié"] is True and "prochaine notification" not in listed
    later(owner, listed["id"], at(9, 0, TUESDAY), "14:00")
    said = "aujourd'hui, mardi 24 novembre 2026, à 14:00"
    assert listed_state(owner, at(9, 5, TUESDAY)) == [(None, True, said, None)]
    # Partie : c'est de nouveau un rappel notifie, plus rien n'est annonce.
    dispatch(at(14, 0, TUESDAY), pusher)
    assert len(pusher.sent) == 2
    assert listed_state(owner, at(14, 5, TUESDAY)) == [(True, None, None, None)]


def test_a_card_that_returns_before_its_notification_says_both(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    spend(owner, FakePusher(), 3)
    card = shown(owner, "Rapport", THURSDAY)
    later(owner, card, at(8, 10), "10:00")
    midnight = "demain, mardi 24 novembre 2026, à 00:00"
    back = "aujourd'hui, lundi 23 novembre 2026, à 10:00"
    [line] = [r for r in reminders(owner, at(9)) if r["id"] == card]
    assert (line["prochaine notification"], line["revient dans Ma journée"]) == (midnight, back)
    # Revenue dans Ma journee, elle attend toujours sa notification.
    [line] = [r for r in reminders(owner, at(11)) if r["id"] == card]
    assert line["prochaine notification"] == midnight and "revient dans Ma journée" not in line


@pytest.mark.parametrize(
    ("case", "why", "outcome"),
    [
        ("no_device", "aucun appareil ne recevait les notifications", "postponed_no_device"),
        ("sensitive", "donnée sensible, jamais en notification", "postponed_sensitive"),
        ("full", "les notifications du jour sont prises", "postponed_full"),
        ("over", "ce rappel s'arrête avant", "postponed_over"),
        ("answered", "il a dit s'y être mis", "answered"),
    ],
)
def test_without_a_next_notification_the_reason_is_given(
    owner: TestClient, vapid: VapidKeys, case: str, why: str, outcome: str
) -> None:
    if case != "no_device":
        add_device(owner)
    if case == "full":
        spend(owner, FakePusher(), 3)
    due = MONDAY if case in ("full", "over") else THURSDAY
    card = shown(owner, "Rapport", due)
    if case == "sensitive":
        asyncio.run(migrator_sql("UPDATE lorakus.core_signals SET data_class = 'sensitive'"))
    now = at(23, 50) if case == "over" else at(8, 10)
    result = later(owner, card, now)
    if case == "answered":
        assert result["notify_at"] is not None
        reply(owner, card, "commence", at(8, 15))
        now = at(8, 15)
    else:
        assert result["notify_at"] is None
    [line] = [r for r in reminders(owner, now) if r["id"] == card]
    assert line["prochaine notification"].startswith(f"aucune : {why}")
    assert "notifié" not in line
    assert ("revient dans Ma journée" in line) is (case != "over")
    why_url = f"/api/v1/notifications/cards/{card}/why"
    assert owner.get(why_url).json()["outcome"] == outcome  # « Pourquoi ? » le dit aussi


def test_a_postponed_reminder_is_never_hidden_by_the_others(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Six rappels demandes et repousses, plus forts qu'une echeance : elle reste dans la liste,
    et passe devant les rappels qui n'attendent rien."""
    add_device(owner)
    report = shown(owner, "Rapport", THURSDAY)
    later(owner, report, at(8, 10), "20:00")
    for number in range(6):
        make(owner, SET, {"text": f"Rappel {number}", "hour": "09:00"}, at(8, 20))
    dispatch(at(9), FakePusher())
    result = call(owner, "assistant.list_reminders", {}, at(9, 5)).json()["result"]
    assert result["rappels"][0]["id"] == report
    assert result["rappels"][0]["prochaine notification"].endswith("à 20:00")
    assert len(result["rappels"]) == 7 or result["remarque"].startswith("7 ouverts")
    # Repousses a leur tour, ils passent dans « à venir » et ne prennent plus de place.
    asyncio.run(
        migrator_sql(
            "UPDATE lorakus.core_signals SET status = 'active', postponements = 1, "
            "snoozed_until = :at, next_check_at = :at WHERE name = 'core.reminder'",
            {"at": at(19)},
        )
    )
    result = call(owner, "assistant.list_reminders", {}, at(9, 10)).json()["result"]
    assert [r["id"] for r in result["rappels"]] == [report]
    assert len(result["à venir"]) == 6


def test_the_list_fits_with_five_long_postponed_reminders(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    for number in range(5):
        task(f"{number} " + "é" * 115, THURSDAY, 60)
    card_shown(at(8))
    found = reminders(owner, at(8, 5))
    for line in found:
        later(owner, line["id"], at(8, 10), "20:00")
    result = call(owner, "assistant.list_reminders", {}, at(8, 15))
    assert result.status_code == 200, result.text
    body = result.json()["result"]
    assert 1 <= len(body["rappels"]) < 5
    assert body["remarque"] == f"5 ouverts, seuls les {len(body['rappels'])} premiers sont là."
