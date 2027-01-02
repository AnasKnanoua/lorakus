"""Les seances de revision, jour par jour (D-AQ) : les jours exacts, jusqu'a la veille.

Un jour se compte avant l'examen : 1 est la veille, 0 le jour meme.
"""

from collections.abc import Collection, Mapping
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from test_planner import frame, task

from lorakus.core.planning.planner import candidates, plan_day
from lorakus.core.planning.service import TaskView
from lorakus.core.planning.spread import first_day, share, slots, steps_for
from lorakus_modules.academic.sessions import minutes_of, titles_of

EXAM = date(2026, 12, 1)
DAY = date(2026, 11, 18)


def proposed(
    count: int, told: int, skip: Collection[int] = (), more: Mapping[int, int] | None = None
) -> dict[int, int]:
    """Ce que Lorakus propose chaque jour, pour un examen annonce `told` jours avant. Tout est
    fait le jour dit, sauf les jours de `skip` ; `more` : des seances faites en plus."""
    extra = more or {}
    first, done = first_day(EXAM, count, 0, EXAM - timedelta(days=told)), 0
    found: dict[int, int] = {}
    for before in range(told, -3, -1):
        part = share(first, EXAM, count, done, EXAM - timedelta(days=before))
        if part:
            found[before] = part
        done += extra.get(before, 0) + (0 if before in skip else part)
    return found


@pytest.mark.parametrize("told", [16, 30, 200])
@pytest.mark.parametrize(
    ("count", "days"),
    [(1, [1]), (2, [3, 1]), (4, [7, 5, 3, 1]), (8, [15, 13, 11, 9, 7, 5, 3, 1])],
)
def test_one_every_two_days_and_the_last_on_the_eve(count: int, days: list[int], told: int) -> None:
    assert proposed(count, told) == dict.fromkeys(days, 1)


@pytest.mark.parametrize(
    ("count", "told", "days"),
    [
        (2, 2, {2: 1, 1: 1}),
        (2, 1, {1: 2}),
        (4, 5, {4: 1, 3: 1, 2: 1, 1: 1}),
        (4, 3, {3: 1, 2: 1, 1: 2}),
        (4, 1, {1: 4}),
        (8, 7, {7: 1, 6: 1, 5: 1, 4: 1, 3: 1, 2: 1, 1: 2}),
        (8, 3, {3: 2, 2: 3, 1: 3}),
        (4, 0, {0: 1}),  # le jour meme : une seule, pour relire
    ],
)
def test_told_too_late_the_rest_is_tighter(count: int, told: int, days: dict[int, int]) -> None:
    assert proposed(count, told) == days


@pytest.mark.parametrize(
    ("count", "skip", "days"),
    [
        (2, [3], {3: 1, 2: 1, 1: 1}),
        (4, [7], {7: 1, 6: 1, 5: 1, 3: 1, 1: 1}),  # le lendemain, puis les jours prevus
        (4, [3], {7: 1, 5: 1, 3: 1, 2: 1, 1: 1}),
        (8, [9], {15: 1, 13: 1, 11: 1, 9: 1, 8: 1, 7: 1, 5: 1, 3: 1, 1: 1}),
        (4, [1], {7: 1, 5: 1, 3: 1, 1: 1, 0: 1}),  # la veille manquee : une, le jour meme
        # Une semaine sans rien : le retard se partage, aucune journee ne prend tout.
        (8, range(5, 16), {**dict.fromkeys(range(8, 16), 1), **dict.fromkeys(range(1, 8), 2)}),
    ],
)
def test_a_missed_one_comes_back_the_next_day(
    count: int, skip: Collection[int], days: dict[int, int]
) -> None:
    assert proposed(count, 30, skip) == days


@pytest.mark.parametrize(
    ("count", "more", "days"),
    [
        (2, {10: 1}, {1: 1}),
        (4, {10: 1}, {5: 1, 3: 1, 1: 1}),  # avant le debut : la premiere n'est plus a faire
        (4, {7: 1}, {7: 1, 3: 1, 1: 1}),  # deux le meme jour : la suivante saute
        (8, {15: 2}, {15: 1, 9: 1, 7: 1, 5: 1, 3: 1, 1: 1}),
        (4, {20: 3}, {1: 1}),  # jamais la derniere
        (4, {20: 4}, {}),
    ],
)
def test_one_done_early_removes_the_next_never_the_last(
    count: int, more: dict[int, int], days: dict[int, int]
) -> None:
    assert proposed(count, 30, more=more) == days


def test_a_new_date_keeps_what_is_done() -> None:
    def left(due: date, done: int, today: date) -> list[int]:
        first = first_day(due, 4, done, today)
        days = [today + timedelta(days=n) for n in range((due - today).days + 1)]
        found: list[int] = []
        for day in days:
            part = share(first, due, 4, done, day)
            found += [(due - day).days] * part
            done += part
        return found

    assert left(EXAM, 2, EXAM - timedelta(days=12)) == [3, 1]  # repousse
    assert left(EXAM, 2, EXAM - timedelta(days=2)) == [2, 1]  # avance : une aujourd'hui
    assert left(EXAM, 4, EXAM - timedelta(days=2)) == []


def test_every_session_has_its_day_before_the_exam() -> None:
    for count in range(1, 21):
        for told in range(1, 60):
            days = slots(first_day(EXAM, count, 0, EXAM - timedelta(days=told)), EXAM, count)
            assert days == sorted(days) and len(days) == count
            assert days[-1] == EXAM - timedelta(days=1)
            assert days[0] >= EXAM - timedelta(days=told)
            assert sum(proposed(count, told).values()) == count


