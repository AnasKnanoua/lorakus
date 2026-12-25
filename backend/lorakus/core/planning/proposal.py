"""Quand travailler, si l'utilisateur ne l'a pas dit (D-AD, ADR 0018) : Lorakus choisit.

Des fonctions pures : aucune base, aucun reseau, aucun LLM (D-M). `choose` rend un cadre du
jour marque `proposed` (une plage et ses repas) ; le planificateur (planner.py) le remplit
comme un cadre donne. Le confirmer par une carte garde donc le meme plan. Un cadre propose
n'est jamais enregistre : il est recalcule a chaque lecture.

**Aucun plafond de travail** : la quantite vient de ce qu'il y a a faire et du temps libre. Peu
de taches font une journee courte, beaucoup une journee longue. Les regles :

1. **Heures** : de 10 h a 22 h, et rien ne commence apres 21 h. Debut au premier moment libre
   d'une demi-heure (ou de la plus courte tache), 10 minutes apres maintenant au plus tot, et
   une demi-heure apres un creneau de l'agenda. La plage finit avec le dernier travail place.
2. **Repas** : 12 h 30 - 13 h 30 et 19 h 30 - 20 h 30 restent libres.
3. **Ordre** (planner.py) : ce qui risque de ne pas etre pret a temps, puis les retards, puis
   les autres echeances, puis ce qui n'en a pas.
4. **Tard le soir, ou agenda plein** : rien ce jour-la, on commence le lendemain.
5. **Sauf s'il le demande** (`asked`, le chat) : il est disponible. Les heures commencent
   maintenant et vont au moins 3 h plus loin, meme apres minuit ; la nuit (avant 6 h), 3 h.
6. **Ou si l'echeance l'impose** : ce qui est a rendre ce jour-la, ou le lendemain sans y
   tenir, elargit les heures (de 8 h a minuit, sans la demi-heure apres un creneau), jusqu'a
   ce que ce travail soit place.
7. **Ce que l'utilisateur dit l'emporte** (`Wishes`) : « pas avant 18 h », « pas apres 20 h »,
   « moins » remplacent les nombres ci-dessus. S'il avait deja donne sa plage, le reste de
   cette plage tient : « moins » ne sort jamais de ses heures ni de ses pauses.

Ces heures sont une proposition a discuter, pas une connaissance de ses habitudes.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Final, Literal
from zoneinfo import ZoneInfo

from lorakus.core.account.clock import day_bounds
from lorakus.core.account.dates import duration, french_date
from lorakus.core.planning.days import (
    MAX_FRAME_MINUTES,
    MIN_FRAME_MINUTES,
    DayFrame,
    Pause,
    local_clock,
)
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
AHEAD: Final = timedelta(hours=3)  # demande tard, ou « pas avant 21 h » : au moins jusque-la
GET_READY: Final = timedelta(minutes=10)
AFTER_EVENT: Final = timedelta(minutes=30)
MEALS: Final = ((time(12, 30), time(13, 30)), (time(19, 30), time(20, 30)))

Reason = Literal["usual", "night", "deadline", "no_task", "late", "full", "finished"]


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
    agenda: Sequence[AgendaView],
    chosen: Sequence[Candidate],
    hours: Interval,
    meals: Sequence[Pause],
    latest: datetime | None = None,
    minutes: int | None = None,
    rest: bool = False,
    pressed: bool = False,
    until: datetime | None = None,
    spill: int | None = None,
) -> _Try:
    """La plage la plus courte, dans `hours`, qui place le plus de travail (au plus `minutes`,
    s'il l'a dit). `pressed` : elle ne va pas plus loin que ce qui presse, ou que `until` ; du
    travail a rendre le lendemain, seuls `spill` minutes pressent (le reste y tient)."""
    window = Interval(max(hours.start, round_up(now.astimezone(UTC) + GET_READY)), hours.end)
    for meal in meals:  # une plage ne finit pas au milieu d'un repas
        if meal.start < window.end < meal.end:
            window = Interval(window.start, meal.start)
    if window.start >= window.end:
        return _Try()
    # L'agenda est reduit une seule fois a ce qui touche ces heures : un calendrier de milliers
    # de creneaux ne doit pas etre relu a chaque quart d'heure essaye.
    taken = busy_intervals(agenda, Interval(window.start - AFTER_EVENT, window.end))
    need = min(MIN_BLOCK_MINUTES, *(c.minutes for c in chosen))
    start = _start(window, taken, meals, need, rest)
    if start is None or (latest is not None and start > latest):
        return _Try()

    def blocks_until(end: datetime) -> list[Block]:
        # Comme plan_day avec ce cadre : seuls les repas qui y tiennent en font partie.
        span = Interval(start, end)
        pauses = [m for m in meals if start <= m.start and m.end <= end]
        slots = free_slots(span, busy_intervals((), span, [*taken, *_spans(pauses)]))
        blocks, _ = fill(slots, chosen, day)
        if any(b.start < m.end and b.end > m.start for b in blocks for m in meals):
            return []  # un repas ne tient pas encore dans la plage : elle finit avant ou apres
        return blocks

    ends = [window.end]
    if minutes is not None or pressed:
        steps = int((window.end - start) / timedelta(minutes=GRID_MINUTES))
        ends = [start + timedelta(minutes=GRID_MINUTES * n) for n in range(1, steps + 1)]
        if not ends or ends[-1] < window.end:
            ends.append(window.end)
    best: list[Block] = []
    score = (0, 0, 0)
    for end in ends:
        blocks = blocks_until(end)
        planned = sum(b.minutes for b in blocks)
        if minutes is not None and planned > minutes:
            continue
        due_today, due_next = _covered(blocks, chosen, day)
        if spill is not None:
            due_next = min(due_next, spill)
        found = (due_today, due_next, 0 if pressed and until is None else planned)
        if pressed and until is not None and end > until:
            found = (*found[:2], score[2])  # au-dela, seul ce qui presse compte
        if blocks and (not best or found > score):
            best, score = blocks, found
    if not best:
        return _Try()
    finish = max(best[-1].end, start + timedelta(minutes=MIN_FRAME_MINUTES))
    inside = tuple(m for m in meals if start <= m.start and m.end <= finish)
    return _Try(DayFrame(day, False, start, finish, inside, proposed=True), score[:2])


def _spill(
    day: date,
    tz: ZoneInfo,
    agenda: Sequence[AgendaView],
    due: Sequence[Candidate],
    following: DayFrame | None,
    opens: time = OPENS,
    closes: time | None = CLOSES,
) -> int:
    """Minutes de `due` (a rendre le lendemain) qui ne tiennent pas le lendemain : a faire ce
    jour-la. `following` : le cadre donne pour le lendemain, s'il existe."""
    tomorrow = day + timedelta(days=1)
    if following is None:
        end = day_bounds(tomorrow, tz)[1] if closes is None else _at(tomorrow, closes, tz)
        window, pauses = Interval(_at(tomorrow, opens, tz), end), None
    elif following.start is None or following.end is None:
        return _total(due)  # pas de travail demain
    else:
        window, pauses = Interval(following.start, following.end), following.breaks
    spans = _spans(_meals(tomorrow, tz) if pauses is None else pauses)
    _, left = fill(free_slots(window, busy_intervals(agenda, window, spans)), due, tomorrow)
    return sum(item.minutes for item in left)


