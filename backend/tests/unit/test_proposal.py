"""Quand travailler, si l'utilisateur ne l'a pas dit (D-AD) : des regles pures, une a une,
puis ensemble sur des journees tirees au hasard.

Reperes : mercredi 18 novembre 2026 a Ankara (UTC+3), comme les tests du planificateur dont
on reprend les aides. `shown` : la plage proposee et les blocs, en heures locales.
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from test_planner import ANKARA, DAY, all_day, at, dice, event, task

from lorakus.core.planning.days import DayFrame, build_frame, day_off
from lorakus.core.planning.planner import candidates, plan_day, pressing
from lorakus.core.planning.proposal import (
    ADVICE,
    MEALS,
    NO_WISHES,
    Proposal,
    Wishes,
    choose,
    explain,
    free_until,
    warn,
)
from lorakus.core.planning.service import AgendaView, TaskView

TOMORROW = DAY + timedelta(days=1)
LATE = date(2026, 11, 10)


def on(day: date, start: tuple[int, int], end: tuple[int, int]) -> AgendaView:
    return AgendaView(
        uuid.uuid4(), "Cours", None, at(*start, day=day), at(*end, day=day), None, None, "calendars"
    )


def clock(moment: datetime | None, tz: ZoneInfo = ANKARA) -> str:
    assert moment is not None
    return f"{moment.astimezone(tz):%H:%M}"


def shown(
    now: datetime,
    tasks: list[TaskView],
    agenda: list[AgendaView] | None = None,
    wishes: Wishes = NO_WISHES,
    following: DayFrame | None = None,
    finished: bool = False,
    given: DayFrame | None = None,
    asked: bool = False,
) -> tuple[str, str, list[tuple[str, str, str]]]:
    """(raison, plage, blocs)."""
    agenda = agenda or []
    found = choose(
        now,
        DAY,
        ANKARA,
        agenda,
        tasks,
        wishes,
        following=following,
        given=given,
        finished=finished,
        asked=asked,
    )
    if found.frame is None:
        return found.reason, "", []
    assert found.frame.proposed
    titles = {t.id: t.title for t in tasks}
    plan = plan_day(now, found.frame, agenda, tasks)
    return (
        found.reason,
        f"{clock(found.frame.start)}-{clock(found.frame.end)}",
        [(titles[b.task_id], clock(b.start), clock(b.end)) for b in plan.blocks],
    )


# ---------------------------------------------------------------- les heures
def test_the_morning_starts_at_ten_and_ends_with_the_work() -> None:
    work = task("TP", due=date(2026, 11, 27), minutes=120)
    assert shown(at(6, 30), [work]) == (
        "usual",
        "10:00-12:15",
        [("TP", "10:00", "11:00"), ("TP", "11:15", "12:15")],
    )


def test_the_afternoon_starts_soon_with_time_to_get_ready() -> None:
    work = [task("TP", minutes=60)]
    assert shown(at(15, 5), work)[1] == "15:15-16:15"  # 10 minutes pile
    assert shown(at(15, 6), work)[1] == "15:30-16:30"  # moins de 10 minutes : quart suivant


def test_meals_stay_free() -> None:
    work = [task("TP", minutes=120)]
    assert shown(at(11, 20), work)[2] == [("TP", "11:30", "12:30"), ("TP", "13:30", "14:30")]
    assert shown(at(12, 40), work)[1].startswith("13:30")  # pendant le repas : apres
    assert shown(at(18, 20), work)[2] == [("TP", "18:30", "19:30"), ("TP", "20:30", "21:30")]


def test_free_until_follows_the_same_hours() -> None:
    """Lu par la proposition du temps libre (D-AK) : libre maintenant, et jusqu'a quand."""

    def until(hour: int, minute: int = 0, agenda: list[AgendaView] | None = None) -> str | None:
        found = free_until(at(hour, minute), DAY, ANKARA, agenda or [])
        return None if found is None else clock(found)

    assert [until(9, 59), until(10), until(12, 29), until(12, 30)] == [None, "12:30", "12:30", None]
    assert [until(13, 29), until(13, 30), until(19, 30)] == [None, "19:30", None]
    assert [until(20, 30), until(21), until(21, 1)] == ["22:00", "22:00", None]
    lesson = [event((15, 0), (16, 0))]
    assert [until(14, 59, lesson), until(15, 0, lesson)] == ["15:00", None]
    assert [until(16, 29, lesson), until(16, 30, lesson)] == [None, "19:30"]
    early = [event((8, 0), (9, 45))]  # fini avant 10 h : la demi-heure compte quand meme
    assert [until(10, 14, early), until(10, 15, early)] == [None, "12:30"]
    assert until(11, 0, [all_day()]) == "12:30"  # un jour ferie n'occupe rien
    assert free_until(at(10), TOMORROW, ANKARA, []) is None