# ------------------------------------------------------------- dans le plan
def exam(title: str, due: date, count: int = 4, done: int = 0) -> list[TaskView]:
    whole = replace(
        task(title, due=due, subtasks=count, open_subtasks=count - done),
        spread_from=first_day(due, count, 0, DAY - timedelta(days=30)),
    )
    return [
        whole,
        *(
            replace(task(f"{title} {n}", parent=whole.id), step_number=n)
            for n in range(done + 1, count + 1)
        ),
    ]


def chosen(tasks: list[TaskView], day: date | None = DAY) -> list[str]:
    return [c.task.title for c in candidates(tasks, day)]


def test_the_plan_only_takes_the_sessions_of_the_day() -> None:
    assert chosen(exam("E", DAY + timedelta(days=7))) == ["E 1"]
    assert chosen(exam("E", DAY + timedelta(days=6), done=1)) == []
    assert chosen(exam("E", DAY + timedelta(days=5), done=1)) == ["E 2"]
    assert chosen(exam("E", DAY + timedelta(days=30))) == []
    assert chosen(exam("E", DAY - timedelta(days=1), done=2)) == []  # passe
    assert chosen(exam("E", DAY + timedelta(days=30)), None) == ["E 1"]  # aucun jour en vue


def test_a_step_with_its_own_date_keeps_it() -> None:
    whole, first, *others = exam("E", DAY + timedelta(days=30))
    dated = replace(task("Fiche", parent=whole.id, due=DAY), step_number=9)
    assert steps_for(whole, [first, *others, dated], DAY) == [dated]


def test_several_exams_the_same_week_after_what_is_due_today() -> None:
    """Une seance par examen et par jour ; ce qui est a rendre aujourd'hui reste devant."""
    exams = [exam(name, DAY + timedelta(days=n)) for name, n in (("A", 7), ("B", 5), ("C", 3))]
    exams[1] = exam("B", DAY + timedelta(days=5), done=1)
    exams[2] = exam("C", DAY + timedelta(days=3), done=2)
    late = task("Retard", due=DAY - timedelta(days=3), minutes=60)
    today = task("DM du soir", due=DAY, minutes=60)
    every = [*exams[0], *exams[1], *exams[2], late, today]
    assert chosen(every) == ["DM du soir", "Retard", "C 3", "B 2", "A 1"]


def test_old_tasks_never_take_the_whole_day_from_the_sessions() -> None:
    late = task("Retard", due=DAY - timedelta(days=3), minutes=600)
    tasks = [*exam("E", DAY + timedelta(days=7)), late]
    now = datetime(2026, 11, 18, 6, 0, tzinfo=UTC)
    plan = plan_day(now, frame((14, 0), (17, 0)), (), tasks)
    names = {t.id: t.title for t in tasks}
    assert names[plan.blocks[0].task_id] == "E 1"
    assert {names[b.task_id] for b in plan.blocks} == {"E 1", "Retard"}


def test_the_session_of_the_day_is_placed_whole() -> None:
    """Un retard qui laisse un quart d'heure ne reduit pas la seance a ce quart d'heure."""
    late = task("Retard", due=DAY - timedelta(days=3), minutes=120)
    tasks = [*exam("E", DAY + timedelta(days=7)), late]
    now = datetime(2026, 11, 18, 6, 0, tzinfo=UTC)
    plan = plan_day(now, frame((14, 0), (17, 0)), (), tasks)
    names = {t.id: t.title for t in tasks}
    placed = sum((b.end - b.start).seconds // 60 for b in plan.blocks if names[b.task_id] == "E 1")
    assert placed == 60


def test_a_step_without_a_rank_comes_last() -> None:
    whole, first, *others = exam("E", DAY + timedelta(days=7))
    loose = replace(task("Sans rang", parent=whole.id), step_number=None)
    assert steps_for(whole, [loose, *others, first], DAY) == [first]


# ------------------------------------------------------- combien de seances
@pytest.mark.parametrize(
    ("title", "count"),
    [
        ("Quiz 2", 2),
        ("Interro", 2),
        ("INTERROGATION écrite", 2),
        ("Contrôle", 4),
        ("DS de mécanique", 4),
        ("Examen", 4),
        ("Partiel", 8),
        ("Examen final", 8),
        ("Finance", 4),
        ("Impartial", 4),
        ("Impartielle", 4),
        ("Finalités", 4),
    ],
)
def test_the_usual_number(title: str, count: int) -> None:
    assert minutes_of(title, None) == [60] * count


@pytest.mark.parametrize(
    ("minutes", "wanted"),
    [
        (30, [30]),
        (60, [60]),
        (14, [14]),
        (74, [74]),
        (75, [60, 15]),
        (130, [65, 65]),
        (150, [60, 60, 30]),
        (1200, [60] * 20),
        (1210, [61] * 19 + [51]),
        (10080, [504] * 20),
    ],
)
def test_his_duration_comes_first(minutes: int, wanted: list[int]) -> None:
    assert minutes_of("Partiel", minutes) == wanted
    assert sum(wanted) == minutes


def test_a_title_says_its_rank_and_fits() -> None:
    assert titles_of("Maths : Partiel", 2) == [
        "Réviser Maths : Partiel (1 sur 2)",
        "Réviser Maths : Partiel (2 sur 2)",
    ]
    assert max(len(t) for t in titles_of("x" * 193, 20)) == 200
