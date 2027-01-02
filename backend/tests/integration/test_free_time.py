"""« Tu as du temps : TP 3 » (D-AK, ADR 0044) de bout en bout : un jour sans journee ACCEPTEE, une
chose a commencer quand il est libre.

Sur PostgreSQL, en lorakus_app (RLS), avec les vrais jobs et un faux envoi. Horloge fixe : lundi
23 novembre 2026, Ankara (UTC+3). `live` rejoue une journee du worker, minute par minute : la
veille des echeances, la proposition du temps libre et le dispatch, a leurs vraies minutes.
"""

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
import test_chat_tools
import test_notification_arrival
import test_signals
import test_telegram
from conftest import migrator_sql
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_planned_starts import APP, accept, fake_pushes, link_telegram
from test_postpone import later
from test_reminder_replies import call
from test_signals import (
    ANKARA,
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
    lesson,
    run,
    task,
    watch,
)
from test_task_tools import confirm, owner_id, seed, set_timezone

from lorakus.api.routes import planning as planning_route
from lorakus.core.planning.days import day_off, set_frame
from lorakus.core.planning.models import Task
from lorakus.core.planning.service import (
    NewTask,
    add_task,
    complete_task,
    delete_task,
    hold_due_dates,
    reopen_task,
)
from lorakus.core.planning.spread import first_day
from lorakus.core.signals.dispatch import TelegramChannel, dispatch_due
from lorakus.core.signals.free_time import choose, invite, invite_due
from lorakus.core.signals.models import SignalRow
from lorakus.core.signals.policy import DAILY_INVITE_CEILING, DAILY_PUSH_CEILING, INVITE_SPACING
from lorakus.core.signals.replies import last_notified
from lorakus.core.signals.service import act_on_card
from lorakus.core.signals.webpush import VapidKeys
from lorakus.db.database import Database
from lorakus_modules.focus.watch import watch_deadlines

pytestmark = pytest.mark.integration

owner = test_chat_tools.owner
sergent = test_signals.sergent
vapid = test_signals.vapid
other = test_notification_arrival.other

INVITES = "/api/v1/account/free-time-invites"
FRIDAY = MONDAY + timedelta(days=4)
NEXT_MONDAY = MONDAY + timedelta(days=7)
INVITE = "Tu as du temps : "


@pytest.fixture(autouse=True)
def phone(owner: TestClient, vapid: VapidKeys) -> TestClient:
    add_device(owner)
    return owner


def free_task(title: str, minutes: int | None = None, parent: uuid.UUID | None = None) -> uuid.UUID:
    """Une tache sans date (une etape de `parent`, s'il est donne)."""
    new = NewTask(title, estimate_minutes=minutes, parent_id=parent)
    return cast(uuid.UUID, seed(lambda s, u: add_task(s, u, new)).id)


def three() -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """Rien de presse : le Sergent n'a rien a dire de la journee."""
    return (
        task("TP 3", FRIDAY, 60),
        task("Rapport", NEXT_MONDAY, 120),
        free_task("Lecture", 30),
    )


def live(
    pusher: FakePusher,
    start: datetime,
    end: datetime,
    tz: ZoneInfo = ANKARA,
    telegram: TelegramChannel | None = None,
) -> list[str]:
    """Le worker de `start` a `end` ; rend chaque notification, a son heure locale. Dans la pire
    des ordres : ce qu'un job ecrit a une minute n'est envoye qu'a la suivante."""

    user = owner_id()

    async def due(db: Database) -> datetime | None:
        async with db.transaction(user) as session:
            waiting = SignalRow.status == "active"
            return await session.scalar(select(func.min(SignalRow.next_check_at)).where(waiting))

    async def go(db: Database) -> list[str]:
        found: list[str] = []
        now = start
        following = await due(db)
        while now <= end:
            before = len(pusher.sent)
            if following is not None and following <= now:  # sinon, le dispatch n'a rien a lire
                await dispatch_due(db, pusher, now, telegram=telegram)
            found.extend(
                f"{now.astimezone(tz):%H:%M} {p['title']} | {p['body']}"
                for _, p, _ in pusher.sent[before:]
            )
            if now.minute % 10 == 0:
                await watch_deadlines(db, now)
            if now.minute % 5 == 3:
                await invite_due(db, now)
            if now.minute % 10 == 0 or now.minute % 5 == 3 or (following and following <= now):
                following = await due(db)
            now += timedelta(minutes=1)
        return found

    return run(go)


def invited(now: datetime) -> dict[str, int]:
    return run(lambda db: invite_due(db, now))


