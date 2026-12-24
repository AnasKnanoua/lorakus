"""Urgence calculee (ADR 0044) : des regles pures, horloge fixe."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from lorakus.core.planning.service import AgendaView
from lorakus.core.signals.urgency import ASSUMED_MINUTES, assess, current_event_end

NOW = datetime(2026, 12, 13, 14, 0, tzinfo=UTC)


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
