"""Quand travailler, si l'utilisateur ne l'a pas dit (D-AD, ADR 0018) : Lorakus choisit.

Des fonctions pures : aucune base, aucun reseau, aucun LLM (D-M). `choose` rend un cadre du
jour marque `proposed` (une plage et ses repas) ; le planificateur (planner.py) le remplit
comme un cadre donne. Le confirmer par une carte garde donc le meme plan. Un cadre propose
n'est jamais enregistre : il est recalcule a chaque lecture.

Un plan court et faisable vaut mieux qu'une journee pleine. Les regles :

1. **Heures** : de 10 h a 22 h, et rien ne commence apres 21 h. Debut au premier moment libre
   d'une demi-heure (ou de la plus courte tache), 10 minutes apres maintenant au plus tot, et
   une demi-heure apres un creneau de l'agenda.
2. **Repas** : 12 h 30 - 13 h 30 et 19 h 30 - 20 h 30 restent libres.
3. **Quantite** : 2 h par jour. Davantage si les echeances l'exigent (pour chacune, le travail
   a rendre d'ici la, divise par les jours qui restent), 6 h au plus. Les retards ne comptent
   pas dans ce calcul : une pile de retards ferait une journee infaisable.
4. **Tard le soir, ou agenda plein** : rien ce jour-la, on commence le lendemain.
5. **Sauf si l'echeance l'impose** : ce qui est a rendre ce jour-la, ou le lendemain sans y
   tenir, elargit les heures (de 8 h a minuit, sans la demi-heure apres un creneau), pour ce
   travail seulement.
6. **Ce que l'utilisateur dit l'emporte** (`Wishes`) : « pas avant 18 h », « pas apres 20 h »,
   « moins » remplacent les nombres ci-dessus. S'il avait deja donne sa plage, le reste de
   cette plage tient : « moins » ne sort jamais de ses heures ni de ses pauses.

Ces heures sont une proposition a discuter, pas une connaissance de ses habitudes.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Final, Literal
from zoneinfo import ZoneInfo

from lorakus.core.account.clock import day_bounds
from lorakus.core.planning.days import MIN_FRAME_MINUTES, DayFrame, Pause, local_clock
from lorakus.core.planning.planner import (
    GRID_MINUTES,
    MIN_BLOCK_MINUTES,
    Block,
    Candidate,
    DayPlan,
    Interval,
    busy_intervals,
    candidates,
    fill,
    free_slots,
    round_up,
)
from lorakus.core.planning.service import AgendaView, TaskView

OPENS: Final = time(10)
CLOSES: Final = time(22)
LATEST_START: Final = time(21)
OPENS_PRESSED: Final = time(8)  # une echeance l'impose : de 8 h a minuit
DAWN: Final = time(6)  # « fini a 1 h » parle de la nuit ; « fini a 8 h », du matin
EVENING: Final = time(20)  # « pas avant 20 h » : la soiree va jusqu'a minuit
GET_READY: Final = timedelta(minutes=10)
AFTER_EVENT: Final = timedelta(minutes=30)
MEALS: Final = ((time(12, 30), time(13, 30)), (time(19, 30), time(20, 30)))
USUAL_MINUTES: Final = 120
MOST_MINUTES: Final = 360

Reason = Literal["usual", "deadline", "no_task", "late", "full", "finished"]


@dataclass(frozen=True)
class Wishes:
    """Ce que l'utilisateur a dit en discutant le plan ; vide : rien."""

    not_before: time | None = None
    not_after: time | None = None
    minutes: int | None = None  # travail voulu ce jour-la


NO_WISHES: Final = Wishes()


@dataclass(frozen=True)
class Proposal:
    """Le cadre propose (None : rien ce jour-la), et pourquoi."""

    frame: DayFrame | None
    reason: Reason


def _at(day: date, moment: time, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, moment, tzinfo=tz).astimezone(UTC)


def _meals(day: date, tz: ZoneInfo) -> list[Pause]:
    return [Pause("meal", _at(day, start, tz), _at(day, end, tz)) for start, end in MEALS]


def _spans(pauses: Sequence[Pause]) -> list[Interval]:
    return [Interval(p.start, p.end) for p in pauses]


def _total(chosen: Sequence[Candidate]) -> int:
    return sum(c.minutes for c in chosen)