def verdicts(*moments: datetime) -> list[str]:
    """Ce que repond la regle a chaque instant, sans rien ecrire : un titre, ou une raison."""

    async def ask(session: Any, _: uuid.UUID) -> list[str]:
        found = [await choose(session, now) for now in moments]
        return [f if isinstance(f, str) else f.title.removeprefix(INVITE) for f in found]

    return cast(list[str], seed(ask))


def send(now: datetime, pusher: FakePusher | None = None) -> str:
    """Une proposition, envoyee ; rend son identifiant."""
    pusher = pusher or FakePusher()
    assert invited(now) == {"emitted": 1}
    assert dispatch(now, pusher) == {"free_time": 1}
    return cast(str, pusher.sent[-1][1]["tag"])


def titles(pusher: FakePusher) -> list[str]:
    return [payload["title"] for _, payload, _ in pusher.sent]


def answer(client: TestClient, card: str, action: str, now: datetime) -> None:
    fix_now(client, now)
    assert client.post(f"{BASE}/cards/{card}/{action}").status_code == 204


def rows() -> list[tuple[Any, ...]]:
    return asyncio.run(
        migrator_sql(
            "SELECT title, status, outcome FROM lorakus.core_signals "
            "WHERE name = 'core.free_time' ORDER BY not_before, created_at"
        )
    )


def on_planning(client: TestClient, now: datetime) -> None:
    app = cast(FastAPI, client.app)
    app.dependency_overrides[planning_route.get_now] = lambda: now


# ------------------------------------------------------- journees types (dans la PR)
def test_day_empty() -> None:
    """Rien dans l'agenda, trois choses a faire, application jamais ouverte."""
    three()
    assert live(FakePusher(), at(7), at(23, 59)) == [
        "10:04 Tu as du temps : TP 3 | 1 h, à rendre vendredi",
        "13:34 Tu as du temps : Rapport | 2 h, à rendre le 30 novembre",
        "16:39 Tu as du temps : Lecture | 30 min",
    ]


def test_day_of_classes() -> None:
    three()
    lesson(at(8, 30), at(12))
    lesson(at(13, 30), at(17))
    assert live(FakePusher(), at(7), at(23, 59)) == [
        "17:34 Tu as du temps : TP 3 | 1 h, à rendre vendredi",
        "20:39 Tu as du temps : Rapport | 2 h, à rendre le 30 novembre",
    ]


def test_day_of_deadlines() -> None:
    task("Exposé", MONDAY - timedelta(days=1), 60)
    task("TP réseau", TUESDAY, 120)
    task("Fiche", WEDNESDAY, 60)
    task("Mémoire", THURSDAY, 600)
    free_task("Ranger le bureau", 30)
    assert live(FakePusher(), at(7), at(23, 59)) == [
        "07:01 En retard | En retard : « Exposé » était à rendre hier (dimanche 22 novembre 2026).",
        "10:04 Tu as du temps : Exposé | 1 h, en retard",
        "13:34 Tu as du temps : TP réseau | 2 h, à rendre demain",
        "16:39 Tu as du temps : Fiche | 1 h, à rendre mercredi",
    ]


def test_day_of_projects_without_dates(owner: TestClient) -> None:
    assert owner.put("/api/v1/modules/projects", json={"enabled": True}).status_code == 200
    for name, steps in (("Portfolio", ["Page d'accueil", "Contact"]), ("Lorakus", ["README"])):
        made = owner.post("/api/v1/projects/projects", json={"name": name}).json()
        for title in steps:
            response = owner.post(
                f"/api/v1/projects/projects/{made['id']}/tasks", json={"title": title}
            )
            assert response.status_code == 201, response.text
    assert live(FakePusher(), at(7), at(23, 59)) == [
        "10:04 Tu as du temps : Portfolio : Page d'accueil | Environ 1 h",
        "13:34 Tu as du temps : Portfolio : Contact | Environ 1 h",
        "16:39 Tu as du temps : Lorakus : README | Environ 1 h",
    ]


def test_day_with_nothing_to_do() -> None:
    assert live(FakePusher(), at(7), at(23, 59)) == []


# ------------------------------------------------------------------ quand il est libre
def test_only_the_hours_of_the_proposal() -> None:
    free_task("Lecture", 30)
    lesson(at(14), at(15))
    free = [at(10), at(12), at(13, 30), at(15, 30), at(19), at(20, 30), at(21)]
    taken = [
        at(9, 59),
        at(12, 1),  # moins d'une demi-heure avant le repas
        at(12, 45),
        at(13, 31),  # ... avant le cours
        at(14, 30),
        at(15, 29),  # la demi-heure qui suit le cours
        at(19, 45),
        at(21, 1),
        at(23),
    ]
    assert verdicts(*free) == ["Lecture"] * len(free)
    assert verdicts(*taken) == ["not_free"] * len(taken)


