"""Planning : /api/v1/planning/... (PR 47 et 49, ADR 0018).

`DELETE /days/{day}` : efface le cadre d'un jour (PR 49) depuis la page ; le donner passe
par une carte du chat.

`GET /today` rend la journee : agenda, plan propose par le planificateur, retards, echeances.
Sans cadre donne, Lorakus en propose un (`frame.proposed`, D-AD), jamais enregistre.
Le plan est une PROPOSITION recalculee a chaque lecture : rien n'est ecrit, ni dans l'agenda
ni ailleurs. La transaction est mise en lecture seule : meme un defaut futur du code ne
pourrait pas ecrire depuis cette route.

`GET /next` : « Quoi faire ? » (PR 65b), cinq taches au plus, celles du plan de `GET /today`
d'abord, avec la raison et l'heure prevue ecrites par le code. Lecture seule, comme `GET /today`.

`POST /tasks/{id}/complete` : « J'ai fini » (PR 65a), pour toute tache, d'un module ou non ;
son module est prevenu comme depuis le chat. Rejouer l'appel ne change rien.

`POST /tasks/{id}/reopen` : l'inverse, pour une tache terminee par erreur, avec les etapes
terminees en meme temps qu'elle. Rejouer l'appel ne change rien non plus.
"""

import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from lorakus.api.auth import client_ip, current_user
from lorakus.core.identity.service import CurrentUser
from lorakus.core.modules.registry import ModuleRegistry
from lorakus.core.planning.days import BREAK_LABEL, BreakKind, DayFrame
from lorakus.core.planning.groups import TaskGroup, groups_of
from lorakus.core.planning.planner import DayPlan
from lorakus.core.planning.service import (
    MAX_ESTIMATE_MINUTES,
    AgendaView,
    ReopenRefusedError,
    TaskNotFoundError,
    TaskStateError,
    TaskView,
    complete_task,
    get_task,
    reopen_task,
)
from lorakus.core.planning.today import TodayView, read_today
from lorakus.core.signals.service import mark_started
from lorakus.core.signals.starts import cancel_day
from lorakus.core.signals.suggestions import suggest
from lorakus.db.database import Database

router = APIRouter(prefix="/v1/planning", tags=["planning"])


def get_database(request: Request) -> Database:
    return cast(Database, request.app.state.database)


def get_registry(request: Request) -> ModuleRegistry:
    return cast(ModuleRegistry, request.app.state.registry)


def get_now() -> datetime:
    """L'instant present ; remplace dans les tests pour fixer « maintenant »."""
    return datetime.now(UTC)


User = Annotated[CurrentUser, Depends(current_user)]
Db = Annotated[Database, Depends(get_database)]
Registry = Annotated[ModuleRegistry, Depends(get_registry)]
Now = Annotated[datetime, Depends(get_now)]


class AgendaEntryOut(BaseModel):
    """Un creneau du jour : horaire (instants UTC) ou journee entiere (pas d'heures)."""

    title: str
    location: str | None
    all_day: bool
    starts_at: datetime | None
    ends_at: datetime | None
    module: str | None


class TaskGroupOut(BaseModel):
    """Le cours ou le projet d'une tache."""

    id: uuid.UUID
    name: str


class TaskOut(BaseModel):
    id: uuid.UUID
    title: str
    due_on: date | None
    days_left: int | None  # jours avant l'echeance (0 : aujourd'hui ; negatif : passee)
    overdue: bool
    estimate_minutes: int | None
    priority: int
    module: str | None  # module proprietaire (ex. academic), None : tache personnelle
    # Son cours ou son projet (celui de sa tache, pour une etape) ; None : aucun, ou module
    # desactive. `title` commence toujours par son nom (« Projet : tache »), sauf une etape.
    group: TaskGroupOut | None
    open_steps: int  # etapes encore ouvertes : terminer la tache les termine aussi


class TaskDoneIn(BaseModel):
    """Fin d'une tache : le temps reellement passe, si l'utilisateur le donne."""

    model_config = ConfigDict(extra="forbid")

    actual_minutes: int | None = Field(default=None, ge=1, le=MAX_ESTIMATE_MINUTES)