def _hours(
    now: datetime, day: date, tz: ZoneInfo, wishes: Wishes, *, pressed: bool, here: bool
) -> Interval:
    """Les heures ou chercher : les siennes, sinon celles des regles 1, 5 et 6. `here` : il
    demande, aujourd'hui, donc il est disponible."""
    before, after = wishes.not_before, wishes.not_after
    midnight = day_bounds(day, tz)[1]
    if before is not None:
        opens = _at(day, before, tz)
    elif here:
        opens = now
    elif after is not None and DAWN < after <= OPENS:
        opens = _at(day, OPENS_PRESSED if after > time(8, 30) else DAWN, tz)  # il le dit
    else:
        opens = _at(day, OPENS_PRESSED if pressed else OPENS, tz)
    start = max(opens, now)
    if after is not None:
        closes = _at(day, after, tz)
        if closes <= start and (after <= DAWN or (before is not None and after <= before)):
            closes = _at(day + timedelta(days=1), after, tz)  # « jusqu'a 1 h » : cette nuit
    elif here and before is None and now.astimezone(tz).time() < DAWN:
        closes = start + AHEAD
    else:
        closes = midnight if pressed else _at(day, CLOSES, tz)
        if here or before is not None:
            closes = max(closes, round_up(start + AHEAD))
    return Interval(opens, min(closes, start + timedelta(minutes=MAX_FRAME_MINUTES)))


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
    asked: bool = False,
) -> Proposal:
    """Le cadre propose pour le jour `day` (aujourd'hui ou plus tard), vu a l'instant `now`.

    `agenda` couvre ce jour et le lendemain. `given` : la plage que l'utilisateur a donnee et
    dont il discute (`wishes`). `finished` : sa plage est finie ; seul ce qui est a rendre ce
    jour-la peut encore etre propose. `asked` : il demande lui-meme (chat), donc il est la."""
    now = now.astimezone(UTC)
    chosen = candidates(tasks)
    minutes = wishes.minutes
    his = None if given is None else _his_hours(day, tz, wishes, given)
    if given is not None and his is not None and chosen:
        found = _try(now, day, agenda, chosen, his, given.breaks, minutes=minutes)
        return Proposal(found.frame, "usual" if found.frame is not None else "full")
    meals = _meals(day, tz)
    due_today = _total([c for c in chosen if c.due_on == day])
    if finished and not due_today:
        return Proposal(None, "finished")
    if not chosen:
        return Proposal(None, "no_task")

    here = asked and now.astimezone(tz).date() == day
    usual = _Try()
    if not finished:
        hours = _hours(now, day, tz, wishes, pressed=False, here=here)
        latest = None if here or wishes.not_before is not None else _at(day, LATEST_START, tz)
        usual = _try(now, day, agenda, chosen, hours, meals, latest, minutes, rest=True)

    due_next = [c for c in chosen if c.due_on == day + timedelta(days=1)]
    spill = 0 if finished else _spill(day, tz, agenda, due_next, following)
    if usual.covered[0] < due_today or usual.covered[1] < spill:
        hours = _hours(now, day, tz, wishes, pressed=True, here=here)
        until = None if usual.frame is None else usual.frame.end
        pressed = _try(
            now,
            day,
            agenda,
            chosen,
            hours,
            meals,
            None,
            minutes,
            pressed=True,
            until=until,
            spill=spill,
        )
        if pressed.covered > usual.covered:
            return Proposal(pressed.frame, "deadline")
    if usual.frame is not None:
        late = here and wishes == NO_WISHES and _is_night(usual.frame, tz)
        return Proposal(usual.frame, "night" if late else "usual")
    if finished:
        return Proposal(None, "finished")
    late = round_up(now + GET_READY) > _at(day, LATEST_START, tz)
    return Proposal(None, "late" if late else "full")