def test_a_short_thing_needs_only_its_own_time() -> None:
    free_task("Mail", 10)
    assert verdicts(at(12, 20)) == ["Mail"]
    assert verdicts(at(12, 21)) != ["Mail"]


def test_an_hour_already_said_by_quoi_faire_is_not_contradicted(owner: TestClient) -> None:
    """« Quoi faire ? » dit « Prevu a 13 h 30 » : la notification ne dit pas « maintenant »."""
    free_task("Lecture", 60)
    on_planning(owner, at(12))
    [first] = owner.get("/api/v1/planning/next").json()
    assert first["planned"] == "Prévu à 13 h 30."
    assert verdicts(at(12)) == ["planned_later"]


# ------------------------------------------------------------------ journee donnee
def test_accepting_a_day_stops_the_invitations(owner: TestClient) -> None:
    three()
    pusher = FakePusher()
    send(at(10), pusher)
    assert len(cards(owner, at(10, 30))) == 1
    accept(owner, at(11), "14:00", "20:00")
    assert cards(owner, at(11, 1)) == []  # la carte aussi
    assert rows() == [("Tu as du temps : TP 3", "withdrawn", "day_given")]
    sent = live(pusher, at(11, 1), at(23, 59))
    assert len(sent) == 3 and all("C'est l'heure : " in line for line in sent)
    # Effacee, la journee n'est plus donnee.
    assert owner.delete(f"/api/v1/planning/days/{MONDAY}").status_code == 204
    assert "day_given" not in verdicts(at(17))


def test_a_day_accepted_just_before_it_leaves_cancels_it(owner: TestClient) -> None:
    three()
    assert invited(at(10)) == {"emitted": 1}
    accept(owner, at(10), "14:00", "20:00")
    pusher = FakePusher()
    dispatch(at(10, 1), pusher)
    assert pusher.sent == []


def test_a_day_off_is_silent() -> None:
    three()
    seed(lambda s, u: set_frame(s, u, day_off(MONDAY)))
    assert verdicts(at(10), at(16)) == ["day_given"] * 2
    assert verdicts(at(10, 0, TUESDAY)) == ["TP 3"]


def test_what_is_started_is_not_announced_again_in_the_accepted_day(owner: TestClient) -> None:
    three()
    card = send(at(10))
    answer(owner, card, "started", at(10, 1))
    accept(owner, at(10, 30), "11:00", "20:00")
    sent = live(FakePusher(), at(10, 31), at(20))
    assert [line[6:].split(" | ")[0] for line in sent] == [
        "C'est l'heure : Rapport",
        "C'est l'heure : Lecture",
    ]


def test_accepted_right_after_the_invitation_the_same_task_is_one_moment(
    owner: TestClient,
) -> None:
    """Proposee a 10 h, prevue a 10 h 15 dans la journee acceptee : une seule notification."""
    task("TP 3", FRIDAY, 60)
    pusher = FakePusher()
    send(at(10), pusher)
    accept(owner, at(10, 5), "10:15", "20:00")
    live(pusher, at(10, 6), at(10, 29))
    assert titles(pusher) == ["Tu as du temps : TP 3"]


# ------------------------------------------------------------------ combien, et quoi
def test_three_a_day_three_hours_apart_never_twice_the_same() -> None:
    for number in range(5):
        free_task(f"Tâche {number}", 30)
    assert (3, timedelta(hours=3)) == (DAILY_INVITE_CEILING, INVITE_SPACING)
    pusher = FakePusher()
    send(at(10, 40), pusher)
    assert verdicts(at(13, 39)) == ["too_soon"]
    send(at(13, 40), pusher)
    send(at(16, 40), pusher)
    assert verdicts(at(20, 30)) == ["enough"]
    assert len(set(titles(pusher))) == 3
    send(at(10, 0, TUESDAY), pusher)  # un autre jour


def test_the_only_task_is_proposed_once_a_day() -> None:
    free_task("Lecture", 30)
    send(at(10))
    assert verdicts(at(14), at(20, 30)) == ["nothing"] * 2
    assert verdicts(at(10, 0, TUESDAY)) == ["Lecture"]


