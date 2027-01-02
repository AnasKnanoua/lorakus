"""Un examen note donne ses seances de revision, reparties jusqu'a la veille (D-AQ).

Repere : mercredi 18 novembre 2026 a Ankara. Le calcul des jours est dans test_spread.py ; ici, tout
le parcours : la carte, la base, le plan de chaque jour, une nouvelle date, une nouvelle duree.
"""

import json
import uuid
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any, cast

import pytest
import test_homework_without_date
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_academic_api import LIST_TASKS, assessment, deliver_events, opened
from test_chat_tools import of, send, use_model
from test_day_planning import tool_result
from test_homework_never_lost import report_of, set_now
from test_homework_without_date import Chat
from test_task_tools import confirm, seed, tasks
from test_today import DAY, at

from lorakus.ai.testing import FakeReply
from lorakus.core.planning import service as planning
from lorakus.core.planning.models import Task
from lorakus.core.planning.service import NewTask, add_task, complete_task, get_task, set_estimate
from lorakus.core.signals.starts import work_left
from lorakus_modules.academic.models import Assessment
from lorakus_modules.academic.service import (
    TASKS,
    AcademicError,
    NewAssessment,
    complete_assessment,
    reopen_assessment,
    update_assessment,
)

pytestmark = pytest.mark.integration

conversation = test_homework_without_date.conversation
_assistant_owner = test_homework_without_date._assistant_owner
owner = test_homework_without_date.owner
chat = test_homework_without_date.chat


def on(before: int) -> str:
    return str(DAY + timedelta(days=before))


def plan(client: TestClient, day: date) -> list[str]:
    """Les taches que Ma journee place ce jour-la, dans l'ordre."""
    set_now(client, at(9, 0, day))
    answer = client.get("/api/v1/planning/today").json()
    return list(dict.fromkeys(block["task"]["title"] for block in answer["plan"]))


def finish(title: str) -> None:
    async def done(session: Any, user: uuid.UUID) -> None:
        ident = await session.scalar(select(Task.id).where(Task.title == title))
        await complete_task(session, user, ident, at(12))

    seed(done)


def steps() -> list[tuple[str, str]]:
    """Titre et etat des seances de la seule evaluation."""

    async def read(session: Any, user: uuid.UUID) -> list[tuple[str, str]]:
        ident = await session.scalar(select(Assessment.id))
        return [(s.title, s.status) for s in await TASKS.steps(session, str(ident))]

    return list(seed(read))


def minutes() -> list[int | None]:
    async def read(session: Any, user: uuid.UUID) -> list[int | None]:
        rows = await session.scalars(
            select(Task).where(Task.parent_id.is_not(None)).order_by(Task.step_number)
        )
        return [row.estimate_minutes for row in rows]

    return list(seed(read))


def whole_id() -> str:
    async def read(session: Any, user: uuid.UUID) -> uuid.UUID | None:
        found: uuid.UUID | None = await session.scalar(
            select(Task.id).where(Task.owner_module == "academic")
        )
        return found

    return str(seed(read))


def card_of(client: TestClient, conversation: str, tool: str, **arguments: Any) -> dict[str, Any]:
    use_model(client, FakeReply("", tool_calls=((tool, arguments),)), "Voilà.")
    [card] = of(send(client, conversation, "Change-le"), "card")
    return cast(dict[str, Any], card)


def first_day_of_the_task() -> tuple[date | None, int | None]:
    async def read(session: Any, user: uuid.UUID) -> tuple[date | None, int | None]:
        row = await session.scalar(select(Task).where(Task.owner_module == "academic"))
        return row.spread_from, row.estimate_minutes

    found: tuple[date | None, int | None] = seed(read)
    return found