def _is_night(frame: DayFrame, tz: ZoneInfo) -> bool:
    """Commence a une heure ou Lorakus ne proposerait rien de lui-meme."""
    if frame.start is None:
        return False
    start = frame.start.astimezone(tz).time()
    return start > LATEST_START or start < DAWN


def missing(
    plan: DayPlan,
    day: date,
    tz: ZoneInfo,
    agenda: Sequence[AgendaView],
    following: DayFrame | None,
) -> tuple[list[tuple[Candidate, int]], list[tuple[Candidate, int]]]:
    """Le travail a rendre ce jour-la, puis le lendemain, qui ne tient plus (minutes en trop).
    Le lendemain compte de 8 h a minuit, sauf si l'utilisateur en a donne le cadre."""
    if plan.frame is not None and plan.frame.off:
        return [], []  # il a decide de ne pas travailler
    left = {item.task_id: item.minutes for item in plan.leftovers}
    end = None if plan.frame is None or not plan.frame.proposed else plan.frame.end
    if end is not None and end <= _at(day, OPENS_PRESSED, tz):
        # Propose la nuit, a sa demande : toute la journee reste devant lui.
        due = [
            replace(c, minutes=left[c.task.id])
            for c in plan.candidates
            if c.due_on == day and c.task.id in left
        ]
        over = _spill(day - timedelta(days=1), tz, agenda, due, None, OPENS_PRESSED, None)
        return _last(due, over), []
    late = [(c, left[c.task.id]) for c in plan.candidates if c.due_on == day and c.task.id in left]
    due = [
        replace(c, minutes=left[c.task.id])
        for c in plan.candidates
        if c.due_on == day + timedelta(days=1) and c.task.id in left
    ]
    over = _spill(day, tz, agenda, due, following, OPENS_PRESSED, None)
    return late, _last(due, over)