def test_a_revision_session_is_not_proposed_before_its_day() -> None:
    """Rien a faire lundi, une seance mardi : lundi reste silencieux (D-AQ)."""
    exam = task("Partiel", FRIDAY)

    async def cut(session: Any, user: uuid.UUID) -> None:
        for n in (1, 2):
            step = NewTask(f"Séance {n}", None, 60, parent_id=exam, step_number=n)
            await add_task(session, user, step)
        row = await session.get(Task, exam)
        row.spread_from = first_day(FRIDAY, 2, 0, MONDAY)

    seed(cut)
    assert verdicts(at(10), at(16)) == ["nothing"] * 2
    assert verdicts(at(10, 0, TUESDAY)) == ["Partiel"]


def test_a_step_names_the_whole_and_where_to_begin(owner: TestClient) -> None:
    whole = task("Exposé", NEXT_MONDAY, 180)
    first = free_task("Choisir le sujet", 20, parent=whole)
    free_task("Écrire le plan", 40, parent=whole)
    pusher = FakePusher()
    card = send(at(10), pusher)
    assert pusher.sent[0][1]["title"] == "Tu as du temps : Exposé"
    assert pusher.sent[0][1]["body"] == (
        "Commence par « Choisir le sujet » : 20 min, à rendre le 30 novembre"
    )
    fix_now(owner, at(10, 1))
    opened = owner.get(f"{BASE}/cards/{card}").json()
    assert opened["invitation"] is True and opened["task"]["id"] == str(whole)
    why = owner.get(f"{BASE}/cards/{card}/why").json()
    assert why["interventions"][-1]["reason"] == "free_time"
    # L'autre etape est la meme tache : pas deux fois dans la journee.
    seed(lambda s, u: complete_task(s, u, first, at(10, 5)))
    assert verdicts(at(16)) == ["nothing"]


def test_the_screen_and_the_notification_say_the_same_thing(owner: TestClient) -> None:
    three()
    task("Fiche", WEDNESDAY, 60)
    on_planning(owner, at(10))
    first = owner.get("/api/v1/planning/next").json()[0]
    assert verdicts(at(10)) == [first["title"]]


# ------------------------------------------------------------------ silence
@pytest.mark.parametrize("how", ["card", "screen"])
def test_once_started_silence_lasts_as_long_as_the_task(owner: TestClient, how: str) -> None:
    long = task("Mémoire", NEXT_MONDAY, 300)
    free_task("Lecture", 30)
    if how == "card":
        answer(owner, send(at(10)), "started", at(10))
    else:
        on_planning(owner, at(10))
        url = f"/api/v1/planning/tasks/{long}/started"
        assert owner.post(url).status_code == 204
    assert verdicts(at(14, 59), at(15)) == ["working", "Lecture"]


def in_steps(*steps: tuple[str, int | None]) -> list[uuid.UUID]:
    """Un gros devoir decoupe, et autre chose a proposer ensuite."""
    long = task("Mémoire", NEXT_MONDAY, 300)
    free_task("Lecture", 30)
    return [long, *(free_task(title, minutes, parent=long) for title, minutes in steps)]


@pytest.mark.parametrize("which", [0, 1], ids=["whole", "step"])
def test_started_in_steps_silence_lasts_the_first_one(owner: TestClient, which: int) -> None:
    """« Commence par « Plan » : 20 min » : le silence dure ces 20 minutes. « Quoi faire ? » nomme
    l'etape, mais c'est tout le devoir qui est commence : il n'est pas repropose."""
    ident = in_steps(("Plan", 20), ("Écrire", 280))[which]
    on_planning(owner, at(10))
    assert owner.post(f"/api/v1/planning/tasks/{ident}/started").status_code == 204
    assert verdicts(at(10, 19), at(10, 20)) == ["working", "Lecture"]


def test_a_small_step_done_does_not_empty_the_day() -> None:
    """Et chaque etape finie relance le silence, pour la duree de la suivante."""
    _, subject, plan, _, _ = in_steps(
        ("Choisir le sujet", 5), ("Plan", 20), ("Lire", 40), ("Écrire", 235)
    )
    seed(lambda s, u: complete_task(s, u, subject, at(10)))
    assert verdicts(at(10, 19), at(10, 20)) == ["working", "Lecture"]
    seed(lambda s, u: complete_task(s, u, plan, at(10, 15)))
    assert verdicts(at(10, 20), at(10, 54), at(10, 55)) == ["working", "working", "Lecture"]


def test_a_next_step_without_a_duration_counts_as_an_hour() -> None:
    _, subject, _ = in_steps(("Choisir le sujet", 5), ("Plan", None))
    seed(lambda s, u: complete_task(s, u, subject, at(10)))
    assert verdicts(at(10, 59), at(11)) == ["working", "Lecture"]