def change(today: date = DAY, **more: Any) -> None:
    """Corrige la seule evaluation, comme la page."""

    async def write(session: Any, user: uuid.UUID) -> None:
        row = await session.scalar(select(Assessment))
        fields = {
            "kind": row.kind,
            "title": row.title,
            "due_on": row.due_on,
            "weight": row.weight,
            "estimate_minutes": row.estimate_minutes,
        }
        new = NewAssessment(**(fields | more))
        await update_assessment(session, user, row.id, new, today=today)

    seed(write)


def test_the_card_says_how_many_and_from_when(owner: TestClient, chat: Chat) -> None:
    lines = chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    assert lines == [
        "Ajouter un examen : « Contrôle »",
        "Cours : Maths (nouveau cours)",
        "Date : vendredi 27 novembre 2026 (dans 9 jours)",
        "Révisions : 4 séances, à partir du vendredi 20 novembre",
    ]
    assert steps() == [(f"Réviser Maths : Contrôle ({n} sur 4)", "open") for n in range(1, 5)]
    assert first_day_of_the_task() == (DAY + timedelta(days=1), None)
    # La page Cours ne dit pas une duree qu'il n'a pas donnee.
    assert opened(owner)[0]["estimate_minutes"] is None


@pytest.mark.parametrize(
    ("said", "line"),
    [
        ({"title": "Quiz", "due_on": on(1)}, "Révisions : 2 séances, à partir d'aujourd'hui"),
        ({"estimate_minutes": 60, "due_on": on(2)}, "Révisions : 1 séance, à partir de demain"),
        ({"count": 2, "due_on": on(1)}, "Révisions : 4 séances chacun, à partir d'aujourd'hui"),
        ({"title": "Partiel", "due_on": on(0)}, None),  # le jour meme : rien a repartir
        ({"title": "Partiel"}, None),  # sans date
        ({"kind": "devoir", "title": "TP", "due_on": on(9)}, None),
    ],
)  # fmt: skip
def test_the_line_of_the_card(
    owner: TestClient, chat: Chat, said: dict[str, Any], line: str | None
) -> None:
    lines = chat.note(**({"kind": "examen"} | said))
    assert [text for text in lines if "séance" in text] == ([] if line is None else [line])
    assert bool(line) == any("Réviser" in t["title"] for t in tasks(owner))


def test_each_day_its_own_sessions_and_a_missed_one_comes_back(
    owner: TestClient, chat: Chat
) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    title = "Réviser Maths : Contrôle ({} sur 4)"
    assert plan(owner, DAY + timedelta(days=1)) == []
    assert plan(owner, DAY + timedelta(days=2)) == [title.format(1)]
    assert plan(owner, DAY + timedelta(days=3)) == [title.format(1)]  # manquee hier
    finish(title.format(1))
    assert plan(owner, DAY + timedelta(days=3)) == []
    assert plan(owner, DAY + timedelta(days=4)) == [title.format(2)]
    finish(title.format(2))
    finish(title.format(3))  # en avance
    assert plan(owner, DAY + timedelta(days=6)) == []
    assert plan(owner, DAY + timedelta(days=8)) == [title.format(4)]  # la veille
    finish(title.format(4))
    assert plan(owner, DAY + timedelta(days=8)) == []
    # Rien n'est jamais en retard, et l'examen reste a passer.
    assert owner.get("/api/v1/planning/today").json()["overdue"] == []
    assert len(opened(owner)) == 1