def test_half_an_hour_of_rest_follows_a_class() -> None:
    work = [task("TP", minutes=60)]
    assert shown(at(9, 0), work, [event((9, 0), (15, 0))])[1] == "15:30-16:30"
    assert shown(at(15, 10), work, [event((9, 0), (15, 0))])[1] == "15:30-16:30"
    assert shown(at(15, 40), work, [event((9, 0), (15, 0))])[1] == "16:00-17:00"
    assert shown(at(9, 0), work, [all_day()])[1] == "10:00-11:00"  # un jour ferie n'occupe rien


def test_a_gap_too_short_is_skipped() -> None:
    classes = [event((9, 0), (14, 0)), event((14, 45), (16, 0))]  # 45 min moins 30 de repos
    assert shown(at(8, 0), [task("TP")], classes)[1] == "16:30-17:30"
    # Une tache de 15 minutes, elle, y tient.
    assert shown(at(8, 0), [task("Mail", minutes=15)], classes)[2] == [("Mail", "14:30", "14:45")]


def test_a_class_that_just_ended_still_gives_its_rest() -> None:
    assert shown(at(15, 1), [task("TP")], [event((13, 0), (15, 0))])[1] == "15:30-16:30"


@pytest.mark.parametrize(
    ("now", "reason"), [((20, 50), "usual"), ((20, 51), "late"), ((23, 0), "late")]
)
def test_nothing_starts_after_nine_in_the_evening(now: tuple[int, int], reason: str) -> None:
    assert shown(at(*now), [task("TP", due=date(2026, 11, 27))])[0] == reason


# ------------------------------------------------------- l'echeance l'impose
def test_late_at_night_only_a_deadline_brings_work() -> None:
    old = task("Vieux", due=LATE, minutes=60)
    exercise = task("Exo", due=TOMORROW, minutes=60)
    today = task("DM", due=DAY, minutes=None)
    assert shown(at(23, 0), [old]) == ("late", "", [])  # un retard attend demain matin
    assert shown(at(23, 0), [old, exercise]) == ("late", "", [])  # demain suffit
    # A rendre ce soir : ce soir, et ce travail seulement.
    assert shown(at(23, 0), [old, exercise, today]) == (
        "deadline",
        "23:15-00:00",
        [("DM", "23:15", "00:00")],
    )
    # Demain est plein : ce soir aussi.
    busy = [on(TOMORROW, (9, 0), (21, 45))]
    assert shown(at(22, 0), [old, exercise], busy) == (
        "deadline",
        "22:15-23:15",
        [("Exo", "22:15", "23:15")],
    )
    # Ce qui tient demain n'allonge pas la soiree : seul le devoir du jour presse.
    short = task("DM", due=DAY, minutes=30)
    assert shown(at(21, 45), [exercise, short])[1:] == ("22:00-22:30", [("DM", "22:00", "22:30")])
    # Il l'a dit lui-meme : pas de travail demain, ou deux heures le soir.
    assert shown(at(22, 0), [exercise], following=day_off(TOMORROW))[0] == "deadline"
    evening = build_frame(TOMORROW, ANKARA, time(18), time(20))
    assert shown(at(22, 0), [exercise], following=evening)[0] == "late"
    # Trop tard, meme pour une echeance.
    assert shown(at(23, 50), [today]) == ("late", "", [])


