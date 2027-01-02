"""Un devoir du soir n'est jamais oublie (plainte d'Anas, 2027-01-02).

A « j'ai quoi a faire aujourd'hui », Lorakus parlait des projets, pas du devoir a rendre le soir
meme : il n'etait qu'un creneau du plan, coupe quand le rapport debordait. Ici, les rapports du
Sergent, construits sans base, avec les aides de test_sergent_reports.py.
"""

import dataclasses
import re
from datetime import date, timedelta

import pytest
from test_planner import DAY, at, event, frame, task
from test_sergent_reports import TP, academic, facts, view

from lorakus.core.agents.contract import SpecialistReport
from lorakus.core.planning.days import day_off
from lorakus.core.planning.service import AgendaView, TaskView
from lorakus_modules.focus.reports import TASKS_SOURCE, day_report, deadlines_report

TONIGHT = academic("Maths : DM 3", DAY)
OLD = [task(f"Vieux retard {n}", due=DAY - timedelta(days=3 + n)) for n in range(3)]
STEPS = [
    dataclasses.replace(task(f"Projet : étape {n}", minutes=60), owner_module="projects")
    for n in range(30)
]
CLASSES = [event((8, 0), (12, 0), "Cours A"), event((13, 0), (18, 0), "Cours B")]
HOURS = [(0, 20), (6, 0), (9, 0), (14, 0), (18, 30), (21, 0), (22, 30), (23, 20), (23, 50)]


def told(report: SpecialistReport) -> int:
    """Les taches nommees ou comptees dans les faits groupes, et celles que le resume compte."""
    total = 0
    for fact in report.facts:
        for part in fact.value.split(" ; "):
            rest = re.fullmatch(r"et (\d+) autres?", part)
            total += int(rest[1]) if rest else 1
    dropped = re.search(r"(\d+) autres? éléments? non détaillé", report.summary)
    return total + (int(dropped[1]) if dropped else 0)


@pytest.mark.parametrize("hour", HOURS)
@pytest.mark.parametrize("agenda", [[], CLASSES], ids=["libre", "cours"])
@pytest.mark.parametrize("others", [[], STEPS, [*OLD, *STEPS]], ids=["seul", "projets", "retards"])
def test_homework_due_tonight_is_always_said_first(
    hour: tuple[int, int], agenda: list[AgendaView], others: list[TaskView]
) -> None:
    report = day_report(view([*others, TONIGHT], agenda, now=at(*hour)))
    assert report.summary.startswith("Pour aujourd'hui : « Maths : DM 3 ». ")
    assert facts(report)[0] == (
        "Pour aujourd'hui, mercredi 18 novembre 2026",
        "Maths : DM 3",
        "Devoir ou examen « Maths : DM 3 »",
        True,
    )
    due = deadlines_report(view([*others, TONIGHT], agenda, now=at(*hour)))
    assert due.summary.startswith("Pour aujourd'hui : « Maths : DM 3 ». ")
    assert due.facts[0] == report.facts[0]


def test_homework_is_said_on_a_day_off_and_after_his_hours() -> None:
    for day_frame in (day_off(DAY), frame((8, 0), (12, 0))):
        report = day_report(view([TONIGHT, *OLD], day_frame=day_frame))
        assert report.summary.startswith("Pour aujourd'hui : « Maths : DM 3 ». ")
        assert report.facts[0].value == "Maths : DM 3"


@pytest.mark.parametrize("count", [1, 2, 5, 9, 40])
@pytest.mark.parametrize("length", [5, 70, 200])
@pytest.mark.parametrize("filler", ["é", '"'])  # un guillemet est double dans le JSON
def test_what_is_due_today_is_named_or_counted_never_lost(
    count: int, length: int, filler: str
) -> None:
    tasks = [academic(f"{n:02}{filler * (length - 2)}", DAY, minutes=300) for n in range(count)]
    report = day_report(view([*tasks, *OLD, *STEPS], CLASSES, now=at(19, 0)))
    named = [f for f in report.facts if f.label.startswith("Pour aujourd'hui")]
    assert named and named == list(report.facts[: len(named)])
    assert told(report.model_copy(update={"facts": named, "summary": ""})) == count
    opening = re.match(r"Pour aujourd'hui : « 00.*?»(?: et (\d+) autres?)?\. ", report.summary)
    assert opening is not None and int(opening[1] or 0) == count - 1
    if filler == "é":  # l'alerte du temps garde sa place, meme ce jour-la
        assert "Attention" in [f.label for f in report.facts]


def test_homework_comes_before_other_tasks_of_the_day() -> None:
    bread = task("Acheter du pain", due=DAY, minutes=10)
    report = day_report(view([bread, TONIGHT]))
    assert report.facts[0].value == "Maths : DM 3 ; Acheter du pain"
    assert report.facts[0].source == TASKS_SOURCE


def test_a_step_is_not_said_twice_with_its_task() -> None:
    whole = dataclasses.replace(TONIGHT, open_subtasks=2, subtasks=2)
    same = task("Étape 1", due=DAY, parent=whole.id)
    other = task("Étape du TP", due=DAY, parent=TP.id)
    report = day_report(view([whole, same, other, TP]))
    assert report.facts[0].value == "Maths : DM 3 ; Étape du TP"


