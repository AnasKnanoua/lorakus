"""Rappel quotidien de révision, de bout en bout : réglages, job, politique, carte,
notification, « Session faite », réponses.

Sur PostgreSQL, en lorakus_app (RLS), avec le vrai job de dispatch et un faux envoi. Horloge
fixe : lundi 23 novembre 2026, Ankara (UTC+3). Le lien est un exemple, jamais un vrai.
"""

import asyncio
import json
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from conftest import BASE_URL, migrator_sql
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from test_chat_tools import OTHER_EMAIL, OTHER_PASSWORD, OWNER_PASSWORD
from test_reminder_replies import Model, create_user, reminders, replies_audited, reply, say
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
    interventions,
    lesson,
    old_sleep,
    owner,
    run,
    sergent,
    signals,
    task,
    vapid,
    watch,
)
from test_task_tools import set_timezone
from test_telegram import CHAT, FakeBot, PollState, available, channel, link

from lorakus.core.identity.crypto import FieldCipher
from lorakus.core.signals.dispatch import dispatch_due
from lorakus.core.signals.webpush import VapidKeys
from lorakus.settings import get_settings
from lorakus_modules.revision import router as revision_router
from lorakus_modules.revision.reminder import remind, remind_all
from lorakus_modules.revision.service import mark_done

pytestmark = pytest.mark.integration
__all__ = ["available", "owner", "sergent", "vapid"]

BASE = "/api/v1/revision"
LINK = "https://revisions.example.org/session?cle=lien-prive"
TITLE = "Ta session de révision de 5 minutes t'attend"


@pytest.fixture(autouse=True)
def revision(sergent: TestClient) -> TestClient:
    assert sergent.put("/api/v1/modules/revision", json={"enabled": True}).status_code == 200
    return sergent


def clock(client: TestClient, now: datetime) -> None:
    app = cast(FastAPI, client.app)
    app.dependency_overrides[revision_router.get_now] = lambda: now


def configure(
    client: TestClient,
    now: datetime,
    remind_at: str = "18:00",
    days: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7),
    enabled: bool = True,
    url: str | None = LINK,
) -> dict[str, Any]:
    clock(client, now)
    body = {"enabled": enabled, "remind_at": remind_at, "days": list(days), "url": url}
    response = client.put(f"{BASE}/settings", json=body)
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def settings(client: TestClient, now: datetime) -> dict[str, Any]:
    clock(client, now)
    response = client.get(f"{BASE}/settings")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def done(client: TestClient, now: datetime) -> dict[str, Any]:
    clock(client, now)
    response = client.post(f"{BASE}/done")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def tick(now: datetime, pusher: FakePusher | None = None) -> int:
    """Une minute du worker : le job du rappel, puis le dispatch. Rend les rappels emis."""
    totals = run(lambda db: remind_all(db, now))
    assert totals["crashed"] == 0
    dispatch(now, pusher)
    return totals["emitted"]


