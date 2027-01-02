"""Routes du module academic, montees sous /api/v1/academic (PR 46).

Le Core ajoute la verification de session et d'activation du module. « Aujourd'hui », les
retards et le nombre de jours restants sont calcules ICI, dans le fuseau du compte : la page
n'a pas a deviner quel jour il est chez l'utilisateur.
"""

import uuid
from dataclasses import asdict
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.api.auth import client_ip, current_user
from lorakus.core.account.clock import local_today
from lorakus.core.account.service import user_timezone
from lorakus.core.identity.service import CurrentUser
from lorakus.core.planning.service import MAX_ESTIMATE_MINUTES
from lorakus.db.database import Database
from lorakus_modules.academic.service import (
    MAX_COURSE_CHARS,
    MAX_TITLE_CHARS,
    AcademicError,
    AssessmentNotFoundError,
    AssessmentView,
    CourseNotFoundError,
    CourseView,
    InCourse,
    NewAssessment,
    Revisions,
    add_assessment,
    add_course,
    check_due,
    complete_assessment,
    delete_assessment,
    delete_course,
    list_assessments,
    list_courses,
    plan_sessions,
    reopen_assessment,
    revisions,
    update_assessment,
)

router = APIRouter()
User = Annotated[CurrentUser, Depends(current_user)]
COURSE_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Cours introuvable.")
ASSESSMENT_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Évaluation introuvable.")
Kind = Literal["assignment", "exam"]


def _database(request: Request) -> Database:
    return cast(Database, request.app.state.database)


def _refused(error: AcademicError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error))


class CourseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=MAX_COURSE_CHARS)


class CourseOut(BaseModel):
    id: uuid.UUID
    name: str
    open_assessments: int


class AssessmentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Kind = "assignment"
    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS)
    # Toujours present, `null` s'il n'y en a pas : un oubli n'efface jamais une date.
    due_on: date | None
    weight: float | None = Field(default=None, gt=0, le=100)
    estimate_minutes: int | None = Field(default=None, ge=1, le=MAX_ESTIMATE_MINUTES)

    def new(self) -> NewAssessment:
        weight = None if self.weight is None else Decimal(str(self.weight))
        return NewAssessment(self.kind, self.title, self.due_on, weight, self.estimate_minutes)


class AssessmentIn(AssessmentBody):
    course_id: uuid.UUID | None = None  # sans cours


class AssessmentEdit(AssessmentBody):
    """Le cours absent n'est pas touche (une page chargee avant D-AI ne l'envoie pas) ; `null`
    le retire."""

    course_id: uuid.UUID | None = None

    def course(self) -> InCourse | None:
        return InCourse(self.course_id) if "course_id" in self.model_fields_set else None


class CompleteIn(BaseModel):
    """Fin d'une evaluation : le temps reellement passe, si l'utilisateur le donne (PR 49)."""

    model_config = ConfigDict(extra="forbid")

    actual_minutes: int | None = Field(default=None, ge=1, le=MAX_ESTIMATE_MINUTES)


class SessionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    planned: bool  # false : retirer les seances posees par Lorakus ; true : les remettre


class SessionsOut(BaseModel):
    """Les seances de revision d'un examen (D-AQ)."""

    total: int
    done: int
    next_id: uuid.UUID | None  # la tache de la prochaine seance
    next_on: date | None
    removable: bool
    can_plan: bool
    follows: bool  # leur nombre suit la duree


class AssessmentOut(BaseModel):
    """Une evaluation, avec ce que le serveur sait du temps : retard et jours restants."""

    id: uuid.UUID
    course_id: uuid.UUID | None
    course_name: str | None
    kind: Kind
    title: str
    due_on: date | None  # date a preciser
    weight: float | None
    estimate_minutes: int | None
    status: Literal["open", "done"]
    overdue: bool
    days_left: int | None
    completed_at: datetime | None
    sessions: SessionsOut | None = None  # absent pour un devoir


def _course(view: CourseView) -> CourseOut:
    return CourseOut(id=view.id, name=view.name, open_assessments=view.open_assessments)


def _assessment(view: AssessmentView, today: date, sessions: Revisions | None) -> AssessmentOut:
    return AssessmentOut(
        id=view.id,
        course_id=view.course_id,
        course_name=view.course_name,
        kind=cast(Kind, view.kind),
        title=view.title,
        due_on=view.due_on,
        weight=None if view.weight is None else float(view.weight),
        estimate_minutes=view.estimate_minutes,
        status=cast(Literal["open", "done"], view.status),
        overdue=view.overdue(today),
        days_left=view.days_left(today),
        completed_at=view.completed_at,
        sessions=None if sessions is None else SessionsOut(**asdict(sessions)),
    )


async def _one(session: AsyncSession, view: AssessmentView, today: date) -> AssessmentOut:
    return _assessment(view, today, (await revisions(session, [view], today)).get(view.id))