def test_homework_due_today_stays_first(owner: TestClient, chat: Chat, conversation: str) -> None:
    for name in ("Maths", "Chimie", "Histoire"):
        chat.note(course=name, kind="examen", title="Contrôle", due_on=on(3))
    chat.note(course="Anglais", title="DM", due_on=on(0))
    found = plan(owner, DAY)
    assert found[0] == "Anglais : DM"
    assert sorted(found[1:]) == [
        f"Réviser {name} : Contrôle (1 sur 4)" for name in ("Chimie", "Histoire", "Maths")
    ]
    provider = use_model(owner, "D'accord.")
    send(owner, conversation, "J'ai quoi à faire aujourd'hui ?")
    lines = report_of(provider)
    assert "Pour aujourd'hui" in lines[1] and "Anglais : DM" in lines[1]
    for name in ("Maths", "Chimie", "Histoire"):
        assert any(f": réviser {name} : Contrôle (1 sur 4)" in line for line in lines)
        assert not any(f"{name} : Contrôle (2 sur 4)" in line for line in lines)
    assert not any("travailler sur Réviser" in line for line in lines)
    # Dans la liste du chat : la prochaine seance de chaque examen, pas les douze.
    provider = use_model(owner, FakeReply("", tool_calls=((LIST_TASKS, {}),)), "Voilà.")
    send(owner, conversation, "Lis mes tâches.")
    listed = json.loads(tool_result(provider).content)["taches"]
    assert len(listed) == 7
    assert [t["seances_de_revision"] for t in listed if "seances_de_revision" in t] == [
        "0 faites sur 4"
    ] * 3


def test_a_new_date_keeps_what_is_done(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    finish("Réviser Maths : Contrôle (1 sur 4)")
    before, _ = first_day_of_the_task()
    # Ni la date ni la duree : rien ne se redecale, meme quatre jours plus tard.
    change(DAY + timedelta(days=4), title="Contrôle 2")
    assert first_day_of_the_task()[0] == before
    assert steps()[0] == ("Réviser Maths : Contrôle 2 (1 sur 4)", "done")
    change(due_on=DAY + timedelta(days=20))
    assert first_day_of_the_task()[0] == DAY + timedelta(days=12)
    assert [state for _, state in steps()] == ["done", "open", "open", "open"]
    assert plan(owner, DAY + timedelta(days=13)) == []
    assert plan(owner, DAY + timedelta(days=15)) == ["Réviser Maths : Contrôle 2 (2 sur 4)"]
    change(due_on=None)  # date retiree : plus rien a placer, rien d'efface
    assert plan(owner, DAY + timedelta(days=19)) == []
    assert len(steps()) == 4


def test_a_date_moved_from_the_chat_moves_the_sessions(owner: TestClient, chat: Chat) -> None:
    """L'evenement arrive apres que la tache a change de date."""
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on="2031-10-20")
    card = card_of(
        owner, chat.conversation, "assistant__move_task", task_id=whole_id(), due_on="2031-10-30"
    )
    assert card["summary"].split("\n")[-1] == "Révisions : 4 séances, à partir du jeudi 23 octobre"
    assert "sans date suivent" not in card["summary"]  # dit une fois
    assert confirm(owner, card) == 200
    assert first_day_of_the_task()[0] == date(2031, 10, 12)
    assert deliver_events() == (1, 0)
    assert first_day_of_the_task()[0] == date(2031, 10, 22)
    assert opened(owner)[0]["due_on"] == "2031-10-30"


@pytest.mark.parametrize("first", ["date", "duration"])
@pytest.mark.parametrize("kind", ["examen", "devoir"])
def test_a_date_and_a_duration_said_together_are_both_kept(
    owner: TestClient, chat: Chat, kind: str, first: str
) -> None:
    """Deux cartes confirmees avant que Cours n'en entende parler : chaque evenement ne change que
    ce qu'il annonce, dans les deux ordres."""
    chat.note(course="Maths", kind=kind, title="Contrôle", due_on="2031-10-20")
    whole = whole_id()
    wanted: dict[str, tuple[str, dict[str, Any]]] = {
        "date": ("assistant__move_task", {"due_on": "2031-10-30"}),
        "duration": ("assistant__set_estimate", {"minutes": 600, "estimate_by": "utilisateur"}),
    }
    for name in (first, *(wanted.keys() - {first})):
        tool, arguments = wanted[name]
        card = card_of(owner, chat.conversation, tool, task_id=whole, **arguments)
        assert ("évision" in card["summary"]) == (kind == "examen")
        assert confirm(owner, card) == 200
    assert deliver_events() == (2, 0)
    [mine] = opened(owner)
    assert (mine["due_on"], mine["estimate_minutes"]) == ("2031-10-30", 600)
    [task] = tasks(owner, whole=True)
    assert (str(task["due_on"]), task["estimate"]) == ("2031-10-30", 600)
    assert len(steps()) == (10 if kind == "examen" else 0)
    if kind == "examen":
        assert first_day_of_the_task()[0] == date(2031, 10, 10)