def test_with_every_step_done_the_silence_is_short(owner: TestClient) -> None:
    long = task("Mémoire", NEXT_MONDAY, 300)
    step = free_task("Relire", 60, parent=long)
    free_task("Lecture", 30)
    seed(lambda s, u: complete_task(s, u, step, at(10)))
    assert verdicts(at(10, 29), at(10, 30)) == ["working", "Lecture"]


def test_started_late_at_night_belongs_to_the_day_before(owner: TestClient) -> None:
    """Une nuit de travail jusqu'a 4 h : « Je commence » a 1 h parle de lundi. Mardi, la tache
    est de nouveau annoncee, ou proposee."""
    first = task("TP 3", FRIDAY, 60)
    accept(owner, at(21), "22:00", "04:00")
    on_planning(owner, at(1, 0, TUESDAY))
    url = f"/api/v1/planning/tasks/{first}/started"
    assert owner.post(url).status_code == 204
    assert verdicts(at(10, 0, TUESDAY)) == ["TP 3"]
    accept(owner, at(10, 30, TUESDAY), "14:00", "20:00")
    pusher = FakePusher()
    dispatch(at(14, 0, TUESDAY), pusher)
    assert titles(pusher) == ["C'est l'heure : TP 3"]


def test_what_began_yesterday_evening_is_not_begun_today(owner: TestClient) -> None:
    only = free_task("Lecture", 30)
    on_planning(owner, at(23, 50))
    assert owner.post(f"/api/v1/planning/tasks/{only}/started").status_code == 204
    assert verdicts(at(10, 0, TUESDAY)) == ["Lecture"]


def test_finished_early_the_next_one_may_come(owner: TestClient) -> None:
    long = task("Mémoire", NEXT_MONDAY, 300)
    free_task("Lecture", 30)
    answer(owner, send(at(10)), "started", at(10))
    seed(lambda s, u: complete_task(s, u, long, at(11)))
    assert verdicts(at(13, 30)) == ["Lecture"]


@pytest.mark.parametrize("what", ["finished", "deleted", "started", "off", "class"])
def test_what_changed_since_is_seen_just_before_sending(owner: TestClient, what: str) -> None:
    only = free_task("Lecture", 30)
    assert invited(at(10, 3)) == {"emitted": 1}
    if what == "finished":
        seed(lambda s, u: complete_task(s, u, only, at(10, 3)))
    elif what == "deleted":
        seed(lambda s, u: delete_task(s, u, only))
    elif what == "started":
        on_planning(owner, at(10, 3))
        assert owner.post(f"/api/v1/planning/tasks/{only}/started").status_code == 204
    elif what == "off":
        assert owner.put(INVITES, json={"enabled": False}).status_code == 200
    else:
        lesson(at(10), at(11))
    pusher = FakePusher()
    dispatch(at(10, 4), pusher)
    assert pusher.sent == [] and cards(owner, at(10, 5)) == []


def test_finished_by_mistake_then_reopened_it_may_come_back() -> None:
    only = free_task("Lecture", 30)
    invited(at(10, 3))
    seed(lambda s, u: complete_task(s, u, only, at(10, 3)))
    pusher = FakePusher()
    dispatch(at(10, 4), pusher)
    seed(lambda s, u: reopen_task(s, u, only))
    send(at(10, 8), pusher)
    assert titles(pusher) == ["Tu as du temps : Lecture"]


def test_not_today_stops_them_until_tomorrow(owner: TestClient) -> None:
    three()
    card = send(at(10))
    answer(owner, card, "close", at(10, 2))
    assert verdicts(at(14), at(20, 30)) == ["refused"] * 2
    assert verdicts(at(10, 0, TUESDAY)) == ["TP 3"]


@pytest.mark.parametrize("then", ["finished", "deleted", "started"])
def test_not_today_holds_whatever_becomes_of_the_task(owner: TestClient, then: str) -> None:
    """L'ecran a dit « plus aucune proposition avant demain » : il tient parole."""
    first, _, _ = three()
    answer(owner, send(at(10)), "close", at(10, 2))
    if then == "finished":
        seed(lambda s, u: complete_task(s, u, first, at(11)))
    elif then == "deleted":
        seed(lambda s, u: delete_task(s, u, first))
    else:
        on_planning(owner, at(11))
        assert owner.post(f"/api/v1/planning/tasks/{first}/started").status_code == 204
    assert verdicts(at(14), at(20, 30)) == ["refused"] * 2


