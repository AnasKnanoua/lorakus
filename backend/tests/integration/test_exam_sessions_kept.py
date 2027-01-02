"""Les seances de revision dans la duree (D-AQ) : les examens notes avant elles, celles qu'il
retire, celle qu'il supprime, et la notification du premier jour.

Repere : mercredi 18 novembre 2026 a Ankara. Les routes de la page lisent l'heure reelle : leurs
examens sont en 2031.
"""

import asyncio
import uuid
from datetime import date, datetime, timedelta
from typing import Any

import pytest
import test_homework_without_date
import test_signals
import test_telegram
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from test_academic_api import assessment, deliver_events, opened
from test_exam_sessions import (
    card_of,
    change,
    finish,
    first_day_of_the_task,
    minutes,
    on,
    plan,
    steps,
    whole_id,
)
from test_homework_without_date import Chat
from test_planned_starts import STARTS, accept
from test_signals import FakePusher, add_device, cards, dispatch, lesson, run
from test_task_tools import confirm, seed
from test_telegram import CHAT, FakeBot, PollState, channel, link
from test_today import DAY, at

from lorakus.core.planning import service as planning
from lorakus.core.planning.models import Task
from lorakus.core.planning.service import NewTask, add_task
from lorakus.core.signals.dispatch import dispatch_due
from lorakus.core.signals.models import PLANNED_START, SignalRow
from lorakus.core.signals.policy import REVISION_START
from lorakus.core.signals.starts import planned_until
from lorakus_modules.academic.models import Assessment
from lorakus_modules.academic.service import TASKS, list_assessments, plan_sessions, revisions
from lorakus_modules.academic.watch import announce_all, equip_all

pytestmark = pytest.mark.integration

conversation = test_homework_without_date.conversation
_assistant_owner = test_homework_without_date._assistant_owner
owner = test_homework_without_date.owner
chat = test_homework_without_date.chat
vapid = test_signals.vapid
available = test_telegram.available
NAMES = [f"Réviser Maths : Contrôle ({n} sur 4)" for n in range(1, 5)]
NINE = at(9)
NOTED = at(9, 0, DAY - timedelta(days=5))
EXAMS = "/api/v1/academic/assessments"


def equip(now: datetime = NINE) -> dict[str, int]:
    return run(lambda db: equip_all(db, now))


def announce(now: datetime) -> dict[str, int]:
    return run(lambda db: announce_all(db, now))


def as_before(noted: datetime = NOTED) -> None:
    """Toutes les evaluations comme notees avant les seances de revision."""

    async def write(session: Any, user: uuid.UUID) -> None:
        for row in await session.scalars(select(Assessment)):
            await TASKS.drop_steps(session, str(row.id))
            await TASKS.spread(session, str(row.id), None)
            row.sessions = None
        await session.execute(update(Assessment).values(created_at=noted))

    seed(write)


def noted_before() -> None:
    """Notees il y a cinq jours, leurs seances deja la."""

    async def write(session: Any, user: uuid.UUID) -> None:
        await session.execute(update(Assessment).values(created_at=NOTED))

    seed(write)


def delete_step(client: TestClient, chat: Chat, title: str) -> dict[str, Any]:
    async def read(session: Any, user: uuid.UUID) -> uuid.UUID | None:
        found: uuid.UUID | None = await session.scalar(select(Task.id).where(Task.title == title))
        return found

    card = card_of(client, chat.conversation, "assistant__delete_task", task_id=str(seed(read)))
    assert confirm(client, card) == 200
    return card


