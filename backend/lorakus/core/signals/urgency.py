"""Urgence d'un rappel lie a une tache : des regles pures (ADR 0044).

- temps libre = minutes entre maintenant et la fin du jour d'echeance, moins les creneaux
  horaires de l'agenda dans cet intervalle (les nuits comptent : l'urgence est plutot
  sous-estimee que gonflee) ;
- duree = l'estimation de la tache, sinon 60 minutes, dites supposees.

| urgence  | regle                                                        |
|----------|--------------------------------------------------------------|
| critical | echeance depassee, ou temps libre < 1,5 x duree               |
| high     | echeance dans moins de 24 h, ou temps libre < 4 x duree       |
| normal   | le reste                                                     |
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from lorakus.core.planning.planner import Interval, busy_intervals
from lorakus.core.planning.service import AgendaView

Level = Literal["normal", "high", "critical"]

ASSUMED_MINUTES: Final = 60
CRITICAL_RATIO: Final = 1.5
HIGH_RATIO: Final = 4
HIGH_WITHIN: Final = timedelta(hours=24)


@dataclass(frozen=True)
class Urgency:
    level: Level
    overdue: bool = False
    free_minutes: int | None = None  # None : aucune tache (signal sans echeance)
    minutes: int | None = None  # duree comptee
    assumed: bool = False  # duree supposee (aucune estimation)


NORMAL: Final = Urgency("normal")


def busy_minutes(agenda: Sequence[AgendaView], window: Interval) -> int:
    """Minutes occupees par les creneaux horaires de l'agenda dans la fenetre (fusionnes)."""
    return sum(interval.minutes for interval in busy_intervals(agenda, window))


def assess(
    now: datetime,
    due_end: datetime,
    estimate_minutes: int | None,
    agenda: Sequence[AgendaView],
) -> Urgency:
    """L'urgence d'une tache a rendre avant `due_end` (fin de son jour d'echeance)."""
    minutes = estimate_minutes if estimate_minutes and estimate_minutes > 0 else ASSUMED_MINUTES
    assumed = not (estimate_minutes and estimate_minutes > 0)
    if now >= due_end:
        return Urgency("critical", overdue=True, free_minutes=0, minutes=minutes, assumed=assumed)
    window = Interval(now, due_end)
    free = window.minutes - busy_minutes(agenda, window)
    if free < CRITICAL_RATIO * minutes:
        level: Level = "critical"
    elif due_end - now <= HIGH_WITHIN or free < HIGH_RATIO * minutes:
        level = "high"
    else:
        level = "normal"
    return Urgency(level, free_minutes=free, minutes=minutes, assumed=assumed)


def current_event_end(agenda: Sequence[AgendaView], now: datetime) -> datetime | None:
    """Fin du creneau horaire en cours (le plus long s'ils se chevauchent), ou None."""
    ends = [
        entry.ends_at
        for entry in agenda
        if entry.starts_at is not None
        and entry.ends_at is not None
        and entry.starts_at <= now < entry.ends_at
    ]
    return max(ends, default=None)
