"""Verdict d'une reponse a un rappel (PR 61) : des regles pures, horloge fixe.

Repere : lundi 23 novembre 2026 a Ankara (UTC+3), un devoir a rendre jeudi 26 (fin du jour :
vendredi 27 a 0 h, heure d'Ankara).
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from lorakus.core.account.clock import local_instant
from lorakus.core.planning.service import AgendaView
from lorakus.core.signals.postpone import Comeback
from lorakus.core.signals.urgency import NORMAL, assess
from lorakus.core.signals.verdict import Verdict, judge, latest_start
from lorakus.core.telegram.understand import (
    MEANING,
    _reply_ok,  # pyright: ignore[reportPrivateUsage]
    fixed_reply,
)
from lorakus_modules.assistant.reminder_tools import SAY

ANKARA = ZoneInfo("Europe/Istanbul")
PARIS = ZoneInfo("Europe/Paris")
MONDAY = date(2026, 11, 23)
DUE_END = datetime(2026, 11, 27, tzinfo=ANKARA)  # fin de jeudi 26
EXPIRES = DUE_END
CHOSEN = timedelta(hours=3)  # l'heure choisie par Lorakus dans ces tests (later.py)


def at(hour: int, minute: int = 0, day: date = MONDAY) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=ANKARA).astimezone(UTC)


def slot(start: datetime, end: datetime) -> AgendaView:
    return AgendaView(uuid.uuid4(), "Cours", None, start, end, None, None, "calendars")


def verdict(
    intent: str,
    now: datetime,
    estimate: int | None,
    requested: datetime | None = None,
    agenda: tuple[AgendaView, ...] = (),
    due_end: datetime | None = DUE_END,
) -> Verdict:
    urgency = assess(now, due_end, estimate, agenda) if due_end is not None else NORMAL
    return judge(
        intent,  # type: ignore[arg-type]
        now,
        urgency,
        due_end,
        estimate,
        agenda,
        EXPIRES,
        requested,
        now + CHOSEN,
    )


def test_done_without_a_task_has_nothing_to_tick() -> None:
    """Revision du jour : « c'est fait » termine le rappel, sans tache a cocher."""
    found = judge("done", at(20), NORMAL, None, None, (), EXPIRES, None, None, has_task=False)
    assert found == Verdict("noted", "done_closed")
    said = fixed_reply(found, None, at(20), ANKARA, "https://app.lorakus.app")
    assert (
        said == "Bravo ! Le dernier rappel est terminé. Une tâche à cocher ? C'est dans Ma journée."
    )


def test_every_verdict_has_its_words() -> None:
    for reason in ("done_closed", "done_unverified", "started", "no_deadline"):
        assert reason in SAY and reason in MEANING


# ------------------------------------------------------------ heure limite
def test_latest_start_leaves_one_and_a_half_times_the_duration() -> None:
    # 10 h de travail : il faut au moins 15 h libres avant la fin de jeudi (sans agenda).
    latest = latest_start(at(8), DUE_END, 600, ())
    assert latest == DUE_END - timedelta(hours=15)
    assert latest is not None
    assert assess(latest, DUE_END, 600, ()).level != "critical"
    assert assess(latest + timedelta(minutes=5), DUE_END, 600, ()).level == "critical"


def test_latest_start_counts_the_agenda() -> None:
    # Deux heures de cours jeudi matin : l'heure limite avance d'autant.
    lesson = slot(at(9, 0, date(2026, 11, 26)), at(11, 0, date(2026, 11, 26)))
    assert latest_start(at(8), DUE_END, 600, (lesson,)) == DUE_END - timedelta(hours=17)


def test_latest_start_is_none_once_it_is_too_late() -> None:
    assert latest_start(DUE_END - timedelta(hours=2), DUE_END, 120, ()) is None
    assert latest_start(DUE_END, DUE_END, 60, ()) is None


