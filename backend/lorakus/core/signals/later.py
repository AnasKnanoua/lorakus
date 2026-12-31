"""« Plus tard » : a quelle heure revenir (ADR 0044, D-Y). Des regles pures, sans modele.

Le rappel revient au premier moment libre assez long pour avancer :

1. jamais avant MIN_DELAY (1 h, la duree supposee d'une tache sans estimation) : plus tot, ce
   serait « tout de suite » ; plus tard, du temps perdu avant l'echeance ;
2. si l'utilisateur a donne sa plage de travail du jour : dans cette plage, hors pauses ;
3. sinon, hors des creneaux de l'agenda. Agenda vide : dans 1 h, c'est le repli ;
4. jamais si tard que l'urgence serait devenue critique (meme regle que les rappels) ;
5. a distance d'une autre notification deja promise (SPACING).

Quand rien ne convient (l'echeance ou la fin du rappel est trop proche), le delai descend a
SHORT_DELAY et un petit moment libre suffit ; en dernier recours, l'heure tombe pendant un
creneau. None : le rappel s'arrete avant. Aucune heure de la journee n'est supposee : sans
plage de travail, la nuit est un moment comme un autre (D-T).

Seule une plage DONNEE compte ici, jamais celle que Lorakus propose (planning/proposal.py) :
une proposition est recalculee sans cesse et glisse avec l'heure, l'utilisateur n'y a rien
promis. Sa carte confirmee, elle devient une plage donnee, et compte.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from lorakus.core.planning.days import DayFrame
from lorakus.core.planning.planner import (
    ASSUMED_MINUTES,
    MIN_SLOT_MINUTES,
    Interval,
    busy_intervals,
    free_slots,
    round_up,
)
from lorakus.core.planning.service import AgendaView
from lorakus.core.signals.verdict import STEP, critical_at

MIN_DELAY: Final = timedelta(hours=1)
SHORT_DELAY: Final = timedelta(minutes=15)
SPACING: Final = timedelta(minutes=15)

# La raison, dite apres l'heure : « 17 h 30, quand ton agenda se libère ». Generique : le titre
# d'un creneau n'est jamais repris (Telegram la lit aussi, ADR 0035).
WORK_START: Final = "au début de ton temps de travail"
WORK: Final = "pendant ton temps de travail"
AFTER_BREAK: Final = "après ta pause"
AFTER_EVENT: Final = "quand ton agenda se libère"
FREE: Final = "rien dans ton agenda à ce moment"
PRESSING: Final = "le temps presse"


@dataclass(frozen=True)
class Later:
    at: datetime
    why: str


def last_moment(expires_at: datetime) -> datetime:
    """Apres cet instant, le rappel expirerait avant d'avoir pu servir."""
    return expires_at - STEP


def _first(
    window: Interval,
    busy: Sequence[Interval],
    need: int,
    planned: Sequence[datetime],
    allowed: Callable[[datetime], bool],
) -> datetime | None:
    if window.end <= window.start:
        return None
    for slot in free_slots(window, busy):
        moment = slot.start
        for other in sorted(planned):
            if abs(moment - other) < SPACING:
                moment = other + SPACING
        if slot.end - moment >= timedelta(minutes=need) and allowed(moment):
            return moment
    return None


def choose(
    now: datetime,
    expires_at: datetime,
    due_end: datetime | None,
    estimate: int | None,
    agenda: Sequence[AgendaView],
    frame: DayFrame | None,
    planned: Sequence[datetime] = (),
    has_task: bool = True,
    avoid: Sequence[Interval] = (),
    latest: datetime | None = None,
) -> Later | None:
    """L'heure du retour, et pourquoi elle. `agenda` va jusqu'a l'expiration ; `planned` : les
    notifications deja promises ; `has_task` : faux pour la revision du jour (5 minutes) ;
    `avoid` et `latest` : les moments a eviter et le plus tardif, pour une proposition du temps
    libre."""
    last = min(last_moment(expires_at), latest or expires_at)
    # Une echeance deja passee n'impose plus aucune heure limite.
    limit = due_end if due_end is not None and now < due_end else None
    need = min(estimate or ASSUMED_MINUTES, ASSUMED_MINUTES) if has_task else MIN_SLOT_MINUTES
    pauses = [*avoid, *(Interval(p.start, p.end) for p in (frame.breaks if frame else ()))]

    def in_time(moment: datetime) -> bool:
        return moment <= last and (
            limit is None or not critical_at(moment, limit, estimate, agenda)
        )

    start = round_up(now + MIN_DELAY, 5)
    if frame is not None and frame.start is not None and frame.end is not None:
        window = Interval(max(start, frame.start), min(frame.end, expires_at))
        busy = busy_intervals(agenda, window, pauses)
        if (moment := _first(window, busy, need, planned, in_time)) is not None:
            if moment == frame.start:
                return Later(moment, WORK_START)
            return Later(moment, _after(moment, agenda, pauses) or WORK)
    window = Interval(start, expires_at)
    busy = busy_intervals(agenda, window, pauses)
    if (moment := _first(window, busy, need, planned, in_time)) is not None:
        return Later(moment, _after(moment, agenda, pauses) or FREE)

    start = round_up(now + SHORT_DELAY, 5)
    window = Interval(start, expires_at if limit is None else min(limit, expires_at))
    busy = busy_intervals(agenda, window, pauses)
    moment = _first(window, busy, MIN_SLOT_MINUTES, planned, lambda m: m <= last) or start
    return Later(moment, PRESSING) if moment <= last else None


def _after(
    moment: datetime, agenda: Sequence[AgendaView], pauses: Sequence[Interval]
) -> str | None:
    if any(entry.ends_at == moment for entry in agenda):
        return AFTER_EVENT
    return AFTER_BREAK if any(pause.end == moment for pause in pauses) else None
