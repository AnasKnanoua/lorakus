"""L'instant d'un rappel demande (PR 64a) : chaque regle, horloge fixe, aucun modele.

Repere : lundi 23 novembre 2026, 14 h a Ankara (UTC+3, sans changement d'heure). Les changements
d'heure sont verifies a Paris, en 2027.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from lorakus.core.reminders.service import MAX_TEXT_CHARS, ReminderError, clean_text, spoken
from lorakus.core.reminders.when import Said, WhenError, exact, resolve
from lorakus.core.telegram.inbox import ASKS_REMINDER, SAYS_WHEN

ANKARA = ZoneInfo("Europe/Istanbul")
PARIS = ZoneInfo("Europe/Paris")
MONDAY = date(2026, 11, 23)
NOW = datetime(2026, 11, 23, 14, 0, tzinfo=ANKARA).astimezone(UTC)


def local(day: date, hour: str, tz: ZoneInfo = ANKARA) -> datetime:
    return datetime.combine(day, time.fromisoformat(hour), tz).astimezone(UTC)


def problem(said: Said, now: datetime = NOW, tz: ZoneInfo = ANKARA) -> str:
    with pytest.raises(WhenError) as caught:
        resolve(said, now, tz)
    return caught.value.problem


@pytest.mark.parametrize(
    ("said", "day", "hour"),
    [
        (Said(hour="15:00"), MONDAY, "15:00"),  # a venir : aujourd'hui
        (Said(hour="09:00"), date(2026, 11, 24), "09:00"),  # passee, aucun jour dit : demain
        (Said(hour="14:00"), date(2026, 11, 24), "14:00"),  # l'instant meme est passe
        (Said(hour="15:00", day="aujourd_hui"), MONDAY, "15:00"),
        (Said(hour="15:00", day="demain"), date(2026, 11, 24), "15:00"),
        (Said(hour="03:00", day="demain"), date(2026, 11, 24), "03:00"),  # la nuit aussi
        (Said(hour="15:00", day="apres_demain"), date(2026, 11, 25), "15:00"),
        (Said(hour="15:00", day="vendredi"), date(2026, 11, 27), "15:00"),
        (Said(hour="15:00", day="dimanche"), date(2026, 11, 29), "15:00"),
        (Said(hour="15:00", day="lundi"), date(2026, 11, 30), "15:00"),  # jamais aujourd'hui
        (Said(hour="09:00", in_days=3), date(2026, 11, 26), "09:00"),
        (Said(hour="09:00", in_days=366), date(2027, 11, 24), "09:00"),
        (Said(hour="09:00", date="03"), date(2026, 12, 3), "09:00"),
        (Said(hour="15:00", date="23"), MONDAY, "15:00"),
        (Said(hour="09:00", date="03/01"), date(2027, 1, 3), "09:00"),
        (Said(hour="09:00", date="31"), date(2026, 12, 31), "09:00"),  # novembre n'en a pas
        (Said(hour="09:00", date="03/01/2027"), date(2027, 1, 3), "09:00"),
    ],
)
def test_the_code_computes_the_right_day_and_hour(said: Said, day: date, hour: str) -> None:
    assert resolve(said, NOW, ANKARA) == local(day, hour)


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        (Said(), "no_hour"),
        (Said(day="demain"), "no_hour"),
        (Said(date="03/01"), "no_hour"),
        (Said(in_days=2), "no_hour"),
        (Said(hour="13:59", day="aujourd_hui"), "past"),
        (Said(hour="14:00", day="aujourd_hui"), "past"),
        (Said(hour="09:00", in_days=0), "past"),
        (Said(hour="09:00", date="23"), "past"),  # aujourd'hui, passee : jamais dans un mois
        (Said(hour="09:00", date="23/11"), "past"),  # ... ni dans un an
        (Said(hour="09:00", date="22/11/2026"), "past"),
        (Said(hour="09:00", date="31/02"), "bad_date"),
        (Said(hour="09:00", date="31/02/2027"), "bad_date"),
        (Said(hour="09:00", date="29/02"), "bad_date"),  # 2027 n'est pas bissextile
        (Said(hour="09:00", date="25/11/2027"), "too_far"),
    ],
)
def test_nothing_is_ever_invented(said: Said, expected: str) -> None:
    assert problem(said) == expected


def test_a_delay_counts_from_now_to_the_minute() -> None:
    now = NOW + timedelta(seconds=40)
    assert resolve(Said(in_minutes=20), now, ANKARA) == NOW + timedelta(minutes=20)
    assert resolve(Said(in_minutes=1), now, ANKARA) > now
    # Une duree l'emporte sur une heure ajoutee par erreur.
    assert resolve(Said(in_minutes=20, hour="09:00"), NOW, ANKARA) == NOW + timedelta(minutes=20)


def test_the_day_is_the_one_of_the_account_not_of_the_server() -> None:
    late = datetime(2026, 11, 23, 22, 30, tzinfo=UTC)  # mardi 1 h 30 a Ankara, lundi a Paris
    said = Said(hour="09:00", day="demain")
    assert resolve(said, late, ANKARA) == local(date(2026, 11, 25), "09:00")
    assert resolve(said, late, PARIS) == local(date(2026, 11, 24), "09:00", PARIS)


def test_the_hour_stays_right_across_a_clock_change() -> None:
    before = datetime(2027, 3, 27, 12, 0, tzinfo=PARIS)
    after = resolve(Said(hour="09:00", day="demain"), before.astimezone(UTC), PARIS)
    assert after == datetime(2027, 3, 28, 7, 0, tzinfo=UTC)  # UTC+2 : l'ete a commence
    # 2 h 30 n'existe pas cette nuit-la : 3 h 30, et c'est ce qui est affiche.
    missing = resolve(Said(hour="02:30", day="demain"), before.astimezone(UTC), PARIS)
    assert missing.astimezone(PARIS).strftime("%d %H:%M") == "28 03:30"
    # Une duree reste une duree : 24 h vraies, donc 13 h le lendemain.
    day_later = resolve(Said(in_minutes=1440), before.astimezone(UTC), PARIS)
    assert day_later.astimezone(PARIS).strftime("%d %H:%M") == "28 13:00"
    # A l'automne, 2 h 30 existe deux fois : la premiere (UTC+2).
    autumn = datetime(2027, 10, 30, 12, 0, tzinfo=PARIS).astimezone(UTC)
    twice = resolve(Said(hour="02:30", day="demain"), autumn, PARIS)
    assert twice == datetime(2027, 10, 31, 0, 30, tzinfo=UTC)


def test_the_exact_form_keeps_the_same_instant_whenever_it_is_read() -> None:
    moment = resolve(Said(hour="00:05", day="demain"), NOW, ANKARA)
    fixed = exact(moment, ANKARA)
    assert fixed == Said(hour="00:05", date="24/11/2026")
    after_midnight = local(date(2026, 11, 24), "00:02")
    assert resolve(fixed, after_midnight, ANKARA) == moment
    # Confirme trop tard : refuse, jamais l'annee suivante.
    assert problem(fixed, local(date(2026, 11, 24), "00:06")) == "past"


@pytest.mark.parametrize(
    "wrong",
    [
        {"hour": "24:00"},
        {"hour": "9h"},
        {"date": "32"},
        {"date": "3"},
        {"day": "bientot"},
        {"in_days": -1},
        {"in_days": 367},
        {"in_minutes": 0},
        {"in_minutes": 10081},
        {"at": "2026-11-24T15:00"},
    ],
)
def test_the_model_can_only_give_words_from_the_closed_form(wrong: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Said.model_validate(wrong)


def test_the_moment_is_always_said_with_its_date() -> None:
    assert spoken(local(MONDAY, "15:00"), NOW, ANKARA) == (
        "aujourd'hui, lundi 23 novembre 2026, à 15:00"
    )
    assert spoken(local(date(2026, 11, 24), "15:00"), NOW, ANKARA) == (
        "demain, mardi 24 novembre 2026, à 15:00"
    )
    assert spoken(local(date(2026, 11, 27), "15:00"), NOW, ANKARA) == (
        "vendredi 27 novembre 2026 à 15:00"
    )


def test_the_text_is_one_visible_line() -> None:
    assert clean_text("  Appeler\n le\u200b dentiste ") == "Appeler le dentiste"
    long = clean_text("mot " * 100)
    assert len(long) <= MAX_TEXT_CHARS and long.endswith("…")
    for empty in ("", "  \n", "\u200b"):
        with pytest.raises(ReminderError):
            clean_text(empty)


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        *((said, True) for said in ("15h", "15 h 30", "à 9", "9", "15:30", "midi", "le 3 à 9h")),
        *((said, True) for said in ("vendredi 10h", "dans 20 min", "demain", "le 03/01")),
        *((said, False) for said in ("acheter 3 pains", "un bot", "lire 2 chapitres", "oui")),
    ],
)
def test_only_a_moment_answers_the_question(reply: str, expected: bool) -> None:
    assert (SAYS_WHEN.search(reply) is not None) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("rappelle-moi de sortir", True),
        ("Rappelles-moi le pain", True),
        ("rappel moi le pain", True),
        ("préviens-moi à 15h", True),
        ("previens moi à 15h", True),
        ("tu peux me rappeler son nom ?", False),
        ("une appli de rappels", False),
    ],
)
def test_an_obvious_request_is_recognised(text: str, expected: bool) -> None:
    assert (ASKS_REMINDER.search(text) is not None) is expected