def test_a_full_agenda_waits_for_tomorrow_unless_something_is_due() -> None:
    full = [event((9, 0), (21, 30))]
    assert shown(at(8, 30), [task("TP", due=date(2026, 11, 27))], full) == ("full", "", [])
    # A rendre aujourd'hui : apres les cours, sans la demi-heure de repos.
    due = [task("DM", due=DAY, minutes=60)]
    assert shown(at(8, 30), due, full) == ("deadline", "21:30-22:30", [("DM", "21:30", "22:30")])
    assert shown(at(6, 0), due, full)[1] == "08:00-09:00"  # ou avant eux, des 8 h


def test_what_is_due_today_is_never_lost_to_a_late_task() -> None:
    old = task("Vieux", due=LATE, minutes=600)
    homework = task("DM", due=DAY, minutes=60)
    assert shown(at(9, 0), [old, homework])[2][:2] == [
        ("DM", "10:00", "11:00"),
        ("Vieux", "11:15", "12:15"),
    ]
    # Meme quand tout tient : il est encore temps pour lui, plus pour le retard (2027-01-02).
    short = task("Vieux", due=LATE, minutes=60)
    assert [b[0] for b in shown(at(9, 0), [short, homework])[2]] == ["DM", "Vieux"]
    # Ce qui est a rendre demain ne passe devant un retard que si la place manque.
    tomorrow = task("TP", due=DAY + timedelta(days=1), minutes=60)
    assert [b[0] for b in shown(at(9, 0), [short, tomorrow])[2]] == ["Vieux", "TP"]


def test_the_frame_is_measured_with_the_order_of_the_plan() -> None:
    """La plage finit avec le dernier bloc : calculee dans un autre ordre, elle debordait."""
    tasks = [task("Vieux", due=LATE, minutes=45), task("DM", due=DAY, minutes=240)]
    _, hours, blocks = shown(at(9, 0), tasks)
    assert blocks[-1] == ("Vieux", "16:00", "16:45")
    assert hours == "10:00-16:45"


# ------------------------------------------------------------- la quantite
def test_almost_nothing_to_do_makes_a_short_day() -> None:
    assert shown(at(9, 0), [task("Mail", minutes=30)])[1] == "10:00-10:30"


def test_a_lot_to_do_fills_the_free_time_without_any_ceiling() -> None:
    """Demande d'Anas : « il faut pas qu'il se freine avec le 2 heures par jour »."""
    work = [task(f"T{n}", due=DAY + timedelta(days=n), minutes=180) for n in range(3, 8)]
    reason, hours, blocks = shown(at(9, 0), work)
    assert (reason, hours) == ("usual", "10:00-21:30")
    assert [(start, end) for _, start, end in blocks] == [
        ("10:00", "11:00"),
        ("11:15", "12:15"),
        ("13:30", "14:30"),
        ("14:45", "15:45"),
        ("16:00", "17:00"),
        ("17:15", "18:15"),
        ("18:30", "19:30"),
        ("20:30", "21:30"),
    ]
    # L'agenda, lui, compte : une journee de cours en laisse moins.
    classes = [event((9, 0), (12, 0)), event((14, 0), (17, 0))]
    assert shown(at(8, 0), work, classes)[1] == "13:30-22:00"


def test_twenty_late_tasks_never_take_the_place_of_a_close_deadline() -> None:
    late = [task(f"R{n}", due=LATE, minutes=60) for n in range(20)]
    exam = task("Exposé", due=TOMORROW, minutes=120)
    blocks = shown(at(9, 0), [*late, exam])[2]
    assert [title for title, _, _ in blocks[:2]] == ["Exposé", "Exposé"]
    # Puis les retards, autant que le temps libre le permet.
    assert len(blocks) == 8 and all(title.startswith("R") for title, _, _ in blocks[2:])
    # Plus loin, une echeance garde sa part du jour : 6 h en 4 jours, 1 h 30 aujourd'hui.
    project = task("Projet", due=DAY + timedelta(days=3), minutes=360)
    blocks = shown(at(9, 0), [*late, project])[2]
    assert [title for title, _, _ in blocks].count("Projet") == 2
    assert blocks[1] == ("Projet", "11:15", "11:45")