class NextTaskOut(BaseModel):
    """Une tache a commencer maintenant, ou l'etape suivante d'une tache decoupee."""

    id: uuid.UUID
    title: str
    part_of: str | None  # titre de la tache dont c'est une etape
    reason: str
    overdue: bool
    estimate_minutes: int | None
    open_steps: int
    signal_id: uuid.UUID | None  # rappel encore ouvert, a fermer avec « Je commence »
    starts_at: datetime | None  # son premier bloc dans le plan du moment, sinon celui de demain
    # « Prévu à 15 h 45, après « Machine Learning ». » ; None : maintenant, ou pas dans le plan.
    planned: str | None


class PlanBlockOut(BaseModel):
    """Un bloc de travail propose."""

    task: TaskOut
    starts_at: datetime
    ends_at: datetime
    minutes: int


class LeftoverOut(BaseModel):
    """Ce qui n'a pas trouve de place aujourd'hui."""

    task: TaskOut
    minutes: int


class BreakOut(BaseModel):
    """Une pause du cadre (repas, sport...) : aucun travail n'y est propose."""

    kind: BreakKind
    label: str
    starts_at: datetime
    ends_at: datetime


class FrameOut(BaseModel):
    """Le cadre du jour, donne par l'utilisateur ou propose par Lorakus (`proposed`). `off` :
    pas de travail ce jour-la ; sinon la plage de travail (elle peut finir le lendemain) et
    ses pauses."""

    off: bool
    proposed: bool
    starts_at: datetime | None
    ends_at: datetime | None
    breaks: list[BreakOut]


class TomorrowOut(BaseModel):
    """Le lendemain : son cadre (donne ou propose) et ses blocs."""

    day: date
    frame: FrameOut
    plan: list[PlanBlockOut]


class TodayOut(BaseModel):
    day: date
    timezone: str
    generated_at: datetime
    # None : ni donne, ni propose (`note` dit pourquoi).
    frame: FrameOut | None
    # Ce que Lorakus propose, en une phrase ; None quand l'utilisateur a donne sa journee.
    note: str | None
    # Travail a rendre aujourd'hui ou demain qui ne tient plus, et quoi faire ; None : tout va.
    warning: str | None
    agenda: list[AgendaEntryOut]
    plan: list[PlanBlockOut]
    planned_minutes: int
    # Le plan de demain, seulement quand rien n'est propose aujourd'hui.
    tomorrow: TomorrowOut | None
    # Ce qui ne tient pas dans la plage DONNEE ; vide si elle est proposee : le reste
    # attend son jour, et `warning` dit ce qui ne peut pas attendre.
    unplanned: list[LeftoverOut]
    # Taches sans duree : 1 h est comptee.
    unestimated: list[TaskOut]
    overdue: list[TaskOut]
    upcoming: list[TaskOut]


Groups = Mapping[uuid.UUID, TaskGroup]


def _task(task: TaskView, today: date, groups: Groups) -> TaskOut:
    group = groups.get(task.id)
    return TaskOut(
        id=task.id,
        title=task.title,
        due_on=task.due_on,
        days_left=None if task.due_on is None else (task.due_on - today).days,
        overdue=task.overdue(today),
        estimate_minutes=task.estimate_minutes,
        priority=task.priority,
        module=task.owner_module,
        group=None if group is None else TaskGroupOut(id=group.id, name=group.name),
        open_steps=task.open_subtasks,
    )


def _entry(entry: AgendaView) -> AgendaEntryOut:
    return AgendaEntryOut(
        title=entry.title,
        location=entry.location,
        all_day=entry.all_day,
        starts_at=entry.starts_at,
        ends_at=entry.ends_at,
        module=entry.owner_module,
    )


def _frame(frame: DayFrame | None) -> FrameOut | None:
    if frame is None:
        return None
    return FrameOut(
        off=frame.off,
        proposed=frame.proposed,
        starts_at=frame.start,
        ends_at=frame.end,
        breaks=[
            BreakOut(kind=p.kind, label=BREAK_LABEL[p.kind], starts_at=p.start, ends_at=p.end)
            for p in frame.breaks
        ],
    )


def _blocks(view: TodayView, plan: DayPlan, groups: Groups) -> list[PlanBlockOut]:
    return [
        PlanBlockOut(
            task=_task(view.tasks[str(b.task_id)], view.day, groups),
            starts_at=b.start,
            ends_at=b.end,
            minutes=b.minutes,
        )
        for b in plan.blocks
    ]


