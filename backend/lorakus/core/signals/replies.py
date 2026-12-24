"""Reponses aux rappels (PR 61) : retrouver le rappel vise, juger, appliquer. Sans modele.

Le modele de langage (chat, ou compréhension des messages Telegram) n'apporte qu'une
intention d'une liste fermee et, peut-etre, une heure. Tout le reste est ici : l'urgence est
recalculee comme pour la decision de prevenir (meme fonction), le verdict est rendu par
verdict.judge, et son effet se limite a l'etat du rappel, comme les boutons de sa carte :

- toujours « vu » : aucune notification ne suivra (une reaction suffit, ADR 0042) ;
- « c'est fait » a un rappel sans tache (revision du jour, briefing) ferme sa carte, comme « OK » ;
- un report accepte repousse la carte jusqu'a l'heure dite (elle revient dans Ma journee) ;
- jamais rien sur la tache elle-meme.

Chaque reponse est inscrite au journal d'audit : intention et verdict, jamais le texte.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import day_bounds, local_today
from lorakus.core.account.service import user_timezone
from lorakus.core.identity.service import audit
from lorakus.core.planning.service import (
    AgendaView,
    TaskNotFoundError,
    TaskView,
    agenda_for_days,
    get_task,
)
from lorakus.core.signals.models import InterventionRow, SignalRow
from lorakus.core.signals.policy import TEST_SIGNAL
from lorakus.core.signals.service import task_ref
from lorakus.core.signals.urgency import NORMAL, Urgency, assess
from lorakus.core.signals.verdict import Intent, Verdict, judge

# Sur Telegram, une reponse vise le dernier rappel notifie dans ce delai (le message du bot
# ne dit pas lequel : jamais de detail). Au-dela, ce n'est plus une reponse.
TELEGRAM_REPLY_WINDOW: Final = timedelta(hours=12)
# Rappels proposes au modele dans le chat.
MAX_LISTED: Final = 5


class ReminderNotFoundError(Exception):
    """Rappel inconnu, termine, ferme ou expire : rien a quoi repondre."""


@dataclass(frozen=True)
class TaskUrgency:
    """L'urgence d'un rappel et ce qui l'a donnee."""

    urgency: Urgency
    task: TaskView | None
    due_end: datetime | None  # fin du jour d'echeance (fuseau du compte)
    agenda: Sequence[AgendaView]
    tz: ZoneInfo
    today: date


async def task_urgency(session: AsyncSession, row: SignalRow, now: datetime) -> TaskUrgency:
    """L'urgence d'un signal lie a une tache qui a une echeance ; NORMAL sinon. L'agenda lu
    couvre aujourd'hui jusqu'au jour d'echeance (aujourd'hui seulement sans tache)."""
    tz = await user_timezone(session)
    today = local_today(now, tz)
    ref = task_ref(row.subject_ref)
    task = None
    if ref is not None:
        try:
            task = await get_task(session, ref)
        except TaskNotFoundError:
            task = None
    days = 1
    if task is not None and task.due_on is not None:
        days = max(1, (task.due_on - today).days + 1)
    agenda = await agenda_for_days(session, today, days, tz)
    if task is None or task.due_on is None:
        return TaskUrgency(NORMAL, task, None, agenda, tz, today)
    due_end = day_bounds(task.due_on, tz)[1]
    return TaskUrgency(
        assess(now, due_end, task.estimate_minutes, agenda), task, due_end, agenda, tz, today
    )


def _answerable(now: datetime):
    return (
        SignalRow.status.in_(("active", "done")),
        SignalRow.closed_at.is_(None),
        SignalRow.expires_at > now,
        SignalRow.name != TEST_SIGNAL,
    )


@dataclass(frozen=True)
class ReminderView:
    """Un rappel auquel on peut repondre, et ce que le verdict en dirait."""

    id: uuid.UUID
    title: str
    body: str
    notified: bool  # une notification est partie
    context: TaskUrgency


