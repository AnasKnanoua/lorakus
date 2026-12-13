"""Eveil estime et urgence (ADR 0044) : des regles pures, horloge fixe."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from lorakus.core.planning.service import AgendaView
from lorakus.core.presence.rules import AWAKE_WINDOW, SLEEP_GRACE, Declaration, estimate
from lorakus.core.signals.urgency import ASSUMED_MINUTES, assess, current_event_end

NOW = datetime(2026, 12, 13, 14, 0, tzinfo=UTC)


# ---------------------------------------------------------------- eveil
def test_recent_activity_means_awake_whatever_the_hour() -> None:
    three_am = datetime(2026, 12, 13, 3, 0, tzinfo=UTC)  # nuit blanche active
    assert estimate(three_am, three_am - timedelta(minutes=20), None).state == "awake"
    assert estimate(NOW, NOW - AWAKE_WINDOW, None).state == "awake"


def test_a_long_silence_is_silent_even_in_the_afternoon() -> None:
    nap = estimate(NOW, NOW - AWAKE_WINDOW - timedelta(minutes=1), None)
    assert nap.state == "silent"
    assert nap.last_activity == NOW - AWAKE_WINDOW - timedelta(minutes=1)
    assert estimate(NOW, None, None).state == "silent"  # jamais vu : rien de suppose


def test_going_to_sleep_lasts_until_a_real_activity() -> None:
    slept = Declaration("asleep", NOW - timedelta(hours=6))
    assert estimate(NOW, None, slept).state == "asleep"
    # Une requete de l'application juste apres : pas un reveil.
    assert estimate(NOW, slept.at + SLEEP_GRACE, slept).state == "asleep"
    # Une activite plus tard : reveille.
    later = slept.at + SLEEP_GRACE + timedelta(minutes=1)
    assert estimate(later + timedelta(minutes=5), later, slept).state == "awake"


def test_saying_awake_counts_as_activity() -> None:
    woke = Declaration("awake", NOW - timedelta(minutes=10))
    found = estimate(NOW, NOW - timedelta(hours=9), woke)
    assert found.state == "awake"
    assert found.last_activity == woke.at
    assert estimate(NOW + AWAKE_WINDOW + timedelta(minutes=11), None, woke).state == "silent"


# ---------------------------------------------------------------- urgence
def slot(start: datetime, minutes: int) -> AgendaView:
    end = start + timedelta(minutes=minutes)
    return AgendaView(uuid.uuid4(), "Cours", None, start, end, None, None, "calendars")


def all_day() -> AgendaView:
    day = NOW.date()
    return AgendaView(uuid.uuid4(), "Examen", None, None, None, day, day + timedelta(days=1), None)


@pytest.mark.parametrize(
    ("hours_left", "estimate_minutes", "level"),
    [
        (100, 120, "normal"),
        (30, 120, "normal"),  # 30 h libres > 4 x 2 h, et plus de 24 h
        (23, 60, "high"),  # moins de 24 h
        (30, 480, "high"),  # 30 h libres < 4 x 8 h, a plus de 24 h
        (2, 120, "critical"),  # 2 h libres < 1,5 x 2 h
    ],
)
def test_urgency_tiers(hours_left: int, estimate_minutes: int, level: str) -> None:
    found = assess(NOW, NOW + timedelta(hours=hours_left), estimate_minutes, [])
    assert found.level == level
    assert found.free_minutes == hours_left * 60
    assert not found.assumed


def test_an_overdue_task_is_critical() -> None:
    found = assess(NOW, NOW, 30, [])
    assert (found.level, found.overdue, found.free_minutes) == ("critical", True, 0)


def test_an_unknown_duration_is_assumed_and_said() -> None:
    found = assess(NOW, NOW + timedelta(hours=100), None, [])
    assert (found.minutes, found.assumed) == (ASSUMED_MINUTES, True)


def test_agenda_slots_eat_free_time_but_whole_days_do_not() -> None:
    due = NOW + timedelta(hours=5)
    busy = [slot(NOW + timedelta(hours=1), 120), slot(NOW + timedelta(hours=2), 120), all_day()]
    found = assess(NOW, due, 60, busy)
    assert found.free_minutes == 5 * 60 - 180  # deux cours qui se chevauchent : 3 h, une fois
    assert found.level == "high"
    tight = assess(NOW, due, 90, busy)  # 2 h libres < 1,5 x 1 h 30
    assert tight.level == "critical"


def test_current_event_end() -> None:
    assert current_event_end([slot(NOW - timedelta(minutes=30), 60)], NOW) == NOW + timedelta(
        minutes=30
    )
    assert current_event_end([slot(NOW, 60), slot(NOW - timedelta(hours=1), 180)], NOW) == (
        NOW + timedelta(hours=2)
    )
    assert current_event_end([slot(NOW + timedelta(minutes=1), 60), all_day()], NOW) is None
    assert current_event_end([slot(NOW - timedelta(hours=1), 60)], NOW) is None  # fini


def test_an_activity_dated_in_the_future_proves_nothing() -> None:
    # Horloges decalees ou donnees fausses : au-dela d'une minute, ignoree.
    assert estimate(NOW, NOW + timedelta(seconds=30), None).state == "awake"
    assert estimate(NOW, NOW + timedelta(hours=2), None).state == "silent"
    slept = Declaration("asleep", NOW + timedelta(hours=2))
    assert estimate(NOW, NOW - timedelta(minutes=5), slept).state == "awake"