def _last(due: Sequence[Candidate], over: int) -> list[tuple[Candidate, int]]:
    """Les `over` minutes en trop, prises a la fin : le dernier place deborde le premier."""
    found: list[tuple[Candidate, int]] = []
    for candidate in reversed(due):
        if over <= 0:
            break
        found.append((candidate, min(over, candidate.minutes)))
        over -= candidate.minutes
    return found[::-1]


# ------------------------------------------------------------------- texte
_NOTHING: Final[dict[Reason, str]] = {
    "no_task": "Aucune tâche à faire : rien à proposer.",
    "late": "Il est trop tard pour commencer aujourd'hui.",
    "full": "Aucun moment libre assez long dans ces heures.",
    "finished": "Ta plage de travail est finie.",
}


ADVICE: Final = (
    "Fais d'abord l'essentiel, demande un délai, ou dis à Lorakus que tu peux travailler plus."
)


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _title(block: Block, tasks: Sequence[TaskView]) -> str:
    return _cut(next((t.title for t in tasks if t.id == block.task_id), ""), 80)


def explain(
    proposal: Proposal | None,
    following: DayPlan | None,
    tasks: Sequence[TaskView],
    tz: ZoneInfo,
    plan: DayPlan | None = None,
) -> str | None:
    """Ce que Lorakus propose, la premiere action d'abord, en une ou deux phrases ; None quand
    l'utilisateur a donne sa journee. `following` : le plan du lendemain, quand ce jour-la
    n'en a pas."""
    if proposal is None:
        return None
    frame = proposal.frame
    if frame is not None and frame.start is not None and frame.end is not None:
        hours = f"de {local_clock(frame.start, tz)} à {local_clock(frame.end, tz)}"
        text = f"Lorakus te propose {hours}"
        if plan is not None and plan.blocks:
            text += f", en commençant par « {_title(plan.blocks[0], tasks)} »"
        if proposal.reason == "deadline":
            return f"{text}. Une échéance est trop proche pour attendre."
        if proposal.reason == "night":
            return f"{text}. Demain est possible aussi."
        return f"{text}."
    text = _NOTHING[proposal.reason]
    if following is not None and following.blocks:
        first = following.blocks[0]
        title = _title(first, tasks)
        text += f" Demain, commence à {local_clock(first.start, tz)} par « {title} »."
    return text


def warn(
    plan: DayPlan,
    day: date,
    today: date,
    tz: ZoneInfo,
    agenda: Sequence[AgendaView],
    following: DayFrame | None,
) -> str | None:
    """Une phrase pour ce qui est a rendre tres vite et ne tient plus, et quoi faire ; None si
    tout tient. Jamais tu : le reste attend son jour, cela non."""
    parts: list[str] = []
    for when, late in zip(
        (day, day + timedelta(days=1)), missing(plan, day, tz, agenda, following), strict=True
    ):
        if not late:
            continue
        more = len(late) - 1
        others = "" if not more else f" et {more} autre{'s' if more > 1 else ''}"
        word = {today: "aujourd'hui", today + timedelta(days=1): "demain"}.get(when)
        due = word or f"le {french_date(when)}"
        lacking = duration(sum(minutes for _, minutes in late))
        parts.append(
            f"« {_cut(late[0][0].task.title, 40)} »{others}, à rendre {due} ({lacking} de trop)"
        )
    if not parts:
        return None
    return f"Le temps manque pour {' ; '.join(parts)}. {ADVICE}"