def daily_minutes(chosen: Sequence[Candidate], day: date) -> int:
    """Le travail propose ce jour-la (regle 3)."""
    wanted = USUAL_MINUTES
    dues = {c.due_on for c in chosen if c.due_on is not None and c.due_on >= day}
    for last in dues:
        due = [c for c in chosen if c.due_on is not None and day <= c.due_on <= last]
        days = (last - day).days + 1
        quarters = -(-_total(due) // (days * GRID_MINUTES))  # au quart d'heure superieur
        wanted = max(wanted, quarters * GRID_MINUTES)
    return min(wanted, MOST_MINUTES)


def _start(
    window: Interval, taken: Sequence[Interval], meals: Sequence[Pause], need: int, rest: bool
) -> datetime | None:
    """Le premier moment libre de `need` minutes ; `rest` : une demi-heure apres un creneau."""
    for slot in free_slots(window, busy_intervals((), window, [*taken, *_spans(meals)])):
        start = slot.start
        if rest:
            for event in taken:
                if event.end <= start < event.end + AFTER_EVENT:
                    start = round_up(event.end + AFTER_EVENT)
        if slot.end - start >= timedelta(minutes=need):
            return start
    return None


def _covered(blocks: Sequence[Block], chosen: Sequence[Candidate], day: date) -> tuple[int, int]:
    """Minutes placees pour ce qui est a rendre ce jour-la, et le lendemain."""
    due = {c.task.id: c.due_on for c in chosen}
    tomorrow = day + timedelta(days=1)
    return (
        sum(b.minutes for b in blocks if due[b.task_id] == day),
        sum(b.minutes for b in blocks if due[b.task_id] == tomorrow),
    )


@dataclass(frozen=True)
class _Try:
    frame: DayFrame | None = None
    covered: tuple[int, int] = (0, 0)


def _try(
    now: datetime,
    day: date,
    tz: ZoneInfo,
    agenda: Sequence[AgendaView],
    chosen: Sequence[Candidate],
    hours: Interval,
    meals: Sequence[Pause],
    latest: datetime | None,
    effort: int,
    rest: bool,
) -> _Try:
    """La plage la plus courte, dans `hours`, qui place le plus de travail sans depasser
    `effort` ; ce qui est a rendre le plus tot compte d'abord."""
    window = Interval(max(hours.start, round_up(now.astimezone(UTC) + GET_READY)), hours.end)
    if window.start >= window.end:
        return _Try()
    # L'agenda est reduit une seule fois a ce qui touche ces heures : un calendrier de milliers
    # de creneaux ne doit pas etre relu a chaque quart d'heure essaye.
    taken = busy_intervals(agenda, Interval(window.start - AFTER_EVENT, window.end))
    need = min(MIN_BLOCK_MINUTES, *(c.minutes for c in chosen))
    start = _start(window, taken, meals, need, rest)
    if start is None or (latest is not None and start > latest):
        return _Try()
    best: tuple[tuple[int, int, int], datetime] | None = None
    covered = (0, 0)
    end = start
    while end < hours.end:
        end = min(end + timedelta(minutes=GRID_MINUTES), hours.end)
        span = Interval(start, end)
        # Comme plan_day avec ce cadre : seuls les repas qui y tiennent en font partie.
        pauses = [m for m in meals if start <= m.start and m.end <= end]
        slots = free_slots(span, busy_intervals((), span, [*taken, *_spans(pauses)]))
        blocks, _ = fill(slots, chosen, day)
        planned = sum(b.minutes for b in blocks)
        if not blocks or planned > effort:
            continue
        if any(b.start < m.end and b.end > m.start for b in blocks for m in meals):
            continue  # un repas ne tient pas encore dans la plage : elle finit avant ou apres
        soon = _covered(blocks, chosen, day)
        score = (*soon, planned)
        if best is None or score > best[0]:
            best, covered = (score, blocks[-1].end), soon
    if best is None:
        return _Try()
    finish = max(best[1], start + timedelta(minutes=MIN_FRAME_MINUTES))
    inside = tuple(m for m in meals if start <= m.start and m.end <= finish)
    return _Try(DayFrame(day, False, start, finish, inside, proposed=True), covered)


def _spill(
    day: date,
    tz: ZoneInfo,
    agenda: Sequence[AgendaView],
    chosen: Sequence[Candidate],
    following: DayFrame | None,
) -> int:
    """Minutes a rendre le lendemain qui ne tiennent pas le lendemain : a faire ce jour-la.
    `following` : le cadre donne pour le lendemain, s'il existe."""
    tomorrow = day + timedelta(days=1)
    due = [c for c in chosen if c.due_on == tomorrow]
    if following is None:
        window, pauses = Interval(_at(tomorrow, OPENS, tz), _at(tomorrow, CLOSES, tz)), None
    elif following.start is None or following.end is None:
        return _total(due)  # pas de travail demain
    else:
        window, pauses = Interval(following.start, following.end), following.breaks
    spans = _spans(_meals(tomorrow, tz) if pauses is None else pauses)
    _, left = fill(free_slots(window, busy_intervals(agenda, window, spans)), due, tomorrow)
    return max(sum(item.minutes for item in left), _total(due) - MOST_MINUTES)


def _hours(day: date, tz: ZoneInfo, wishes: Wishes, pressed: bool) -> Interval:
    """Les heures ou chercher : les siennes, sinon celles des regles 1 et 5."""
    midnight = day_bounds(day, tz)[1]
    before, after = wishes.not_before, wishes.not_after
    if before is not None:
        opens = before
    elif after is not None and DAWN < after <= OPENS:
        opens = OPENS_PRESSED if after > time(8, 30) else DAWN  # tot, puisqu'il le dit
    else:
        opens = OPENS_PRESSED if pressed else OPENS
    if after is not None and after > opens:
        closes = _at(day, after, tz)
    elif after is not None or pressed or (before is not None and before >= EVENING):
        closes = midnight  # « pas apres 1 h » : la proposition s'arrete a minuit
    else:
        closes = _at(day, CLOSES, tz)
    return Interval(_at(day, opens, tz), closes)


def _his_hours(day: date, tz: ZoneInfo, wishes: Wishes, given: DayFrame) -> Interval | None:
    """Sa plage, avec la borne qu'il vient de changer ; None : elle n'a plus de sens, donc une
    nouvelle proposition. Une nuit finit le lendemain : « pas avant 1 h » y est le lendemain."""
    if given.start is None or given.end is None:
        return None
    start, end = given.start, given.end
    if wishes.not_before is not None:
        start = _at(day, wishes.not_before, tz)
        after_midnight = _at(day + timedelta(days=1), wishes.not_before, tz)
        if start < given.start and after_midnight < given.end:
            start = after_midnight
    if wishes.not_after is not None:
        end = _at(day, wishes.not_after, tz)
        after_midnight = _at(day + timedelta(days=1), wishes.not_after, tz)
        if end <= start and after_midnight <= given.end:
            end = after_midnight
    return Interval(start, end) if start < end else None


def choose(
    now: datetime,
    day: date,
    tz: ZoneInfo,
    agenda: Sequence[AgendaView],
    tasks: Sequence[TaskView],
    wishes: Wishes = NO_WISHES,
    *,
    following: DayFrame | None = None,
    given: DayFrame | None = None,
    finished: bool = False,
) -> Proposal:
    """Le cadre propose pour le jour `day` (aujourd'hui ou plus tard), vu a l'instant `now`.

    `agenda` couvre ce jour et le lendemain. `given` : la plage que l'utilisateur a donnee et
    dont il discute (`wishes`). `finished` : sa plage est finie ; seul ce qui est a rendre ce
    jour-la peut encore etre propose."""
    chosen = candidates(tasks)
    his = None if given is None else _his_hours(day, tz, wishes, given)
    if given is not None and his is not None and chosen:
        effort = wishes.minutes or his.minutes
        found = _try(now, day, tz, agenda, chosen, his, given.breaks, None, effort, rest=False)
        return Proposal(found.frame, "usual" if found.frame is not None else "full")
    meals = _meals(day, tz)
    due_today = _total([c for c in chosen if c.due_on == day])
    if finished and not due_today:
        return Proposal(None, "finished")
    if not chosen:
        return Proposal(None, "no_task")

    usual = _Try()
    if not finished:
        hours = _hours(day, tz, wishes, pressed=False)
        latest = _at(day, LATEST_START, tz) if wishes.not_before is None else None
        effort = wishes.minutes or daily_minutes(chosen, day)
        usual = _try(now, day, tz, agenda, chosen, hours, meals, latest, effort, rest=True)

    spill = 0 if finished else _spill(day, tz, agenda, chosen, following)
    if usual.covered[0] < due_today or usual.covered[1] < spill:
        hours = _hours(day, tz, wishes, pressed=True)
        effort = wishes.minutes or min(due_today + spill, MOST_MINUTES)
        pressed = _try(now, day, tz, agenda, chosen, hours, meals, None, effort, rest=False)
        if pressed.covered > usual.covered:
            return Proposal(pressed.frame, "deadline")
    if usual.frame is not None:
        return Proposal(usual.frame, "usual")
    if finished:
        return Proposal(None, "finished")
    late = round_up(now.astimezone(UTC) + GET_READY) > _at(day, LATEST_START, tz)
    return Proposal(None, "late" if late else "full")


# ------------------------------------------------------------------- texte
_NOTHING: Final[dict[Reason, str]] = {
    "no_task": "Aucune tâche à faire : rien à proposer.",
    "late": "Il est trop tard pour commencer aujourd'hui.",
    "full": "Aucun moment libre assez long dans ces heures.",
    "finished": "Ta plage de travail est finie.",
}


def explain(
    proposal: Proposal | None,
    following: DayPlan | None,
    tasks: Sequence[TaskView],
    tz: ZoneInfo,
) -> str | None:
    """Ce que Lorakus propose, en une ou deux phrases ; None quand l'utilisateur a donne sa
    journee. `following` : le plan du lendemain, quand ce jour-la n'en a pas."""
    if proposal is None:
        return None
    frame = proposal.frame
    if frame is not None and frame.start is not None and frame.end is not None:
        hours = f"de {local_clock(frame.start, tz)} à {local_clock(frame.end, tz)}"
        text = f"Lorakus te propose {hours}."
        if proposal.reason == "deadline":
            text += " Une échéance est trop proche pour attendre."
        return text
    text = _NOTHING[proposal.reason]
    if following is not None and following.blocks:
        first = following.blocks[0]
        title = next((t.title for t in tasks if t.id == first.task_id), "")
        text += f" Demain, commence à {local_clock(first.start, tz)} par « {title} »."
    return text