def test_a_deadline_lengthens_the_day_for_itself_only() -> None:
    classes = [event((9, 0), (20, 30))]
    late, due = task("Vieux", due=LATE, minutes=600), task("DM", due=DAY, minutes=120)
    assert shown(at(8, 30), [late, due], classes) == (
        "deadline",
        "20:30-22:45",
        [("DM", "20:30", "21:30"), ("DM", "21:45", "22:45")],
    )


@pytest.mark.parametrize("minutes", [65, 70, 130])
def test_the_last_minutes_of_a_task_are_kept(minutes: int) -> None:
    """Un dernier bloc de cinq minutes compte : ni perdu, ni annonce comme « de trop »."""
    work = [task("A", due=DAY, minutes=minutes), task("Mail", minutes=5)]
    found = choose(at(9, 0), DAY, ANKARA, [], work)
    plan = plan_day(at(9, 0), found.frame, [], work)
    assert (plan.planned_minutes, plan.leftovers) == (minutes + 5, ())
    assert warn(plan, DAY, DAY, ANKARA, [], None) is None


def test_projects_without_deadline_are_proposed_too() -> None:
    projects = [task("Site", minutes=180), task("Bot", minutes=None)]
    reason, hours, blocks = shown(at(13, 0), projects)
    assert (reason, hours) == ("usual", "13:30-18:15")
    assert [title for title, _, _ in blocks] == ["Bot", "Site", "Site", "Site"]


def test_what_is_already_done_never_stops_the_day() -> None:
    done = [task(f"Fini {n}", due=DAY, minutes=240, status="done") for n in range(4)]
    assert shown(at(18, 0), [*done, task("Suite", minutes=60)])[2] == [("Suite", "18:15", "19:15")]


def test_only_late_tasks_start_with_the_oldest() -> None:
    piles = [task(f"R{n}", due=LATE + timedelta(days=n), minutes=600) for n in range(5)]
    reason, hours, blocks = shown(at(15, 0), piles)
    assert (reason, hours) == ("usual", "15:15-21:30")
    assert {b[0] for b in blocks} == {"R0"}


# ------------------------------------------------ il le demande lui-meme
@pytest.mark.parametrize(
    ("now", "hours"),
    [
        ((23, 0), "23:15-01:30"),  # tard : trois heures devant lui, meme apres minuit
        ((20, 50), "21:00-00:00"),
        ((1, 0), "01:15-03:30"),  # la nuit : trois heures, pas toute la journee
        ((7, 0), "07:15-21:30"),  # debout tot : « pas avant 10 h » n'a plus de sens
    ],
)
def test_when_he_asks_he_is_available_now(now: tuple[int, int], hours: str) -> None:
    work = [task("TP", minutes=900)]
    assert shown(at(*now), work, asked=True)[1] == hours


def test_asking_about_tomorrow_does_not_start_it_now() -> None:
    found = choose(at(23, 0), TOMORROW, ANKARA, [], [task("TP", minutes=60)], asked=True)
    assert found.frame is not None and found.frame.start == at(10, day=TOMORROW)


def test_a_night_plan_stops_where_his_hours_of_tomorrow_begin() -> None:
    work = [task("TP", minutes=600)]
    early = build_frame(TOMORROW, ANKARA, time(0), time(6))
    assert shown(at(22, 30), work, asked=True, following=early)[1] == "22:45-23:45"
    assert shown(at(23, 50), work, asked=True, following=early)[0] == "late"


