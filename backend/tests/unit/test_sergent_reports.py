"""Rapports du Sergent (PR 50, D-AD) : des regles, chaque fait avec sa source, aucune question.

Reperes : mercredi 18 novembre 2026 a Ankara (UTC+3), comme les tests du planificateur dont
on reprend les aides. La vue du jour est construite sans base : plan_day est pur.
"""

import dataclasses
import re
from datetime import date, datetime, timedelta

import pytest
from test_planner import ANKARA, DAY, all_day, at, event, frame, task

from lorakus.core.agents.contract import MAX_REPORT_CHARS, SpecialistReport
from lorakus.core.planning.days import DayFrame, day_off
from lorakus.core.planning.planner import plan_day, work_window
from lorakus.core.planning.proposal import choose, explain, warn
from lorakus.core.planning.service import AgendaView, TaskView
from lorakus.core.planning.today import TodayView, upcoming_tasks
from lorakus_modules.focus.reports import (
    AGENDA_SOURCE,
    FRAME_SOURCE,
    PLAN_SOURCE,
    TASKS_SOURCE,
    day_report,
    deadlines_report,
    task_source,
)

NOW = at(13, 0)


def view(
    tasks: list[TaskView],
    agenda: list[AgendaView] | None = None,
    day_frame: DayFrame | None = None,
    now: datetime = NOW,
) -> TodayView:
    """Comme read_day : le cadre donne, sinon celui que Lorakus propose."""
    agenda = agenda or []
    over = day_frame is not None and not day_frame.off and work_window(now, day_frame) is None
    proposal = following = None
    if day_frame is None or over:
        proposal = choose(now, DAY, ANKARA, agenda, tasks, finished=over)
        day_frame = proposal.frame or day_frame
        if proposal.frame is None:
            later = choose(now, DAY + timedelta(days=1), ANKARA, agenda, tasks).frame
            following = plan_day(now, later, agenda, tasks)
    plan = plan_day(now, day_frame, agenda, tasks)
    return TodayView(
        day=DAY,
        timezone="Europe/Istanbul",
        now=now,
        agenda=tuple(agenda),
        plan=plan,
        tasks={str(t.id): t for t in tasks},
        overdue=tuple(t for t in tasks if t.due_on is not None and t.due_on < DAY),
        upcoming=upcoming_tasks(tasks, DAY),
        note=explain(proposal, following, tasks, ANKARA, plan),
        warning=warn(plan, DAY, DAY, ANKARA, agenda, None),
        following=following,
    )


def facts(report: SpecialistReport) -> list[tuple[str, str, str, bool]]:
    return [(f.label, f.value, f.source, f.measured) for f in report.facts]


def academic(title: str, due: date | None, minutes: int | None = None) -> TaskView:
    return dataclasses.replace(
        task(title, due=due, minutes=minutes), owner_module="academic", owner_ref="x"
    )


TP = academic("Machine Learning : TP 2", date(2026, 11, 20), 180)
LATE = task("Rapport de stage", due=date(2026, 11, 16), minutes=60)
DM = task("DM d'algo", due=date(2026, 11, 19), minutes=None)  # sans duree


# ------------------------------------------------------------ journee
def test_without_a_frame_a_plan_is_proposed_and_nothing_is_asked() -> None:
    report = day_report(view([TP, LATE, DM], [event((15, 0), (17, 0), "CENG 499")]))
    assert report.status == "ok"
    assert report.summary == (
        "Aucun rendu prévu aujourd'hui. "
        "Lorakus te propose de 13 h 30 à 21 h 30, en commençant par « Rapport de stage ». "
        "Tâches : 1 en retard, 1 de durée supposée."
    )
    assert report.clarification is None
    assert facts(report)[:8] == [
        (
            "En retard",
            "Rapport de stage (lundi 16 novembre, il y a 2 jours)",
            "Tâche « Rapport de stage »",
            True,
        ),
        (
            "Bientôt",
            "Machine Learning : TP 2 (vendredi 20 novembre, dans 2 jours) ; "
            "DM d'algo (jeudi 19 novembre, demain)",
            TASKS_SOURCE,
            True,
        ),
        (
            "Ta journée",
            "proposé par Lorakus, pas encore confirmé : travail de 13:30 à 21:30, "
            "pauses : 19:30 - 20:30",
            PLAN_SOURCE,
            False,
        ),
        ("13:30 - 14:30", "travailler sur Rapport de stage", PLAN_SOURCE, False),
        ("15:00 - 17:00", "CENG 499", "Agenda (calendrier importé)", True),
        ("17:00 - 18:00", "travailler sur DM d'algo", PLAN_SOURCE, False),
        ("18:15 - 19:15", "travailler sur Machine Learning : TP 2", PLAN_SOURCE, False),
        ("20:30 - 21:30", "travailler sur Machine Learning : TP 2", PLAN_SOURCE, False),
    ]
    assert report.confidence is not None and report.confidence.level == 1.0


