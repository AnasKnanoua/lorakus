"""« Tu as du temps : TP 3 » (D-AK, ADR 0044) : un jour sans journee acceptee, proposer UNE chose
a commencer quand l'utilisateur est libre. Des regles, sans IA (D-M).

`choose` rend la proposition qui vaut a cet instant, ou pourquoi il n'y en a pas. Le job
(`invite_due`) l'emet ; le dispatch la redemande juste avant d'envoyer (`refresh`) : si la reponse
a change entre-temps, rien ne part. Rien n'est donc jamais envoye en retard, meme apres un
redemarrage. Dans l'ordre :

1. reglage allume, et aucune journee donnee pour ce jour : acceptee, ses taches sont deja
   annoncees (starts.py) ; sans travail, il a dit non ;
2. pas refusee aujourd'hui (« Pas aujourd'hui », ou « OK » sur la carte), moins de 3 dans la
   journee, 3 heures d'ecart, aucune autre en attente (« Plus tard ») ;
3. libre maintenant : les heures de la proposition (proposal.free_until) ;
4. pas deja au travail : apres « Je commence » ou une etape finie, le silence dure la prochaine
   etape ouverte de cette tache, ou toute sa duree si elle n'est pas decoupee ;
5. le choix de « Quoi faire ? » (suggestions.ranked), sans les taches deja proposees ou
   commencees aujourd'hui. S'il dit d'attendre (« Prevu a 15 h »), ici aussi, sauf si la chose
   tient en entier avant le prochain creneau.

Un autre rappel au meme moment la fait attendre : c'est le dispatch qui le sait. Les nombres de la
regle 2 sont dans policy.py.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final, Literal, cast
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import local_today
from lorakus.core.account.dates import DAYS, MONTHS, duration, relative_day
from lorakus.core.account.service import free_time_invites, user_timezone
from lorakus.core.planning.days import current_day, day_began, get_frame, local_clock
from lorakus.core.planning.models import Task
from lorakus.core.planning.planner import ASSUMED_MINUTES, MIN_BLOCK_MINUTES
from lorakus.core.planning.proposal import closing, free_until
from lorakus.core.planning.service import agenda_for_days, get_task, open_steps
from lorakus.core.signals.models import FREE_TIME, InterventionRow, SignalRow, invite_prefix
from lorakus.core.signals.policy import DAILY_INVITE_CEILING, INVITE_SPACING
from lorakus.core.signals.postpone import lock_budget
from lorakus.core.signals.service import (
    CAUSE_GONE,
    Fact,
    SignalDraft,
    emit,
    fact_rows,
    open_tasks_among,
    short_title,
    task_ref,
)
from lorakus.core.signals.suggestions import Suggestion, ranked
from lorakus.db.database import Database

log = structlog.get_logger("lorakus.signals")

MODULE: Final = "core"
RULE: Final = (
    "Aucune journée acceptée aujourd'hui, et tu es libre : une seule chose à commencer, le choix "
    "de « Quoi faire ? ». Entre 10 h et 21 h, hors repas ; trois par jour au plus, à 3 heures "
    "d'écart, jamais deux fois la même tâche."
)
# Un telephone rallume plus tard la recoit encore tant qu'elle est vraie, une heure au plus.
MAX_TTL: Final = timedelta(hours=1)
MIN_TTL: Final = timedelta(minutes=10)

# Pourquoi rien n'est propose.
Reason = Literal[
    "invites_off",
    "day_given",
    "refused",
    "waiting",
    "enough",
    "too_soon",
    "not_free",
    "working",
    "nothing",
    "planned_later",
]


# --------------------------------------------------------------------- ce jour-la
@dataclass(frozen=True)
class History:
    """Les propositions de ce jour, celle qu'on examine exclue."""

    refused: bool = False
    waiting: bool = False  # prete a partir, ou promise apres « Plus tard »
    sent: int = 0
    last: datetime | None = None
    known: frozenset[uuid.UUID] = frozenset()  # taches deja proposees