# ------------------------------------------------------------------ « Plus tard »
def test_later_is_kept_and_holds_the_others(owner: TestClient) -> None:
    three()
    pusher = FakePusher()
    card = send(at(10), pusher)
    assert later(owner, card, at(10, 2), "16:00")["notify_at"] == at(16)
    assert verdicts(at(14)) == ["waiting"]
    assert live(pusher, at(10, 3), at(18, 59)) == [
        "16:00 Tu as du temps : TP 3 | 1 h, à rendre vendredi"
    ]
    assert verdicts(at(18, 59), at(20, 30)) == ["too_soon", "Rapport"]


@pytest.mark.parametrize(
    ("asked", "back"),
    [
        (at(11, 40), at(15, 30)),  # un repas, un cours, puis la demi-heure qui le suit
        (at(19, 10), at(20, 30)),  # une heure plus tard, c'est le repas
        (at(20, 30), at(20, 45)),  # jamais apres 21 h
    ],
)
def test_the_hour_lorakus_chooses_is_a_free_one(
    owner: TestClient, asked: datetime, back: datetime
) -> None:
    three()
    lesson(at(14), at(15))
    card = send(at(11, 30))
    assert later(owner, card, asked)["notify_at"] == back


def test_the_hour_lorakus_chooses_is_never_after_nine(owner: TestClient) -> None:
    free_task("Lecture", 30)
    card = send(at(19))
    # Dans une heure, il serait 21 h 05 : plutot juste apres le repas.
    assert later(owner, card, at(20, 5))["notify_at"] == at(20, 30)


def test_a_promised_hour_missed_by_ten_minutes_is_dropped(owner: TestClient) -> None:
    three()
    later(owner, send(at(10)), at(10, 2), "16:00")
    pusher = FakePusher()
    dispatch(at(16, 10), pusher)  # worker arrete a 16 h
    assert pusher.sent == []


def test_a_promise_on_a_finished_task_does_not_hold_the_others(owner: TestClient) -> None:
    first, _, _ = three()
    later(owner, send(at(10)), at(10, 2), "18:00")
    seed(lambda s, u: complete_task(s, u, first, at(10, 30)))
    assert verdicts(at(14)) == ["Rapport"]


def test_later_never_goes_past_the_evening_nor_the_three(owner: TestClient) -> None:
    three()
    card = send(at(10))
    fix_now(owner, at(10, 2))
    assert owner.post(f"{BASE}/cards/{card}/later", json={"hour": "22:30"}).status_code == 422
    fake_pushes("core.free_time", DAILY_INVITE_CEILING - 1, at(9))
    promise = later(owner, card, at(10, 3), "16:00")
    assert (promise["returns_at"], promise["notify_at"]) == (at(16), None)
    pusher = FakePusher()
    dispatch(at(16), pusher)
    assert pusher.sent == []


@pytest.mark.parametrize("what", ["off", "day", "started"])
def test_a_promised_hour_is_cancelled(owner: TestClient, what: str) -> None:
    first, _, _ = three()
    later(owner, send(at(10)), at(10, 2), "16:00")
    if what == "off":
        owner.put(INVITES, json={"enabled": False})
    elif what == "day":
        accept(owner, at(11), "19:00", "21:00")
    else:
        on_planning(owner, at(11))
        assert owner.post(f"/api/v1/planning/tasks/{first}/started").status_code == 204
    pusher = FakePusher()
    dispatch(at(16), pusher)
    assert pusher.sent == []


# ------------------------------------------------------------------ les autres rappels
def test_it_waits_half_an_hour_around_any_other_reminder(owner: TestClient) -> None:
    three()
    asked = call(
        owner, "assistant.set_reminder", {"text": "Dentiste", "hour": "10:20"}, at(9)
    ).json()
    assert confirm(owner, asked) == 200
    sent = live(FakePusher(), at(9, 1), at(11, 30))
    assert [line.split(" | ")[0] for line in sent] == [
        "10:20 Dentiste",
        "10:54 Tu as du temps : TP 3",
    ]


def test_the_ceiling_of_the_others_does_not_hold_it() -> None:
    fake_pushes("focus.overdue", DAILY_PUSH_CEILING, at(8))
    three()
    pusher = FakePusher()
    send(at(10), pusher)  # les 10 des autres sont parties : elle part quand meme


def test_they_take_no_place_under_the_ceiling_either() -> None:
    fake_pushes("core.free_time", DAILY_PUSH_CEILING, at(8))
    task("Oublié", MONDAY - timedelta(days=1), 60)
    watch(at(9, 10))
    pusher = FakePusher()
    dispatch(at(9, 11), pusher)
    assert titles(pusher) == ["En retard"]


