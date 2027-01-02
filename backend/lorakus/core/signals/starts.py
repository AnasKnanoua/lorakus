"""« C'est l'heure : TP 3 » (D-AJ, ADR 0044) : prevenir au debut de chaque tache d'une journee
acceptee. Des regles, sans IA (D-M), sans table ni job de plus.

**Les heures acceptees sont gardees.** Quand l'utilisateur confirme ses heures (la carte), le plan
de ce jour est calcule une fois, et chaque tache donne un signal pret pour son heure. Relire le
plan a chaque passage ne marcherait pas : il repart toujours de « maintenant », donc une tache pas
encore marquee finie y reste en tete, et la suivante ne serait jamais annoncee. Une journee
seulement proposee (`frame.proposed`) n'engage personne : elle ne passe jamais ici.

- **Une annonce par tache**, a son premier bloc ; les etapes d'une tache comptent ensemble.
- **Changer ou effacer la journee** retire les annonces de l'ancienne dans la meme transaction.
  La cle dit la tache et l'heure : reprise a l'identique, une annonce deja partie ne repart pas.
- **Changer ses heures en pleine tache ne la fait pas recommencer** : le nouveau plan la remet
  « maintenant », avec une autre heure. Deja annoncee, elle ne l'est de nouveau que si elle est
  repoussee a plus tard ; commencee, plus du tout ce jour-la.
- **A l'heure dite, la verite du moment l'emporte** (`refresh`, appele par le dispatch avant
  chaque decision) : reglage coupe, journee effacee, tache commencee depuis l'accord, creneau pris
  dans l'agenda : rien. Tache finie ou supprimee : le dispatch le voit deja. Le titre et la duree
  sont relus a ce moment.

Le retard permis et le plafond sont dans policy.py.
"""

import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final, cast
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import day_bounds, local_today
from lorakus.core.account.dates import day_and_time, duration
from lorakus.core.account.service import planned_starts, user_timezone
from lorakus.core.planning.days import DayFrame, clear_frame, day_began, set_frame
from lorakus.core.planning.models import PlanningDay, Task
from lorakus.core.planning.planner import (
    ASSUMED_MINUTES,
    GRID_MINUTES,
    MIN_SLOT_MINUTES,
    Interval,
    busy_intervals,
)
from lorakus.core.planning.service import (
    TaskNotFoundError,
    TaskView,
    agenda_for_days,
    get_task,
    open_steps,
)
from lorakus.core.planning.spread import steps_for
from lorakus.core.planning.today import TodayView, read_day
from lorakus.core.signals.models import (
    FREE_TIME,
    PLANNED_START,
    InterventionRow,
    SignalRow,
    invite_prefix,
    start_prefix,
)
from lorakus.core.signals.policy import SAME_MOMENT, START_LATE
from lorakus.core.signals.service import (
    SEVERAL,
    Fact,
    SignalDraft,
    emit,
    fact_rows,
    short_title,
    task_ref,
)

MODULE: Final = "core"
PLAN: Final = "Ta journée acceptée"
RULE: Final = (
    "Tu as accepté cette journée : une notification au début de chaque tâche prévue, une seule "
    "par tâche et par heure. Rien si la tâche est commencée ou finie, si la journée a changé, ou "
    "avec plus de 10 minutes de retard."
)


# ------------------------------------------------------------------- textes
@dataclass(frozen=True)
class Work:
    """Ce qui reste a faire d'une tache, relu a l'instant ; pour un examen, ses seances du jour."""

    minutes: int
    assumed: bool  # une duree au moins est supposee


async def work_left(session: AsyncSession, task: TaskView, day: date) -> Work:
    steps = await open_steps(session, task.id)
    parts = steps_for(task, steps, day) or steps[:1] or [task]
    known = [part.estimate_minutes for part in parts]
    return Work(sum(m or ASSUMED_MINUTES for m in known), not all(known))