async def _history(session: AsyncSession, day: date, but: uuid.UUID | None) -> History:
    rows = (
        await session.execute(
            select(
                SignalRow,
                func.count(InterventionRow.id),
                func.max(InterventionRow.created_at),
            )
            .outerjoin(
                InterventionRow,
                (InterventionRow.signal_id == SignalRow.id) & (InterventionRow.level == 2),
            )
            .where(
                SignalRow.name == FREE_TIME,
                SignalRow.dedup_key.startswith(invite_prefix(day), autoescape=True),
                SignalRow.id.is_distinct_from(but),
            )
            .group_by(SignalRow.id)
        )
    ).all()
    refused = False
    waiting: set[uuid.UUID] = set()
    known: set[uuid.UUID] = set()
    for row, sent, _ in rows:
        if (ref := task_ref(row.subject_ref)) is None:
            continue
        if row.closed_at is not None and row.outcome != "started":
            refused = True  # quoi que devienne la tache ensuite : l'ecran l'a promis
        if row.status == "active":
            waiting.add(ref)
        # Retiree avant d'etre envoyee : elle peut revenir.
        if sent or row.status != "withdrawn" or row.outcome not in CAUSE_GONE:
            known.add(ref)
    return History(
        refused=refused,
        # Finie entre-temps, elle ne partira pas : elle ne retient plus les autres.
        waiting=bool(await open_tasks_among(session, waiting)),
        sent=sum(sent for _, sent, _ in rows),
        last=max(
            (at for at in (cast(datetime | None, row[2]) for row in rows) if at), default=None
        ),
        known=frozenset(known),
    )


async def _begun(session: AsyncSession, since: datetime) -> dict[uuid.UUID, datetime]:
    """Taches encore ouvertes auxquelles il s'est mis depuis `since`, et le dernier signe."""
    starts = await session.execute(
        select(Task.id, Task.started_at).where(Task.status == "open", Task.started_at >= since)
    )
    steps = await session.execute(
        select(Task.parent_id, func.max(Task.completed_at))
        .where(Task.parent_id.is_not(None), Task.status == "done", Task.completed_at >= since)
        .group_by(Task.parent_id)
    )
    found: dict[uuid.UUID, datetime] = {}
    signs: list[tuple[uuid.UUID | None, datetime | None]] = [
        (r[0], r[1]) for r in (*starts, *steps)
    ]
    for ident, moment in signs:
        if ident is not None and moment is not None:
            found[ident] = max(moment, found.get(ident, moment))
    still_open = await open_tasks_among(session, set(found))
    return {ident: moment for ident, moment in found.items() if ident in still_open}


async def _working(session: AsyncSession, begun: dict[uuid.UUID, datetime], now: datetime) -> bool:
    """Le silence dure ce qu'il a a faire maintenant, depuis le dernier signe : la prochaine etape,
    pas tout le devoir. Une petite etape cochee a 10 h ne vide donc pas la journee ; la suivante,
    cochee a son tour, relance le silence."""
    for ident, moment in begun.items():
        task = await get_task(session, ident)
        steps = await open_steps(session, ident)
        if task.subtasks > 0 and not steps:
            minutes = MIN_BLOCK_MINUTES  # toutes ses etapes sont faites : reste a la terminer
        else:
            minutes = (steps[0] if steps else task).estimate_minutes or ASSUMED_MINUTES
        if now < moment + timedelta(minutes=minutes):
            return True
    return False


# ------------------------------------------------------------------------- textes
def due_words(due: date, today: date) -> str:
    """« à rendre lundi » : court, et sans calcul a faire pour celui qui le lit."""
    days = (due - today).days
    if days < 0:
        return "en retard"
    if days <= 1:
        return f"à rendre {relative_day(due, today)}"
    if days < 7:
        return f"à rendre {DAYS[due.weekday()]}"
    return f"à rendre le {due.day} {MONTHS[due.month - 1]}"


def draft(
    found: Suggestion, title: str, day: date, now: datetime, until: datetime, tz: ZoneInfo
) -> SignalDraft:
    """`title` : celui de la tache entiere, que l'ecran ouvert par la notification montre aussi."""
    minutes = found.task.estimate_minutes
    length = duration(minutes or ASSUMED_MINUTES)
    said = length if minutes else f"environ {length}"
    if found.group != found.task.id:  # une petite etape se commence plus facilement
        said = f"Commence par « {found.task.title} » : {said}"
    if found.due_on is not None:
        said += f", {due_words(found.due_on, day)}"
    return SignalDraft(
        name=FREE_TIME,
        kind="proactive",
        strength=0.2,  # apres tous les rappels
        data_class="personal",
        dedup_key=f"{invite_prefix(day)}{found.group}",
        subject_ref=f"task:{found.group}",
        title=short_title(f"Tu as du temps : {title}"),
        body=said[0].upper() + said[1:],
        rule=RULE,
        url="/today",
        not_before=now,
        expires_at=closing(day, tz),  # « Plus tard » reste dans ces heures, jamais le lendemain
        facts=(
            Fact("Tâche", found.task.title, "Tâches"),
            Fact("Choix", found.reason, "Quoi faire ?"),
            Fact("Durée", length, "Planning", measured=bool(minutes)),
            Fact("Libre", f"jusqu'à {local_clock(until, tz)}", "Agenda"),
        ),
        created_at=now,
    )


# --------------------------------------------------------------------- la decision
async def _free_until(
    session: AsyncSession, now: datetime, day: date, tz: ZoneInfo
) -> datetime | None:
    return free_until(now, day, tz, await agenda_for_days(session, day, 1, tz))


