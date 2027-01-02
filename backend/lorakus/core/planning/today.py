"""Vue « Aujourd'hui » (PR 47, 49 et D-AD) : le cadre du jour, l'agenda, le plan propose, les
retards, les echeances.

Le cadre est celui que l'utilisateur a donne ; sinon Lorakus en propose un (proposal.py), et
`plan.frame.proposed` le dit. Quand rien n'est propose aujourd'hui (trop tard, agenda plein,
plage finie), la vue donne aussi le plan du lendemain.

Le jour « en cours » est celui d'hier tant que sa plage de travail n'est pas finie (nuit
blanche) : a 2 h du matin, on est encore dans la journee de la veille. Seule une plage donnee
compte ici ; une proposition s'arrete a minuit.

Une lecture, rien d'autre : la vue est recalculee a chaque demande, a partir de l'agenda, des
taches ouvertes et de l'heure du compte. Elle n'ecrit ni creneau, ni tache, ni trace. La route
qui la sert ouvre d'ailleurs une transaction en lecture seule : PostgreSQL lui-meme refuserait
une ecriture.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import day_bounds, local_today
from lorakus.core.account.service import timezone_name, user_timezone
from lorakus.core.planning.days import current_day, get_frame
from lorakus.core.planning.planner import DayPlan, plan_day, work_window
from lorakus.core.planning.proposal import (
    NO_WISHES,
    OPENS,
    Proposal,
    Wishes,
    choose,
    explain,
    warn,
)
from lorakus.core.planning.service import (
    MAX_LIST,
    AgendaView,
    TaskView,
    agenda_for_days,
    list_tasks,
)

# « Echeances » : aujourd'hui et les sept jours suivants.
UPCOMING_DAYS: Final = 7


@dataclass(frozen=True)
class TodayView:
    day: date
    timezone: str
    now: datetime
    # Creneaux qui touchent ce jour ou sa plage de travail, journees entieres d'abord.
    agenda: tuple[AgendaView, ...]
    plan: DayPlan
    tasks: dict[str, TaskView]  # taches ouvertes, par identifiant
    overdue: tuple[TaskView, ...]  # echeance passee, la plus ancienne d'abord
    upcoming: tuple[TaskView, ...]  # echeance d'aujourd'hui a J+7, la plus proche d'abord
    # Ce que Lorakus propose, en une phrase ; None quand l'utilisateur a donne sa journee.
    note: str | None = None
    following: DayPlan | None = None  # le lendemain, quand rien n'est propose aujourd'hui
    warning: str | None = None  # a rendre aujourd'hui ou demain, et ca ne tient plus


def upcoming_tasks(tasks: list[TaskView], today: date) -> tuple[TaskView, ...]:
    last = today + timedelta(days=UPCOMING_DAYS)
    return tuple(t for t in tasks if t.due_on is not None and today <= t.due_on <= last)


def without_date(view: TodayView, module: str) -> tuple[TaskView, ...]:
    """Les taches de ce module dont la date reste a dire, la plus ancienne d'abord. Une etape suit
    sa tache."""
    found = [
        t
        for t in view.tasks.values()
        if t.owner_module == module and t.due_on is None and t.parent_id is None
    ]
    return tuple(sorted(found, key=lambda t: (t.created_at, t.title)))


def last_day_due(view: TodayView) -> date:
    """Le dernier jour « a rendre aujourd'hui ». Pendant une nuit de travail, la journee en cours
    est celle de la veille, mais la date a change : ce qui est a rendre a la nouvelle date compte
    aussi."""
    local = local_today(view.now, ZoneInfo(view.timezone))
    return local if local == view.day + timedelta(days=1) else view.day


def due_between(view: TodayView, first: date, last: date | None = None) -> tuple[TaskView, ...]:
    """Ce qui est a rendre de `first` a `last` (None : sans fin), la plus proche d'abord. Une etape
    n'est pas dite en plus de sa tache, sauf si elle est a rendre un autre jour."""
    tasks = list(view.tasks.values())
    due = {t.id: t.due_on for t in tasks}
    chosen = [
        (t.due_on, n, t)
        for n, t in enumerate(tasks)
        if t.due_on is not None
        and first <= t.due_on
        and (last is None or t.due_on <= last)
        and (t.parent_id is None or due.get(t.parent_id) != t.due_on)
    ]
    return tuple(task for _, _, task in sorted(chosen, key=lambda item: item[:2]))


