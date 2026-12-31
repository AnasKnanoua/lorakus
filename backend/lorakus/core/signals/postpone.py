"""Repousser un rappel (« Plus tard », ADR 0044, D-Y) : l'heure, et la notification promise.

Un meme calcul (later.choose) pour le bouton, le chat et Telegram ; une heure dite par
l'utilisateur l'emporte. Le rappel reste le meme signal, donc terminer la tache ou noter la
session faite l'arrete toujours. Chaque report ouvre droit a UNE nouvelle notification
(`postponements`, puis `round` sur l'intervention).

La promesse : `next_check_at` porte l'heure ou la notification partira vraiment. Si le budget
du jour est deja pris (notifications parties et promises), c'est le debut du premier jour qui a
de la place ; s'il n'y en a pas avant la fin du rappel, ou aucun appareil, rien n'est promis.
La politique garde ensuite cette place (Surroundings.reserved_today).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Final, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import day_bounds, local_instant, local_today
from lorakus.core.account.dates import day_and_time
from lorakus.core.account.service import user_timezone
from lorakus.core.planning.days import current_day, get_frame
from lorakus.core.planning.proposal import last_start, rests
from lorakus.core.planning.service import (
    AgendaView,
    TaskNotFoundError,
    TaskView,
    agenda_for_days,
    get_task,
)
from lorakus.core.signals.later import Later, choose, last_moment
from lorakus.core.signals.models import (
    FREE_TIME,
    PLANNED_START,
    STARTERS,
    InterventionRow,
    PushSubscriptionRow,
    SignalRow,
)
from lorakus.core.signals.policy import (
    DAILY_INVITE_CEILING,
    DAILY_PUSH_BUDGET,
    DAILY_PUSH_CEILING,
    DAILY_START_CEILING,
    NO_CARD_DELAY,
    ON_TIME,
    TEST_SIGNAL,
    WEB_PUSH_ONLY,
)
from lorakus.core.signals.service import card_state, task_ref
from lorakus.core.signals.urgency import NORMAL, Urgency, assess
from lorakus.core.telegram.service import notify_chat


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


# ------------------------------------------------------------------- budget
# Quatre comptes distincts : les 3 du jour, le plafond de 10 (les 3 compris), puis les annonces du
# plan (D-AJ) et les propositions du temps libre (D-AK), qui n'entrent dans aucun des deux.
Lane = Literal["budget", "ceiling", "starts", "invites"]


async def pushes_between(session: AsyncSession, start: datetime, end: datetime, lane: Lane) -> int:
    """Notifications de ce compte parties dans [start, end[ (celles de test ne comptent pas)."""
    counted = {
        "budget": SignalRow.name.not_in({TEST_SIGNAL, *STARTERS, *ON_TIME}),
        "ceiling": SignalRow.name.not_in({TEST_SIGNAL, *STARTERS}),
        "starts": SignalRow.name == PLANNED_START,
        "invites": SignalRow.name == FREE_TIME,
    }[lane]
    count = await session.scalar(
        select(func.count())
        .select_from(InterventionRow)
        .join(SignalRow, SignalRow.id == InterventionRow.signal_id)
        .where(
            InterventionRow.level == 2,
            InterventionRow.created_at >= start,
            InterventionRow.created_at < end,
            counted,
        )
    )
    return count or 0


async def lock_budget(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Un seul calcul du budget a la fois par compte : sans ce verrou, deux « Plus tard »
    touches ensemble se verraient promettre la meme derniere place. A prendre avant de
    verrouiller la ligne du rappel, toujours dans cet ordre ; relache a la fin de la
    transaction."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"signals.budget:{user_id}"},
    )


async def promised(session: AsyncSession, but: uuid.UUID, lane: Lane) -> list[datetime]:
    """Heures des notifications promises et pas encore parties, sauf celle du signal `but` :
    apres un « Plus tard », les rappels demandes a une heure, les taches du plan accepte.
    Chacune dans son compte."""
    waiting = {
        "budget": and_(SignalRow.postponements > 0, SignalRow.name.not_in({*STARTERS, *ON_TIME})),
        "ceiling": and_(
            or_(SignalRow.postponements > 0, SignalRow.name.in_(ON_TIME)),
            SignalRow.name.not_in(STARTERS),
        ),
        "starts": SignalRow.name == PLANNED_START,
        "invites": and_(SignalRow.postponements > 0, SignalRow.name == FREE_TIME),
    }[lane]
    rows = await session.scalars(
        select(SignalRow.next_check_at).where(
            SignalRow.status == "active",
            SignalRow.closed_at.is_(None),
            waiting,
            SignalRow.next_check_at.is_not(None),
            SignalRow.id != but,
        )
    )
    return [moment for moment in rows if moment is not None]


# Pourquoi aucune notification ne suivra ; garde dans `outcome` (« Pourquoi ? », et le chat).
Silent = Literal["postponed_over", "postponed_sensitive", "postponed_no_device", "postponed_full"]
SILENT: Final[dict[str, str]] = {
    "postponed_over": "ce rappel s'arrête avant",
    "postponed_sensitive": "donnée sensible, jamais en notification",
    "postponed_no_device": "aucun appareil ne recevait les notifications quand il l'a repoussé",
    "postponed_full": "les notifications du jour sont prises, et ce rappel s'arrête avant qu'il "
    "y ait de la place",
    "answered": "il a dit s'y être mis ou avoir fini, après l'avoir repoussé",
}


def why_silent(outcome: str | None) -> str:
    return SILENT.get(outcome or "", "elle n'a pas pu être prévue")


async def _promise(
    session: AsyncSession,
    row: SignalRow,
    at: datetime,
    context: TaskUrgency,
) -> datetime | Silent:
    """Quand la notification partira, au plus tot a `at` ; sinon, pourquoi elle ne partira pas."""
    if row.data_class == "sensitive":
        return "postponed_sensitive"
    devices = await session.scalar(select(func.count()).select_from(PushSubscriptionRow))
    if not devices and (row.name in WEB_PUSH_ONLY or await notify_chat(session) is None):
        return "postponed_no_device"
    task, moment = context.task, at
    # Ces deux-la ne valent que ce jour-la : pas de place, pas de lendemain.
    only_then = row.name in STARTERS
    while moment <= last_moment(row.expires_at):
        start, following = day_bounds(local_today(moment, context.tz), context.tz)
        critical = (
            row.name not in NO_CARD_DELAY
            and task is not None
            and context.due_end is not None
            and assess(moment, context.due_end, task.estimate_minutes, context.agenda).level
            == "critical"
        )
        # Le plafond compte tout ; le budget, seulement ce qui y entre.
        limits: dict[Lane, int] = {"ceiling": DAILY_PUSH_CEILING}
        if only_then:
            limits = (
                {"starts": DAILY_START_CEILING}
                if row.name == PLANNED_START
                else {"invites": DAILY_INVITE_CEILING}
            )
        elif not critical and row.name not in ON_TIME:
            limits["budget"] = DAILY_PUSH_BUDGET
        for lane, limit in limits.items():
            taken = await pushes_between(session, start, following, lane) + sum(
                start <= other < following for other in await promised(session, row.id, lane)
            )
            if taken >= limit:
                break
        else:
            return moment
        if only_then:
            break
        moment = following
    return "postponed_full"


# ------------------------------------------------------------------- report
@dataclass(frozen=True)
class Comeback:
    """Ce qui suit un « Plus tard ». `at` : la carte revient (None : le rappel s'arrete avant) ;
    `why` : pourquoi cette heure (None : l'utilisateur l'a dite) ; `notify_at` : la notification
    part (None : aucune)."""

    at: datetime | None = None
    why: str | None = None
    notify_at: datetime | None = None


class TooLateError(ValueError):
    """L'heure demandee tombe apres la fin du rappel."""


async def propose(
    session: AsyncSession, row: SignalRow, context: TaskUrgency, now: datetime
) -> Later | None:
    """L'heure choisie par Lorakus pour ce rappel."""
    tz = context.tz
    days = (local_today(row.expires_at, tz) - context.today).days + 1
    agenda = await agenda_for_days(session, context.today, days, tz)
    # Une proposition du temps libre garde ses heures (free_time.py).
    invite = row.name == FREE_TIME
    return choose(
        now,
        row.expires_at,
        context.due_end,
        context.task.estimate_minutes if context.task is not None else None,
        agenda,
        await get_frame(session, await current_day(session, now, tz)),
        [
            *await promised(session, row.id, "ceiling"),
            *await promised(session, row.id, "starts"),
            *await promised(session, row.id, "invites"),
        ],
        has_task=context.task is not None,
        avoid=rests(context.today, tz, agenda) if invite else (),
        latest=last_start(context.today, tz) if invite else None,
    )


async def postpone(
    session: AsyncSession,
    row: SignalRow,
    at: datetime | None,
    why: str | None,
    context: TaskUrgency,
    now: datetime,
) -> Comeback:
    """Repousse le rappel jusqu'a `at` (ligne deja verrouillee par l'appelant)."""
    row.seen_at = row.seen_at or now
    row.locked_until = None
    if at is None or at > last_moment(row.expires_at):
        row.outcome = "postponed_over"
        row.snoozed_until = row.expires_at  # la carte ne revient pas
        row.status, row.next_check_at = "done", None
        return Comeback()
    promise = await _promise(session, row, at, context)
    notify_at = promise if isinstance(promise, datetime) else None
    row.outcome = promise if isinstance(promise, str) else "postponed"
    row.snoozed_until = at
    row.postponements += 1
    row.status = "done" if notify_at is None else "active"
    row.next_check_at = notify_at
    return Comeback(at, why, notify_at)


def standing(row: SignalRow) -> Comeback | None:
    """La notification deja annoncee pour ce rappel et pas encore partie."""
    if row.status != "active" or row.postponements == 0 or row.next_check_at is None:
        return None
    return Comeback(row.snoozed_until, None, row.next_check_at)


@dataclass(frozen=True)
class LaterOn:
    """Un rappel repousse, relu ensuite : ce qui l'attend encore."""

    comeback: Comeback
    silent: str | None  # pourquoi aucune notification ne suivra ; None : elle est annoncee


def later_on(row: SignalRow, now: datetime) -> LaterOn | None:
    """None : jamais repousse, ou deja revenu sans rien d'autre a attendre."""
    if (promised_one := standing(row)) is not None:
        return LaterOn(promised_one, None)
    until = row.snoozed_until
    if until is None or until <= now:
        return None
    back = until if until < row.expires_at else None
    return LaterOn(Comeback(back), why_silent(row.outcome))


async def postpone_card(
    session: AsyncSession,
    user_id: uuid.UUID,
    signal_id: uuid.UUID,
    hour: str | None,
    now: datetime,
) -> Comeback | None:
    """« Plus tard » touche sur une carte, a l'heure choisie par Lorakus ou a `hour` (« 21:00 »,
    demain si elle est passee). None : rappel inconnu. Un rappel sans carte, ou qui n'attend
    plus de reponse, ne change pas. TooLateError si `hour` tombe apres la fin du rappel."""
    await lock_budget(session, user_id)
    row = await session.scalar(
        select(SignalRow)
        .where(SignalRow.id == signal_id, SignalRow.name != TEST_SIGNAL)
        .with_for_update()
    )
    if row is None:
        return None
    context = await task_urgency(session, row, now)
    shown = await session.scalar(
        select(InterventionRow.id).where(
            InterventionRow.signal_id == row.id, InterventionRow.level == 1
        )
    )
    if shown is None or card_state(row, context.task, now) != "open":
        return Comeback()
    requested = local_instant(now, context.tz, hour, None)
    if requested is not None:
        if requested > last_moment(row.expires_at):
            raise TooLateError
        return await postpone(session, row, requested, None, context, now)
    found = await propose(session, row, context, now)
    at, why = (None, None) if found is None else (found.at, found.why)
    return await postpone(session, row, at, why, context, now)


def describe(comeback: Comeback, now: datetime, tz: ZoneInfo) -> str:
    """Ce qui va se passer, en une phrase sans aucun detail du rappel (chat et Telegram)."""

    def clock(moment: datetime) -> str:
        found = day_and_time(moment.astimezone(tz), local_today(now, tz))
        return found.removeprefix("aujourd'hui ")

    if comeback.at is None:
        return "Ce rappel s'arrête avant : il ne reviendra pas."
    if comeback.notify_at == comeback.at:
        why = f", {comeback.why}" if comeback.why else ""
        return f"Nouvelle notification {clock(comeback.at)}{why}."
    back = f"Il revient dans Ma journée {clock(comeback.at)}"
    if comeback.notify_at is None:
        return f"{back}, sans notification."
    return (
        f"{back} ; la notification attendra {clock(comeback.notify_at)}, "
        "car celles du jour sont prises."
    )