def test_late_at_night_tomorrow_is_only_the_other_choice() -> None:
    work = [task("TP", minutes=60)]
    assert shown(at(23, 0), work, asked=True)[:2] == ("night", "23:15-00:15")
    assert shown(at(15, 0), work, asked=True)[0] == "usual"
    # Une heure dite : il a choisi, rien a ajouter.
    assert shown(at(22, 0), work, wishes=Wishes(minutes=30), asked=True)[0] == "usual"
    # La page, elle, attend demain.
    assert shown(at(23, 0), work)[0] == "late"


def test_no_task_no_plan() -> None:
    assert shown(at(9, 0), []) == ("no_task", "", [])
    assert shown(at(9, 0), [task(status="done")]) == ("no_task", "", [])


def test_a_missing_duration_counts_for_one_hour() -> None:
    assert shown(at(9, 0), [task("DM", minutes=None)])[2] == [("DM", "10:00", "11:00")]


# ------------------------------------------------- ce qu'il dit l'emporte
@pytest.mark.parametrize(
    ("wishes", "hours"),
    [
        (Wishes(not_before=time(18)), "18:00-21:30"),  # le diner reste libre
        (Wishes(not_before=time(21, 30)), "21:30-00:30"),  # plus tard que nos 21 h et 22 h
        (Wishes(not_before=time(7)), "15:15-21:30"),  # deja passe : maintenant
        (Wishes(not_after=time(16)), "15:15-16:00"),
        (Wishes(not_after=time(1)), "15:15-01:00"),
        (Wishes(minutes=60), "15:15-16:15"),
        (Wishes(minutes=30), "15:15-15:45"),
        (Wishes(minutes=240), "15:15-21:00"),
        (Wishes(time(18), time(19), 30), "18:00-18:30"),
    ],
)
def test_what_the_owner_says_wins(wishes: Wishes, hours: str) -> None:
    assert shown(at(15, 0), [task("TP", minutes=600)], wishes=wishes)[1] == hours


def test_early_hours_are_his_to_ask() -> None:
    work = [task("TP", minutes=600)]
    assert shown(at(5, 0), work, wishes=Wishes(not_before=time(6)))[1] == "06:00-19:30"
    assert shown(at(5, 0), work, wishes=Wishes(not_after=time(9)))[1] == "08:00-09:00"
    # « Fini à 8 h » : le matin, jamais compris comme « jusqu'à minuit ».
    assert shown(at(5, 0), work, wishes=Wishes(not_after=time(8)))[1] == "06:00-08:00"
    assert shown(at(5, 0), work, wishes=Wishes(not_after=time(6, 15)))[0] == "full"


def test_impossible_hours_give_no_plan() -> None:
    work = [task("TP", minutes=60)]
    assert shown(at(15, 0), work, wishes=Wishes(not_after=time(14)))[0] == "full"
    assert shown(at(15, 0), work, wishes=Wishes(time(18), time(18, 15)))[0] == "full"


@pytest.mark.parametrize(
    ("wishes", "hours"),
    [
        (Wishes(minutes=60), "20:00-21:00"),  # « moins » : dans sa plage, pas à 15 h 15
        (Wishes(minutes=150), "20:00-23:15"),  # sa pause de 21 h à 21 h 30 aussi
        (Wishes(not_before=time(22)), "22:00-01:00"),  # l'autre borne reste la sienne
        (Wishes(not_before=time(0, 30)), "00:30-01:00"),  # sa nuit finit le lendemain
        (Wishes(not_after=time(0)), "20:00-23:45"),
        (Wishes(not_before=time(16), minutes=60), "16:00-17:00"),  # une heure dite rouvre
        (Wishes(not_after=time(18)), "15:15-17:30"),  # hors de sa plage : nouvelle proposition
    ],
)
def test_discussing_his_own_hours_keeps_the_rest_of_them(wishes: Wishes, hours: str) -> None:
    night = build_frame(DAY, ANKARA, time(20), time(1), [("break", time(21), time(21, 30))])
    work = [task("TP", minutes=600)]
    assert shown(at(15, 0), work, wishes=wishes, given=night)[:2] == ("usual", hours)


