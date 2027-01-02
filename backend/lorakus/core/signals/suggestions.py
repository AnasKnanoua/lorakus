"""« Quoi faire ? » (PR 65b) : quelle tache commencer maintenant, et pourquoi. Sans IA.

**Le plan d'abord** (D-AD) : les taches du plan que montre « Ma journee » (today.read_today),
dans l'ordre de leurs heures, ou celles du plan de demain quand rien n'est prevu aujourd'hui.
Deux ecrans ne disent donc jamais deux choses differentes. Une heure qui n'est pas pour tout de
suite est ecrite (« Prevu a 15 h 45, apres ... »).

Puis ce qui n'a pas de place dans le plan. L'urgence est celle des rappels (urgency.assess,
memes entrees que postpone.task_urgency). Des regles pures, dans l'ordre :

1. ce qui est a rendre aujourd'hui, comme dans le plan : il est encore temps ;
2. les retards, le plus ancien d'abord ;
3. l'urgence : critique, haute, normale ;
4. l'echeance la plus proche ;
5. les taches sans date, a la fin (etapes de projet comprises) ;
6. a egalite, l'ordre du planificateur (planner.candidates : priorite, duree, anciennete).

Une seule proposition par tache : d'une tache decoupee, sa prochaine etape, sinon « Autre
chose » montrerait cinq fois le meme travail. Son urgence reste celle de la tache entiere,
comme pour son rappel. Une tache dont toutes les etapes sont faites est proposee elle-meme,
apres celles de meme urgence et de meme date : son retard serait rappele, il reste a la finir.

Lecture seule : rien n'est ecrit, et proposer une tache ne repond pas a son rappel.
"""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import day_bounds, local_today
from lorakus.core.account.dates import french_date, relative_day
from lorakus.core.account.service import user_timezone
from lorakus.core.planning.days import local_clock
from lorakus.core.planning.planner import Block, candidates
from lorakus.core.planning.service import AgendaView, TaskView, agenda_for_days
from lorakus.core.planning.today import read_today
from lorakus.core.signals.models import SignalRow
from lorakus.core.signals.policy import TEST_SIGNAL
from lorakus.core.signals.service import task_ref
from lorakus.core.signals.urgency import NORMAL, Level, Urgency, assess

MAX_SUGGESTIONS: Final = 5
# Une proposition laisse 10 minutes, puis attend le quart d'heure : en dessous d'une demi-heure,
# c'est maintenant.
SOON: Final = timedelta(minutes=30)
_RANK: Final[dict[Level, int]] = {"critical": 0, "high": 1, "normal": 2}


@dataclass(frozen=True)
class Suggestion:
    """Une tache a commencer (ou l'etape suivante d'une tache), et sa raison."""

    task: TaskView
    whole: TaskView  # la tache entiere : la meme, ou celle dont `task` est une etape
    due_on: date | None
    urgency: Urgency
    reason: str
    starts_at: datetime | None = None  # son premier bloc du plan ; None : pas dans le plan
    planned: str | None = None  # quand, en une phrase ; None : maintenant, ou pas de place
    early: bool = False  # un examen dont la prochaine seance n'est pas pour aujourd'hui

    @property
    def group(self) -> uuid.UUID:
        return _group(self.task)


def _group(task: TaskView) -> uuid.UUID:
    """Le travail dont fait partie cette tache : la tache entiere, meme si elle n'est pas dans la
    liste lue (MAX_LIST), ou `whole` est alors l'etape elle-meme."""
    return task.parent_id or task.id


def _reason(task: TaskView, due: date | None, today: date, urgency: Urgency) -> str:
    if due is None:
        text = "Sans date limite."
    elif urgency.overdue:
        text = f"En retard : c'était à rendre {relative_day(due, today)} ({french_date(due)})."
    else:
        text = f"À rendre {relative_day(due, today)} ({french_date(due)})."
        if urgency.level == "critical":
            text += " Le temps commence à manquer."
    if task.subtasks > 0 and task.open_subtasks == 0 and task.spread_from is None:
        text += " Toutes ses étapes sont faites : il reste à la terminer."
    return text