def test_the_card_of_the_plan_takes_no_room_from_what_the_model_reads() -> None:
    today = view([TP, LATE, DM], [event((15, 0), (17, 0), "CENG 499")])
    pause = {"kind": "repas", "start": "19:30", "end": "20:30"}
    card = {"day": "aujourd_hui", "start": "13:30", "end": "21:30", "breaks": [pause] * 6}
    report = day_report(today, card)
    [action] = report.suggested_actions
    assert (action.tool, action.arguments) == ("assistant.set_day", card)
    assert report.model_copy(update={"suggested_actions": []}) == day_report(today)


def test_late_tasks_are_named_or_counted_in_one_fact_before_the_hours() -> None:
    """Places a la fin, ils etaient coupes d'un rapport plein : « 1 en retard », sans dire quoi."""
    late = [task(f"Retard {n}", due=date(2026, 11, 10 + n), minutes=30) for n in range(5)]
    report = day_report(view(late, day_frame=frame((13, 0), (13, 30))))
    assert [f.label for f in report.facts[:2]] == ["En retard", "Ta journée"]
    assert report.facts[0].value == (
        "Retard 0 (mardi 10 novembre, il y a 8 jours) ; "
        "Retard 1 (mercredi 11 novembre, il y a 7 jours) ; "
        "Retard 2 (jeudi 12 novembre, il y a 6 jours) ; et 2 autres"
    )
    assert "Tâches : 5 en retard," in report.summary


def test_late_at_night_the_report_gives_the_hours_of_tomorrow() -> None:
    report = day_report(view([TP], now=at(23, 0)))
    assert report.summary == (
        "Aucun rendu prévu aujourd'hui. Il est trop tard pour commencer aujourd'hui ; "
        "demain, commence à 10 h par « Machine Learning : TP 2 »."
    )
    assert facts(report)[1:] == [
        (
            "Demain",
            "proposé par Lorakus, pas encore confirmé : travail de 10:00 à 14:30",
            PLAN_SOURCE,
            False,
        )
    ]


def test_work_that_cannot_be_ready_comes_before_the_plan_with_what_to_do() -> None:
    work = [task("DM", due=DAY, minutes=600), task("Exposé", due=date(2026, 11, 19), minutes=900)]
    report = day_report(view(work, now=at(20, 0)))
    assert [f.label for f in report.facts[:5]] == [
        "Pour aujourd'hui, mercredi 18 novembre 2026",
        "Attention",
        "Quoi faire",
        "Bientôt",
        "Ta journée",
    ]
    assert report.facts[1].value == (
        "Le temps manque pour « DM », à rendre aujourd'hui (7 h de trop) ; "
        "« Exposé », à rendre demain (3 h 15 de trop)."
    )
    assert report.facts[2].value.startswith("Fais d'abord l'essentiel")


def test_nothing_to_do_proposes_nothing_and_asks_nothing() -> None:
    report = day_report(view([]))
    assert report.clarification is None
    assert report.facts == []
    assert report.summary == "Aucune tâche à faire : rien à proposer."


