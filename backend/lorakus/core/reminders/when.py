"""L'instant d'un rappel, calcule par le code (PR 64a, ADR 0044, D-M).

Le modele de langage ne calcule aucune date : il rend les MOTS du moment dit (« demain »,
« vendredi », « 15:00 », « dans 20 minutes »), chacun dans un champ ferme. Ici, des regles
pures en font un instant, dans le fuseau du compte, ou disent ce qui manque. L'instant est
toujours remontre a l'utilisateur en date absolue (carte du chat, reponse du bot).

| ce qui est dit                    | instant                                                    |
|-----------------------------------|------------------------------------------------------------|
| « dans 20 minutes », « dans 2 h » | maintenant + duree, a la minute                            |
| une heure, sans jour              | aujourd'hui si elle est a venir, sinon demain              |
| « aujourd'hui » et une heure      | aujourd'hui ; deja passee : refuse (`past`), rien d'invente |
| « demain », « apres-demain »,     | ce jour-la, a cette heure                                  |
| « dans 3 jours »                  |                                                            |
| « vendredi »                      | le prochain vendredi, jamais aujourd'hui                   |
| « le 3 », « le 3 janvier »        | la prochaine fois que ce jour arrive ; aujourd'hui, heure  |
|                                   | passee : refuse (`past`), jamais l'annee suivante          |
| un jour sans heure, « ce soir »   | `no_hour` : la question est posee, aucune heure supposee   |

Changement d'heure : une heure qui n'existe pas (2 h 30 la nuit du passage a l'heure d'ete)
devient l'heure reelle suivante (3 h 30), et c'est elle qui est remontree ; une heure qui existe
deux fois est la premiere.
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Final, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from lorakus.core.account.dates import DAYS

HOUR: Final = r"^([01]\d|2[0-3]):[0-5]\d$"
# « 03 », « 03/01 » ou « 03/01/2027 » : jour, mois, annee.
DAY_DATE: Final = r"^(0[1-9]|[12]\d|3[01])(/(0[1-9]|1[0-2])(/20\d\d)?)?$"
MAX_DAYS_AHEAD: Final = 366
MAX_MINUTES_AHEAD: Final = 7 * 24 * 60

Day = Literal[
    "aujourd_hui",
    "demain",
    "apres_demain",
    "lundi",
    "mardi",
    "mercredi",
    "jeudi",
    "vendredi",
    "samedi",
    "dimanche",
]
Problem = Literal["no_hour", "past", "bad_date", "too_far"]
_OFFSETS: Final[dict[str, int]] = {"aujourd_hui": 0, "demain": 1, "apres_demain": 2}


class WhenError(ValueError):
    """Aucun instant : `problem` dit pourquoi. Jamais un instant suppose a la place."""

    def __init__(self, problem: Problem) -> None:
        super().__init__(problem)
        self.problem: Problem = problem


class Said(BaseModel):
    """Les mots du moment, tels que compris par le modele. Tout peut manquer. Les descriptions
    font partie du schema des outils du chat."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    hour: str | None = Field(
        default=None,
        pattern=HOUR,
        description="HH:MM sur 24 h, seulement si l'utilisateur dit une heure (midi : 12:00). "
        "« ce soir », « demain matin » : null, n'invente jamais d'heure.",
    )
    day: Day | None = Field(default=None, description="Le jour qu'il dit, sans rien calculer.")
    date: str | None = Field(
        default=None,
        pattern=DAY_DATE,
        description="« le 3 » : 03 ; « le 3 janvier » : 03/01 ; avec l'année : 03/01/2027.",
    )
    in_days: int | None = Field(
        default=None,
        ge=0,
        le=MAX_DAYS_AHEAD,
        description="« dans 3 jours » : 3 ; « dans une semaine » : 7.",
    )
    in_minutes: int | None = Field(
        default=None,
        ge=1,
        le=MAX_MINUTES_AHEAD,
        description="« dans 20 minutes » : 20 ; « dans 2 heures » : 120. Alors hour reste null.",
    )

    @property
    def has_day(self) -> bool:
        return self.day is not None or self.date is not None or self.in_days is not None

    def said(self) -> "Said":
        """Le moment seul, quand un schema plus large (outil, message) en herite."""
        return Said(**{name: getattr(self, name) for name in Said.model_fields})