async def answerable(session: AsyncSession, now: datetime) -> list[ReminderView]:
    """Rappels visibles (carte creee) et encore ouverts, les plus forts d'abord."""
    rows = list(
        await session.scalars(
            select(SignalRow)
            .join(
                InterventionRow,
                (InterventionRow.signal_id == SignalRow.id) & (InterventionRow.level == 1),
            )
            .where(*_answerable(now))
            .order_by(SignalRow.strength.desc(), SignalRow.created_at, SignalRow.id)
            .limit(MAX_LISTED)
        )
    )
    notified = set(
        await session.scalars(
            select(InterventionRow.signal_id).where(
                InterventionRow.level == 2,
                InterventionRow.signal_id.in_([row.id for row in rows]),
            )
        )
    )
    views: list[ReminderView] = []
    for row in rows:
        context = await task_urgency(session, row, now)
        if task_ref(row.subject_ref) is not None and context.task is None:
            continue  # tache supprimee entre-temps : plus de rappel
        if context.task is not None and context.task.status != "open":
            continue
        views.append(ReminderView(row.id, row.title, row.body, row.id in notified, context))
    return views


async def last_notified(session: AsyncSession, now: datetime) -> uuid.UUID | None:
    """Le rappel vise par une reponse sur Telegram : le dernier notifie depuis 12 h, encore
    ouvert ; None sinon."""
    return await session.scalar(
        select(SignalRow.id)
        .join(
            InterventionRow,
            (InterventionRow.signal_id == SignalRow.id) & (InterventionRow.level == 2),
        )
        .where(*_answerable(now), InterventionRow.created_at >= now - TELEGRAM_REPLY_WINDOW)
        .order_by(InterventionRow.created_at.desc(), SignalRow.id)
        .limit(1)
    )


@dataclass(frozen=True)
class Answer:
    verdict: Verdict
    context: TaskUrgency
    title: str  # titre de la carte : pour le chat seulement, jamais pour Telegram


async def answer(
    session: AsyncSession,
    user_id: uuid.UUID,
    signal_id: uuid.UUID,
    intent: Intent,
    requested: datetime | None,
    now: datetime,
    source: str,
) -> Answer:
    """Juge la reponse et l'applique au rappel. ReminderNotFoundError si rien a repondre."""
    row = await session.scalar(
        select(SignalRow).where(SignalRow.id == signal_id, *_answerable(now)).with_for_update()
    )
    if row is None:
        raise ReminderNotFoundError
    context = await task_urgency(session, row, now)
    if task_ref(row.subject_ref) is not None and (
        context.task is None or context.task.status != "open"
    ):
        raise ReminderNotFoundError
    estimate = context.task.estimate_minutes if context.task is not None else None
    verdict = judge(
        intent,
        now,
        context.urgency,
        context.due_end,
        estimate,
        context.agenda,
        row.expires_at,
        requested,
        has_task=context.task is not None,
    )
    values: dict[str, object] = {"seen_at": func.coalesce(SignalRow.seen_at, now)}
    if verdict.snooze_until is not None:
        values["snoozed_until"] = verdict.snooze_until
    if verdict.reason == "done_closed":  # comme le bouton « OK » de la carte
        values["closed_at"] = func.coalesce(SignalRow.closed_at, now)
    await session.execute(update(SignalRow).where(SignalRow.id == row.id).values(**values))
    await audit(
        session,
        user_id,
        "signal.reply",
        "success",
        None,
        {
            "source": source,
            "signal": row.name,
            "intent": intent,
            "decision": verdict.decision,
            "reason": verdict.reason,
            "urgency": context.urgency.level,
        },
    )
    return Answer(verdict, context, row.title)


def local_instant(
    now: datetime, tz: ZoneInfo, hour: str | None, day: str | None
) -> datetime | None:
    """L'instant d'une heure dite (« 22:00 », « aujourd_hui » ou « demain »), dans le fuseau du
    compte ; None sans heure. Sans jour dit, une heure deja passee aujourd'hui est celle de
    demain (« je m'y mets a 1 h », dit a 23 h)."""
    if hour is None:
        return None
    hours, minutes = (int(part) for part in hour.split(":"))
    local_now = now.astimezone(tz)
    moment = local_now.replace(hour=hours, minute=minutes, second=0, microsecond=0)
    if day == "demain" or (day is None and moment <= local_now):
        moment = (local_now + timedelta(days=1)).replace(
            hour=hours, minute=minutes, second=0, microsecond=0
        )
    # replace() garde le decalage du jour de depart : on recalcule l'heure locale exacte
    # (changement d'heure entre aujourd'hui et demain).
    return datetime.combine(moment.date(), moment.time(), tz)