# ------------------------------------------------------------------ cours
@router.get("/courses")
async def get_courses(request: Request, user: User) -> list[CourseOut]:
    async with _database(request).transaction(user.id) as session:
        return [_course(c) for c in await list_courses(session)]


@router.post("/courses", status_code=status.HTTP_201_CREATED)
async def create_course(body: CourseIn, request: Request, user: User) -> CourseOut:
    try:
        async with _database(request).transaction(user.id) as session:
            return _course(await add_course(session, user.id, body.name, client_ip(request)))
    except AcademicError as error:
        raise _refused(error) from None


@router.delete("/courses/{course_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_course(course_id: uuid.UUID, request: Request, user: User) -> Response:
    try:
        async with _database(request).transaction(user.id) as session:
            await delete_course(session, user.id, course_id, client_ip(request))
    except CourseNotFoundError:
        raise COURSE_NOT_FOUND from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------ evaluations
@router.get("/assessments")
async def get_assessments(
    request: Request, user: User, state: Literal["open", "done"] = "open"
) -> list[AssessmentOut]:
    async with _database(request).transaction(user.id) as session:
        today = local_today(datetime.now(UTC), await user_timezone(session))
        views = await list_assessments(session, state)
        found = await revisions(session, views, today)
        return [_assessment(view, today, found.get(view.id)) for view in views]


@router.post("/assessments", status_code=status.HTTP_201_CREATED)
async def create_assessment(body: AssessmentIn, request: Request, user: User) -> AssessmentOut:
    try:
        async with _database(request).transaction(user.id) as session:
            today = local_today(datetime.now(UTC), await user_timezone(session))
            check_due(body.due_on, today, allow_past=True)
            view = await add_assessment(
                session, user.id, body.course_id, body.new(), ip=client_ip(request), today=today
            )
            return await _one(session, view, today)
    except AcademicError as error:
        raise _refused(error) from None
    except CourseNotFoundError:
        raise COURSE_NOT_FOUND from None


@router.put("/assessments/{assessment_id}")
async def change_assessment(
    assessment_id: uuid.UUID, body: AssessmentEdit, request: Request, user: User
) -> AssessmentOut:
    try:
        async with _database(request).transaction(user.id) as session:
            today = local_today(datetime.now(UTC), await user_timezone(session))
            check_due(body.due_on, today, allow_past=True)
            view = await update_assessment(
                session,
                user.id,
                assessment_id,
                body.new(),
                client_ip(request),
                course=body.course(),
                today=today,
            )
            return await _one(session, view, today)
    except AcademicError as error:
        raise _refused(error) from None
    except CourseNotFoundError:
        raise COURSE_NOT_FOUND from None
    except AssessmentNotFoundError:
        raise ASSESSMENT_NOT_FOUND from None


@router.put("/assessments/{assessment_id}/sessions")
async def change_sessions(
    assessment_id: uuid.UUID, body: SessionsIn, request: Request, user: User
) -> AssessmentOut:
    """Retire d'un geste les seances de revision posees par Lorakus, ou les remet."""
    try:
        async with _database(request).transaction(user.id) as session:
            today = local_today(datetime.now(UTC), await user_timezone(session))
            view = await plan_sessions(
                session, user.id, assessment_id, body.planned, client_ip(request), today=today
            )
            return await _one(session, view, today)
    except AcademicError as error:
        raise _refused(error) from None
    except AssessmentNotFoundError:
        raise ASSESSMENT_NOT_FOUND from None


@router.post("/assessments/{assessment_id}/complete")
async def finish_assessment(
    assessment_id: uuid.UUID, request: Request, user: User, body: CompleteIn | None = None
) -> AssessmentOut:
    try:
        async with _database(request).transaction(user.id) as session:
            now = datetime.now(UTC)
            today = local_today(now, await user_timezone(session))
            view = await complete_assessment(
                session,
                user.id,
                assessment_id,
                now,
                client_ip(request),
                actual_minutes=None if body is None else body.actual_minutes,
            )
            return await _one(session, view, today)
    except AcademicError as error:
        raise _refused(error) from None
    except AssessmentNotFoundError:
        raise ASSESSMENT_NOT_FOUND from None


@router.post("/assessments/{assessment_id}/reopen")
async def undo_finish_assessment(
    assessment_id: uuid.UUID, request: Request, user: User
) -> AssessmentOut:
    try:
        async with _database(request).transaction(user.id) as session:
            today = local_today(datetime.now(UTC), await user_timezone(session))
            view = await reopen_assessment(session, user.id, assessment_id, client_ip(request))
            return await _one(session, view, today)
    except AcademicError as error:
        raise _refused(error) from None
    except AssessmentNotFoundError:
        raise ASSESSMENT_NOT_FOUND from None


@router.delete("/assessments/{assessment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_assessment(assessment_id: uuid.UUID, request: Request, user: User) -> Response:
    try:
        async with _database(request).transaction(user.id) as session:
            await delete_assessment(session, user.id, assessment_id, client_ip(request))
    except AssessmentNotFoundError:
        raise ASSESSMENT_NOT_FOUND from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
