"""« Plus tard » relu dans le chat (ADR 0044, D-Y) : tout rappel repousse dit quand part sa
prochaine notification, ou pourquoi il n'y en aura pas. Sur PostgreSQL, horloge fixe.

Defaut vu par Anas le 25 decembre 2026 : deux rappels repousses a la suite, puis le chat repond
que la revision « a deja ete envoyee ». Repere : lundi 23 novembre 2026, Ankara (UTC+3).
"""

import asyncio
from datetime import datetime
from typing import Any, cast

import pytest
import test_chat_tools
import test_signals
from conftest import migrator_sql
from fastapi.testclient import TestClient
from test_postpone import later, shown, spend, tags
from test_remind_me import SET, make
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

from lorakus.core.signals.webpush import VapidKeys

pytestmark = pytest.mark.integration

owner = test_chat_tools.owner
sergent = test_signals.sergent
vapid = test_signals.vapid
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
    assert (coming["id"], coming["quand"]) == (
        water,
        "aujourd'hui, lundi 23 novembre 2026, à 16:05",
    )
    [other] = result["rappels"]
    assert other["id"] == revision and "notifié" not in other
    assert other["prochaine notification"] == "aujourd'hui, lundi 23 novembre 2026, à 16:20"

    for moment in (at(16, 4), at(16, 5), at(16, 6), at(16, 20), at(16, 21), at(20)):
        tick(moment, pusher)
    assert tags(pusher) == [water, revision]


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
