"""« Quoi faire ? » (PR 65b) : l'ordre des taches proposees, des regles pures, horloge fixe.

Repere : lundi 23 novembre 2026, 14 h a Ankara (UTC+3).
"""

import random
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from lorakus.core.planning.planner import Block
from lorakus.core.planning.service import AgendaView, TaskView
from lorakus.core.signals.suggestions import Suggestion, follow, rank

TZ = ZoneInfo("Europe/Istanbul")
TODAY = date(2026, 11, 23)
NOW = datetime(2026, 11, 23, 11, 0, tzinfo=UTC)
CREATED = datetime(2026, 11, 1, tzinfo=UTC)


def task(title: str, days: int | None = None, minutes: int | None = 60, **more: Any) -> TaskView:
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "title": title,
        "notes": None,
        "status": "open",
        "priority": 2,
        "due_on": None if days is None else TODAY + timedelta(days=days),
        "estimate_minutes": minutes,
        "parent_id": None,
        "owner_module": None,
        "owner_ref": None,
        "source_kind": "user",
        "created_at": CREATED,
        "completed_at": None,
    }
    return TaskView(**(fields | more))


def ranked(*tasks: TaskView, agenda: tuple[AgendaView, ...] = ()) -> list[Suggestion]:
    return rank(NOW, tasks, agenda, TZ)


def titles(*tasks: TaskView, agenda: tuple[AgendaView, ...] = ()) -> list[str]:
    return [s.task.title for s in ranked(*tasks, agenda=agenda)]


def test_nothing_open_gives_nothing() -> None:
    assert ranked() == []
    assert ranked(task("Finie", 1, status="done")) == []


def test_the_order_whatever_the_input_order() -> None:
    wanted = [
        task("Haute aujourd'hui", 0),  # comme dans le plan : devant les retards
        task("Vieux retard", -4),
        task("Retard d'hier", -1),
        task("Critique dans 2 jours", 2, 3000),  # 58 h libres < 1,5 x 50 h
        task("Haute dans 3 jours", 3, 1500),  # 82 h libres < 4 x 25 h
        task("Normale demain", 1),  # 34 h : plus de 24 h
        task("Normale dans 5 jours", 5),
        task("Sans date, prioritaire", None, priority=1),
        task("Sans date", None),
    ]
    for seed in range(20):
        mixed = random.Random(seed).sample(wanted, len(wanted))  # noqa: S311 (test reproductible)
        assert titles(*mixed) == [t.title for t in wanted]


def test_the_agenda_counts_as_for_reminders() -> None:
    """Un creneau occupe tout le temps libre d'ici demain : la tache longue passe devant."""
    long = task("Longue", 1, 300)
    short = task("Courte", 1, 30, priority=1)
    assert titles(long, short) == ["Courte", "Longue"]
    start = NOW + timedelta(hours=1)
    busy = AgendaView(
        uuid.uuid4(), "Voyage", None, start, start + timedelta(hours=28), None, None, None
    )
    found = ranked(long, short, agenda=(busy,))
    assert [(s.task.title, s.urgency.level) for s in found] == [
        ("Longue", "critical"),  # 6 h libres < 1,5 x 5 h
        ("Courte", "normal"),
    ]


def test_one_suggestion_per_task_its_next_step() -> None:
    whole = task("Rapport", 2, 3000, subtasks=3, open_subtasks=2)
    steps = [
        task(f"Étape {n}", None, 45, parent_id=whole.id, step_number=n, created_at=CREATED)
        for n in (3, 2)
    ]
    found = ranked(*steps, task("Autre", 1), whole)
    assert [s.task.title for s in found] == ["Étape 2", "Autre"]
    # L'urgence est celle de la tache entiere (50 h), pas de l'etape (45 min).
    assert (found[0].whole, found[0].urgency.level) == (whole, "critical")
    assert found[0].reason.startswith("À rendre dans 2 jours")


def test_a_task_whose_steps_are_all_done_remains_to_finish() -> None:
    [found] = ranked(task("Rapport", -1, subtasks=2, open_subtasks=0))
    assert found.task.title == "Rapport"
    assert found.reason.endswith("Toutes ses étapes sont faites : il reste à la terminer.")


def test_a_finished_split_task_keeps_its_place_by_date() -> None:
    split = task("Rapport", 5, subtasks=2, open_subtasks=0)
    assert titles(task("Plus tard", 6), split, task("Sans date")) == [
        "Rapport",
        "Plus tard",
        "Sans date",
    ]


def test_a_step_without_its_parent_in_the_list_stands_alone() -> None:
    step = task("Étape", 1, parent_id=uuid.uuid4())
    [found] = ranked(step)
    assert (found.task, found.whole) == (step, step)


@pytest.mark.parametrize(
    ("days", "minutes", "reason"),
    [
        (-1, 60, "En retard : c'était à rendre hier (dimanche 22 novembre 2026)."),
        (0, 60, "À rendre aujourd'hui (lundi 23 novembre 2026)."),
        (
            1,
            1500,
            "À rendre demain (mardi 24 novembre 2026). Le temps commence à manquer.",
        ),
        (6, None, "À rendre dans 6 jours (dimanche 29 novembre 2026)."),
        (None, 60, "Sans date limite."),
    ],
)
def test_the_reason_is_written_by_the_code(
    days: int | None, minutes: int | None, reason: str
) -> None:
    assert ranked(task("T", days, minutes))[0].reason == reason