def test_the_plan_comes_with_hours_sources_and_what_is_estimated() -> None:
    day = frame((14, 0), (22, 0), breaks=(((19, 0), (19, 45)),))
    agenda = [event((15, 0), (16, 0), "CENG 499"), all_day("Anniversaire")]
    report = day_report(view([TP, LATE], agenda, day))

    assert report.status == "ok"
    assert report.summary == (
        "Aucun rendu prévu aujourd'hui. Plan proposé : 4 h de travail. Tâches : 1 en retard."
    )
    assert report.clarification is None  # tout a une duree : rien a demander
    assert facts(report) == [
        (
            "En retard",
            "Rapport de stage (lundi 16 novembre, il y a 2 jours)",
            "Tâche « Rapport de stage »",
            True,
        ),
        (
            "Bientôt",
            "Machine Learning : TP 2 (vendredi 20 novembre, dans 2 jours)",
            "Devoir ou examen « Machine Learning : TP 2 »",
            True,
        ),
        ("Toute la journée", "Anniversaire", AGENDA_SOURCE, True),
        ("Ta journée", "travail de 14:00 à 22:00, pauses : 19:00 - 19:45", FRAME_SOURCE, True),
        ("14:00 - 15:00", "travailler sur Rapport de stage", PLAN_SOURCE, False),
        ("15:00 - 16:00", "CENG 499", "Agenda (calendrier importé)", True),
        (
            "16:00 - 19:00",
            "travailler sur Machine Learning : TP 2, pauses comprises",
            PLAN_SOURCE,
            False,
        ),
        ("19:45 - 20:15", "travailler sur Machine Learning : TP 2", PLAN_SOURCE, False),
    ]


def test_assumed_durations_are_said_not_asked() -> None:
    later = task("Lecture", due=date(2026, 11, 24), minutes=None)
    report = day_report(view([later, DM, TP], day_frame=frame((14, 0), (22, 0))))
    assert report.clarification is None
    assert report.summary == (
        "Aucun rendu prévu aujourd'hui. "
        "Plan proposé : 5 h de travail. Tâches : 2 de durée supposée."
    )
    unknown = [f for f in facts(report) if f[0] == "Durée supposée (1 h)"]
    assert unknown == [("Durée supposée (1 h)", "DM d'algo ; Lecture", TASKS_SOURCE, True)]


def test_a_night_frame_says_when_hours_are_the_next_day() -> None:
    night = frame((21, 0), (2, 0))
    report = day_report(view([TP], day_frame=night, now=at(21, 0)))
    assert report.facts[1].value == "travail de 21:00 à 02:00 (le lendemain)"
    assert [f.label for f in report.facts[2:]] == [
        "21:00 - 00:30 (le lendemain)",
    ]


def test_a_day_off_and_a_finished_frame_ask_nothing() -> None:
    off = day_report(view([TP, DM], day_frame=day_off(DAY)))
    assert off.summary == (
        "Aucun rendu prévu aujourd'hui. "
        "Jour sans travail : rien n'est proposé. Tâches : 1 de durée supposée."
    )
    assert facts(off)[1] == ("Ta journée", "pas de travail aujourd'hui", FRAME_SOURCE, True)
    assert off.clarification is None
    over = day_report(view([TP, DM], day_frame=frame((8, 0), (12, 0))))  # il est 13 h
    assert over.summary == (
        "Aucun rendu prévu aujourd'hui. "
        "Ta plage de travail est finie ; demain, commence à 10 h par « DM d'algo ». "
        "Tâches : 1 de durée supposée."
    )
    assert over.clarification is None


def test_what_does_not_fit_is_counted_in_the_summary() -> None:
    big = task("Projet", due=date(2026, 11, 20), minutes=600)
    report = day_report(view([big], day_frame=frame((14, 0), (18, 0))))
    assert report.summary == (
        "Aucun rendu prévu aujourd'hui. "
        "Plan proposé : 3 h de travail. Tâches : 7 h sans place aujourd'hui."
    )


def test_an_empty_frame_says_there_is_nothing_to_place() -> None:
    report = day_report(view([], day_frame=frame((14, 0), (22, 0))))
    assert report.summary == "Rien à placer dans ta plage de travail."
    assert report.clarification is None