@pytest.mark.parametrize("first", ["date", "duration"])
def test_a_duration_then_the_missing_date_are_both_kept(
    owner: TestClient, chat: Chat, first: str
) -> None:
    """Note sans date : la duree donnee dans le chat n'est pas perdue quand la date arrive, meme
    avant que Cours ait entendu parler de la duree. La carte annonce le bon nombre."""
    chat.note(course="Maths", kind="examen", title="Contrôle")

    def duration() -> None:
        arguments = {"task_id": whole_id(), "minutes": 600, "estimate_by": "utilisateur"}
        card = card_of(owner, chat.conversation, "assistant__set_estimate", **arguments)
        assert confirm(owner, card) == 200

    if first == "duration":
        duration()
    lines = chat.note(course="Maths", kind="examen", title="Contrôle", due_on="2031-10-30")
    said = 10 if first == "duration" else 4
    assert lines[-1].startswith(f"Révisions : {said} séances, à partir du")
    if first == "date":
        duration()
    assert deliver_events() == (1, 0)
    [mine] = opened(owner)
    assert (mine["due_on"], mine["estimate_minutes"]) == ("2031-10-30", 600)
    [task] = tasks(owner, whole=True)
    assert (str(task["due_on"]), task["estimate"]) == ("2031-10-30", 600)
    assert len(steps()) == 10


def test_an_exam_noted_before_this_version_says_it_gets_sessions(
    owner: TestClient, chat: Chat
) -> None:
    """Date, sans seance : la carte d'une duree ou d'une date annonce celles que le clic pose."""
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on="2031-10-20")

    async def as_before(session: Any, user: uuid.UUID) -> None:
        row = await session.scalar(select(Assessment))
        await TASKS.set_steps(session, user, str(row.id), [])
        await TASKS.spread(session, str(row.id), None)
        row.sessions = None

    seed(as_before)
    wanted: list[tuple[str, dict[str, Any], int]] = [
        ("assistant__set_estimate", {"minutes": 360, "estimate_by": "utilisateur"}, 6),
        ("assistant__move_task", {"due_on": "2031-10-30"}, 6),
    ]
    for tool, arguments, count in wanted:
        seed(as_before)
        card = card_of(owner, chat.conversation, tool, task_id=whole_id(), **arguments)
        assert (
            card["summary"].split("\n")[-1].startswith(f"Révisions : {count} séances, à partir du ")
        )
        assert steps() == []
        assert confirm(owner, card) == 200
        assert deliver_events() == (1, 0)
        assert len(steps()) == count


def test_his_own_steps_do_not_follow_a_duration(owner: TestClient, chat: Chat) -> None:
    """La carte ne promet pas de changer un decoupage qui est le sien."""
    chat.note(course="Maths", kind="examen", title="Contrôle")

    whole = uuid.UUID(whole_id())

    async def cut(session: Any, user: uuid.UUID) -> None:
        for n in (1, 2):
            await add_task(session, user, NewTask(f"Chapitre {n}", None, 60, parent_id=whole))

    seed(cut)
    change(due_on=date(2031, 10, 20))
    card = card_of(
        owner,
        chat.conversation,
        "assistant__set_estimate",
        task_id=whole_id(),
        minutes=600,
        estimate_by="utilisateur",
    )
    assert "évision" not in card["summary"]
    assert confirm(owner, card) == 200
    assert deliver_events() == (1, 0)
    assert {title for title, _ in steps()} == {"Chapitre 1", "Chapitre 2"}


