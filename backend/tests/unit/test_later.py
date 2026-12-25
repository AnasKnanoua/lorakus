"""« Plus tard » : l'heure choisie (ADR 0044, D-Y). Regles pures, horloge fixe.

Repere : lundi 23 novembre 2026 a Ankara (UTC+3), un devoir a rendre jeudi 26.
"""

import random
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from lorakus.core.planning.days import build_frame, day_off
from lorakus.core.planning.service import AgendaView
from lorakus.core.signals.later import (
    AFTER_BREAK,
    AFTER_EVENT,
    FREE,
    MIN_DELAY,
    PRESSING,
    SHORT_DELAY,
    WORK,
    WORK_START,
    Later,
    choose,
    last_moment,
)
from lorakus.core.signals.verdict import critical_at

ANKARA = ZoneInfo("Europe/Istanbul")
MONDAY = date(2026, 11, 23)
THURSDAY = date(2026, 11, 26)
DUE_END = datetime(2026, 11, 27, tzinfo=ANKARA).astimezone(UTC)


def at(hour: int, minute: int = 0, day: date = MONDAY) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=ANKARA).astimezone(UTC)


def slot(start: datetime, end: datetime) -> AgendaView:
    return AgendaView(uuid.uuid4(), "Cours", None, start, end, None, None, "calendars")


def later(now: datetime, *agenda: AgendaView, estimate: int | None = 60, **more: Any) -> Any:
    values: dict[str, Any] = {"expires_at": DUE_END, "due_end": DUE_END, "frame": None, **more}
    return choose(now, estimate=estimate, agenda=agenda, **values)


def test_an_empty_agenda_gives_one_hour_later() -> None:
    assert later(at(10)) == Later(at(11), FREE)
    assert later(at(10, 2)) == Later(at(11, 5), FREE)  # une heure qui se lit


def test_a_class_is_left_alone_and_its_end_is_the_moment() -> None:
    assert later(at(10), slot(at(10, 30), at(17, 30))) == Later(at(17, 30), AFTER_EVENT)
    # Un cours fini avant l'heure minimale ne compte plus.
    assert later(at(10), slot(at(9), at(10, 40))) == Later(at(11), FREE)


def test_the_moment_must_be_long_enough_for_the_task() -> None:
    # 30 minutes libres a 11 h, puis cours jusqu'a 14 h.
    morning = (slot(at(9), at(11)), slot(at(11, 30), at(14)))
    assert later(at(10), *morning, estimate=60) == Later(at(14), AFTER_EVENT)
    assert later(at(10), *morning, estimate=30) == Later(at(11), AFTER_EVENT)
    # Sans estimation : 1 h supposee. Un long travail se commence dans 1 h libre.
    assert later(at(10), *morning, estimate=None).at == at(14)
    hour = (slot(at(9), at(11)), slot(at(12), at(14)))
    assert later(at(10), *hour, estimate=300).at == at(11)
    # Sans tache (révision de 5 minutes) : un quart d'heure suffit.
    assert later(at(10), *morning, due_end=None, has_task=False).at == at(11)


def test_the_work_hours_he_gave_come_first() -> None:
    frame = build_frame(MONDAY, ANKARA, time(15), time(3), [("meal", time(19), time(20))])
    assert later(at(10), frame=frame) == Later(at(15), WORK_START)
    assert later(at(16), frame=frame) == Later(at(17), WORK)
    assert later(at(18), frame=frame) == Later(at(20), AFTER_BREAK)
    assert later(at(16), slot(at(16), at(18)), frame=frame) == Later(at(18), AFTER_EVENT)
    # Plus de place dans la plage, ou jour sans travail : le premier moment libre.
    short = build_frame(MONDAY, ANKARA, time(9), time(12))
    assert later(at(11, 30), frame=short) == Later(at(12, 30), FREE)
    assert later(at(10), frame=day_off(MONDAY)) == Later(at(11), FREE)