def draft(
    task: TaskView,
    work: Work,
    day: date,
    start: datetime,
    end: datetime,
    agreed: datetime,
    tz: ZoneInfo,
) -> SignalDraft:
    """L'annonce ; le meme niveau de detail que les autres rappels (le titre de la tache)."""
    local = start.astimezone(tz)
    length = duration(work.minutes)
    said = f"Environ {length}, durée supposée" if work.assumed else length
    return SignalDraft(
        name=PLANNED_START,
        kind="scheduled",
        strength=0.5,
        data_class="personal",
        dedup_key=f"{start_prefix(day)}{task.id}:{start:%Y%m%dT%H%MZ}",
        subject_ref=f"task:{task.id}",
        title=short_title(f"C'est l'heure : {task.title}"),
        body=f"{said}. Prévu à {local:%H:%M}.",
        firm_body=said,
        rule=RULE,
        url="/today",
        not_before=start,
        expires_at=end,  # la fin de la journee de travail : « Plus tard » reste dedans
        facts=(
            Fact("Tâche", task.title, "Tâches"),
            Fact("Heure prévue", day_and_time(local, local_today(start, tz)), PLAN),
            Fact("Durée", length, "Planning", measured=not work.assumed),
        ),
        created_at=agreed,  # le premier accord du jour : « commencee depuis » part d'ici
    )


# ------------------------------------------------------------------- journee
@dataclass(frozen=True)
class Before:
    """Ce que les annonces de ce jour ont deja donne, avant un nouvel accord."""

    agreed: datetime | None  # le premier accord du jour
    started: frozenset[uuid.UUID]  # taches deja commencees
    told: Mapping[uuid.UUID, datetime]  # taches deja annoncees : la derniere fois

    def same_start(self, task: uuid.UUID, start: datetime, now: datetime) -> bool:
        """Deja annoncee, et le nouveau plan ne fait que la continuer : il la met au premier
        quart d'heure libre, ou moins de SAME_MOMENT apres l'annonce."""
        told = self.told.get(task)
        return told is not None and (
            start - now <= timedelta(minutes=GRID_MINUTES) or start - told < SAME_MOMENT
        )


async def _before(session: AsyncSession, day: date, tz: ZoneInfo) -> Before:
    rows = (
        await session.execute(
            select(
                SignalRow.subject_ref,
                SignalRow.outcome,
                SignalRow.created_at,
                func.max(InterventionRow.created_at),
            )
            .outerjoin(InterventionRow, InterventionRow.signal_id == SignalRow.id)
            .where(*_of_day(day))
            .group_by(SignalRow.id)
        )
    ).all()
    # « Je commence » d'avant tout accord (proposition du temps libre, « Quoi faire ? ») compris.
    begun = Task.started_at >= await day_began(session, day, tz)
    started = set(await session.scalars(select(Task.id).where(begun)))
    told: dict[uuid.UUID, datetime] = {}
    for ref, outcome, _, sent in rows:
        last = cast(datetime | None, sent)  # aucune intervention : jamais annoncee
        if (task := task_ref(ref)) is None:
            continue
        if outcome == "started":
            started.add(task)
        if last is not None:
            told[task] = max(last, told.get(task, last))
    return Before(min((row[2] for row in rows), default=None), frozenset(started), told)


def _of_day(day: date) -> tuple[ColumnElement[bool], ...]:
    return (
        SignalRow.module == MODULE,
        SignalRow.name == PLANNED_START,
        SignalRow.dedup_key.startswith(start_prefix(day), autoescape=True),
    )


async def _forget(session: AsyncSession, day: date, keep: Collection[uuid.UUID] = ()) -> None:
    """Retire les annonces de ce jour, sauf celles des taches `keep`. `day_changed` : si la meme
    tache revient a la meme heure, la meme ligne revit, avec son histoire (jamais deux fois la
    meme notification). Une tache commencee le reste."""
    await session.execute(
        update(SignalRow)
        .where(
            *_of_day(day),
            SignalRow.status.in_(("active", "done")),
            SignalRow.outcome.is_distinct_from("started"),
            SignalRow.subject_ref.not_in([f"task:{ident}" for ident in keep]),
        )
        .values(status="withdrawn", outcome="day_changed", next_check_at=None, locked_until=None)
    )