def test_without_room_the_sessions_he_has_follow_the_date(
    owner: TestClient, chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pas de place pour les seances en plus : celles qui existent se repartissent avant la
    nouvelle date, pas apres."""
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on="2031-10-30")
    assert first_day_of_the_task()[0] == date(2031, 10, 22)
    monkeypatch.setattr(planning, "MAX_OPEN_TASKS", 5)
    for tool, arguments in (
        ("assistant__set_estimate", {"minutes": 480, "estimate_by": "utilisateur"}),
        ("assistant__move_task", {"due_on": "2031-10-15"}),
    ):
        card = card_of(owner, chat.conversation, tool, task_id=whole_id(), **arguments)
        assert confirm(owner, card) == 200
        assert deliver_events() == (1, 0)
    assert opened(owner)[0]["due_on"] == "2031-10-15"
    assert len(steps()) == 4
    assert first_day_of_the_task()[0] == date(2031, 10, 7)


def test_without_room_the_new_date_still_counts(
    owner: TestClient, chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Trop de taches ouvertes pour de nouvelles seances : la date changee dans le chat reste."""
    chat.note(course="Maths", kind="examen", title="Partiel")
    card = card_of(
        owner, chat.conversation, "assistant__move_task", task_id=whole_id(), due_on="2031-10-30"
    )
    assert "Révisions : 8 séances, à partir du" in card["summary"]
    assert confirm(owner, card) == 200
    monkeypatch.setattr(planning, "MAX_OPEN_TASKS", 3)
    assert deliver_events() == (1, 0)
    assert opened(owner)[0]["due_on"] == "2031-10-30"
    assert steps() == []
    monkeypatch.undo()
    change(title="Partiel 1")  # la prochaine modification les pose
    assert len(steps()) == 8


def test_a_duration_given_to_one_session_is_kept(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))

    async def give(session: Any, user: uuid.UUID) -> None:
        ident = await session.scalar(select(Task.id).where(Task.step_number == 1))
        await set_estimate(session, user, ident, 90, "user")

    seed(give)
    change(title="Contrôle 2")
    assert minutes() == [90, 60, 60, 60]


def test_the_evening_shows_the_session_of_tomorrow(owner: TestClient, chat: Chat) -> None:
    """« Quoi faire ? » le soir suit le plan de demain, avec une seance absente d'aujourd'hui."""
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    eve = DAY + timedelta(days=1)
    set_now(owner, at(9, 0, eve))
    asked = owner.get("/api/v1/planning/next")
    assert asked.status_code == 200, asked.text
    evening = at(23, 30, eve)
    set_now(owner, evening)
    later = owner.get("/api/v1/planning/next")
    assert later.status_code == 200, later.text
    assert [s["title"] for s in later.json()] == ["Réviser Maths : Contrôle (1 sur 4)"]
    assert "demain" in later.json()[0]["planned"]


def test_nothing_to_start_before_its_day(owner: TestClient, chat: Chat) -> None:
    """L'examen d'apres-demain en huit n'est pas une chose a commencer maintenant."""
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(20))
    set_now(owner, at(9))
    assert owner.get("/api/v1/planning/next").json() == []


def test_two_exams_one_already_cut(owner: TestClient, chat: Chat) -> None:
    """La carte nomme celui qui recoit des seances."""
    chat.note(course="Maths", kind="examen", title="Partiel", count=2)

    async def cut(session: Any, user: uuid.UUID) -> None:
        whole = await session.scalar(select(Task.id).where(Task.title == "Maths : Partiel 1"))
        await add_task(
            session, user, NewTask("Chapitre 1", None, 45, parent_id=whole, step_number=1)
        )

    seed(cut)
    lines = chat.note(course="Maths", kind="examen", title="Partiel", count=2, due_on=on(20))
    assert "Révisions pour « Partiel 2 » : 8 séances, à partir du lundi 23 novembre" in lines
    assert sum("Réviser" in t["title"] for t in tasks(owner)) == 8