def _on(day: date, hour: str, tz: ZoneInfo) -> datetime:
    """L'heure locale `hour` du jour `day`, en UTC (une heure inexistante devient la suivante)."""
    hours, minutes = (int(part) for part in hour.split(":"))
    return datetime.combine(day, time(hours, minutes), tz).astimezone(UTC)


def _dated(said: str, today: date) -> date:
    """Le jour de « 03 » ou « 03/01 » : aujourd'hui ou le prochain ; tel quel avec l'annee."""
    number, *rest = (int(part) for part in said.split("/"))
    if len(rest) == 2:
        try:
            day = date(rest[1], rest[0], number)
        except ValueError:
            raise WhenError("bad_date") from None
        if day > today + timedelta(days=MAX_DAYS_AHEAD):
            raise WhenError("too_far")
        return day
    for offset in range(MAX_DAYS_AHEAD):
        day = today + timedelta(days=offset)
        if day.day == number and (not rest or day.month == rest[0]):
            return day
    raise WhenError("bad_date")  # « 31/02 », ou « 29/02 » loin d'une annee bissextile


def resolve(said: Said, now: datetime, tz: ZoneInfo) -> datetime:
    """L'instant dit, en UTC et toujours a venir ; WhenError sinon."""
    if said.in_minutes is not None:
        moment = now.astimezone(UTC) + timedelta(minutes=said.in_minutes)
        return moment.replace(second=0, microsecond=0)
    if said.hour is None:
        raise WhenError("no_hour")
    today = now.astimezone(tz).date()
    if said.date is not None:
        day = _dated(said.date, today)
    elif said.in_days is not None:
        day = today + timedelta(days=said.in_days)
    elif said.day is None:
        # Aucun jour dit : aujourd'hui si l'heure est a venir, sinon demain (regle ecrite, et
        # le jour choisi est toujours remontre).
        day = today
        if _on(day, said.hour, tz) <= now:
            day += timedelta(days=1)
    elif said.day in _OFFSETS:
        day = today + timedelta(days=_OFFSETS[said.day])
    else:
        ahead = (DAYS.index(said.day) - today.weekday()) % 7
        day = today + timedelta(days=ahead or 7)
    moment = _on(day, said.hour, tz)
    if moment <= now:
        raise WhenError("past")
    return moment


def on_day(day: date, hour: str, now: datetime, tz: ZoneInfo) -> datetime:
    """L'heure locale `hour` du jour choisi dans un calendrier ; WhenError si elle est passee ou
    au-dela d'un an."""
    today = now.astimezone(tz).date()
    if day > today + timedelta(days=MAX_DAYS_AHEAD):
        raise WhenError("too_far")
    if day < today or (moment := _on(day, hour, tz)) <= now:
        raise WhenError("past")
    return moment


def exact_moment(said: Said, tz: ZoneInfo) -> datetime | None:
    """L'instant garde par une carte (`exact`), meme passe ; None s'il n'est pas exact."""
    try:
        day = datetime.strptime(said.date or "", "%d/%m/%Y").replace(tzinfo=tz).date()
        return None if said.hour is None else _on(day, said.hour, tz)
    except ValueError:
        return None


def exact(moment: datetime, tz: ZoneInfo) -> Said:
    """Le meme instant, dit sans mot relatif : date et heure locales. C'est ce qu'une carte
    garde, pour que « demain » confirme apres minuit reste le jour affiche."""
    local = moment.astimezone(tz)
    return Said(hour=f"{local:%H:%M}", date=f"{local:%d/%m/%Y}")
