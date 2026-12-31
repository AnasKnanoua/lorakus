"""Reponses aux rappels (PR 61) : retrouver le rappel vise, juger, appliquer. Sans modele.

Le modele de langage (chat, ou compréhension des messages Telegram) n'apporte qu'une
intention d'une liste fermee et, peut-etre, une heure. Tout le reste est ici : l'urgence est
recalculee comme pour la decision de prevenir (meme fonction), le verdict est rendu par
verdict.judge, et son effet se limite a l'etat du rappel, comme les boutons de sa carte :

- toujours « vu » : aucune notification ne suivra (une reaction suffit, ADR 0042), sauf
  apres un report ;
- « c'est fait » a un rappel sans tache (revision du jour) ferme sa carte, comme « OK » ;
- un report accepte repousse le rappel a l'heure dite, sinon a celle que Lorakus choisit,
  avec une nouvelle notification (postpone.py, D-Y) ;
- « je m'y mets » : le debut de cette tache n'est plus a annoncer (starts.py) ;
- jamais rien sur la tache elle-meme.

Chaque reponse est inscrite au journal d'audit : intention et verdict, jamais le texte.
"""

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import and_, case, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.identity.service import audit
from lorakus.core.signals.models import InterventionRow, SignalRow
from lorakus.core.signals.policy import TEST_SIGNAL, WEB_PUSH_ONLY
from lorakus.core.signals.postpone import (
    Comeback,
    LaterOn,
    TaskUrgency,
    later_on,
    lock_budget,
    postpone,
    propose,
    standing,
    task_urgency,
)
from lorakus.core.signals.service import hold_task, mark_started, task_ref
from lorakus.core.signals.verdict import Intent, Verdict, judge, says_when

# Sur Telegram, une reponse vise le dernier rappel notifie dans ce delai (le message du bot
# ne dit pas lequel : jamais de detail). Au-dela, ce n'est plus une reponse.
TELEGRAM_REPLY_WINDOW: Final = timedelta(hours=12)
# Rappels lus pour le chat ; l'outil en montre autant que son resultat peut en contenir.
MAX_LISTED: Final = 20


class ReminderNotFoundError(Exception):
    """Rappel inconnu, termine, ferme ou expire : rien a quoi repondre."""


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
    later: LaterOn | None  # repousse : quand il revient


async def answerable(
    session: AsyncSession, now: datetime, but: Collection[uuid.UUID] = ()
) -> list[ReminderView]:
    """Rappels visibles (carte creee) et encore ouverts, sauf `but` : ceux qui attendent apres
    un « Plus tard », puis les plus forts."""
    waiting = or_(
        SignalRow.snoozed_until > now,
        and_(SignalRow.postponements > 0, SignalRow.next_check_at.is_not(None)),
    )
    rows = list(
        await session.scalars(
            select(SignalRow)
            .join(
                InterventionRow,
                (InterventionRow.signal_id == SignalRow.id) & (InterventionRow.level == 1),
            )
            .where(*_answerable(now), SignalRow.id.not_in(but))
            .order_by(
                case((waiting, 0), else_=1),
                SignalRow.strength.desc(),
                SignalRow.created_at,
                SignalRow.id,
            )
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
        views.append(
            ReminderView(
                row.id, row.title, row.body, row.id in notified, context, later_on(row, now)
            )
        )
    return views


async def last_notified(session: AsyncSession, now: datetime) -> uuid.UUID | None:
    """Le rappel vise par une reponse sur Telegram : le dernier notifie depuis 12 h, encore
    ouvert ; None sinon. Jamais une annonce du plan : Telegram ne les montre pas, et « c'est
    fait » viserait une autre tache."""
    return await session.scalar(
        select(SignalRow.id)
        .join(
            InterventionRow,
            (InterventionRow.signal_id == SignalRow.id) & (InterventionRow.level == 2),
        )
        .where(
            *_answerable(now),
            SignalRow.name.not_in(WEB_PUSH_ONLY),
            InterventionRow.created_at >= now - TELEGRAM_REPLY_WINDOW,
        )
        .order_by(InterventionRow.created_at.desc(), SignalRow.id)
        .limit(1)
    )


@dataclass(frozen=True)
class Answer:
    verdict: Verdict
    context: TaskUrgency
    title: str  # titre de la carte : pour le chat seulement, jamais pour Telegram
    # La notification qui suivra : celle du report accepte, ou celle deja annoncee si un
    # nouveau report est refuse. None : aucune.
    comeback: Comeback | None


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
    await lock_budget(session, user_id)
    if intent == "started":
        await hold_task(session, signal_id)  # avant le rappel : voir hold_task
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
    later = None
    if intent in ("postpone", "cannot") and not says_when(intent, requested, now):
        later = await propose(session, row, context, now)
    verdict = judge(
        intent,
        now,
        context.urgency,
        context.due_end,
        estimate,
        context.agenda,
        row.expires_at,
        requested,
        None if later is None else later.at,
        has_task=context.task is not None,
    )
    row.seen_at = row.seen_at or now
    if verdict.reason == "done_closed":  # comme le bouton « OK » de la carte
        row.closed_at = now
    comeback = None
    if verdict.snooze_until is not None:
        why = None if later is None else later.why
        comeback = await postpone(session, row, verdict.snooze_until, why, context, now)
    elif verdict.decision == "insist":
        comeback = standing(row)  # refuse : rien ne change, une heure annoncee tient toujours
    elif standing(row) is not None:  # commence ou fini : l'heure annoncee est annulee
        row.status, row.outcome, row.next_check_at = "done", "answered", None
    if intent == "started" and context.task is not None:
        await mark_started(session, context.task.id, now)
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
    return Answer(verdict, context, row.title, comeback)