def test_a_card_whose_sessions_changed_is_refused(owner: TestClient, chat: Chat) -> None:
    """Ce que la carte annonce est ce qui est fait, sinon rien."""
    chat.note(course="Maths", kind="examen", title="Contrôle")
    card = chat.card(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    assert "4 séances" in card["summary"]
    change(estimate_minutes=600)
    assert confirm(owner, card) != 200
    assert opened(owner)[0]["due_on"] is None and steps() == []


def test_every_session_is_read_beyond_the_limit(
    owner: TestClient, chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La liste est coupee : ni les seances ni les taches sans date n'en disparaissent."""
    chat.note(course="Maths", kind="examen", title="Partiel", due_on=on(20))

    async def more(session: Any, user: uuid.UUID) -> list[str]:
        await add_task(session, user, NewTask("Ranger"))
        monkeypatch.setattr(planning, "MAX_LIST", 2)
        return [t.title for t in await planning.list_tasks(session, "open", 2)]

    found = seed(more)
    assert found[:2] == ["Maths : Partiel", "Ranger"] and len(found) == 10


def test_another_duration_changes_the_number(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(20))
    finish("Réviser Maths : Contrôle (1 sur 4)")
    change(estimate_minutes=150)
    assert steps() == [
        ("Réviser Maths : Contrôle (1 sur 3)", "done"),
        ("Réviser Maths : Contrôle (2 sur 3)", "open"),
        ("Réviser Maths : Contrôle (3 sur 3)", "open"),
    ]
    assert first_day_of_the_task() == (DAY + timedelta(days=14), 150)
    change(estimate_minutes=360)
    assert [state for _, state in steps()] == ["done", *["open"] * 5]
    finish("Réviser Maths : Contrôle (2 sur 6)")
    change(estimate_minutes=30)  # moins que ce qui est fait : le fait reste, sa duree aussi
    assert [state for _, state in steps()] == ["done", "done"]
    assert minutes() == [60, 60]


def test_no_longer_an_exam_has_no_sessions(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    change(kind="assignment")
    assert steps() == [] and first_day_of_the_task() == (None, None)
    assert plan(owner, DAY) == ["Maths : Contrôle"]  # de nouveau une tache ordinaire
    change(kind="exam")
    assert len(steps()) == 4
    # Une seance faite : un choix touche par erreur n'efface pas ce travail.
    finish("Réviser Maths : Contrôle (1 sur 4)")
    with pytest.raises(AcademicError, match="déjà révisé"):
        change(kind="assignment")
    assert [state for _, state in steps()] == ["done", "open", "open", "open"]


def test_the_date_said_later_places_them(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Partiel")
    assert steps() == []
    lines = chat.note(course="Maths", kind="examen", title="Partiel", due_on=on(20))
    assert lines[0] == "Mettre la date : « Partiel »"
    assert lines[3] == "Révisions : 8 séances, à partir du lundi 23 novembre"
    assert len(steps()) == 8


def test_his_own_steps_are_kept_and_only_spread(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Partiel")

    async def cut(session: Any, user: uuid.UUID) -> None:
        whole = await session.scalar(select(Task.id))
        for n, title in enumerate(("Chapitre 1", "Chapitre 2"), start=1):
            await add_task(session, user, NewTask(title, None, 45, parent_id=whole, step_number=n))

    seed(cut)
    lines = chat.note(course="Maths", kind="examen", title="Partiel", due_on=on(9))
    assert not any("Révisions" in line for line in lines)
    assert steps() == [("Chapitre 1", "open"), ("Chapitre 2", "open")]
    assert plan(owner, DAY + timedelta(days=5)) == []
    assert plan(owner, DAY + timedelta(days=6)) == ["Chapitre 1"]
    change(title="Partiel blanc", estimate_minutes=600)
    assert [title for title, _ in steps()] == ["Chapitre 1", "Chapitre 2"]


def test_finished_then_reopened_finds_its_sessions(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    finish("Réviser Maths : Contrôle (1 sur 4)")

    def through(act: Callable[..., Any], *more: Any) -> None:
        async def run(session: Any, user: uuid.UUID) -> None:
            await act(session, user, await session.scalar(select(Assessment.id)), *more)

        seed(run)

    through(complete_assessment, at(15))
    assert {state for _, state in steps()} == {"done"}
    through(reopen_assessment)
    assert [state for _, state in steps()] == ["done", "open", "open", "open"]


def test_the_start_notice_counts_the_sessions_of_the_day(owner: TestClient, chat: Chat) -> None:
    """« C'est l'heure » dit le travail du jour, pas les quatre heures."""
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(3))

    async def read(session: Any, user: uuid.UUID) -> int:
        whole = await session.scalar(select(Task.id).where(Task.owner_module == "academic"))
        return (await work_left(session, await get_task(session, whole), DAY)).minutes

    assert seed(read) == 60


def test_an_exam_already_passed_gets_none(owner: TestClient) -> None:
    """Par la page, a l'heure reelle : une date de 2026 est passee."""
    assessment(owner, None, title="Partiel", kind="exam", due_on="2026-12-15")
    assert steps() == []


def test_a_finished_exam_receives_no_session(owner: TestClient, chat: Chat) -> None:
    """Termine dans le chat, Cours pas encore prevenu : rien ne s'ouvre sous une tache finie."""
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))

    async def write(session: Any, user: uuid.UUID) -> None:
        ref = str(await session.scalar(select(Assessment.id)))
        await complete_task(session, user, uuid.UUID(whole), at(12))
        await TASKS.set_steps(session, user, ref, [(f"Séance {n}", 60) for n in range(1, 7)])

    whole = whole_id()
    seed(write)
    assert [state for _, state in steps()] == ["done"] * 4


def test_syncing_twice_changes_nothing(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))

    async def idents(session: Any, user: uuid.UUID) -> list[uuid.UUID]:
        return list(await session.scalars(select(Task.id).order_by(Task.id)))

    before = seed(idents)
    change()
    change()
    assert seed(idents) == before


def test_the_open_task_limit_still_holds(
    owner: TestClient, chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(planning, "MAX_OPEN_TASKS", 4)
    card = chat.card(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    assert confirm(owner, card) != 200
    assert opened(owner) == [] and tasks(owner) == []  # tout ou rien


def test_on_the_day_homework_comes_before_the_exam(owner: TestClient, chat: Chat) -> None:
    """Une seance qui reste le jour de l'examen passe apres ce qui est a rendre ce jour-la, meme
    plus long."""
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    chat.note(course="Anglais", title="DM", estimate_minutes=180, due_on=on(9))
    for n in (1, 2, 3):
        finish(f"Réviser Maths : Contrôle ({n} sur 4)")
    day = DAY + timedelta(days=9)
    assert plan(owner, day) == ["Anglais : DM", "Réviser Maths : Contrôle (4 sur 4)"]
    titles = [s["title"] for s in owner.get("/api/v1/planning/next").json()]
    assert titles == ["Anglais : DM", "Réviser Maths : Contrôle (4 sur 4)"]


def test_the_urgency_counts_what_is_left(owner: TestClient, chat: Chat) -> None:
    """Sept seances faites sur huit : une heure reste, pas huit."""
    chat.note(course="Maths", kind="examen", title="Partiel", estimate_minutes=480, due_on=on(20))
    for n in range(1, 8):
        finish(f"Réviser Maths : Partiel ({n} sur 8)")

    async def read(session: Any, user: uuid.UUID) -> int | None:
        whole = await session.scalar(select(Task.id).where(Task.owner_module == "academic"))
        return (await get_task(session, whole)).minutes_left

    assert seed(read) == 60