# --------------------------------------------------------------- a l'heure choisie
def test_it_shows_and_rings_at_the_chosen_time_not_before(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    pusher = FakePusher()
    assert configure(owner, at(9))["next_at"] == "2026-11-23T15:00:00Z"
    for moment in (at(9, 1), at(17, 59)):
        assert tick(moment, pusher) == 0
        assert cards(owner, moment) == []
    assert pusher.sent == [] and signals() == []

    assert tick(at(18), pusher) == 1
    [card] = cards(owner, at(18))
    assert (card["module"], card["title"], card["url"]) == ("revision", TITLE, "/revisions")
    [(_, payload, ttl)] = pusher.sent
    assert payload["title"] == TITLE and payload["url"] == f"/revisions?signal={card['id']}"
    assert ttl == 6 * 3600  # jamais apres minuit
    assert interventions() == [(1, "app", "new", 0, 0), (2, "push", "chosen_time", 1, 0)]

    # Une seule fois ce jour-la, puis la carte disparait a minuit et le lendemain recommence.
    for moment in (at(18, 1), at(20), at(23, 59)):
        assert tick(moment, pusher) == 0
    assert len(pusher.sent) == 1
    assert cards(owner, at(0, 0, TUESDAY)) == []
    assert tick(at(17, 59, TUESDAY), pusher) == 0
    assert tick(at(18, 0, TUESDAY), pusher) == 1
    assert len(pusher.sent) == 2


def test_nothing_on_a_day_not_chosen(owner: TestClient) -> None:
    saved = configure(owner, at(9), days=(3, 2))
    assert saved["days"] == [2, 3] and saved["next_at"] == "2026-11-24T15:00:00Z"
    emitted = [tick(at(18, 0, MONDAY + timedelta(days=n))) for n in range(8)]
    assert emitted == [0, 1, 1, 0, 0, 0, 0, 0]


def test_disabled_nothing_is_emitted(owner: TestClient) -> None:
    assert settings(owner, at(9)) == {
        "enabled": False,
        "remind_at": "18:00",
        "days": [1, 2, 3, 4, 5, 6, 7],
        "url": None,
        "done_today": False,
        "next_at": None,
    }
    assert tick(at(18)) == 0  # jamais regle
    assert configure(owner, at(19), enabled=False)["next_at"] is None
    assert tick(at(18, 0, TUESDAY)) == 0  # regle, mais arrete
    configure(owner, at(19, 0, TUESDAY))
    assert owner.put("/api/v1/modules/revision", json={"enabled": False}).status_code == 200
    assert tick(at(18, 0, WEDNESDAY)) == 0  # module desactive
    assert owner.get(f"{BASE}/settings").status_code == 404
    assert signals() == []


def test_the_time_is_read_in_the_account_timezone(owner: TestClient) -> None:
    set_timezone(owner, "America/New_York")
    zone = ZoneInfo("America/New_York")
    due = datetime.combine(MONDAY, time(18), tzinfo=zone).astimezone(UTC)
    configure(owner, due - timedelta(hours=5))
    assert tick(at(18)) == 0
    assert tick(due - timedelta(minutes=1)) == 0
    assert tick(due) == 1


def test_the_local_time_holds_across_a_clock_change(owner: TestClient) -> None:
    """Paris, dimanche 28 mars 2027 : 2 h devient 3 h. 18 h reste 18 h, chez l'utilisateur."""
    set_timezone(owner, "Europe/Paris")
    configure(owner, datetime(2027, 3, 26, 9, tzinfo=UTC))
    saturday, sunday = datetime(2027, 3, 27, 17, tzinfo=UTC), datetime(2027, 3, 28, 16, tzinfo=UTC)
    for due in (saturday, sunday):
        assert tick(due - timedelta(minutes=1)) == 0
        assert tick(due) == 1


# ------------------------------------------------------------------ un par jour
def test_one_a_day_even_if_the_time_changes(owner: TestClient, vapid: VapidKeys) -> None:
    add_device(owner)
    pusher = FakePusher()
    configure(owner, at(9), remind_at="10:00")
    assert tick(at(10), pusher) == 1
    # La page n'annonce pas un second rappel qui ne viendra pas.
    saved = configure(owner, at(11), remind_at="18:00")
    assert saved["next_at"] == "2026-11-24T15:00:00Z"
    assert tick(at(18), pusher) == 0
    # Arrete puis reactive le meme jour : toujours un seul.
    configure(owner, at(18, 5), enabled=False)
    configure(owner, at(18, 6), remind_at="19:00")
    assert tick(at(19), pusher) == 0
    assert len(pusher.sent) == 1
    assert tick(at(19, 0, TUESDAY), pusher) == 1


def test_a_time_already_past_when_chosen_waits_for_the_next_day(owner: TestClient) -> None:
    saved = configure(owner, at(15), remind_at="08:00")
    assert saved["next_at"] == "2026-11-24T05:00:00Z"
    assert tick(at(15, 1)) == 0
    # Changer seulement le lien ne decale pas le rappel ; la minute choisie en cours compte.
    configure(owner, at(16, 0) + timedelta(seconds=20), remind_at="16:00")
    configure(owner, at(16, 1), remind_at="16:00", url="https://autre.example.org")
    assert tick(at(16, 1)) == 1


def test_a_late_worker_still_reminds_the_same_day(owner: TestClient) -> None:
    configure(owner, at(9))
    assert tick(at(21)) == 1
    configure(owner, at(9, 0, TUESDAY))
    assert tick(at(0, 5, WEDNESDAY)) == 0  # mardi est passe : rien en retard d'un jour


# --------------------------------------------------------------- « Session faite »
def test_done_before_the_time_prevents_the_reminder(owner: TestClient, vapid: VapidKeys) -> None:
    add_device(owner)
    pusher = FakePusher()
    configure(owner, at(9))
    after = done(owner, at(12))
    assert after["done_today"] is True and after["next_at"] == "2026-11-24T15:00:00Z"
    # Meme en changeant l'heure ensuite.
    configure(owner, at(12, 5), remind_at="13:00")
    for moment in (at(13), at(18), at(23, 59)):
        assert tick(moment, pusher) == 0
    assert pusher.sent == [] and signals() == []
    assert settings(owner, at(0, 1, TUESDAY))["done_today"] is False
    assert tick(at(13, 0, TUESDAY), pusher) == 1


def budget_spent(owner: TestClient) -> FakePusher:
    """Trois notifications deja parties lundi : la suivante attend minuit."""
    add_device(owner)
    pusher = FakePusher()
    for number in range(3):
        task(f"En retard {number}", MONDAY - timedelta(days=1))
    watch(at(10))
    dispatch(at(10, 1), pusher)
    assert len(pusher.sent) == 3
    pusher.sent.clear()
    for card in cards(owner, at(10, 5)):  # trois cartes au plus : laisser la place
        assert owner.post(f"/api/v1/notifications/cards/{card['id']}/close").status_code == 204
    return pusher


def revision_signals() -> list[tuple[Any, ...]]:
    return [s[1:3] for s in signals() if s[0].startswith("revision.")]


def test_done_removes_the_card_and_a_waiting_notification(
    owner: TestClient, vapid: VapidKeys
) -> None:
    """Budget epuise a 23 h 55 : sans « Session faite », la notification partirait a minuit
    (budget neuf, et ce rappel vit encore jusqu'a 0 h 05)."""
    pusher = budget_spent(owner)
    configure(owner, at(9), remind_at="23:55")
    tick(at(23, 55), pusher)
    assert revision_signals() == [("active", "budget")]
    assert "revision" in [c["module"] for c in cards(owner, at(23, 56))]
    done(owner, at(23, 57))
    assert "revision" not in [c["module"] for c in cards(owner, at(23, 58))]
    tick(at(0, 0, TUESDAY), pusher)
    assert pusher.sent == []
    assert revision_signals() == [("withdrawn", "session_done")]


def test_later_brings_the_session_back_once_unless_it_is_done(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    pusher = FakePusher()
    configure(owner, at(9), remind_at="18:00")
    tick(at(18), pusher)
    [card] = [c for c in cards(owner, at(18, 1)) if c["module"] == "revision"]
    url = f"/api/v1/notifications/cards/{card['id']}/later"
    back = datetime.fromisoformat(owner.post(url).json()["notify_at"])
    assert back == at(19, 5)
    tick(back, pusher)
    tick(at(19, 6), pusher)
    assert len(pusher.sent) == 2  # celle de 18 h, puis une seule nouvelle
    cards(owner, at(19, 10))
    assert owner.post(url).json()["notify_at"] is not None
    done(owner, at(19, 20))
    tick(at(20, 10), pusher)
    tick(at(23, 59), pusher)
    assert len(pusher.sent) == 2


def test_stopping_the_reminder_removes_the_card_of_the_day(owner: TestClient) -> None:
    configure(owner, at(9))
    tick(at(18))
    configure(owner, at(18, 5), days=(2,))
    assert cards(owner, at(18, 6)) == []
    assert [s[1:3] for s in signals()] == [("withdrawn", "reminder_off")]


# ------------------------------------------------------- agenda, budget, sommeil
def test_it_arrives_at_the_chosen_hour_even_during_a_class(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    pusher = FakePusher()
    configure(owner, at(9))
    lesson(at(17, 30), at(18, 50))
    tick(at(18), pusher)
    assert len(pusher.sent) == 1


def test_it_counts_in_the_daily_budget_and_never_exceeds_it(
    owner: TestClient, vapid: VapidKeys
) -> None:
    add_device(owner)
    pusher = FakePusher()
    configure(owner, at(9))
    for number in range(3):
        task(f"En retard {number}", MONDAY - timedelta(days=1))
    watch(at(10))
    dispatch(at(10, 1), pusher)
    assert len(pusher.sent) == 3
    assert tick(at(18), pusher) == 1
    tick(at(23, 59), pusher)
    assert len(pusher.sent) == 3
    # Le lendemain, budget neuf : le rappel de ce jour-la part.
    assert tick(at(18, 0, TUESDAY), pusher) == 1
    count = "SELECT count(*) FROM lorakus.core_interventions WHERE reason = 'chosen_time'"
    assert asyncio.run(migrator_sql(count)) == [(1,)]


def test_it_rings_while_the_owner_sleeps_or_is_away(owner: TestClient, vapid: VapidKeys) -> None:
    add_device(owner)
    pusher = FakePusher()
    configure(owner, at(9), remind_at="03:30")
    old_sleep(at(3, 0, TUESDAY))
    away: dict[str, object] = {"m": at(12) - timedelta(days=14)}
    asyncio.run(migrator_sql("UPDATE lorakus.core_sessions SET last_seen_at = :m", away))
    assert tick(at(3, 30, TUESDAY), pusher) == 1
    assert len(pusher.sent) == 1


# ------------------------------------------------------------- le lien reste ici
def test_the_link_never_leaves_the_module(
    owner: TestClient, vapid: VapidKeys, available: None, caplog: pytest.LogCaptureFixture
) -> None:
    add_device(owner)
    bot, pusher = FakeBot(), FakePusher()
    link(owner, bot, PollState(), at(7))
    assert owner.put("/api/v1/telegram", json={"notify": True}).status_code == 200
    configure(owner, at(9))
    run(lambda db: remind_all(db, at(18)))
    run(lambda db: dispatch_due(db, pusher, at(18), telegram=channel(bot)))
    assert bot.sent[-1] == (
        CHAT,
        "Lorakus : un rappel t'attend. Ouvre Ma journée : https://app.lorakus.app/today",
    )
    [card] = cards(owner, at(18))
    why = owner.get(f"/api/v1/notifications/cards/{card['id']}/why").json()
    stored = asyncio.run(
        migrator_sql(
            "SELECT (SELECT string_agg(s::text, ' ') FROM lorakus.core_signals s), "
            "(SELECT string_agg(i::text, ' ') FROM lorakus.core_interventions i), "
            "(SELECT string_agg(a::text, ' ') FROM lorakus.core_audit_events a)"
        )
    )
    everything = json.dumps([pusher.sent, bot.sent, card, why], default=str, ensure_ascii=False)
    everything += str(stored) + caplog.text  # et les journaux
    assert "/api/v1/revision/settings" in everything
    assert TITLE in everything
    assert "revisions.example" not in everything and "lien-prive" not in everything


def test_why_explains_the_reminder(owner: TestClient) -> None:
    configure(owner, at(9), days=(1, 3))
    tick(at(18))
    [card] = cards(owner, at(18))
    why = owner.get(f"/api/v1/notifications/cards/{card['id']}/why").json()
    assert why["rule"].startswith("Révisions : un seul rappel par jour choisi")
    assert [(f["label"], f["value"]) for f in why["facts"]] == [
        ("Jour", "lundi 23 novembre 2026"),
        ("Heure choisie", "18:00"),
        ("Jours choisis", "lundi, mercredi"),
        ("Session du jour", "pas encore faite"),
    ]


# ------------------------------------------------------------- « c'est fait »
def test_done_said_in_the_chat_closes_the_card(owner: TestClient, vapid: VapidKeys) -> None:
    pusher = budget_spent(owner)
    configure(owner, at(9), remind_at="23:55")
    tick(at(23, 55), pusher)
    now = at(23, 56)
    [listed] = [r for r in reminders(owner, now) if "révision" in r["titre"]]
    said = reply(owner, listed["id"], "fait", now)
    assert "aucune tâche" in said["verdict"] and "task_id" not in said
    assert "revision" not in [c["module"] for c in cards(owner, at(23, 57))]
    # Sans cette reponse, la notification en attente partirait a minuit.
    tick(at(0, 0, TUESDAY), pusher)
    assert pusher.sent == []
    [audited] = replies_audited()
    assert (audited["decision"], audited["reason"]) == ("noted", "done_closed")
    # Limite ecrite dans l'ADR 0044 : la page Révisions, elle, n'est pas cochee.
    assert settings(owner, at(23, 58))["done_today"] is False


def test_done_said_on_telegram_closes_the_card(owner: TestClient, available: None) -> None:
    bot = FakeBot()
    link(owner, bot, PollState(), at(7))
    assert owner.put("/api/v1/telegram", json={"notify": True}).status_code == 200
    configure(owner, at(9))
    run(lambda db: remind_all(db, at(18)))
    run(lambda db: dispatch_due(db, None, at(18), telegram=channel(bot)))
    model = Model('{"intent": "fait", "hour": null, "day": null}', "Bravo, belle session !")
    assert say(bot, PollState(), "c'est fait", at(18, 10), model) == "Bravo, belle session !"
    assert cards(owner, at(18, 11)) == []


# ------------------------------------------------------------------- reglages
@pytest.mark.parametrize(
    "change",
    [
        {"url": "http://revisions.example.org"},
        {"url": "javascript:alert(1)"},
        {"url": None},
        {"url": "   "},
        {"days": []},
        {"days": [0]},
        {"days": [8]},
        {"remind_at": "24:00"},
        {"remind_at": "8:00"},
        {"remind_at": "18:00:30"},
        {"inconnu": 1},
    ],
)
def test_bad_settings_are_refused_and_change_nothing(
    owner: TestClient, change: dict[str, Any]
) -> None:
    before = configure(owner, at(9))
    body = {"enabled": True, "remind_at": "20:00", "days": [1], "url": LINK} | change
    assert owner.put(f"{BASE}/settings", json=body).status_code == 422
    assert settings(owner, at(9)) == before


@pytest.mark.parametrize(
    ("sql", "constraint"),
    [
        ("SET url_ciphertext = 'https://a.example'", "ck_rev_settings_url_encrypted"),
        ("SET url_ciphertext = NULL", "ck_rev_settings_enabled"),
        ("SET days = '{}'", "ck_rev_settings_days"),
        ("SET days = '{1,8}'", "ck_rev_settings_days"),
        ("SET days = '{1,NULL}'", "ck_rev_settings_days"),
    ],
)
def test_the_database_refuses_incoherent_settings(
    owner: TestClient, sql: str, constraint: str
) -> None:
    configure(owner, at(9))
    with pytest.raises(IntegrityError, match=constraint):
        asyncio.run(migrator_sql(f"UPDATE lorakus.rev_settings {sql}"))


def test_another_account_sees_and_receives_nothing(owner: TestClient) -> None:
    configure(owner, at(9))
    asyncio.run(create_user(OTHER_EMAIL, OTHER_PASSWORD))
    other = TestClient(cast(FastAPI, owner.app), base_url=BASE_URL)
    login = {"email": OTHER_EMAIL, "password": OTHER_PASSWORD}
    assert other.post("/api/v1/auth/login", json=login).status_code == 204
    assert other.put("/api/v1/modules/revision", json={"enabled": True}).status_code == 200
    assert settings(other, at(9))["url"] is None
    assert done(other, at(9))["done_today"] is True
    # « Session faite » de l'autre compte ne touche pas le rappel du proprietaire.
    assert settings(owner, at(9))["done_today"] is False
    assert tick(at(18)) == 1
    fix_now(owner, at(18))
    assert other.get("/api/v1/notifications/cards").json() == []
    assert len(cards(owner, at(18))) == 1


def test_the_link_is_encrypted_and_bound_to_its_owner(owner: TestClient) -> None:
    configure(owner, at(9))
    [(stored,)] = asyncio.run(migrator_sql("SELECT url_ciphertext FROM lorakus.rev_settings"))
    assert str(stored).startswith("v1:") and "revisions" not in str(stored)
    assert settings(owner, at(9))["url"] == LINK
    # Recopie sur un autre compte (ou cle changee) : illisible, et la page repond quand meme.
    asyncio.run(create_user(OTHER_EMAIL, OTHER_PASSWORD))
    asyncio.run(
        migrator_sql(
            "INSERT INTO lorakus.rev_settings (user_id, enabled, remind_at, days, "
            "url_ciphertext, scheduled_at) SELECT u.id, s.enabled, s.remind_at, s.days, "
            "s.url_ciphertext, s.scheduled_at FROM lorakus.rev_settings s, lorakus.core_users u "
            "WHERE u.role <> 'owner'"
        )
    )
    other = TestClient(cast(FastAPI, owner.app), base_url=BASE_URL)
    login = {"email": OTHER_EMAIL, "password": OTHER_PASSWORD}
    assert other.post("/api/v1/auth/login", json=login).status_code == 204
    assert other.put("/api/v1/modules/revision", json={"enabled": True}).status_code == 200
    assert settings(other, at(9))["url"] is None


def test_a_reminder_at_the_last_minute_still_rings(owner: TestClient, vapid: VapidKeys) -> None:
    add_device(owner)
    pusher = FakePusher()
    configure(owner, at(9), remind_at="23:59")
    dispatch(at(23, 59), pusher)  # le dispatch passe avant le job, dans la meme minute
    run(lambda db: remind_all(db, at(23, 59)))
    dispatch(at(0, 0, TUESDAY), pusher)
    assert len(pusher.sent) == 1
    assert cards(owner, at(0, 9, TUESDAY)) == []


def test_done_after_a_timezone_change_removes_the_card_left(owner: TestClient) -> None:
    set_timezone(owner, "America/New_York")
    due = datetime(2026, 11, 23, 23, tzinfo=UTC)  # 18 h a New York, lundi
    configure(owner, due - timedelta(hours=5))
    assert tick(due) == 1
    set_timezone(owner, "Asia/Tokyo")  # deja mardi
    done(owner, due + timedelta(minutes=5))
    assert cards(owner, due + timedelta(minutes=6)) == []


def test_my_data_contains_the_settings(owner: TestClient) -> None:
    configure(owner, at(9), days=(1,))
    done(owner, at(10))
    proof = {"password": OWNER_PASSWORD}
    assert owner.post("/api/v1/auth/reauth", json=proof).status_code in (200, 204)
    exported = owner.get("/api/v1/data/export").json()["modules_data"]["revision"]["settings"]
    assert exported["link_saved"] is True and "revisions.example" not in json.dumps(exported)
    assert exported["last_done_on"] == date(2026, 11, 23).isoformat()
    assert (exported["enabled"], exported["remind_at"], exported["days"]) == (True, "18:00", [1])


def test_the_job_and_done_never_cross(owner: TestClient) -> None:
    """« Session faite » pendant que le job tourne : quel que soit l'ordre, aucune carte."""
    configure(owner, at(9))
    [(found,)] = asyncio.run(migrator_sql("SELECT id FROM lorakus.core_users WHERE role = 'owner'"))
    user = cast(uuid.UUID, found)

    def vault() -> FieldCipher:
        cipher = FieldCipher.for_connectors(get_settings())
        assert cipher is not None
        return cipher

    async def race(db: Any) -> None:
        async def finish() -> None:
            async with db.transaction(user) as session:
                await mark_done(session, user, vault, at(18))

        async with db.transaction(user) as session:
            assert await remind(session, user, at(18)) is True
            waiting = asyncio.create_task(finish())
            await asyncio.sleep(0.3)
            assert not waiting.done()  # attend la fin du job : la ligne est verrouillee
        await waiting

    run(race)
    dispatch(at(18, 1), None)
    assert cards(owner, at(18, 2)) == []