def test_a_crowded_day_is_cut_to_fit_and_says_so() -> None:
    tasks = [
        task(f"Tâche au titre assez long pour remplir le rapport numéro {n}", minutes=30)
        for n in range(12)
    ]
    agenda = [
        event((h, 0), (h, 30), f"Cours numéro {h} dans un amphithéâtre") for h in range(14, 20)
    ]
    crowded = view(tasks, agenda, frame((13, 0), (23, 0)))
    report = day_report(crowded)
    assert report.status == "partial"
    assert len(report.model_dump_json()) <= MAX_REPORT_CHARS
    dropped = 1 + len(crowded.plan.blocks) + len(agenda) - len(report.facts)
    assert dropped > 0
    assert report.summary.endswith(f"{dropped} autres éléments non détaillés.")
    # Les premiers faits sont gardes, dans l'ordre : le cadre d'abord.
    assert report.facts[0].label == "Ta journée"


def test_an_event_of_the_whole_day_is_said() -> None:
    """Un examen note dans le calendrier, sans heure : le rapport le taisait."""
    report = day_report(view([TP], [all_day("Partiel de maths")]))
    assert report.summary.startswith("Aucun rendu prévu aujourd'hui. ")
    assert ("Toute la journée", "Partiel de maths", AGENDA_SOURCE, True) in facts(report)
    many = day_report(view([TP], [all_day(f"Jour {n}") for n in range(5)]))
    assert [f.value for f in many.facts if f.label == "Toute la journée"] == [
        "Jour 0 ; Jour 1 ; Jour 2 ; et 2 autres"
    ]


def test_every_assumed_duration_is_named_or_counted() -> None:
    tasks = [task(f"{n} {'x' * 58}", due=date(2026, 11, 20), minutes=None) for n in range(6)]
    report = day_report(view(tasks, day_frame=frame((14, 0), (15, 0))))
    [assumed] = [f.value for f in report.facts if f.label == "Durée supposée (1 h)"]
    assert assumed.count(" ; ") == 3 and assumed.endswith(" ; et 3 autres")


def test_a_grouped_fact_that_is_cut_counts_all_it_held() -> None:
    from lorakus_modules.focus import reports

    lines = reports._grouped("En retard", [LATE, TP, DM], lambda t: t.title, most=1)
    full = [reports._Line(lines[0].fact.model_copy(update={"value": "x"}))] * 10
    report = reports._fit(lambda n: f"{n} en moins.", [*full, *lines], at(13, 0))
    assert (len(report.facts), report.summary) == (10, "3 en moins.")


def test_a_late_step_is_not_said_besides_its_task() -> None:
    whole = task("Mémoire", due=date(2026, 11, 16), subtasks=2, open_subtasks=2)
    steps = [task(f"Étape {n}", due=whole.due_on, parent=whole.id, number=n) for n in (1, 2)]
    report = day_report(view([whole, *steps]))
    assert report.facts[0].value == "Mémoire (lundi 16 novembre, il y a 2 jours)"
    assert "Tâches : 1 en retard" in report.summary


@pytest.mark.parametrize(("tonight", "undated"), [(4, 4), (6, 2)])
def test_what_is_late_is_named_even_when_time_is_short(tonight: int, undated: int) -> None:
    long = "au titre d'une cinquantaine de caractères"
    tasks = [academic(f"Devoir {n} {long}", DAY) for n in range(tonight)]
    tasks += [academic(f"Exposé {n} {long}", None) for n in range(undated)]
    report = day_report(view([*tasks, LATE], now=at(18, 0)))
    assert [f.value for f in report.facts if f.label == "En retard"] == [
        "Rapport de stage (lundi 16 novembre, il y a 2 jours)"
    ]


def test_a_crowded_day_still_names_what_is_late() -> None:
    agenda = [
        event((h, 0), (h, 30), f"Cours numéro {h} dans un amphithéâtre") for h in range(8, 20)
    ]
    report = day_report(view([LATE, TP], agenda))
    assert report.status == "partial"
    assert report.facts[0].value == "Rapport de stage (lundi 16 novembre, il y a 2 jours)"