async def _retire_invites(session: AsyncSession, day: date) -> None:
    """La journee vient d'etre donnee : plus de proposition du temps libre ce jour-la, cartes
    comprises (free_time.py)."""
    await session.execute(
        update(SignalRow)
        .where(
            SignalRow.name == FREE_TIME,
            SignalRow.dedup_key.startswith(invite_prefix(day), autoescape=True),
            SignalRow.status.in_(("active", "done")),
            SignalRow.outcome.is_distinct_from("started"),
        )
        .values(status="withdrawn", outcome="day_given", next_check_at=None, locked_until=None)
    )


def first_blocks(view: TodayView) -> dict[uuid.UUID, datetime]:
    """Le debut de chaque tache du plan, a son premier bloc ; une etape compte pour sa tache."""
    found: dict[uuid.UUID, datetime] = {}
    for block in view.plan.blocks:  # deja dans l'ordre du temps
        task = view.tasks[str(block.task_id)]
        found.setdefault(task.parent_id or task.id, block.start)
    return found


async def accept_day(
    session: AsyncSession,
    user_id: uuid.UUID,
    frame: DayFrame,
    now: datetime,
    *,
    source_ref: str | None = None,
    ip: str | None = None,
) -> None:
    """Enregistre la journee confirmee, et prepare l'annonce de chacune de ses taches. Le seul
    chemin pour accepter une journee (test_planned_starts.py). La ligne du jour est ecrite
    d'abord : deux accords simultanes passent l'un apres l'autre."""
    await set_frame(session, user_id, frame, source_ref=source_ref, ip=ip)
    await _retire_invites(session, frame.day)
    if frame.end is None:  # jour sans travail
        await _forget(session, frame.day)
        return
    tz = await user_timezone(session)
    view = await read_day(session, now, frame.day)  # le plan que montre « Ma journee »
    proposed = view.plan.frame is None or view.plan.frame.proposed
    starts = {} if proposed else first_blocks(view)
    before = await _before(session, frame.day, tz)
    going_on = {ident for ident, start in starts.items() if before.same_start(ident, start, now)}
    await _forget(session, frame.day, going_on)
    if going_on:  # leur carte et leur « Je commence » restent, jusqu'a la nouvelle fin
        await session.execute(
            update(SignalRow)
            .where(
                *_of_day(frame.day),
                SignalRow.status.in_(("active", "done")),
                SignalRow.subject_ref.in_([f"task:{ident}" for ident in going_on]),
            )
            .values(expires_at=frame.end)
        )
    for ident, start in starts.items():
        if ident in going_on or ident in before.started:
            continue
        task = view.tasks.get(str(ident)) or await get_task(session, ident)
        work = await work_left(session, task, frame.day)
        agreed = before.agreed or now
        await emit(
            session, user_id, MODULE, draft(task, work, frame.day, start, frame.end, agreed, tz)
        )


async def cancel_day(
    session: AsyncSession, user_id: uuid.UUID, day: date, ip: str | None = None
) -> bool:
    """Efface la journee donnee et ses annonces ; False s'il n'y en avait pas."""
    removed = await clear_frame(session, user_id, day, ip)
    await _forget(session, day)
    return removed