def test_the_day_is_the_one_of_the_account() -> None:
    """Dimanche 21 h 30 UTC : deja lundi a Ankara, une tache de dimanche est en retard."""
    late = datetime(2026, 11, 22, 21, 30, tzinfo=UTC)
    [found] = rank(late, [task("T", -1)], [], TZ)
    assert found.urgency.overdue and found.reason.startswith("En retard : c'était à rendre hier")


# ------------------------------------------------- le plan d'abord (D-AD)
def followed(
    tasks: list[TaskView], *plan: tuple[TaskView, int], agenda: tuple[AgendaView, ...] = ()
) -> list[tuple[str, str | None]]:
    """(titre, quand) ; `plan` : la tache et le debut de son bloc, en minutes apres 14 h."""
    blocks = [
        Block(t.id, NOW + timedelta(minutes=m), NOW + timedelta(minutes=m + 30)) for t, m in plan
    ]
    by_id = {str(t.id): t for t in tasks}
    found = follow(NOW, rank(NOW, tasks, agenda, TZ), blocks, by_id, agenda, TZ)
    starts = [s.starts_at for s in found]
    assert starts[: len(set(t.parent_id or t.id for t, _ in plan))] == sorted(
        s for s in starts if s is not None
    )
    return [(s.task.title, s.planned) for s in found]


def test_the_plan_comes_first_in_its_order_then_the_rest() -> None:
    late, soon, idea = task("Retard", -3), task("Exposé", 1), task("Idée")
    assert followed([late, soon, idea], (soon, 15), (idea, 90)) == [
        ("Exposé", None),  # dans un quart d'heure : maintenant
        ("Idée", "Prévu à 15 h 30."),
        ("Retard", None),  # pas de place dans le plan : apres, sans heure
    ]
    # Plusieurs blocs de la meme tache : une seule proposition, a sa premiere heure.
    assert followed([late, soon], (soon, 30), (late, 60), (soon, 120)) == [
        ("Exposé", "Prévu à 14 h 30."),
        ("Retard", "Prévu à 15 h."),
    ]
    assert followed([late, soon]) == [("Retard", None), ("Exposé", None)]  # aucun plan


def test_a_planned_step_stands_for_its_task() -> None:
    whole = task("Rapport", 2, None, subtasks=2, open_subtasks=2)
    steps = [task(f"Étape {n}", None, parent_id=whole.id, step_number=n) for n in (1, 2)]
    found = followed([whole, *steps, task("Retard", -1)], (steps[1], 0), (steps[0], 45))
    assert found == [("Étape 2", None), ("Retard", None)]  # celle que montre Ma journee


def test_steps_whose_task_is_not_in_the_list_come_once() -> None:
    """La liste s'arrete a 200 taches : une tache sans date peut manquer, pas ses etapes datees."""
    missing = uuid.uuid4()
    steps = [task(f"Étape {n}", n, parent_id=missing, step_number=n) for n in (1, 2)]
    late = task("Retard", -1)
    assert followed([*steps, late], (steps[0], 0), (steps[1], 45)) == [
        ("Étape 1", None),
        ("Retard", None),
    ]
    # Le plan peut commencer par l'autre etape : c'est elle, et elle seule.
    assert followed([*steps, late], (steps[1], 60)) == [
        ("Étape 2", "Prévu à 15 h."),
        ("Retard", None),
    ]
    assert followed([*steps, late]) == [("Retard", None), ("Étape 1", None)]


def test_the_hour_says_the_day_and_what_comes_before() -> None:
    def lesson(title: str, start: int, end: int) -> AgendaView:
        a, b = NOW + timedelta(minutes=start), NOW + timedelta(minutes=end)
        return AgendaView(uuid.uuid4(), title, None, a, b, None, None, "calendars")

    work = task("TP")
    agenda = (lesson("Matin", -120, -10), lesson("Algèbre", 0, 60), lesson("Physique", 30, 75))
    assert followed([work], (work, 105), agenda=agenda) == [
        ("TP", "Prévu à 15 h 45, après « Physique ».")
    ]
    assert followed([work], (work, 135), agenda=agenda) == [("TP", "Prévu à 16 h 15.")]
    # « Matin » est deja fini : ce n'est pas lui qu'on attend.
    assert followed([work], (work, 40), agenda=agenda[:1]) == [("TP", "Prévu à 14 h 40.")]
    assert followed([work], (work, 20 * 60)) == [("TP", "Prévu demain à 10 h.")]
    assert followed([work], (work, 44 * 60)) == [
        ("TP", "Prévu le mercredi 25 novembre 2026 à 10 h.")
    ]


def test_an_exam_of_the_day_counts_what_is_left_after_homework() -> None:
    """Une heure reste sur huit : pas critique. Et meme critique, le devoir du jour passe devant :
    il se rend, l'examen se passe (D-AQ)."""
    exam = {"spread_from": TODAY, "subtasks": 8}
    [alone] = ranked(task("Partiel", 0, 480, **exam, open_subtasks=1, open_minutes=60))
    assert (alone.urgency.level, alone.urgency.minutes) == ("high", 60)
    heavy = task(
        "Partiel", 0, 480, spread_from=TODAY, subtasks=8, open_subtasks=8, open_minutes=480
    )
    found = ranked(heavy, task("DM", 0, 30))
    assert [(s.task.title, s.urgency.level) for s in found] == [
        ("DM", "high"),
        ("Partiel", "critical"),
    ]