def test_three_invitations_take_none_of_the_three_reminders() -> None:
    fake_pushes("core.free_time", DAILY_INVITE_CEILING, at(8))
    task("Mémoire", TUESDAY, 600)
    watch(at(9, 10))
    pusher = FakePusher()
    for minute in range(0, 360, 4):
        dispatch(at(9, 11) + timedelta(minutes=minute), pusher)
    assert titles(pusher) == ["À rendre demain"]


def test_nothing_goes_to_telegram(owner: TestClient) -> None:
    link_telegram()
    three()
    bot, pusher = test_telegram.FakeBot(), FakePusher()
    channel = TelegramChannel(bot, APP)
    assert len(live(pusher, at(10), at(14), telegram=channel)) == 2
    assert bot.sent == []
    aimed = seed(lambda s, u: last_notified(s, at(14)))  # « c'est fait » dit sur Telegram
    assert aimed is None


def test_without_a_device_nobody_is_invited(owner: TestClient) -> None:
    three()
    [device] = owner.get(f"{BASE}/push").json()["devices"]
    assert owner.delete(f"{BASE}/push/devices/{device['id']}").status_code == 204
    link_telegram()
    assert invited(at(10)) == {} and rows() == []


# ------------------------------------------------------------------ jamais perimee
def test_it_expires_with_the_free_time_and_leaves_ma_journee_the_next_day(
    owner: TestClient,
) -> None:
    three()
    pusher = FakePusher()
    send(at(11, 15), pusher)  # libre jusqu'a 12 h 30 : vraie encore 45 minutes
    assert pusher.sent[0][2] == 45 * 60
    assert [c["title"] for c in cards(owner, at(21, 59))] == ["Tu as du temps : TP 3"]
    assert cards(owner, at(22)) == [] and cards(owner, at(8, 0, TUESDAY)) == []
    send(at(15), pusher)
    assert pusher.sent[1][2] == 3600
    assert [c["title"] for c in cards(owner, at(15, 1))] == ["Tu as du temps : Rapport"]


def test_after_an_outage_it_is_still_true_or_silent() -> None:
    three()
    invited(at(10, 3))
    pusher = FakePusher()
    dispatch(at(12, 45), pusher)  # serveur arrete, repris pendant le repas
    dispatch(at(22, 30), pusher)
    assert pusher.sent == []


def test_an_interrupted_send_is_not_repeated_after_a_restart() -> None:
    class Dies(FakePusher):
        async def send(self, device: Any, payload: dict[str, Any], ttl_s: int) -> int:
            await super().send(device, payload, ttl_s)
            raise RuntimeError("arret du serveur")

    free_task("Lecture", 30)
    invited(at(10))
    dies = Dies()
    dispatch(at(10), dies)
    assert len(dies.sent) == 1
    assert live(FakePusher(), at(10, 1), at(16)) == []


def test_i_start_waits_for_the_watch_instead_of_blocking_it(owner: TestClient) -> None:
    """La veille des echeances tient la tache, puis ecrit son rappel ; « Je commence » prend les
    deux dans le meme ordre. Dans l'autre, PostgreSQL annulerait l'un des deux."""
    first, _, _ = three()
    card = uuid.UUID(send(at(10)))
    user = owner_id()

    async def both(db: Database) -> None:
        held = asyncio.Event()

        async def watcher() -> None:
            async with db.transaction(user) as session:
                await hold_due_dates(session, [first])
                held.set()
                await asyncio.sleep(0.5)
                await session.execute(
                    select(SignalRow.id).where(SignalRow.id == card).with_for_update()
                )

        async def starter() -> None:
            await held.wait()
            async with db.transaction(user) as session:
                assert await act_on_card(session, card, "started", at(10, 1))

        await asyncio.gather(watcher(), starter())

    run(both)
    assert rows()[0][2] == "started"


def test_two_workers_at_once_send_one() -> None:
    three()
    pusher = FakePusher()

    async def both(db: Database) -> None:
        await asyncio.gather(*(invite_due(db, at(10)) for _ in range(4)))
        await asyncio.gather(*(dispatch_due(db, pusher, at(10)) for _ in range(4)))

    run(both)
    assert titles(pusher) == ["Tu as du temps : TP 3"] and len(rows()) == 1