async def choose(
    session: AsyncSession, now: datetime, but: uuid.UUID | None = None
) -> SignalDraft | Reason:
    """La proposition qui vaut maintenant, ou pourquoi il n'y en a pas. `but` : le signal qu'on
    examine, pour qu'il ne s'empeche pas lui-meme."""
    if not await free_time_invites(session):
        return "invites_off"
    tz = await user_timezone(session)
    day = await current_day(session, now, tz)
    if await get_frame(session, day) is not None:
        return "day_given"
    past = await _history(session, day, but)
    if past.refused:
        return "refused"
    if past.waiting:
        return "waiting"
    if past.sent >= DAILY_INVITE_CEILING:
        return "enough"
    if past.last is not None and now < past.last + INVITE_SPACING:
        return "too_soon"
    until = await _free_until(session, now, day, tz)
    if until is None:
        return "not_free"
    begun = await _begun(session, await day_began(session, day, tz))
    if await _working(session, begun, now):
        return "working"
    order = await ranked(session, now)
    if not order:
        return "nothing"
    # La seance d'un autre jour n'est pas proposee en avance (D-AQ).
    order = [s for s in order if not s.early]
    found = next((s for s in order if s.group not in past.known | begun.keys()), None)
    if found is None:
        return "nothing"
    need = min(MIN_BLOCK_MINUTES, found.task.estimate_minutes or ASSUMED_MINUTES)
    if until - now < timedelta(minutes=need):
        return "not_free"
    # « Quoi faire ? » donne une heure plus tard : la proposition l'attend, sauf pour une chose qui
    # tient en entier avant le prochain creneau.
    whole_fits = found.task.estimate_minutes is not None and (
        until - now >= timedelta(minutes=found.task.estimate_minutes)
    )
    if order[0].planned is not None and not whole_fits:
        return "planned_later"
    whole = await get_task(session, found.group)
    return draft(found, whole.title, day, now, until, tz)


async def ttl(session: AsyncSession, now: datetime) -> timedelta:
    """Combien de temps une proposition envoyee maintenant reste vraie."""
    tz = await user_timezone(session)
    until = await _free_until(session, now, local_today(now, tz), tz)
    if until is None:  # apres « Plus tard », a une heure que l'utilisateur a choisie
        return MIN_TTL
    return max(MIN_TTL, min(MAX_TTL, until - now - timedelta(minutes=MIN_BLOCK_MINUTES)))


async def refresh(session: AsyncSession, row: SignalRow, now: datetime) -> str | None:
    """Pourquoi cette proposition n'a plus lieu d'etre ; None : elle vaut toujours, et ses textes
    viennent d'etre relus. Appele par le dispatch, ligne et budget verrouilles.

    Repoussee, son heure est promise, a dix minutes pres (policy.py) : seuls un reglage coupe, une
    journee donnee et « Pas aujourd'hui » l'annulent (tache commencee : mark_started l'a deja
    retiree). Ses textes restent ceux qu'il a lus."""
    if row.postponements > 0:
        if not await free_time_invites(session):
            return "invites_off"
        day = await current_day(session, now, await user_timezone(session))
        if await get_frame(session, day) is not None:
            return "day_given"
        return "refused" if (await _history(session, day, row.id)).refused else None
    fresh = await choose(session, now, but=row.id)
    if isinstance(fresh, str) or fresh.dedup_key != row.dedup_key:
        return "not_now"  # la meme pourra revenir plus tard dans la journee
    row.title, row.body, row.facts = fresh.title, fresh.body, fact_rows(fresh.facts)
    return None


# ----------------------------------------------------------------------------- job
async def invite(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> str:
    """Emet la proposition du moment ; rend « emitted », ou pourquoi il n'y en a pas. Le verrou :
    deux workers ne choisissent pas deux taches a la fois."""
    await lock_budget(session, user_id)
    found = await choose(session, now)
    if isinstance(found, str):
        return found
    return "emitted" if await emit(session, user_id, MODULE, found) else "known"


async def invite_due(database: Database, now: datetime) -> dict[str, int]:
    """Tous les utilisateurs concernes, chacun sous sa RLS ; un echec n'arrete pas les autres."""
    async with database.transaction(None) as session:
        users = list(
            await session.scalars(text("SELECT user_id FROM lorakus.core_users_to_invite()"))
        )
    totals: dict[str, int] = {}
    for user in users:
        try:
            async with database.transaction(user) as session:
                outcome = await invite(session, user, now)
        except Exception:
            log.exception("free_time_crashed")
            outcome = "crashed"
        totals[outcome] = totals.get(outcome, 0) + 1
    return totals