def _touches(entry: AgendaView, day: date, start: datetime, end: datetime) -> bool:
    if entry.starts_at is None or entry.ends_at is None:  # journee entiere : ce jour-la
        return entry.start_date is not None and entry.start_date <= day < (entry.end_date or day)
    return entry.starts_at < end and entry.ends_at > start


async def read_today(
    session: AsyncSession, now: datetime, *, asked: bool = False, undated_of: str | None = None
) -> TodayView:
    """La journee de l'utilisateur de la session, vue a l'instant `now` (aware)."""
    tz = await user_timezone(session)
    return await read_day(
        session, now, await current_day(session, now, tz), asked=asked, undated_of=undated_of
    )


async def read_day(
    session: AsyncSession,
    now: datetime,
    day: date,
    wishes: Wishes = NO_WISHES,
    *,
    asked: bool = False,
    undated_of: str | None = None,
) -> TodayView:
    """La vue d'un jour donne (le lendemain pour le briefing, P5), vue a l'instant `now` :
    meme calcul que « Ma journee », avec le cadre et l'agenda de ce jour-la. `wishes` : ce que
    l'utilisateur dit en discutant le plan ; une nouvelle proposition remplace alors le cadre
    donne, dans cette lecture seulement. `asked` : il le demande lui-meme (le chat, pas la
    page) ; il est donc disponible, meme tard ou une fois sa plage finie. `undated_of` : voir
    `list_tasks`."""
    tz = await user_timezone(session)
    given = await get_frame(session, day)
    next_day = day + timedelta(days=1)
    next_given = await get_frame(session, next_day)
    # Trois jours : le lendemain sert a decider si une echeance peut attendre, et le plan du
    # lendemain regarde lui aussi le jour d'apres.
    agenda = await agenda_for_days(session, day, 3, tz)
    tasks = await list_tasks(session, "open", MAX_LIST, undated_of=undated_of)

    over = given is not None and not given.off and work_window(now, given) is None
    # Une nuit de travail finie avant 10 h n'est pas la journee : le jour reste a proposer.
    morning = datetime.combine(day, OPENS, tzinfo=tz)
    early = given is not None and given.end is not None and given.end <= morning
    proposal: Proposal | None = None
    # « Moins » un jour sans travail ne le rouvre pas : seule une heure dite le fait.
    closed = given is not None and given.off and wishes == Wishes(minutes=wishes.minutes)
    if given is None or over or (wishes != NO_WISHES and not closed):
        proposal = choose(
            now,
            day,
            tz,
            agenda,
            tasks,
            wishes,
            following=next_given,
            given=None if over else given,
            finished=over and wishes == NO_WISHES and not (asked or early),
            asked=asked,
        )
    frame = given if proposal is None or proposal.frame is None else proposal.frame
    following: DayPlan | None = None
    if proposal is not None and proposal.frame is None and day == local_today(now, tz):
        later = next_given or choose(now, next_day, tz, agenda, tasks).frame
        following = plan_day(now, later, agenda, tasks)

    plan = plan_day(now, frame, agenda, tasks)
    start, end = day_bounds(day, tz)
    if frame is not None and frame.end is not None:
        end = max(end, frame.end)  # une plage qui passe minuit
    return TodayView(
        day=day,
        timezone=await timezone_name(session),
        now=now,
        agenda=tuple(e for e in agenda if _touches(e, day, start, end)),
        plan=plan,
        tasks={str(t.id): t for t in tasks},
        overdue=tuple(t for t in tasks if t.overdue(day)),
        upcoming=upcoming_tasks(tasks, day),
        note=explain(proposal, following, tasks, tz, plan),
        following=following,
        warning=warn(plan, day, local_today(now, tz), tz, agenda, next_given),
    )