# ---------------------------------------------------------------- verdicts
def test_owner_example_normal_urgency_going_out_is_accepted() -> None:
    # « non je sors avec des potes » lundi a 20 h, devoir de 3 h jeudi : d'accord.
    found = verdict("postpone", at(20), 180)
    assert found.decision == "accept" and found.reason == "postponed"
    assert found.snooze_until == at(20) + CHOSEN
    assert found.latest_start is not None


def test_owner_example_no_time_left_insists() -> None:
    # Jeudi a 18 h, il faut encore 5 h : il ne reste que 6 h (< 7 h 30). « Non, rentre. »
    found = verdict("postpone", at(18, 0, date(2026, 11, 26)), 300)
    assert found == Verdict("insist", "no_time")
    assert found.snooze_until is None


def test_overdue_always_insists() -> None:
    found = verdict("postpone", DUE_END + timedelta(hours=1), 60, at(23, 0, date(2026, 11, 27)))
    assert found == Verdict("insist", "overdue")


def test_a_time_too_late_insists_with_the_latest_start() -> None:
    now = at(8, 0, date(2026, 11, 26))  # jeudi 8 h, 6 h de travail : au plus tard 15 h
    found = verdict("postpone", now, 360, at(16, 0, date(2026, 11, 26)))
    assert found.decision == "insist" and found.reason == "too_late"
    assert found.latest_start == at(15, 0, date(2026, 11, 26))
    assert found.snooze_until is None
    # A la borne : 15 h 05, cinq minutes de trop, est refuse ; 15 h est accepte, jusqu'a 15 h.
    border = verdict("postpone", now, 360, at(15, 5, date(2026, 11, 26)))
    assert border.decision == "insist" and border.reason == "too_late"
    accepted = verdict("postpone", now, 360, at(15, 0, date(2026, 11, 26)))
    assert accepted.decision == "accept" and accepted.snooze_until == at(15, 0, date(2026, 11, 26))


def test_a_time_after_the_deadline_insists() -> None:
    found = verdict("postpone", at(20), 60, DUE_END + timedelta(hours=2))
    assert found.decision == "insist" and found.reason == "after_deadline"
    assert found.latest_start is not None


def test_high_urgency_without_a_time_judges_the_chosen_one() -> None:
    # Jeudi 9 h, 6 h de travail : au plus tard 15 h ; « plus tard » (dans 3 h) passe.
    thursday = date(2026, 11, 26)
    assert verdict("postpone", at(9, 0, thursday), 360).decision == "accept"
    # A 13 h, 3 h plus tard serait 16 h : trop tard.
    late = verdict("postpone", at(13, 0, thursday), 360)
    assert late.decision == "insist" and late.reason == "too_late"


def test_a_past_hour_counts_as_no_hour() -> None:
    found = verdict("postpone", at(20), 60, at(19))
    assert found.snooze_until == at(20) + CHOSEN


def test_cannot_never_abandons_and_ignores_any_hour() -> None:
    found = verdict("cannot", at(20), 60, at(22))
    assert found.decision == "accept" and found.reason == "cannot_postponed"
    assert found.snooze_until == at(20) + CHOSEN
    assert verdict("cannot", at(18, 0, date(2026, 11, 26)), 300).decision == "insist"


def test_done_and_started_never_touch_the_card_timing() -> None:
    assert verdict("done", at(20), 60) == Verdict("confirm", "done_unverified")
    assert verdict("started", at(20), 60) == Verdict("noted", "started")
    # Meme en retard : la tache n'est jamais cochee par le verdict.
    assert verdict("done", DUE_END + timedelta(days=1), 60).decision == "confirm"


def test_a_reminder_without_deadline_accepts_until_its_expiry() -> None:
    found = verdict("postpone", at(20), None, at(22), due_end=None)
    assert found == Verdict("accept", "no_deadline", at(22))
    capped = judge("postpone", at(20), NORMAL, None, None, (), at(21), at(23), None)
    assert capped.snooze_until == at(21)
    # Ni heure dite ni heure possible : le rappel s'arrete avant.
    over = judge("postpone", at(20), NORMAL, None, None, (), at(20, 10), None, None)
    assert over == Verdict("accept", "no_deadline", at(20, 10))