def test_longer_hours_stay_within_what_a_card_can_keep() -> None:
    night = build_frame(DAY, ANKARA, time(15), time(3))
    found = choose(
        at(5, 0),
        DAY,
        ANKARA,
        [],
        [task("TP", minutes=3000)],
        Wishes(not_before=time(6)),
        given=night,
    )
    assert found.frame is not None and found.frame.end is not None
    assert found.frame.start == at(6, 0)
    assert found.frame.end - at(6, 0) <= timedelta(hours=20)


def test_nothing_fits_in_his_own_hours() -> None:
    evening = build_frame(DAY, ANKARA, time(20), time(22))
    full = [event((19, 0), (23, 0))]
    work = [task("DM", due=DAY, minutes=60)]
    assert shown(at(15, 0), work, full, Wishes(minutes=60), given=evening)[0] == "full"


def test_a_deadline_never_overrides_what_he_said() -> None:
    due = [task("DM", due=DAY, minutes=300)]
    assert shown(at(15, 0), due, wishes=Wishes(minutes=60))[1] == "15:15-16:15"
    reason, hours, _ = shown(at(9, 0), due, wishes=Wishes(not_before=time(20, 30)))
    assert (reason, hours) == ("deadline", "20:30-00:00")
    assert shown(at(9, 0), due, wishes=Wishes(not_after=time(12)))[1] == "09:15-11:30"


# --------------------------------------------- sa plage est deja finie
def test_once_his_hours_are_over_only_todays_deadline_comes_back() -> None:
    other = task("TP", due=TOMORROW, minutes=60)
    assert shown(at(18, 0), [other], finished=True) == ("finished", "", [])
    due = task("DM", due=DAY, minutes=60)
    assert shown(at(18, 0), [other, due], finished=True)[2] == [("DM", "18:15", "19:15")]
    assert shown(at(23, 55), [due], finished=True)[0] == "finished"


# ---------------------------------------------------- changement d'heure
@pytest.mark.parametrize(
    ("day", "utc_start"),
    [
        (date(2026, 10, 24), 8),  # Paris, heure d'ete : 10 h = 8 h UTC
        (date(2026, 10, 25), 9),  # passage a l'heure d'hiver ce jour-la : 9 h UTC
        (date(2026, 3, 28), 9),
        (date(2026, 3, 29), 8),  # passage a l'heure d'ete ce jour-la
    ],
)
def test_hours_are_local_when_the_clocks_change(day: date, utc_start: int) -> None:
    paris = ZoneInfo("Europe/Paris")
    now = datetime(day.year, day.month, day.day, 0, 30, tzinfo=paris).astimezone(UTC)
    found = choose(now, day, paris, [], [task("TP", minutes=600)])
    assert found.frame is not None and found.frame.start is not None
    assert (found.frame.start.hour, clock(found.frame.end, paris)) == (utc_start, "21:30")
    late = datetime(day.year, day.month, day.day, 23, 0, tzinfo=paris).astimezone(UTC)
    pressed = choose(late, day, paris, [], [task("DM", due=day, minutes=60)])
    assert pressed.frame is not None and pressed.frame.end is not None
    assert pressed.frame.end - late == timedelta(hours=1)  # minuit, heure locale