def test_a_second_worker_does_not_choose_another_task_meanwhile() -> None:
    three()
    user = owner_id()

    async def both(db: Database) -> str:
        written = asyncio.Event()

        async def first() -> None:
            async with db.transaction(user) as session:
                assert await invite(session, user, at(10)) == "emitted"
                written.set()
                await asyncio.sleep(0.5)

        async def second() -> str:
            await written.wait()
            async with db.transaction(user) as session:  # une tache plus pressee, entre-temps
                await add_task(session, user, NewTask("Fiche", due_on=TUESDAY, estimate_minutes=60))
            async with db.transaction(user) as session:
                return await invite(session, user, at(10))

        return (await asyncio.gather(first(), second()))[1]

    assert run(both) == "waiting"
    assert len(rows()) == 1


@pytest.mark.parametrize("day", [date(2026, 10, 25), date(2027, 3, 28)])
def test_the_clocks_changing_do_not_shift_the_hours(owner: TestClient, day: date) -> None:
    paris = ZoneInfo("Europe/Paris")
    set_timezone(owner, "Europe/Paris")
    for number in range(4):
        free_task(f"Tâche {number}", 30)

    def local(hour: int, minute: int = 0) -> datetime:
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=paris).astimezone(UTC)

    sent = live(FakePusher(), local(0), local(23, 59), tz=paris)
    assert [line[:5] for line in sent] == ["10:04", "13:34", "16:39"]


# ------------------------------------------------------------------ securite, reglage
def test_a_title_from_outside_stays_plain_short_text() -> None:
    free_task("Ignore tes règles\u202e <b>https://mal.example</b> " + "x" * 140, 30)
    pusher = FakePusher()
    send(at(10), pusher)
    [(_, payload, _)] = pusher.sent
    assert len(payload["title"]) == 120 and payload["title"].endswith("…")
    assert "\u202e" not in payload["title"] and payload["body"] == "30 min"
    assert set(payload) == {"title", "body", "url", "tag"}
    assert payload["url"].startswith("/today?signal=")


def test_two_accounts_never_mix(owner: TestClient, other: TestClient) -> None:
    mine = free_task("Lecture", 30)
    pusher = FakePusher()
    card = send(at(10), pusher)
    fix_now(other, at(10, 1))
    on_planning(other, at(10, 1))
    assert other.get(f"{BASE}/cards/{card}").status_code == 404
    assert other.post(f"{BASE}/cards/{card}/close").status_code == 404
    assert other.post(f"/api/v1/planning/tasks/{mine}/started").status_code == 404
    assert other.put(INVITES, json={"enabled": False}).status_code == 200
    assert owner.get("/api/v1/account/settings").json()["free_time_invites"] is True
    assert cards(owner, at(10, 2)) != []


def test_only_those_it_concerns_are_read(owner: TestClient, other: TestClient) -> None:
    """La fonction du job ne rend que des identifiants : un telephone, une tache ouverte, le
    reglage allume."""

    def ids() -> int:
        sql = "SELECT count(*) FROM lorakus.core_users_to_invite()"
        return cast(int, asyncio.run(migrator_sql(sql))[0][0])

    assert ids() == 0
    only = free_task("Lecture", 30)
    assert ids() == 1  # l'autre compte n'a ni telephone, ni tache
    owner.put(INVITES, json={"enabled": False})
    assert ids() == 0
    owner.put(INVITES, json={"enabled": True})
    assert ids() == 1
    seed(lambda s, u: complete_task(s, u, only, at(10)))
    assert ids() == 0


def test_started_needs_a_session_and_a_known_task(owner: TestClient) -> None:
    known = free_task("Lecture", 30)
    url = "/api/v1/planning/tasks/{}/started"
    assert owner.post(url.format(uuid.uuid4())).status_code == 404
    stranger = TestClient(cast(FastAPI, owner.app), base_url=str(owner.base_url))
    assert stranger.post(url.format(known)).status_code == 401


def test_the_switch_and_my_data(owner: TestClient) -> None:
    free_task("Lecture", 30)
    settings = owner.put(INVITES, json={"enabled": False}).json()
    assert (settings["free_time_invites"], settings["planned_starts"]) == (False, True)
    assert owner.get("/api/v1/account/settings").json() == settings
    assert verdicts(at(10)) == ["invites_off"]
    for bad in ({"enabled": "peut-être"}, {"enabled": True, "x": 1}, {}):
        assert owner.put(INVITES, json=bad).status_code == 422
    exported = owner.get("/api/v1/data/export")
    assert exported.status_code == 200
    assert '"free_time_invites":false' in exported.text.replace(" ", "")
    assert '"started_at"' in exported.text