def test_never_so_late_that_the_work_cannot_be_finished() -> None:
    # Jeudi, 6 h de travail : au plus tard 15 h. Sa plage de 18 h serait trop tard.
    frame = build_frame(THURSDAY, ANKARA, time(18), time(23))
    found = later(at(9, 0, THURSDAY), estimate=360, frame=frame)
    assert found == Later(at(10, 0, THURSDAY), FREE)
    # A 14 h 30, une heure de plus serait trop : le delai descend.
    found = later(at(14, 30, THURSDAY), estimate=360)
    assert found == Later(at(14, 45, THURSDAY), PRESSING)


def test_when_time_is_short_a_small_moment_is_enough() -> None:
    # 22 h 30, 1 h de travail pour minuit : critique. Occupe jusqu'a 23 h.
    now = at(22, 30, THURSDAY)
    assert later(now, slot(at(22), at(23, 0, THURSDAY))) == Later(at(23, 0, THURSDAY), PRESSING)
    # Occupe jusqu'a la fin : mieux vaut pendant le creneau que jamais.
    busy = slot(at(22, 0, THURSDAY), DUE_END)
    assert later(now, busy) == Later(now + SHORT_DELAY, PRESSING)


def test_nothing_once_the_reminder_ends_before() -> None:
    assert later(at(23, 40, THURSDAY)) == Later(at(23, 55, THURSDAY), PRESSING)
    assert later(at(23, 41, THURSDAY)) is None


def test_an_overdue_task_has_no_time_limit_left() -> None:
    now = at(10, 0, date(2026, 11, 28))
    found = later(now, slot(now, now + timedelta(hours=5)), expires_at=now + timedelta(days=5))
    assert found == Later(now + timedelta(hours=5), AFTER_EVENT)


def test_two_promised_notifications_do_not_come_together() -> None:
    assert later(at(10), planned=(at(11),)) == Later(at(11, 15), FREE)
    assert later(at(10), planned=(at(11, 10), at(10, 55))) == Later(at(11, 25), FREE)
    assert later(at(10), planned=(at(11, 15),)) == Later(at(11), FREE)


@pytest.mark.parametrize("seed", range(300))
def test_any_day_keeps_the_rules(seed: int) -> None:
    """Agendas, durees et instants au hasard : les promesses de la regle tiennent toujours."""
    rng = random.Random(seed)  # noqa: S311
    now = at(0) + timedelta(minutes=rng.randrange(0, 4 * 24 * 60 - 1))
    agenda: list[AgendaView] = []
    for _ in range(rng.randrange(0, 12)):
        start = at(0) + timedelta(minutes=5 * rng.randrange(0, 4 * 24 * 12))
        agenda.append(slot(start, start + timedelta(minutes=5 * rng.randrange(3, 80))))
    estimate = rng.choice([None, 15, 45, 60, 180, 600])
    found = later(now, *agenda, estimate=estimate)
    if found is None:
        assert now + SHORT_DELAY > last_moment(DUE_END) - timedelta(minutes=5)
        return
    assert now + SHORT_DELAY <= found.at <= last_moment(DUE_END)
    if found.why != PRESSING:
        assert found.at >= now + MIN_DELAY
        assert not critical_at(found.at, DUE_END, estimate, agenda)
        assert all(not (e.starts_at <= found.at < e.ends_at) for e in agenda)  # type: ignore[operator]
        need = timedelta(minutes=min(estimate or 60, 60))
        assert all(not (found.at < e.starts_at < found.at + need) for e in agenda)  # type: ignore[operator]
    # Le meme calcul rend la meme heure, quel que soit l'ordre de l'agenda.
    rng.shuffle(agenda)
    assert later(now, *agenda, estimate=estimate) == found


def test_the_title_of_an_event_is_never_in_the_reason() -> None:
    event = replace(slot(at(10, 30), at(12)), title="Rendez-vous médical")
    assert "médical" not in later(at(10), event).why
