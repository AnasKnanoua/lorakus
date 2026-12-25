"""« Quoi faire ? » (PR 65b) : quelle tache commencer maintenant, et pourquoi. Sans IA.

L'urgence est celle des rappels (urgency.assess, memes entrees que postpone.task_urgency) : le
bouton et les notifications ne se contredisent jamais. Des regles pures, dans l'ordre :

1. les retards, le plus ancien d'abord ;
2. l'urgence : critique, haute, normale ;
3. l'echeance la plus proche ;
4. les taches sans date, a la fin (etapes de projet comprises) ;
5. a egalite, l'ordre du planificateur (planner.candidates : priorite, duree, anciennete).

Une seule proposition par tache : d'une tache decoupee, sa prochaine etape, sinon « Autre
chose » montrerait cinq fois le meme travail. Son urgence reste celle de la tache entiere,
comme pour son rappel. Une tache dont toutes les etapes sont faites est proposee elle-meme,
apres celles de meme urgence et de meme date : son retard serait rappele, il reste a la finir.

Lecture seule : rien n'est ecrit, et proposer une tache ne repond pas a son rappel.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import day_bounds, local_today
from lorakus.core.account.dates import french_date, relative_day
from lorakus.core.account.service import user_timezone
from lorakus.core.planning.planner import candidates
from lorakus.core.planning.service import (
    MAX_LIST,
    AgendaView,
    TaskView,
    agenda_for_days,
    list_tasks,
)
from lorakus.core.signals.models import SignalRow
from lorakus.core.signals.policy import TEST_SIGNAL
from lorakus.core.signals.service import task_ref
from lorakus.core.signals.urgency import NORMAL, Level, Urgency, assess

MAX_SUGGESTIONS: Final = 5
_RANK: Final[dict[Level, int]] = {"critical": 0, "high": 1, "normal": 2}


@dataclass(frozen=True)
class Suggestion:
    """Une tache a commencer (ou l'etape suivante d'une tache), et sa raison."""

    task: TaskView
    whole: TaskView  # la tache entiere : la meme, ou celle dont `task` est une etape
    due_on: date | None
    urgency: Urgency
    reason: str


def _reason(task: TaskView, due: date | None, today: date, urgency: Urgency) -> str:
    if due is None:
        text = "Sans date limite."
    elif urgency.overdue:
        text = f"En retard : c'était à rendre {relative_day(due, today)} ({french_date(due)})."
    else:
        text = f"À rendre {relative_day(due, today)} ({french_date(due)})."
        if urgency.level == "critical":
            text += " Le temps commence à manquer."
    if task.subtasks > 0 and task.open_subtasks == 0:
        text += " Toutes ses étapes sont faites : il reste à la terminer."
    return text


def rank(
    now: datetime, tasks: Sequence[TaskView], agenda: Sequence[AgendaView], tz: ZoneInfo
) -> list[Suggestion]:
    """Les taches ouvertes a proposer, la premiere d'abord ; l'agenda va jusqu'aux echeances."""
    today = local_today(now, tz)
    by_id = {task.id: task for task in tasks}
    # Par tache entiere : sa premiere etape a faire, ou elle-meme si elle n'en a plus.
    chosen: dict[uuid.UUID, TaskView] = {}
    for candidate in candidates(tasks):
        chosen.setdefault(candidate.task.parent_id or candidate.task.id, candidate.task)
    for task in tasks:
        if task.status == "open" and task.parent_id is None:
            chosen.setdefault(task.id, task)
    found: list[Suggestion] = []
    for ident, task in chosen.items():
        whole = by_id.get(ident, task)
        due = whole.due_on or task.due_on
        urgency = (
            NORMAL
            if due is None
            else assess(now, day_bounds(due, tz)[1], whole.estimate_minutes, agenda)
        )
        found.append(Suggestion(task, whole, due, urgency, _reason(task, due, today, urgency)))
    # Un retard est critique et son jour est passe : il vient donc avant tout le reste.
    return sorted(found, key=lambda s: (_RANK[s.urgency.level], s.due_on or date.max))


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


async def suggest(
    session: AsyncSession, now: datetime
) -> list[tuple[Suggestion, uuid.UUID | None]]:
    """Cinq propositions au plus, chacune avec le rappel que « Je commence » doit fermer."""
    tz = await user_timezone(session)
    today = local_today(now, tz)
    tasks = await list_tasks(session, "open", MAX_LIST)
    last = max((t.due_on for t in tasks if t.due_on is not None), default=today)
    agenda = await agenda_for_days(session, today, max(1, (last - today).days + 1), tz)
    best = rank(now, tasks, agenda, tz)[:MAX_SUGGESTIONS]
    reminders = await _reminders(session, [s.whole.id for s in best], now)
    return [(s, reminders.get(s.whole.id)) for s in best]