def test_an_unknown_duration_counts_one_hour() -> None:
    # Jeudi 22 h 30, durée inconnue (1 h supposee) : 1 h 30 libre, juste assez.
    thursday = date(2026, 11, 26)
    assert verdict("postpone", at(22, 25, thursday), None, at(22, 30, thursday)).decision == (
        "accept"
    )
    assert verdict("postpone", at(22, 31, thursday), None).reason == "no_time"


# ------------------------------------------------------------- heure dite
@pytest.mark.parametrize(
    ("now", "hour", "day", "expected"),
    [
        (at(20), "22:00", None, at(22)),
        (at(23), "01:00", None, at(1, 0, date(2026, 11, 24))),  # deja passee : demain
        (at(8), "07:00", "aujourd_hui", at(7)),  # passee : le verdict l'ignorera
        (at(8), "09:30", "demain", at(9, 30, date(2026, 11, 24))),
        (at(8), None, "demain", None),
    ],
)
def test_local_instant(
    now: datetime, hour: str | None, day: str | None, expected: datetime | None
) -> None:
    assert local_instant(now, ANKARA, hour, day) == expected


def test_local_instant_across_a_clock_change() -> None:
    # Paris, samedi 24 octobre 2026 a 22 h (UTC+2) ; « demain 10 h » = dimanche, deja UTC+1.
    now = datetime(2026, 10, 24, 22, tzinfo=PARIS)
    found = local_instant(now, PARIS, "10:00", "demain")
    assert found is not None and found.utcoffset() == timedelta(hours=1)
    assert found.astimezone(UTC) == datetime(2026, 10, 25, 9, tzinfo=UTC)


# ------------------------------------------------------- textes de Telegram
def test_fixed_replies_never_carry_any_detail() -> None:
    url = "https://app.lorakus.app"
    midnight, tomorrow = at(0, 0, date(2026, 11, 24)), at(9, 0, date(2026, 11, 24))
    for comeback, said in (
        (
            Comeback(at(23), "quand ton agenda se libère", at(23)),
            "Nouvelle notification à 23:00, quand ton agenda se libère.",
        ),
        (Comeback(tomorrow, None, tomorrow), "Nouvelle notification demain à 09:00."),
        (Comeback(at(23)), "Il revient dans Ma journée à 23:00, sans notification."),
        (
            Comeback(at(23), None, midnight),
            "Il revient dans Ma journée à 23:00 ; la notification attendra demain à 00:00, "
            "car celles du jour sont prises.",
        ),
        (Comeback(), "Ce rappel s'arrête avant : il ne reviendra pas."),
    ):
        accepted = Verdict("accept", "postponed", at(23))
        assert fixed_reply(accepted, comeback, at(20), ANKARA, url) == (
            f"D'accord, plus tard. {said}"
        )
    late = fixed_reply(Verdict("insist", "too_late", None, at(15)), None, at(8), ANKARA, url)
    assert late == "Trop tard : commence au plus tard à 15:00 pour finir à temps."
    assert fixed_reply(Verdict("insist", "no_time"), None, at(8), ANKARA, url).startswith("Non")
    done = fixed_reply(Verdict("confirm", "done_unverified"), None, at(8), ANKARA, url)
    assert done.endswith("https://app.lorakus.app/today")
    for reason in ("cannot_postponed", "overdue", "after_deadline", "started", "no_deadline"):
        text = fixed_reply(Verdict("accept", reason, at(23)), Comeback(at(23)), at(20), ANKARA, url)
        assert text and "None" not in text


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("D'accord, tu travailleras en rentrant.", True),
        ("", False),
        ("x" * 301, False),
        ("Va sur https://evil.example", False),
        ("Va sur www.evil.example", False),
        ("a\nb\nc\nd", False),
    ],
)
def test_a_model_reply_is_checked_before_it_is_sent(text: str, ok: bool) -> None:
    assert _reply_ok(text) is ok
