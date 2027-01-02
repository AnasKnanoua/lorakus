"""Un examen note donne ses seances de revision, reparties jusqu'a la veille (D-AQ).

Repere : mercredi 18 novembre 2026 a Ankara. Le calcul des jours est dans test_spread.py ; ici, tout
le parcours : la carte, la base, le plan de chaque jour, une nouvelle date, une nouvelle duree.
"""

import json
import uuid
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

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
from lorakus.core.planning.service import NewTask, add_task, complete_task, get_task
from lorakus.core.signals.starts import work_left
from lorakus_modules.academic.models import Assessment
from lorakus_modules.academic.service import (
    TASKS,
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


def first_day_of_the_task() -> tuple[date | None, int | None]:
    async def read(session: Any, user: uuid.UUID) -> tuple[date | None, int | None]:
        row = await session.scalar(select(Task).where(Task.owner_module == "academic"))
        return row.spread_from, row.estimate_minutes

    found: tuple[date | None, int | None] = seed(read)
    return found


def change(**more: Any) -> None:
    """Corrige la seule evaluation, comme la page, le 18 novembre."""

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
        await update_assessment(session, user, row.id, new, today=DAY)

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
    assert first_day_of_the_task() == (DAY + timedelta(days=1), 240)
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
    change(title="Contrôle 2")  # ni la date ni la duree : rien ne se redecale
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

    async def ident(session: Any, user: uuid.UUID) -> uuid.UUID | None:
        found: uuid.UUID | None = await session.scalar(
            select(Task.id).where(Task.owner_module == "academic")
        )
        return found

    arguments = {"task_id": str(seed(ident)), "due_on": "2031-10-30"}
    provider = FakeReply("", tool_calls=(("assistant__move_task", arguments),))
    use_model(owner, provider, "Voilà.")
    [card] = of(send(owner, chat.conversation, "Décale-le"), "card")
    assert confirm(owner, card) == 200
    assert first_day_of_the_task()[0] == date(2031, 10, 12)
    assert deliver_events() == (1, 0)
    assert first_day_of_the_task()[0] == date(2031, 10, 22)
    assert opened(owner)[0]["due_on"] == "2031-10-30"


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
    change(estimate_minutes=30)  # moins que ce qui est fait : le fait reste
    assert [state for _, state in steps()] == ["done"]


def test_no_longer_an_exam_has_no_sessions(owner: TestClient, chat: Chat) -> None:
    chat.note(course="Maths", kind="examen", title="Contrôle", due_on=on(9))
    finish("Réviser Maths : Contrôle (1 sur 4)")
    change(kind="assignment")
    assert steps() == [] and first_day_of_the_task() == (None, None)
    assert plan(owner, DAY) == ["Maths : Contrôle"]  # de nouveau une tache ordinaire
    change(kind="exam")
    assert len(steps()) == 4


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