def test_a_two_sentence_proposal_still_fits_when_facts_are_dropped() -> None:
    """« Lorakus te propose… Une échéance… », les comptes et ce qui manque : trois phrases, la
    limite du contrat. Un rapport refuse ferait taire le Sergent."""
    tasks = [task(f"T{n}", due=DAY, minutes=None) for n in range(4)]
    agenda = [event((h, 0), (h, 30), f"Cours {h}") for h in range(8, 20)]
    report = day_report(view(tasks, agenda, now=at(20, 55)))
    assert report.status == "partial"
    assert report.summary.startswith("Pour aujourd'hui : « T0 » et 3 autres. Lorakus te propose ")
    assert " ; une échéance est trop proche pour attendre. Tâches : 4 de durée" in report.summary
    assert re.search(r" ; \d+ autres éléments non détaillés\.$", report.summary)


@pytest.mark.parametrize("title", ["Lire chap. 4", "Quoi ? Où ! Etc.", "Lire « A. B. » p. 3"])
def test_a_title_with_dots_does_not_break_the_report(title: str) -> None:
    late = task(title, due=date(2026, 11, 16), minutes=None)
    report = day_report(view([late], now=at(23, 0)))
    assert report.status == "ok"
    assert " ; demain, commence à 10 h par « " in report.summary


def test_one_dropped_fact_is_singular() -> None:
    from lorakus_modules.focus import reports

    assert reports._more(1) == " 1 autre élément non détaillé."
    assert reports._more(0) == ""


def test_long_titles_are_cut_and_module_tasks_say_where_they_come_from() -> None:
    project_task = dataclasses.replace(task("Lorakus : README"), owner_module="projects")
    assert task_source(project_task) == "Projet « Lorakus : README »"
    long = academic("Un intitulé de devoir vraiment très long " * 5, DAY + timedelta(days=1))
    assert task_source(long).startswith("Devoir ou examen « Un intitulé")
    assert len(task_source(long)) <= 120
    report = day_report(view([long]))
    fact = report.facts[-1]
    assert fact.label == "Durée supposée (1 h)"
    assert fact.value.endswith("…") and len(fact.value) <= 200


# ----------------------------------------------------------- echeances
def test_deadlines_list_homework_then_what_is_late_then_the_week() -> None:
    far = task("Plus tard", due=DAY + timedelta(days=9), minutes=30)
    report = deadlines_report(view([far, DM, TP, LATE]))
    assert report.summary == "2 échéances d'ici une semaine, 1 en retard."
    assert facts(report) == [
        (
            "Devoirs et examens",
            "Machine Learning : TP 2 (vendredi 20 novembre, dans 2 jours, 3 h de travail)",
            "Devoir ou examen « Machine Learning : TP 2 »",
            True,
        ),
        (
            "En retard",
            "Rapport de stage (lundi 16 novembre, il y a 2 jours, 1 h de travail)",
            "Tâche « Rapport de stage »",
            True,
        ),
        (
            "Autres échéances de la semaine",
            "DM d'algo (jeudi 19 novembre, demain)",
            "Tâche « DM d'algo »",
            True,
        ),
    ]
    assert report.clarification is None


def test_no_deadline_is_said_plainly() -> None:
    report = deadlines_report(view([task("Sans date", due=None)]))
    assert report.summary == "Aucune échéance d'ici une semaine, rien en retard."
    assert report.facts == []
    only_late = deadlines_report(view([LATE]))
    assert only_late.summary == "Aucune échéance d'ici une semaine, 1 en retard."
    one = deadlines_report(view([DM]))
    assert one.summary == "1 échéance d'ici une semaine, rien en retard."


def test_many_deadlines_are_cut_to_fit() -> None:
    tasks = [
        task(f"Devoir au titre plutôt long numéro {n}", due=DAY + timedelta(days=n % 7), minutes=60)
        for n in range(15)
    ]
    report = deadlines_report(view(tasks))
    assert report.summary.startswith("Pour aujourd'hui : « Devoir au titre plutôt long numéro 0 »")
    assert "15 échéances d'ici une semaine, rien en retard." in report.summary
    assert report.facts[-1].value.endswith(" ; et 8 autres")
    assert len(report.model_dump_json()) <= MAX_REPORT_CHARS


def test_reports_use_the_account_timezone() -> None:
    paris = dataclasses.replace(
        view([TP], day_frame=frame((14, 0), (22, 0))), timezone="Europe/Paris"
    )
    report = day_report(paris)
    # 14:00 a Ankara = 12:00 a Paris
    assert report.facts[1].value.startswith("travail de 12:00 à 20:00")