# -------------------------------------------------------------- le texte
def test_the_note_says_what_and_why() -> None:
    work = [task("TP", minutes=60)]
    due = [task("DM", due=DAY)]

    def note(found: Proposal | None, following: DayFrame | None = None) -> str | None:
        later = None if following is None else plan_day(at(23, 0), following, [], work)
        mine = due if found is not None and found.reason == "deadline" else work
        plan = None if found is None else plan_day(at(12, 0), found.frame, [], mine)
        return explain(found, later, [*work, *due], ANKARA, plan)

    assert note(None) is None  # il a donne sa journee : rien a dire
    assert note(choose(at(15, 0), DAY, ANKARA, [], work)) == (
        "Lorakus te propose de 15 h 15 à 16 h 15, en commençant par « TP »."
    )
    assert note(choose(at(23, 0), DAY, ANKARA, [], work, asked=True)) == (
        "Lorakus te propose de 23 h 15 à 0 h 15, en commençant par « TP ». "
        "Demain est possible aussi."
    )
    assert note(choose(at(22, 0), DAY, ANKARA, [], due)) == (
        "Lorakus te propose de 22 h 15 à 23 h 15, en commençant par « DM ». "
        "Une échéance est trop proche pour attendre."
    )
    tomorrow = choose(at(23, 0), TOMORROW, ANKARA, [], work).frame
    assert note(Proposal(None, "late"), tomorrow) == (
        "Il est trop tard pour commencer aujourd'hui. Demain, commence à 10 h par « TP »."
    )
    assert note(Proposal(None, "full"), day_off(TOMORROW)) == (
        "Aucun moment libre assez long dans ces heures."
    )
    assert note(Proposal(None, "no_task")) == "Aucune tâche à faire : rien à proposer."
    assert note(Proposal(None, "finished")) == "Ta plage de travail est finie."


def test_work_that_cannot_be_ready_in_time_is_said() -> None:
    """Jamais tu : a rendre aujourd'hui ou demain, meme de 8 h a minuit."""

    def said(
        now: datetime,
        tasks: list[TaskView],
        agenda: list[AgendaView] | None = None,
        following: DayFrame | None = None,
        given: DayFrame | None = None,
        asked: bool = False,
    ) -> str:
        found = choose(now, DAY, ANKARA, agenda or [], tasks, following=following, asked=asked)
        frame = given or found.frame
        plan = plan_day(now, frame, agenda or [], tasks)
        return warn(plan, DAY, DAY, ANKARA, agenda or [], following) or ""

    advice = (
        "Fais d'abord l'essentiel, demande un délai, ou dis à Lorakus que tu peux travailler plus."
    )
    assert said(at(22, 0), [task("DM", due=DAY, minutes=180)]) == (
        f"Le temps manque pour « DM », à rendre aujourd'hui (1 h 30 de trop). {advice}"
    )
    # Trop tard pour commencer quoi que ce soit : dit aussi.
    assert said(at(23, 50), [task("DM", due=DAY, minutes=60)]).startswith(
        "Le temps manque pour « DM », à rendre aujourd'hui (1 h de trop)."
    )
    # Demain, de 8 h a minuit, suffit : rien a dire. S'il ne travaille pas demain, si.
    talk = [task("Exposé", due=TOMORROW, minutes=360)]
    assert said(at(23, 0), talk) == ""
    assert "« Exposé », à rendre demain" in said(at(23, 0), talk, None, day_off(TOMORROW))
    full = [on(TOMORROW, (7, 0), (23, 0))]
    two = [*talk, task("Fiche", due=TOMORROW, minutes=600)]
    assert " et 1 autre, à rendre demain" in said(at(20, 0), two, full)
    # Demande a 1 h du matin : la journee entiere reste devant lui, sauf si c'est trop.
    assert said(at(1, 0), [task("DM", due=DAY, minutes=480)], asked=True) == ""
    assert "à rendre aujourd'hui" in said(at(1, 0), [task("DM", due=DAY, minutes=1200)], asked=True)
    # A 5 h 50, le plan finit apres 8 h : la journee reste devant lui aussi.
    assert said(at(5, 50), [task("DM", due=DAY, minutes=300)], asked=True) == ""
    # La meme nuit confirmee par sa carte : la meme reponse.
    night = build_frame(DAY, ANKARA, time(1, 15), time(3, 30))
    assert said(at(1, 0), [task("DM", due=DAY, minutes=300)], given=night) == ""
    # Ce qui est a rendre demain n'est pas oublie la nuit.
    assert "à rendre demain" in said(
        at(1, 0), [task("Mémoire", due=TOMORROW, minutes=2400)], asked=True
    )
    # Une echeance s'arrete a minuit, meme s'il travaille apres.
    assert said(at(23, 0), [task("DM", due=DAY, minutes=120)], asked=True).startswith(
        "Le temps manque pour « DM », à rendre aujourd'hui (1 h 15 de trop)."
    )
    # Deux longs titres : l'alerte tient dans un fait du rapport (200 caracteres).
    many = [task("M" * 90, due=d, minutes=3000) for d in (DAY, TOMORROW) for _ in range(9)]
    assert len(said(at(9, 0), many).removesuffix(ADVICE).rstrip()) <= 200
    # Un retard, ou une echeance plus loin, attend son jour ; un jour sans travail est son choix.
    assert said(at(23, 0), [task("R", due=LATE, minutes=900), task("T", minutes=900)]) == ""
    assert said(at(9, 0), [task("DM", due=DAY)], given=day_off(DAY)) == ""