def _tomorrow(view: TodayView, groups: Groups) -> TomorrowOut | None:
    plan = view.following
    frame = None if plan is None else _frame(plan.frame)
    if plan is None or plan.frame is None or frame is None:
        return None
    return TomorrowOut(day=plan.frame.day, frame=frame, plan=_blocks(view, plan, groups))


def _out(view: TodayView, groups: Groups) -> TodayOut:
    frame = view.plan.frame

    def task(found: TaskView) -> TaskOut:
        return _task(found, view.day, groups)

    return TodayOut(
        day=view.day,
        timezone=view.timezone,
        generated_at=view.now,
        frame=_frame(view.plan.frame),
        note=view.note,
        warning=view.warning,
        agenda=[_entry(e) for e in view.agenda],
        plan=_blocks(view, view.plan, groups),
        planned_minutes=view.plan.planned_minutes,
        tomorrow=_tomorrow(view, groups),
        unplanned=[
            LeftoverOut(task=task(view.tasks[str(left.task_id)]), minutes=left.minutes)
            for left in view.plan.leftovers
            if view.plan.window is not None and not (frame is None or frame.proposed)
        ],
        unestimated=[task(c.task) for c in view.plan.unestimated],
        overdue=[task(t) for t in view.overdue],
        upcoming=[task(t) for t in view.upcoming],
    )


@router.get("/today")
async def today(user: User, database: Db, registry: Registry, now: Now) -> TodayOut:
    async with database.transaction(user.id) as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        view = await read_today(session, now)
        return _out(view, await groups_of(session, view.tasks, registry))


@router.get("/next")
async def next_tasks(user: User, database: Db, now: Now) -> list[NextTaskOut]:
    async with database.transaction(user.id) as session:
        await session.execute(text("SET TRANSACTION READ ONLY"))
        found = await suggest(session, now)
    return [
        NextTaskOut(
            id=s.task.id,
            title=s.task.title,
            part_of=None if s.whole.id == s.task.id else s.whole.title,
            reason=s.reason,
            overdue=s.urgency.overdue,
            estimate_minutes=s.task.estimate_minutes,
            open_steps=s.task.open_subtasks,
            signal_id=signal,
            starts_at=s.starts_at,
            planned=s.planned,
        )
        for s, signal in found
    ]


@router.delete("/days/{day}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_day(day: date, request: Request, user: User, database: Db) -> Response:
    """Efface le cadre d'un jour : Lorakus en propose un de nouveau."""
    async with database.transaction(user.id) as session:
        removed = await cancel_day(session, user.id, day, client_ip(request))
    if not removed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Aucun cadre pour ce jour.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/tasks/{task_id}/complete", status_code=status.HTTP_204_NO_CONTENT)
async def finish_task(
    task_id: uuid.UUID,
    request: Request,
    user: User,
    database: Db,
    now: Now,
    body: TaskDoneIn | None = None,
) -> Response:
    """Termine une tache et ses etapes ouvertes."""
    try:
        async with database.transaction(user.id) as session:
            await complete_task(
                session,
                user.id,
                task_id,
                now,
                client_ip(request),
                actual_minutes=None if body is None else body.actual_minutes,
            )
    except TaskNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tâche inconnue.") from None
    except TaskStateError:
        pass  # deja terminee (appel rejoue, ou finie depuis le chat) : rien a refaire
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/tasks/{task_id}/started", status_code=status.HTTP_204_NO_CONTENT)
async def start_task(task_id: uuid.UUID, user: User, database: Db, now: Now) -> Response:
    """« Je commence » sans rappel a fermer. Une etape compte pour sa tache entiere."""
    try:
        async with database.transaction(user.id) as session:
            task = await get_task(session, task_id)
            await mark_started(session, task.parent_id or task.id, now)
    except TaskNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tâche inconnue.") from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/tasks/{task_id}/reopen", status_code=status.HTTP_204_NO_CONTENT)
async def undo_finish(task_id: uuid.UUID, request: Request, user: User, database: Db) -> Response:
    """Remet a faire une tache terminee par erreur."""
    try:
        async with database.transaction(user.id) as session:
            await reopen_task(session, user.id, task_id, client_ip(request))
    except TaskNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tâche inconnue.") from None
    except ReopenRefusedError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    except TaskStateError:
        pass  # deja a faire : rien a refaire
    return Response(status_code=status.HTTP_204_NO_CONTENT)