def test_exams_are_said_two_weeks_before_and_without_limit_when_asked() -> None:
    near = academic("Réseaux : Partiel", DAY + timedelta(days=12))
    far = academic("Oral", date(2027, 2, 18))
    step = dataclasses.replace(STEPS[0], due_on=DAY + timedelta(days=12))
    soon = [f.value for f in day_report(view([far, near, step])).facts if f.label == "Bientôt"]
    assert soon == ["Réseaux : Partiel (lundi 30 novembre, dans 12 jours)"]
    report = deadlines_report(view([far, near, step]))
    assert report.summary == (
        "Aucune échéance d'ici une semaine, 2 devoirs ou examens plus tard, rien en retard."
    )
    assert report.facts[0].value == (
        "Réseaux : Partiel (lundi 30 novembre, dans 12 jours) ; "
        "Oral (jeudi 18 février, dans 92 jours)"
    )


def test_everything_in_the_deadlines_is_named_or_counted() -> None:
    late = [
        task(f"Retard au titre assez long {n}", due=DAY - timedelta(days=n + 1)) for n in range(9)
    ]
    exams = [academic(f"Examen {n} {'x' * 60}", DAY + timedelta(days=n + 1)) for n in range(20)]
    other = [task(f"Autre {n} {'y' * 60}", due=DAY + timedelta(days=n % 7 + 1)) for n in range(11)]
    report = deadlines_report(view([TONIGHT, *late, *exams, *other]))
    assert told(report) == 1 + 9 + 20 + 11


def test_a_finished_class_never_takes_the_place_of_the_plan() -> None:
    past = [event((h, 0), (h, 30), f"Cours {h}") for h in range(8, 18)]
    report = day_report(view([TONIGHT], past, now=at(18, 30)))
    labels = [f.label for f in report.facts]
    assert labels.index("18:45 - 19:30") < labels.index("08:00 - 08:30")


def test_after_midnight_in_a_working_night_both_dates_are_today() -> None:
    """Il travaille de 20 h a 3 h ; a 1 h, la journee en cours est celle de la veille, et le
    devoir du 19 est pourtant « pour aujourd'hui »."""
    tomorrow = DAY + timedelta(days=1)
    tasks = [*OLD, academic("DM du soir", tomorrow), academic("Réseaux : TP", DAY + timedelta(2))]
    night = frame((20, 0), (3, 0))
    for write in (day_report, deadlines_report):
        report = write(view(tasks, day_frame=night, now=at(1, 0, day=tomorrow)))
        assert report.summary.startswith("Pour aujourd'hui : « DM du soir ». ")
        assert (report.facts[0].label, report.facts[0].value) == (
            "Pour aujourd'hui",
            "DM du soir (jeudi 19 novembre)",
        )
        assert sum("DM du soir (" in fact.value for fact in report.facts) == 1  # dit une fois
        before = write(view(tasks, day_frame=night, now=at(23, 0)))
        assert "Pour aujourd'hui" not in before.summary


# ------------------------------------------------------------------ sans date (D-AP)
EXPOSE = academic("Chimie : Exposé", None)


@pytest.mark.parametrize("hour", HOURS)
@pytest.mark.parametrize("others", [[], [*OLD, *STEPS]], ids=["seul", "occupé"])
def test_homework_without_a_date_is_named_right_after_what_is_due_today(
    hour: tuple[int, int], others: list[TaskView]
) -> None:
    for build in (day_report, deadlines_report):
        report = build(view([*others, EXPOSE, TONIGHT], CLASSES, now=at(*hour)))
        assert report.facts[0].value == "Maths : DM 3"
        # Plus presse encore : ce qui est a rendre aujourd'hui ne tient plus, et quoi en faire.
        too_late = ("Attention", "Quoi faire")
        unknown = next(f for f in report.facts[1:] if f.label not in too_late)
        assert (unknown.label, unknown.value) == ("Date à préciser", "Chimie : Exposé")
        assert "1 devoir ou examen sans date" in report.summary


@pytest.mark.parametrize("count", [1, 2, 9, 40])
def test_every_homework_without_a_date_is_named_or_counted(count: int) -> None:
    tasks = [academic(f"Chimie : Devoir {n} {'é' * 90}", None) for n in range(count)]
    for build in (day_report, deadlines_report):
        report = build(view(tasks))
        [value] = [f.value for f in report.facts if f.label == "Date à préciser"]
        named = value.count("Chimie : Devoir")
        rest = re.search(r"et (\d+) autres?", value)
        assert named >= 1 and named + (int(rest[1]) if rest else 0) == count
        plural = "s" if count > 1 else ""
        assert f"{count} devoir{plural} ou examen{plural} sans date" in report.summary


def test_only_homework_is_asked_for_a_date() -> None:
    """Une tache personnelle, une etape de projet ou de devoir sans date n'a rien a preciser."""
    step = dataclasses.replace(academic("Lire l'énoncé", None), parent_id=TONIGHT.id)
    for build in (day_report, deadlines_report):
        report = build(view([task("Ranger", due=None), *STEPS, step, TONIGHT]))
        assert "Date à préciser" not in [f.label for f in report.facts]
        assert "sans date" not in report.summary