# --------------------------------------------------------------- a l'heure dite
async def refresh(session: AsyncSession, row: SignalRow, now: datetime) -> str | None:
    """Pourquoi cette annonce n'a plus lieu d'etre ; None : elle vaut toujours, et ses textes
    viennent d'etre relus. Appele par le dispatch, ligne verrouillee."""
    if now < row.not_before:
        return None
    if not await planned_starts(session):
        return "starts_off"
    ref = task_ref(row.subject_ref)
    if ref is None:
        return "subject_gone"
    due = row.snoozed_until or row.not_before
    day = await session.scalar(
        select(PlanningDay.day)
        .where(PlanningDay.starts_at <= due, PlanningDay.ends_at > due)
        .limit(1)
    )
    if day is None:
        return "day_changed"
    tz = await user_timezone(session)
    # Une etape finie depuis l'accord, ce jour-la : il s'y est mis. Rouverte entre-temps, elle ne
    # compte pas.
    since = max(row.created_at, day_bounds(day, tz)[0])
    if await session.scalar(
        select(Task.id)
        .where(Task.parent_id == ref, Task.status == "done", Task.completed_at >= since)
        .limit(1)
    ):
        return "started"
    if row.postponements == 0:  # repoussee : son heure a ete choisie d'apres l'agenda
        slot = Interval(row.not_before, row.not_before + timedelta(minutes=MIN_SLOT_MINUTES))
        agenda = await agenda_for_days(session, local_today(slot.start, tz), 2, tz)
        if busy_intervals(agenda, slot):
            return "slot_taken"
    try:
        task = await get_task(session, ref)
    except TaskNotFoundError:
        return "subject_gone"
    work = await work_left(session, task, day)
    fresh = draft(task, work, day, row.not_before, row.expires_at, row.created_at, tz)
    row.title, row.body, row.firm_body = fresh.title, fresh.body, fresh.firm_body
    row.facts = fact_rows(fresh.facts)
    return None


async def planned_until(session: AsyncSession, row: SignalRow, now: datetime) -> datetime | None:
    """La journee acceptee previent-elle aujourd'hui de chaque tache de ce signal (`tasks_ref`) ?
    None : non. Sinon, quand regarder de nouveau : une annonce encore a venir peut tomber (agenda
    pris, journee effacee) ; `now` : elles sont toutes parties."""
    wanted = (row.subject_ref or "").removeprefix(SEVERAL)
    if wanted == (row.subject_ref or "") or not await planned_starts(session):
        return None
    today = local_today(now, await user_timezone(session))
    refs = {f"task:{ident}" for ident in wanted.split(",")}
    sent = (
        select(InterventionRow.id)
        .where(InterventionRow.signal_id == SignalRow.id, InterventionRow.level == 2)
        .exists()
    )
    found = await session.execute(
        select(
            SignalRow.subject_ref, SignalRow.status, SignalRow.outcome, SignalRow.not_before, sent
        ).where(*_of_day(today), SignalRow.subject_ref.in_(refs))
    )
    looks: dict[str | None, datetime] = {}  # par tache : `now` si elle est annoncee
    for ref, status, outcome, at, told in found:
        # Commencee, ou nommee au meme moment par un autre rappel : il le sait deja.
        if told or outcome == "started" or (status == "done" and outcome == "same_task"):
            looks[ref] = now
        elif status == "active" and at + START_LATE > now:
            looks.setdefault(ref, at + START_LATE)
    if set(looks) != refs:
        return None
    return min((at for at in looks.values() if at > now), default=now)


async def told_at(
    session: AsyncSession, row: SignalRow, since: datetime, *, starts: bool
) -> datetime | None:
    """La derniere notification partie depuis `since` pour la tache de ce signal, par un autre
    signal : son annonce (`starts`), ou un autre rappel."""
    if row.subject_ref is None:
        return None
    return await session.scalar(
        select(InterventionRow.created_at)
        .join(SignalRow, SignalRow.id == InterventionRow.signal_id)
        .where(
            InterventionRow.level == 2,
            InterventionRow.created_at > since,
            SignalRow.subject_ref == row.subject_ref,
            SignalRow.id != row.id,
            (SignalRow.name == PLANNED_START) if starts else (SignalRow.name != PLANNED_START),
        )
        .order_by(InterventionRow.created_at.desc())
        .limit(1)
    )