def rank(
    now: datetime,
    tasks: Sequence[TaskView],
    agenda: Sequence[AgendaView],
    tz: ZoneInfo,
    planned: Collection[uuid.UUID] = (),
) -> list[Suggestion]:
    """Les taches ouvertes a proposer, la premiere d'abord ; l'agenda va jusqu'aux echeances.
    `planned` : celles du plan montre, qui peut etre celui de demain."""
    today = local_today(now, tz)
    by_id = {task.id: task for task in tasks}
    # Par tache entiere : sa premiere etape a faire, ou elle-meme si elle n'en a plus.
    chosen: dict[uuid.UUID, TaskView] = {}
    early: set[uuid.UUID] = set()
    for candidate in candidates(tasks, today):
        chosen.setdefault(_group(candidate.task), candidate.task)
    for task in tasks:
        # Un examen dont aucune seance n'est pour aujourd'hui : rien a commencer avant son jour,
        # sauf si le plan montre la donne deja.
        waits = task.spread_from is not None and task.due_on is not None and today < task.due_on
        if task.status != "open" or task.parent_id is not None or task.id in chosen:
            continue
        if not waits or task.id in planned:
            chosen[task.id] = task
            if waits:
                early.add(task.id)
    found: list[Suggestion] = []
    for ident, task in chosen.items():
        whole = by_id.get(ident, task)
        due = whole.due_on or task.due_on
        urgency = (
            NORMAL
            if due is None
            else assess(now, day_bounds(due, tz)[1], whole.minutes_left, agenda)
        )
        reason = _reason(task, due, today, urgency)
        found.append(Suggestion(task, whole, due, urgency, reason, early=ident in early))
    # Un retard est critique et son jour est passe : il vient donc juste apres ce jour-ci.
    return sorted(
        found,
        key=lambda s: (
            s.due_on != today,
            s.due_on == today and s.whole.spread_from is not None,  # un devoir se rend d'abord
            _RANK[s.urgency.level],
            s.due_on or date.max,
        ),
    )


def _planned(
    now: datetime, start: datetime, agenda: Sequence[AgendaView], tz: ZoneInfo
) -> str | None:
    if start - now < SOON:
        return None
    day = {0: "", 1: "demain "}.get((start.astimezone(tz).date() - local_today(now, tz)).days)
    if day is None:
        day = f"le {french_date(start.astimezone(tz).date())} "
    text = f"Prévu {day}à {local_clock(start, tz)}"
    # Ce qui le retient, s'il se termine juste avant : « apres « Machine Learning » ».
    ended = [
        (e.ends_at, e.title)
        for e in agenda
        if e.ends_at is not None and now < e.ends_at <= start < e.ends_at + timedelta(hours=1)
    ]
    return f"{text}, après « {max(ended)[1]} »." if ended else f"{text}."


def follow(
    now: datetime,
    ranked: Sequence[Suggestion],
    blocks: Sequence[Block],
    tasks: Mapping[str, TaskView],
    agenda: Sequence[AgendaView],
    tz: ZoneInfo,
) -> list[Suggestion]:
    """Les taches du plan, dans l'ordre de leurs heures, puis les autres dans le leur."""
    first: dict[uuid.UUID, Block] = {}
    for block in blocks:  # deja dans l'ordre du temps
        first.setdefault(_group(tasks[str(block.task_id)]), block)
    by_group = {_group(s.task): s for s in ranked}
    planned = [
        replace(
            by_group[group],
            task=tasks[str(block.task_id)],
            starts_at=block.start,
            planned=_planned(now, block.start, agenda, tz),
        )
        for group, block in first.items()
    ]
    return [*planned, *(s for s in ranked if _group(s.task) not in first)]


async def _reminders(
    session: AsyncSession, tasks: Sequence[uuid.UUID], now: datetime
) -> dict[uuid.UUID, uuid.UUID]:
    """Par tache, son rappel encore ouvert (carte affichee, repoussee ou a venir)."""
    rows = await session.scalars(
        select(SignalRow)
        .where(
            SignalRow.subject_ref.in_([f"task:{ident}" for ident in tasks]),
            SignalRow.status.in_(("active", "done")),
            SignalRow.closed_at.is_(None),
            SignalRow.expires_at > now,
            SignalRow.name != TEST_SIGNAL,
        )
        .order_by(SignalRow.strength.desc(), SignalRow.created_at, SignalRow.id)
    )
    found: dict[uuid.UUID, uuid.UUID] = {}
    for row in rows:
        if (ref := task_ref(row.subject_ref)) is not None:
            found.setdefault(ref, row.id)
    return found


async def ranked(session: AsyncSession, now: datetime) -> list[Suggestion]:
    """Toutes les taches ouvertes, la premiere a faire d'abord. Lue aussi par la proposition du
    temps libre (free_time.py) : la notification et l'ecran ne disent jamais deux choses."""
    tz = await user_timezone(session)
    today = local_today(now, tz)
    view = await read_today(session, now)  # la meme lecture que « Ma journee »
    tasks = list(view.tasks.values())
    last = max((t.due_on for t in tasks if t.due_on is not None), default=today)
    agenda = await agenda_for_days(session, today, max(1, (last - today).days + 1), tz)
    blocks = view.plan.blocks or (view.following.blocks if view.following is not None else ())
    groups = {_group(view.tasks[str(block.task_id)]) for block in blocks}
    return follow(now, rank(now, tasks, agenda, tz, groups), blocks, view.tasks, agenda, tz)


async def suggest(
    session: AsyncSession, now: datetime
) -> list[tuple[Suggestion, uuid.UUID | None]]:
    """Cinq propositions au plus, chacune avec le rappel que « Je commence » doit fermer."""
    best = (await ranked(session, now))[:MAX_SUGGESTIONS]
    reminders = await _reminders(session, [s.whole.id for s in best], now)
    return [(s, reminders.get(s.whole.id)) for s in best]