# --------------------------------------------------------------- ensemble
@pytest.mark.parametrize("asked", [False, True])
@pytest.mark.parametrize("seed", range(80))
def test_every_proposal_respects_the_rules(seed: int, asked: bool) -> None:
    """Journees tirees au hasard (graine fixe) : les garanties tiennent toujours."""
    rng = dice(seed)
    agenda: list[AgendaView] = []
    for _ in range(rng.randint(0, 6)):
        start = at(7, 0) + timedelta(minutes=15 * rng.randint(0, 150))
        length = timedelta(minutes=5 * rng.randint(2, 40))
        agenda.append(AgendaView(uuid.uuid4(), "x", None, start, start + length, None, None, None))
    tasks = [
        task(
            str(n),
            due=rng.choice([None, DAY + timedelta(days=rng.randint(-5, 6))]),
            minutes=rng.choice([None, 10, 25, 50, 90, 200, 400]),
        )
        for n in range(rng.randint(1, 10))
    ]
    now = at(0, 0) + timedelta(minutes=rng.randint(0, 24 * 60 - 1), seconds=rng.randint(0, 59))

    found = choose(now, DAY, ANKARA, agenda, tasks, asked=asked)

    assert choose(now, DAY, ANKARA, agenda[::-1], tasks[::-1], asked=asked) == found
    if found.frame is None:
        assert found.reason in ("late", "full")
        return
    frame = found.frame
    assert frame.start is not None and frame.end is not None
    plan = plan_day(now, frame, agenda, tasks)
    assert plan.blocks and plan.blocks[0].start == frame.start  # commence par du travail
    assert frame.start >= now + timedelta(minutes=10)
    low, high = (8, 24) if found.reason == "deadline" else (10, 22)
    if not asked:
        assert at(low) <= frame.start and frame.end <= at(0) + timedelta(hours=high)
    last = plan.blocks[-1]
    assert frame.end == max(  # le dernier travail trouve par `choose` est bien dans le plan
        last.end, last.start + timedelta(minutes=15), frame.start + timedelta(minutes=30)
    )
    for block in plan.blocks:
        for meal_start, meal_end in MEALS:
            assert block.end <= at(meal_start.hour, meal_start.minute) or block.start >= at(
                meal_end.hour, meal_end.minute
            )
    if found.reason == "deadline":
        ordered = {c.task.id: c for c in candidates(tasks)}
        assert any(pressing(ordered[b.task_id], DAY) for b in plan.blocks)

    # Confirmer la carte (heures locales, a la minute) donne exactement le meme plan.
    def wall(moment: datetime) -> time:
        return moment.astimezone(ANKARA).time()

    kept = build_frame(
        frame.start.astimezone(ANKARA).date(),
        ANKARA,
        wall(frame.start),
        wall(frame.end),
        [(p.kind, wall(p.start), wall(p.end)) for p in frame.breaks],
    )
    assert (kept.start, kept.end, kept.breaks) == (frame.start, frame.end, frame.breaks)
    if kept.day != DAY:
        return  # commence apres minuit : la carte est celle du lendemain
    warned = [
        warn(plan_day(now, f, agenda, tasks), DAY, DAY, ANKARA, agenda, None) for f in (frame, kept)
    ]
    assert warned[0] == warned[1]
    assert plan_day(now, kept, agenda, tasks).blocks == plan.blocks