# ------------------------------------------------------- examens deja notes
def test_an_exam_noted_before_gets_its_sessions_once(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    as_before()
    assert steps() == []
    assert equip() == {"users": 1, "changed": 1, "crashed": 0}
    assert steps() == [(name, "open") for name in NAMES]
    assert first_day_of_the_task() == (DAY + timedelta(days=1), None)
    assert equip()["changed"] == 0  # rejoue : rien de plus
    assert steps() == [(name, "open") for name in NAMES]


@pytest.mark.parametrize("which", ["passé", "aujourd'hui", "sans date", "terminé", "devoir"])
def test_nothing_for_the_others(owner: TestClient, chat: Chat, which: str) -> None:
    due = {"passé": on(-1), "aujourd'hui": on(0), "sans date": None}.get(which, on(9))
    kind = "assignment" if which == "devoir" else "exam"
    made = assessment(owner, kind=kind, title="Contrôle", due_on=on(30), course_id=None)

    async def write(session: Any, user: uuid.UUID) -> None:
        row = await session.scalar(select(Assessment))
        row.due_on = None if due is None else date.fromisoformat(due)
        if which == "terminé":
            row.status, row.completed_at = "done", at(8)

    assert made["id"]
    as_before()
    seed(write)
    assert equip()["changed"] == 0
    assert steps() == []


def test_without_room_it_waits_and_says_nothing(
    owner: TestClient, chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    as_before()
    monkeypatch.setattr(planning, "MAX_OPEN_TASKS", 3)
    assert equip() == {"users": 1, "changed": 0, "crashed": 0}
    assert steps() == []
    monkeypatch.undo()
    assert equip()["changed"] == 1


def test_an_exam_being_changed_waits_for_the_next_round(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    as_before()
    user = uuid.UUID(owner.get("/api/v1/auth/me").json()["id"])

    async def both(db: Any) -> dict[str, int]:
        async with db.transaction(user) as session:
            await session.scalar(select(Assessment).with_for_update())
            return await asyncio.wait_for(equip_all(db, NINE), 10)

    assert run(both) == {"users": 1, "changed": 0, "crashed": 0}
    assert equip()["changed"] == 1


def test_three_exams_in_a_week_and_what_is_due_today_stays_first(
    owner: TestClient, chat: Chat
) -> None:
    for name, days in (("Maths", 5), ("Chimie", 6), ("Droit", 7)):
        chat.note(course=name, kind="examen", title="Contrôle", due_on=on(days))
    as_before()
    chat.note(course="Anglais", kind="devoir", title="Exposé", due_on=on(0))
    assert equip()["changed"] == 3
    for after in range(7):
        found = plan(owner, DAY + timedelta(days=after))
        if after == 0:
            assert found[0] == "Anglais : Exposé"
        # Lisible : deux seances au plus par examen et par jour, jamais l'examen entier en plus.
        for name in ("Maths", "Chimie", "Droit"):
            mine = [title for title in found if f" {name} : " in title]
            assert len(mine) <= 2, (after, found)
            for title in mine:
                finish(title)
        assert not any(title.endswith(": Contrôle") for title in found), (after, found)


# ------------------------------------------------------------ retirer, remettre
def far_exam(client: TestClient, **more: Any) -> str:
    fields = {"kind": "exam", "title": "Contrôle", "due_on": "2031-10-20", "course_id": None}
    return str(assessment(client, **(fields | more))["id"])


def put(client: TestClient, ident: str, planned: bool) -> dict[str, Any]:
    response = client.put(f"{EXAMS}/{ident}/sessions", json={"planned": planned})
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()["sessions"]
    assert opened(client)[0]["sessions"] == found
    return found


def test_removed_in_one_gesture_and_put_back(owner: TestClient) -> None:
    exam = far_exam(owner)
    [shown] = opened(owner)
    assert shown["sessions"] | {"next_id": None} == {
        "total": 4,
        "done": 0,
        "next_id": None,
        "next_on": "2031-10-13",
        "removable": True,
        "can_plan": False,
        "follows": True,
    }
    for _ in range(2):  # deux appuis : pareil
        gone = put(owner, exam, False)
        assert (gone["total"], gone["removable"], gone["can_plan"]) == (0, False, True)
        assert gone["next_on"] is None and gone["next_id"] is None
        assert steps() == [] and first_day_of_the_task() == (None, None)
    change(today=date(2031, 10, 1), title="Contrôle 2", estimate_minutes=300)
    assert steps() == []  # une modification ne les ramene pas
    assert equip(at(9, 0, date(2031, 10, 1)))["changed"] == 0  # le rattrapage non plus
    for _ in range(2):
        back = put(owner, exam, True)
        assert (back["total"], back["removable"], back["can_plan"]) == (5, True, False)
    assert steps()[0] == ("Réviser Contrôle 2 (1 sur 5)", "open")


def test_what_is_done_stays(owner: TestClient) -> None:
    exam = far_exam(owner)
    finish("Réviser Contrôle (1 sur 4)")
    gone = put(owner, exam, False)
    assert (gone["total"], gone["done"], gone["can_plan"]) == (1, 1, True)
    assert steps() == [("Réviser Contrôle (1 sur 4)", "done")]
    back = put(owner, exam, True)
    assert (back["total"], back["done"]) == (4, 1)


def test_his_own_steps_are_never_removed(owner: TestClient) -> None:
    exam = far_exam(owner, due_on=None)

    async def cut(session: Any, user: uuid.UUID) -> None:
        whole = await session.scalar(select(Task.id).where(Task.owner_ref == exam))
        for n in (1, 2):
            await add_task(session, user, NewTask(f"Chapitre {n}", None, 60, parent_id=whole))

    seed(cut)
    change(due_on=date(2031, 10, 20))
    [shown] = opened(owner)
    assert (shown["sessions"]["total"], shown["sessions"]["removable"]) == (2, False)
    gone = put(owner, exam, False)
    assert (gone["total"], gone["can_plan"]) == (2, False)
    assert {title for title, _ in steps()} == {"Chapitre 1", "Chapitre 2"}
    assert put(owner, exam, True)["total"] == 2


def test_nothing_to_put_back(owner: TestClient) -> None:
    """Tout est fait : ni ses propres etapes, ni la seule seance ne redonnent le bouton."""
    exam = far_exam(owner, due_on=None)

    async def cut(session: Any, user: uuid.UUID) -> None:
        whole = await session.scalar(select(Task.id).where(Task.owner_ref == exam))
        await add_task(session, user, NewTask("Chapitre", None, 60, parent_id=whole))

    seed(cut)
    change(due_on=date(2031, 10, 20))
    finish("Chapitre")
    assert opened(owner)[0]["sessions"]["follows"] is False
    assert put(owner, exam, True)["can_plan"] is False
    assert steps() == [("Chapitre", "done")]


def test_one_session_done_is_enough(owner: TestClient) -> None:
    exam = far_exam(owner, estimate_minutes=60)
    assert opened(owner)[0]["sessions"]["follows"] is True
    finish("Réviser Contrôle (1 sur 1)")
    assert put(owner, exam, False)["can_plan"] is False
    assert put(owner, exam, True)["total"] == 1


def test_only_for_an_open_exam_of_his(owner: TestClient) -> None:
    homework = far_exam(owner, kind="assignment")
    assert opened(owner)[0]["sessions"] is None
    url = f"{EXAMS}/{homework}/sessions"
    assert owner.put(url, json={"planned": True}).status_code == 422
    assert owner.put(f"{EXAMS}/{uuid.uuid4()}/sessions", json={"planned": True}).status_code == 404
    assert owner.put(url, json={}).status_code == 422
    assert steps() == []


def test_the_next_session_is_the_one_of_the_plan(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))

    def following(today: date) -> tuple[str | None, str]:
        async def read(session: Any, user: uuid.UUID) -> tuple[date | None, str]:
            [found] = (await revisions(session, await list_assessments(session), today)).values()
            title: str = await session.scalar(select(Task.title).where(Task.id == found.next_id))
            return found.next_on, title

        day, title = seed(read)
        return str(day), title

    assert following(DAY) == (on(2), NAMES[0])
    assert following(DAY + timedelta(days=3)) == (on(3), NAMES[0])  # manquee : aujourd'hui
    finish(NAMES[0])
    assert following(DAY + timedelta(days=2)) == (on(4), NAMES[1])
    assert NAMES[1] in plan(owner, DAY + timedelta(days=4))


# ------------------------------------------------------------ une seance supprimee
def test_a_deleted_session_does_not_come_back(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on="2031-10-20")
    delete_step(owner, chat, NAMES[1])
    assert deliver_events() == (1, 0)
    three = [(f"Réviser Maths : Contrôle ({n} sur 3)", "open") for n in range(1, 4)]
    assert steps() == three
    first = first_day_of_the_task()[0]
    assert first == date(2031, 10, 14)
    change(today=date(2031, 10, 1), estimate_minutes=600)
    assert steps() == three
    change(today=date(2031, 10, 1), title="Partiel", due_on=date(2031, 10, 30))
    assert steps() == [(f"Réviser Maths : Partiel ({n} sur 3)", "open") for n in range(1, 4)]
    assert first_day_of_the_task()[0] == date(2031, 10, 24)
    assert equip(at(9, 0, date(2031, 10, 1)))["changed"] == 0


def test_two_deleted_then_all_of_them(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on="2031-10-20")
    for left in (3, 2, 1, 0):
        delete_step(owner, chat, steps()[0][0])
        assert deliver_events() == (1, 0)
        assert steps() == [
            (f"Réviser Maths : Contrôle ({n} sur {left})", "open") for n in range(1, left + 1)
        ]
        assert (first_day_of_the_task()[0] is None) is (left == 0)


@pytest.mark.parametrize("left", [3, 0])
def test_an_edit_before_the_event_does_not_bring_it_back(
    owner: TestClient, chat: Chat, left: int
) -> None:
    """Le worker livre l'evenement apres coup : entre-temps, l'examen modifie la recree."""
    hours = 4 if left else 1
    chat.note(
        course="Maths",
        kind="examen",
        title="Contrôle",
        due_on="2031-10-20",
        estimate_minutes=60 * hours,
    )
    delete_step(owner, chat, steps()[0][0])
    change(today=date(2031, 10, 1), title="Partiel")
    assert len(steps()) == hours
    assert deliver_events() == (1, 0)
    assert steps() == [
        (f"Réviser Maths : Partiel ({n} sur {left})", "open") for n in range(1, left + 1)
    ]


def test_each_session_keeps_its_length_after_a_deletion(owner: TestClient, chat: Chat) -> None:
    chat.note(
        course="Maths", kind="examen", title="Contrôle", due_on="2031-10-20", estimate_minutes=210
    )
    assert minutes() == [60, 60, 60, 30]
    finish(NAMES[3])
    delete_step(owner, chat, NAMES[0])
    deliver_events()
    assert [status for _, status in steps()] == ["done", "open", "open"]
    assert minutes() == [30, 60, 60]


def test_the_last_one_deleted_leaves_nothing_to_spread(owner: TestClient, chat: Chat) -> None:
    chat.note(
        course="Maths", kind="examen", title="Contrôle", due_on="2031-10-20", estimate_minutes=60
    )
    delete_step(owner, chat, "Réviser Maths : Contrôle (1 sur 1)")
    assert deliver_events() == (1, 0)
    assert steps() == [] and first_day_of_the_task()[0] is None
    change(today=date(2031, 10, 1), due_on=date(2031, 10, 30))
    assert steps() == [] and first_day_of_the_task()[0] is None


def test_a_personal_step_deleted_tells_no_module(owner: TestClient, chat: Chat) -> None:
    async def make(session: Any, user: uuid.UUID) -> None:
        whole = await add_task(session, user, NewTask("Ménage"))
        await add_task(session, user, NewTask("Cuisine", parent_id=whole.id))

    seed(make)
    delete_step(owner, chat, "Cuisine")
    assert deliver_events() == (0, 0)


def test_turned_into_homework_after_a_deletion(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on="2031-10-20")
    delete_step(owner, chat, NAMES[1])
    deliver_events()
    change(kind="assignment")
    assert steps() == [] and first_day_of_the_task()[0] is None


def test_the_card_says_what_is_left_and_never_a_past_day(owner: TestClient, chat: Chat) -> None:
    """Une seance faite, puis l'examen avance a bientot : « encore », et pas avant aujourd'hui."""
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(20))
    finish(NAMES[0])

    def line(days: int) -> str:
        card = card_of(
            owner,
            chat.conversation,
            "assistant__move_task",
            task_id=whole_id(),
            due_on=on(days),
        )
        return str(card["summary"]).split("\n")[-1]

    assert line(30).startswith("Révisions : encore 3 séances, à partir du ")
    assert line(1) == "Révisions : encore 3 séances, à partir d'aujourd'hui"


# ------------------------------------------------------------ le premier jour
FIRST = DAY + timedelta(days=2)  # premiere seance d'un controle dans 9 jours


def test_one_notification_the_first_day(owner: TestClient, chat: Chat, vapid: Any) -> None:
    add_device(owner)
    pusher = FakePusher()
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    noted_before()
    for day in (DAY + timedelta(days=1), FIRST):
        announce(at(8, 50, day))
        dispatch(at(8, 51, day), pusher)
        assert pusher.sent == []
    assert announce(at(9, 0, FIRST))["changed"] == 1
    for minute in (1, 2, 3):
        announce(at(9, minute, FIRST))
        dispatch(at(9, minute, FIRST), pusher)
    [(_, payload, _)] = pusher.sent
    assert payload["title"] == "Réviser Maths : Contrôle"
    assert payload["body"] == "4 séances, dès aujourd'hui."
    tomorrow = FIRST + timedelta(days=1)
    announce(at(9, 0, tomorrow))
    dispatch(at(9, 1, tomorrow), pusher)
    assert len(pusher.sent) == 1
    assert cards(owner, at(9, 2, tomorrow)) == []


def test_the_deadline_reminder_speaks_alone_near_the_exam(owner: TestClient, chat: Chat) -> None:
    """Un quiz dans 5 jours commence a trois jours : `focus.deadline_soon` part ce jour-la."""
    chat.note(course="Maths", kind="examen", title="Quiz", due_on=on(5))
    noted_before()
    assert announce(at(9, 0, FIRST))["changed"] == 0


def test_too_late_in_the_evening(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    noted_before()
    assert announce(at(20, 0, FIRST))["changed"] == 0
    assert announce(at(19, 59, FIRST))["changed"] == 1


def test_it_follows_what_changes_during_the_day(owner: TestClient, chat: Chat) -> None:
    for name in ("Maths", "Chimie"):
        chat.note(course=name, kind="examen", title="Contrôle", due_on=on(9))
    noted_before()
    announce(at(9, 0, FIRST))
    dispatch(at(9, 1, FIRST), None)
    finish(NAMES[0])
    announce(at(9, 10, FIRST))
    [card] = cards(owner, at(9, 11, FIRST))
    assert (card["title"], card["body"]) == (
        "Réviser Chimie : Contrôle",
        "4 séances, dès aujourd'hui.",
    )


@pytest.mark.parametrize(
    ("placed", "told"),
    [
        ("toutes", ["C'est l'heure : Maths : Contrôle", "C'est l'heure : Chimie : Contrôle"]),
        ("une seule", ["2 examens à réviser dès aujourd'hui", "C'est l'heure : Maths : Contrôle"]),
        ("proposée", ["2 examens à réviser dès aujourd'hui"]),
        ("demain", ["2 examens à réviser dès aujourd'hui"]),
        ("annonces coupées", ["2 examens à réviser dès aujourd'hui"]),
    ],
)
def test_an_accepted_day_that_places_them_speaks_alone(
    owner: TestClient, chat: Chat, vapid: Any, placed: str, told: list[str]
) -> None:
    """A la meme heure, deux notifications pour la meme seance n'apprennent rien."""
    add_device(owner)
    pusher = FakePusher()
    for name in ("Maths", "Chimie"):
        chat.note(course=name, kind="examen", title="Contrôle", due_on=on(9))
    noted_before()
    if placed == "demain":
        accept(owner, at(8, 30, FIRST), "09:00", "12:00", day="demain")
    elif placed != "proposée":
        accept(owner, at(8, 30, FIRST), "09:00", "10:00" if placed == "une seule" else "12:00")
    if placed == "annonces coupées":
        assert owner.put(STARTS, json={"enabled": False}).status_code == 200
    for minute in range(0, 180, 5):
        now = at(9, 0, FIRST) + timedelta(minutes=minute)
        announce(now)
        dispatch(now, pusher)
        if minute == 0:  # la carte, elle, est toujours la
            assert "2 examens à réviser dès aujourd'hui" in [c["title"] for c in cards(owner, now)]
    sent = [payload["title"] for _, payload, _ in pusher.sent]
    assert sorted(sent) == sorted(told)


@pytest.mark.parametrize(
    ("how", "told"),
    [
        ("agenda", ["15:40 2 examens à réviser dès aujourd'hui"]),
        ("effacée", ["10:00 2 examens à réviser dès aujourd'hui"]),
        # Une seule est tombee : l'autre garde son heure.
        (
            "panne",
            [
                "16:00 2 examens à réviser dès aujourd'hui",
                "16:45 C'est l'heure : Chimie : Contrôle",
            ],
        ),
        ("coupées", ["09:00 2 examens à réviser dès aujourd'hui"]),
        ("commencés", []),
    ],
)
def test_an_hour_that_falls_gives_the_first_day_back(
    owner: TestClient, chat: Chat, vapid: Any, how: str, told: list[str]
) -> None:
    """Deux seances prevues a 15 h 30 et 16 h 45. Si leurs annonces tombent apres 9 h, la
    notification du premier jour part : jamais aucune des deux."""
    add_device(owner)
    pusher = FakePusher()
    for name in ("Maths", "Chimie"):
        chat.note(course=name, kind="examen", title="Contrôle", due_on=on(9))
    noted_before()
    accept(owner, at(8, 30, FIRST), "15:30", "18:30")

    async def started(session: Any, _: uuid.UUID) -> None:
        await session.execute(
            update(SignalRow)
            .where(SignalRow.name == PLANNED_START)
            .values(status="withdrawn", outcome="started", next_check_at=None)
        )

    if how == "commencés":
        seed(started)
    if how == "coupées":
        assert owner.put(STARTS, json={"enabled": False}).status_code == 200
    sent: list[str] = []
    for minute in range(0, 600, 5):
        now = at(9, 0, FIRST) + timedelta(minutes=minute)
        if how == "panne" and at(14, 55, FIRST) <= now < at(16, 0, FIRST):
            continue  # worker arrete
        before = len(pusher.sent)
        announce(now)
        dispatch(now, pusher)
        hour = now - at(0, 0, FIRST)
        sent += [f"{hour!s:0>8}"[:5] + f" {p['title']}" for _, p, _ in pusher.sent[before:]]
        if minute == 0 and how == "agenda":
            lesson(at(14, 30, FIRST), at(18, 30, FIRST))
        if minute == 0 and how == "effacée":
            assert owner.delete(f"/api/v1/planning/days/{FIRST}").status_code == 204
    assert sent == told


def test_an_hour_passed_without_a_word_does_not_count(
    owner: TestClient, chat: Chat, vapid: Any
) -> None:
    """Worker arrete a 15 h 30 : examine avant l'annonce en retard, le premier jour ne la croit
    plus a venir."""
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    noted_before()
    accept(owner, at(8, 30, FIRST), "15:30", "18:30")
    announce(at(9, 0, FIRST))

    async def looks(session: Any, _: uuid.UUID) -> list[datetime | None]:
        row = await session.scalar(select(SignalRow).where(SignalRow.name == REVISION_START))
        return [await planned_until(session, row, at(15, minute, FIRST)) for minute in (39, 40)]

    assert seed(looks) == [at(15, 40, FIRST), None]


def test_six_exams_the_same_day_are_still_announced(
    owner: TestClient, chat: Chat, vapid: Any
) -> None:
    """Six identifiants ne tiennent pas dans le sujet d'un signal : il s'en passe."""
    add_device(owner)
    pusher = FakePusher()
    for name in ("Maths", "Chimie", "Anglais", "Droit", "Physique", "Histoire"):
        chat.note(course=name, kind="examen", title="Contrôle", due_on=on(9))
    noted_before()
    assert announce(at(9, 0, FIRST))["crashed"] == 0
    dispatch(at(9, 1, FIRST), pusher)
    [(_, payload, _)] = pusher.sent
    assert payload["title"] == "6 examens à réviser dès aujourd'hui"


def test_two_exams_the_same_day_one_notification(owner: TestClient, chat: Chat, vapid: Any) -> None:
    add_device(owner)
    pusher = FakePusher()
    for name in ("Maths", "Chimie"):
        chat.note(course=name, kind="examen", title="Contrôle", due_on=on(9))
    noted_before()
    announce(at(9, 0, FIRST))
    dispatch(at(9, 1, FIRST), pusher)
    [(_, payload, _)] = pusher.sent
    assert payload["title"] == "2 examens à réviser dès aujourd'hui"
    assert payload["body"] == "Maths : Contrôle, Chimie : Contrôle."


def test_an_exam_noted_the_same_day_gives_none(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))

    async def write(session: Any, user: uuid.UUID) -> None:
        await session.execute(update(Assessment).values(created_at=at(8, 0, FIRST)))

    seed(write)
    assert announce(at(12, 0, FIRST))["changed"] == 0
    assert cards(owner, at(12, 0, FIRST)) == []


@pytest.mark.parametrize("gone", ["séance faite", "retirées", "supprimé", "autre date"])
def test_it_is_withdrawn_when_it_is_no_longer_true(
    owner: TestClient, chat: Chat, gone: str
) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    noted_before()
    announce(at(9, 0, FIRST))
    dispatch(at(9, 1, FIRST), None)
    assert len(cards(owner, at(9, 2, FIRST))) == 1
    if gone == "séance faite":
        finish(NAMES[0])
    elif gone == "autre date":
        change(today=FIRST, due_on=DAY + timedelta(days=30))
    elif gone == "supprimé":
        assert owner.delete(f"{EXAMS}/{opened(owner)[0]['id']}").status_code == 204
    else:

        async def remove(session: Any, user: uuid.UUID) -> None:
            ident = await session.scalar(select(Assessment.id))
            await plan_sessions(session, user, ident, False, today=FIRST)

        seed(remove)
    announce(at(9, 10, FIRST))
    assert cards(owner, at(9, 11, FIRST)) == []


def test_never_on_telegram(owner: TestClient, chat: Chat, vapid: Any, available: None) -> None:
    bot, pusher = FakeBot(), FakePusher()
    link(owner, bot, PollState(), at(7))
    assert owner.put("/api/v1/telegram", json={"notify": True}).status_code == 200
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    noted_before()
    announce(at(9, 0, FIRST))
    before = [text for where, text in bot.sent if where == CHAT]
    run(lambda db: dispatch_due(db, pusher, at(9, 1, FIRST), telegram=channel(bot)))
    assert [text for where, text in bot.sent if where == CHAT] == before
