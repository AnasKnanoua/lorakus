"""Cours et evaluations (PR 46), au-dessus du planning du Core (ADR 0018).

Le module garde le sens metier : un cours, un devoir ou un examen, un coefficient. Une
evaluation peut n'avoir aucun cours (D-AI), ni aucune date (D-AP) : elle est alors notee telle
quelle, et sa date se dit plus tard (`give_date`). Chaque
evaluation cree SA tache par le port `ModuleTasks` (`owner_ref` = identifiant de
l'evaluation) : c'est cette tache que voient la liste des taches, l'assistant et, plus tard,
le planificateur. Les deux restent d'accord dans les deux sens :

- terminer, modifier ou supprimer une evaluation ici met sa tache a jour dans la meme
  transaction ;
- terminer la tache ailleurs (chat) publie `planning.task_completed`, et `on_task_completed`
  termine l'evaluation (events.py).

Toutes les fonctions recoivent une session deja liee a l'utilisateur (RLS) et s'executent
dans la transaction de l'appelant : une carte de confirmation du chat cree l'evaluation et sa
tache dans la meme transaction que sa propre decision (ADR 0040, regle 7).

Aucun LLM, aucun appel reseau : des regles et PostgreSQL.
"""

import re
import unicodedata
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Final, Literal

import structlog
from sqlalchemy import Text, cast, delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import local_today
from lorakus.core.account.service import user_timezone
from lorakus.core.identity.service import audit
from lorakus.core.planning.effects import TaskChange
from lorakus.core.planning.groups import TaskGroup
from lorakus.core.planning.service import (
    MAX_ESTIMATE_MINUTES,
    EstimateSource,
    InvalidTaskError,
    ModuleTasks,
    ReopenRefusedError,
    TaskLimitError,
    TaskView,
    clean_line,
)
from lorakus.core.planning.spread import first_day, next_day, slots
from lorakus_modules.academic.models import Assessment, Course
from lorakus_modules.academic.sessions import SESSION_MINUTES, minutes_of, revision_line, titles_of

MODULE_ID: Final = "academic"
TASKS: Final = ModuleTasks(MODULE_ID)
log = structlog.get_logger("lorakus.academic")

Kind = Literal["assignment", "exam"]
Status = Literal["open", "done"]

MAX_COURSES: Final = 50
MAX_OPEN_ASSESSMENTS: Final = 200
MAX_LIST: Final = 200
MAX_COURSE_CHARS: Final = 80
# Titre de la tache = « cours : titre » : 80 + 3 + 110 tiennent dans les 200 du planning.
MAX_TITLE_CHARS: Final = 110
MAX_WEIGHT: Final = Decimal(100)
# Une echeance plus lointaine (ou plus ancienne) est presque toujours une erreur de saisie.
MAX_DAYS_AHEAD: Final = 5 * 366
MAX_DAYS_BEHIND: Final = 366

# « CSEC 504 », « CSEC-504 » : ce qui separe les lettres d'un code de son numero.
_CODE_GAP: Final = re.compile(r"(?<=[^\W\d_])[\s\-\u2010-\u2015\u2212]+(?=\d)")

KIND_LABEL: Final[dict[str, str]] = {"assignment": "Devoir", "exam": "Examen"}


class AcademicError(Exception):
    """Refus lisible par l'utilisateur (message en francais, tutoiement)."""


class DuplicateAssessmentError(AcademicError):
    """Une evaluation ouverte du meme cours porte deja ce titre et cette echeance."""

    def __init__(self) -> None:
        super().__init__("Cette évaluation existe déjà, avec la même échéance.")


class CourseNotFoundError(Exception):
    """Cours absent ou d'un autre utilisateur (la RLS les confond)."""


class AssessmentNotFoundError(Exception):
    """Evaluation absente ou d'un autre utilisateur (la RLS les confond)."""


@dataclass(frozen=True)
class CourseView:
    id: uuid.UUID
    name: str
    open_assessments: int
    created_at: datetime


@dataclass(frozen=True)
class NewAssessment:
    """Contenu d'une evaluation, a creer ou a corriger (valide par le service)."""

    kind: Kind
    title: str
    due_on: date | None  # None : date a preciser
    weight: Decimal | None = None
    estimate_minutes: int | None = None


@dataclass(frozen=True)
class InCourse:
    """Le cours voulu pour une evaluation corrigee ; `id` a None : sans cours."""

    id: uuid.UUID | None


@dataclass(frozen=True)
class AssessmentView:
    id: uuid.UUID
    course_id: uuid.UUID | None  # None : sans cours
    course_name: str | None
    kind: str
    title: str
    due_on: date | None  # None : date a preciser
    weight: Decimal | None
    estimate_minutes: int | None
    status: str
    created_at: datetime
    completed_at: datetime | None
    sessions: str | None = None  # d'ou viennent ses seances de revision (academic_0004)

    def overdue(self, today: date) -> bool:
        """En retard : ouverte, et son jour d'echeance est passe (pas « aujourd'hui »)."""
        return self.status == "open" and self.due_on is not None and self.due_on < today

    def days_left(self, today: date) -> int | None:
        """Jours avant l'echeance (0 : aujourd'hui ; negatif : passee ; None : sans date)."""
        return None if self.due_on is None else (self.due_on - today).days


# ------------------------------------------------------------- validation
def _line(text: str, limit: int, empty: str, too_long: str) -> str:
    """Une ligne visible (memes regles que les titres de taches), ou un refus lisible."""
    try:
        value = clean_line(text, max(limit, len(text)))
    except InvalidTaskError:
        raise AcademicError(empty) from None  # rien de visible
    if len(value) > limit:
        raise AcademicError(too_long)
    return value


def clean_course_name(name: str) -> str:
    return _line(
        name,
        MAX_COURSE_CHARS,
        "Donne un nom à ce cours.",
        f"Nom du cours trop long ({MAX_COURSE_CHARS} caractères au plus).",
    )


def clean_title(title: str) -> str:
    return _line(
        title,
        MAX_TITLE_CHARS,
        "Donne un titre à cette évaluation.",
        f"Titre trop long ({MAX_TITLE_CHARS} caractères au plus).",
    )


def course_key(name: str) -> str:
    """Cle de comparaison d'un nom de cours : sans casse, sans accents, espaces regroupes, et le
    numero colle aux lettres qui le precedent.

    « Réseaux » et « RÉSEAUX » designent le meme cours, « csec504 », « CSEC 504 » et « CSEC-504 »
    aussi. Rien d'autre n'est rapproche : ni deux numeros (« Maths 1 » et « Maths 11 », « Algo 1
    2 » et « Algo 12 »), ni un nom et son debut (« Réseaux » et « Réseaux avancés »).
    La migration academic_0002 garde une copie de cette regle.
    """
    decomposed = unicodedata.normalize("NFKD", name)
    bare = "".join(c for c in decomposed if not unicodedata.combining(c))
    key = _CODE_GAP.sub("", " ".join(bare.casefold().split()))
    if not key:
        raise AcademicError("Donne un nom à ce cours.")
    return key


def clean_weight(weight: Decimal | None) -> Decimal | None:
    """Coefficient : plus grand que 0, 100 au plus, deux decimales."""
    if weight is None:
        return None
    try:
        value = weight.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise AcademicError("Coefficient invalide.") from None
    if not value.is_finite() or value <= 0 or value > MAX_WEIGHT:
        raise AcademicError("Le coefficient doit être plus grand que 0, et de 100 au plus.")
    return value


def check_due(due_on: date | None, today: date, *, allow_past: bool) -> None:
    """Echeance plausible. Le chat refuse toute date passee (erreur du modele probable) ; la
    page accepte un devoir deja en retard, saisi par l'utilisateur lui-meme. Sans date :
    rien a verifier."""
    if due_on is None:
        return
    if due_on < today and not allow_past:
        raise AcademicError("Cette échéance est déjà passée : vérifie le jour voulu.")
    if due_on < today - timedelta(days=MAX_DAYS_BEHIND):
        raise AcademicError("Échéance trop ancienne : vérifie l'année.")
    if due_on > today + timedelta(days=MAX_DAYS_AHEAD):
        raise AcademicError("Échéance trop lointaine : vérifie l'année.")


def _checked(new: NewAssessment) -> NewAssessment:
    if new.kind not in KIND_LABEL:
        raise AcademicError("Type d'évaluation inconnu.")
    if new.estimate_minutes is not None and not 1 <= new.estimate_minutes <= MAX_ESTIMATE_MINUTES:
        raise AcademicError("Durée estimée invalide.")
    return NewAssessment(
        kind=new.kind,
        title=clean_title(new.title),
        due_on=new.due_on,
        weight=clean_weight(new.weight),
        estimate_minutes=new.estimate_minutes,
    )


def task_title(course_name: str | None, title: str) -> str:
    """Titre de la tache du planning : « Machine Learning : Devoir 2 », ou « Devoir 2 »."""
    return title if course_name is None else f"{course_name} : {title}"


def _view(row: Assessment, course_name: str | None) -> AssessmentView:
    return AssessmentView(
        id=row.id,
        course_id=row.course_id,
        course_name=course_name,
        kind=row.kind,
        title=row.title,
        due_on=row.due_on,
        weight=row.weight,
        estimate_minutes=row.estimate_minutes,
        status=row.status,
        created_at=row.created_at,
        completed_at=row.completed_at,
        sessions=row.sessions,
    )


# ------------------------------------------------------------------ cours
async def list_courses(session: AsyncSession) -> list[CourseView]:
    """Cours par ordre alphabetique, avec leur nombre d'evaluations encore ouvertes."""
    opened = (
        select(Assessment.course_id, func.count().label("n"))
        .where(Assessment.status == "open")
        .group_by(Assessment.course_id)
        .subquery()
    )
    rows = await session.execute(
        select(Course, func.coalesce(opened.c.n, 0))
        .outerjoin(opened, opened.c.course_id == Course.id)
        .order_by(Course.name_key, Course.id)
    )
    return [CourseView(c.id, c.name, n, c.created_at) for c, n in rows]


async def course_groups(session: AsyncSession, refs: Sequence[str]) -> dict[str, TaskGroup]:
    """Le cours de chaque tache du planning (manifeste : `task_groups`) ; sans cours, aucun."""
    ref = cast(Assessment.id, Text)
    rows = await session.execute(
        select(ref, Course.id, Course.name)
        .join(Course, Course.id == Assessment.course_id)
        .where(ref.in_(refs))
    )
    return {found: TaskGroup(ident, name) for found, ident, name in rows}


async def find_course(session: AsyncSession, name: str) -> CourseView | None:
    """Cours de ce nom (sans casse ni accents), ou None."""
    key = course_key(clean_course_name(name))
    course = await session.scalar(select(Course).where(Course.name_key == key))
    return None if course is None else CourseView(course.id, course.name, 0, course.created_at)


async def add_course(
    session: AsyncSession, user_id: uuid.UUID, name: str, ip: str | None = None
) -> CourseView:
    clean = clean_course_name(name)
    key = course_key(clean)
    if await session.scalar(select(Course.id).where(Course.name_key == key)) is not None:
        raise AcademicError("Tu as déjà un cours de ce nom.")
    count = await session.scalar(select(func.count()).select_from(Course))
    if (count or 0) >= MAX_COURSES:
        raise AcademicError(f"{MAX_COURSES} cours au plus : supprime-en un avant d'en ajouter.")
    course = Course(id=uuid.uuid4(), user_id=user_id, name=clean, name_key=key)
    session.add(course)
    await session.flush()
    await session.refresh(course)
    await audit(
        session, user_id, "academic.course_add", "success", ip, {"course_id": str(course.id)}
    )
    return CourseView(course.id, course.name, 0, course.created_at)


async def delete_course(
    session: AsyncSession, user_id: uuid.UUID, course_id: uuid.UUID, ip: str | None = None
) -> int:
    """Supprime un cours, ses evaluations et leurs taches ; rend le nombre d'evaluations."""
    course = await session.get(Course, course_id, with_for_update=True)
    if course is None:
        raise CourseNotFoundError(course_id)
    # Verrouillees : un devoir qui change de cours au meme moment garde sa tache.
    owned = select(Assessment.id).where(Assessment.course_id == course.id)
    ids = list(await session.scalars(owned.order_by(Assessment.id).with_for_update()))
    for assessment_id in ids:
        await TASKS.delete(session, str(assessment_id))
    await session.execute(delete(Course).where(Course.id == course.id))  # cascade
    await audit(
        session,
        user_id,
        "academic.course_delete",
        "success",
        ip,
        {"course_id": str(course_id), "assessments": len(ids)},
    )
    return len(ids)


# ------------------------------------------------------------ evaluations
async def list_assessments(
    session: AsyncSession, status: Status = "open", limit: int = MAX_LIST
) -> list[AssessmentView]:
    """Ouvertes : echeance la plus proche d'abord, sans date a la fin ; terminees : les plus
    recentes d'abord."""
    query = (
        select(Assessment, Course.name)
        .outerjoin(Course, Course.id == Assessment.course_id)
        .where(Assessment.status == status)
    )
    if status == "open":
        query = query.order_by(
            Assessment.due_on.asc().nulls_last(), Assessment.created_at, Assessment.id
        )
    else:
        query = query.order_by(Assessment.completed_at.desc(), Assessment.id)
    rows = await session.execute(query.limit(max(1, min(limit, MAX_LIST))))
    return [_view(row, name) for row, name in rows]


async def find_open_duplicate(
    session: AsyncSession,
    course_id: uuid.UUID | None,
    title: str,
    due_on: date | None,
    *,
    except_id: uuid.UUID | None = None,
) -> uuid.UUID | None:
    """Evaluation ouverte du meme cours (ou sans cours elle aussi), de meme titre (casse ignoree)
    et de meme echeance (ou toutes deux sans date)."""
    query = select(Assessment.id).where(
        Assessment.course_id.is_not_distinct_from(course_id),
        Assessment.status == "open",
        Assessment.due_on.is_not_distinct_from(due_on),
        func.lower(Assessment.title) == func.lower(clean_title(title)),
    )
    if except_id is not None:
        query = query.where(Assessment.id != except_id)
    return await session.scalar(query.limit(1))


def same_name(base: str, title: str) -> bool:
    """« Devoir », « Devoir 2 » : le titre `base`, seul ou suivi d'un numero."""
    return re.fullmatch(rf"{re.escape(base.lower())}( \d+)?", title.lower()) is not None


async def undated(session: AsyncSession, course: InCourse | None = None) -> list[AssessmentView]:
    """Les evaluations ouvertes sans date, la plus ancienne d'abord. `course` : celles de ce cours,
    ou sans cours."""
    query = (
        select(Assessment, Course.name)
        .outerjoin(Course, Course.id == Assessment.course_id)
        .where(Assessment.status == "open", Assessment.due_on.is_(None))
    )
    if course is not None:
        query = query.where(Assessment.course_id.is_not_distinct_from(course.id))
    rows = await session.execute(query.order_by(Assessment.created_at, Assessment.title))
    return [_view(row, name) for row, name in rows]


async def numbered_titles(
    session: AsyncSession, course_id: uuid.UUID | None, base: str, count: int
) -> list[str]:
    """« Deux devoirs de maths » : « Devoir 1 » et « Devoir 2 », ou les premiers numeros que les
    evaluations ouvertes de ce cours n'ont pas deja."""
    taken = {
        title.lower()
        for title in await session.scalars(
            select(Assessment.title).where(
                Assessment.course_id.is_not_distinct_from(course_id), Assessment.status == "open"
            )
        )
    }
    titles: list[str] = []
    number = 0
    while len(titles) < count:
        number += 1
        title = clean_title(f"{base} {number}")
        if title.lower() not in taken:
            titles.append(title)
    return titles


async def _sync_task(
    session: AsyncSession,
    row: Assessment,
    course_name: str | None,
    today: date | None = None,
    estimate_source: EstimateSource = "user",
) -> None:
    """La tache de l'evaluation dit la meme chose qu'elle, seances de revision comprises. `today` :
    le jour local ; absent, celui de l'horloge."""
    ref = str(row.id)
    steps = await TASKS.steps(session, ref, hold=True)
    before = await TASKS.get(session, ref)
    if row.kind != "exam" and row.sessions == "auto" and any(s.status == "done" for s in steps):
        # Ses seances partiraient avec ce qu'il a deja fait, pour un choix touche par erreur.
        raise AcademicError(
            "Tu as déjà révisé cet examen : il ne peut plus devenir un devoir. Si c'en est un, "
            "supprime-le et note-le de nouveau."
        )
    try:
        await TASKS.upsert(
            session,
            row.user_id,
            ref,
            task_title(course_name, row.title),
            due_on=row.due_on,
            estimate_minutes=row.estimate_minutes,
            estimate_source=estimate_source,
        )
    except TaskLimitError:
        raise _too_many() from None
    same_day = before is not None and before.due_on == row.due_on
    await _sync_sessions(session, row, course_name, today, same_day=same_day)


def _too_many() -> AcademicError:
    return AcademicError(
        "Tu as trop de tâches ouvertes : termines-en avant d'ajouter une évaluation."
    )


async def _sync_sessions(
    session: AsyncSession,
    row: Assessment,
    course_name: str | None,
    today: date | None,
    *,
    same_day: bool,
    at_most: int | None = None,
) -> None:
    """Les seances de revision de l'examen, sans toucher a la date ni a la duree de sa tache :
    l'utilisateur vient peut-etre de les changer ailleurs. `same_day` : la date n'a pas change.
    `at_most` : combien il en laisse, apres en avoir supprime."""
    if today is None:
        today = local_today(datetime.now(UTC), await user_timezone(session))
    ref = str(row.id)
    steps = await TASKS.steps(session, ref, hold=True)
    was = row.sessions
    row.sessions = _sessions(row, bool(steps), today)
    planned = minutes_of(row.title, row.estimate_minutes) if row.sessions == "auto" else []
    fewer = row.sessions == "own" and _by_lorakus(steps)
    if fewer:
        # Il en a supprime : leur nombre ne remonte plus, leur titre suit l'examen. Les faites
        # d'abord, comme `set_steps` : chacune garde sa duree.
        kept = sorted(steps, key=lambda step: step.status == "open")
        planned = [step.estimate_minutes or SESSION_MINUTES for step in kept][:at_most]
    if planned or fewer or was == "auto":
        names = titles_of(task_title(course_name, row.title), len(planned))
        try:
            await TASKS.set_steps(session, row.user_id, ref, list(zip(names, planned, strict=True)))
        except TaskLimitError:
            raise _too_many() from None
    if row.sessions is None:
        if was is not None:  # ce n'est plus un examen ; ses propres etapes restent
            await TASKS.drop_steps(session, ref)
            await TASKS.spread(session, ref, None)
        return
    now = await TASKS.steps(session, ref)
    task = await TASKS.get(session, ref)
    settled = same_day and task is not None and task.spread_from is not None
    if not now:  # toutes retirees : plus rien a repartir
        await TASKS.spread(session, ref, None)
    elif row.due_on is not None and not (settled and len(now) == len(steps)):
        done = sum(step.status == "done" for step in now)
        await TASKS.spread(session, ref, first_day(row.due_on, len(now), done, today))


def _by_lorakus(steps: Sequence[TaskView]) -> bool:
    """Des seances posees par Lorakus, et aucune etape de l'utilisateur."""
    return bool(steps) and all(step.source_kind == "module" for step in steps)


async def _follow_sessions(
    session: AsyncSession,
    row: Assessment,
    *,
    same_day: bool,
    today: date | None = None,
    at_most: int | None = None,
) -> None:
    """Apres un changement fait sur la tache. Sans place pour de nouvelles seances, le changement
    reste et les seances attendent : il compte plus qu'elles."""
    ident = str(row.id)  # illisible apres un retour en arriere
    name = await _course_name(session, row)
    if today is None:
        today = local_today(datetime.now(UTC), await user_timezone(session))
    try:
        async with session.begin_nested():
            await _sync_sessions(session, row, name, today, same_day=same_day, at_most=at_most)
    except AcademicError:
        log.warning("revision_sessions_skipped", assessment=ident)
        await session.refresh(row)
        # Celles qu'il a deja suivent quand meme la nouvelle date.
        steps = await TASKS.steps(session, ident)
        if row.sessions is not None and row.due_on is not None and steps:
            done = sum(step.status == "done" for step in steps)
            await TASKS.spread(session, ident, first_day(row.due_on, len(steps), done, today))


@dataclass(frozen=True)
class Revisions:
    """Les seances de revision d'un examen, pour sa page."""

    total: int = 0
    done: int = 0
    next_id: uuid.UUID | None = None  # la prochaine a faire
    next_on: date | None = None  # son jour ; None : aucune, ou l'examen est passe
    removable: bool = False  # Lorakus en a pose, et il en reste
    can_plan: bool = False  # retirees : Lorakus peut les remettre
    follows: bool = False  # leur nombre suit la duree de l'examen


async def revisions(
    session: AsyncSession, views: Sequence[AssessmentView], today: date
) -> dict[uuid.UUID, Revisions]:
    """Les seances de chaque examen de `views` ; un devoir n'en a pas."""
    exams = {str(view.id): view for view in views if view.kind == "exam"}
    steps = await TASKS.steps_of(session, list(exams))
    tasks = await counted_tasks(session, steps)
    return {
        view.id: _revisions(view, tasks.get(ref), steps.get(ref, []), today)
        for ref, view in exams.items()
    }


async def counted_tasks(
    session: AsyncSession, steps: Mapping[str, Sequence[TaskView]]
) -> dict[str, TaskView]:
    """Les taches de ces etapes, avec leur nombre : le planning ne les compte pas dans `many`."""
    return {
        ref: replace(
            task,
            subtasks=len(steps[ref]),
            open_subtasks=sum(step.status == "open" for step in steps[ref]),
        )
        for ref, task in (await TASKS.many(session, list(steps))).items()
    }


def _revisions(
    view: AssessmentView, task: TaskView | None, steps: Sequence[TaskView], today: date
) -> Revisions:
    left = [step for step in steps if step.status == "open"]
    made = [step for step in left if step.source_kind == "module"]
    done = len(steps) - len(left)
    ahead = view.status == "open" and view.due_on is not None and view.due_on > today
    planned = len(minutes_of(view.title, view.estimate_minutes))
    return Revisions(
        total=len(steps),
        done=done,
        next_id=left[0].id if left else None,
        next_on=None if task is None else next_day(task, today),
        removable=view.sessions is not None and bool(made),
        can_plan=ahead
        and view.sessions == "own"
        and not left
        and (not steps or _by_lorakus(steps))
        and planned > done,
        follows=view.sessions == "auto",
    )


async def plan_sessions(
    session: AsyncSession,
    user_id: uuid.UUID,
    assessment_id: uuid.UUID,
    wanted: bool,
    ip: str | None = None,
    *,
    today: date,
) -> AssessmentView:
    """Retire les seances posees par Lorakus, ou les remet. Ce qui est deja fait reste, et les
    etapes de l'utilisateur aussi. Le refaire ne change rien."""
    row, course_name = await _locked(session, assessment_id)
    if row.status != "open" or row.kind != "exam":
        raise AcademicError("Les révisions sont pour un examen à venir.")
    ref = str(row.id)
    steps = await TASKS.steps(session, ref, hold=True)
    if wanted:
        if not _revisions(_view(row, course_name), None, steps, today).can_plan:
            return _view(row, course_name)
        row.sessions = "auto"
        await _sync_sessions(session, row, course_name, today, same_day=False)
    else:
        await TASKS.drop_steps(session, ref)
        row.sessions = "own"  # ce n'est plus Lorakus qui decide : elles ne reviennent pas
        if not await TASKS.steps(session, ref):
            await TASKS.spread(session, ref, None)
    row.updated_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(row)
    action = "academic.sessions_plan" if wanted else "academic.sessions_remove"
    await audit(session, user_id, action, "success", ip, {"assessment_id": ref})
    return _view(row, course_name)


async def equip(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> int:
    """Donne leurs seances aux examens a venir qui n'en ont pas encore recu ; combien en ont recu.
    Un examen en train d'etre modifie attend le passage suivant."""
    today = local_today(now, await user_timezone(session))
    rows = await session.scalars(
        select(Assessment)
        .where(
            Assessment.user_id == user_id,
            Assessment.status == "open",
            Assessment.kind == "exam",
            Assessment.sessions.is_(None),
            Assessment.due_on > today,
        )
        .order_by(Assessment.due_on, Assessment.created_at)
        .with_for_update(skip_locked=True)
    )
    found = list(rows)
    for row in found:
        await _follow_sessions(session, row, same_day=False, today=today)
    await session.flush()
    return sum(row.sessions is not None for row in found)


async def revision_effects(
    session: AsyncSession, owner_ref: str, today: date, change: TaskChange
) -> list[str]:
    """Ce qu'une nouvelle date ou duree fait aux seances, pour la carte du chat (manifeste :
    `task_effects`) : le calcul meme du clic. Un devoir, ou rien qui change : aucune ligne."""
    try:
        row = await session.get(Assessment, uuid.UUID(owner_ref))
    except ValueError:
        return []
    task = await TASKS.get(session, owner_ref)
    if row is None or task is None or row.kind != "exam" or row.status != "open":
        return []
    due = change.due_on or task.due_on
    steps = await TASKS.steps(session, owner_ref)
    if due is None or due <= today:
        return []
    count = len(steps)
    if row.sessions == "auto" or (row.sessions is None and not steps):
        minutes = change.minutes or task.estimate_minutes or row.estimate_minutes
        count = len(minutes_of(row.title, minutes))
    done = sum(step.status == "done" for step in steps)
    if count <= done or (change.due_on is None and count == len(steps)):
        return []
    first = slots(first_day(due, count, done, today), due, count)[done]
    return [revision_line([count - done], max(first, today), today, left=done > 0)]


async def known_minutes(session: AsyncSession, view: AssessmentView) -> int | None:
    """Sa duree, lue sur sa tache : celle qu'il vient de donner dans le chat n'est peut-etre pas
    encore arrivee jusqu'a l'evaluation."""
    task = await TASKS.get(session, str(view.id))
    return view.estimate_minutes if task is None else task.estimate_minutes or view.estimate_minutes


async def is_cut(session: AsyncSession, view: AssessmentView) -> bool:
    """Lorakus n'y posera pas de seances : l'utilisateur a deja decoupe sa tache."""
    if view.sessions is not None:
        return view.sessions != "auto"
    return bool(await TASKS.steps(session, str(view.id)))


def _sessions(row: Assessment, cut: bool, today: date) -> str | None:
    """D'ou viennent les seances de cette evaluation (voir academic_0004). `cut` : sa tache a deja
    des etapes. Un examen du jour meme ou passe n'en recoit pas ; celles qu'il a restent."""
    if row.kind != "exam":
        return None
    if row.sessions is not None or row.due_on is None or row.due_on <= today:
        return row.sessions
    return "own" if cut else "auto"


async def _check_room(session: AsyncSession) -> None:
    opened = await session.scalar(
        select(func.count()).select_from(Assessment).where(Assessment.status == "open")
    )
    if (opened or 0) >= MAX_OPEN_ASSESSMENTS:
        raise AcademicError(f"{MAX_OPEN_ASSESSMENTS} évaluations ouvertes au plus.")


async def _hold_course(
    session: AsyncSession, user_id: uuid.UUID, course_id: uuid.UUID | None
) -> str | None:
    """Le nom du cours, verrouille jusqu'a la fin de la transaction : deux ajouts identiques en
    meme temps se verraient sinon tous les deux seuls. Sans cours, un verrou par compte."""
    if course_id is None:
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"academic.no_course:{user_id}"},
        )
        return None
    course = await session.get(Course, course_id, with_for_update=True)
    if course is None:
        raise CourseNotFoundError(course_id)
    return course.name


async def add_assessment(
    session: AsyncSession,
    user_id: uuid.UUID,
    course_id: uuid.UUID | None,
    new: NewAssessment,
    *,
    source_ref: str | None = None,
    ip: str | None = None,
    estimate_source: EstimateSource = "user",
    today: date | None = None,
) -> AssessmentView:
    """Cree une evaluation, avec ou sans cours, et sa tache. Jamais deux ouvertes identiques.

    `estimate_source` : « assistant » si la duree est une estimation de Lorakus que
    l'utilisateur a confirmee (PR 49) ; elle est gardee sur la tache.
    """
    checked = _checked(new)
    course_name = await _hold_course(session, user_id, course_id)
    await _check_room(session)
    if await find_open_duplicate(session, course_id, checked.title, checked.due_on) is not None:
        raise DuplicateAssessmentError
    row = Assessment(
        id=uuid.uuid4(),
        user_id=user_id,
        course_id=course_id,
        kind=checked.kind,
        title=checked.title,
        due_on=checked.due_on,
        weight=checked.weight,
        estimate_minutes=checked.estimate_minutes,
        source_kind="conversation" if source_ref else "user",
        source_ref=source_ref,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    await _sync_task(session, row, course_name, today, estimate_source)
    await audit(
        session, user_id, "academic.assessment_add", "success", ip, {"assessment_id": str(row.id)}
    )
    return _view(row, course_name)


async def _locked(session: AsyncSession, assessment_id: uuid.UUID) -> tuple[Assessment, str | None]:
    row = await session.get(Assessment, assessment_id, with_for_update=True)
    if row is None:
        raise AssessmentNotFoundError(assessment_id)
    return row, await _course_name(session, row)


async def _course_name(session: AsyncSession, row: Assessment) -> str | None:
    return await session.scalar(select(Course.name).where(Course.id == row.course_id))


async def update_assessment(
    session: AsyncSession,
    user_id: uuid.UUID,
    assessment_id: uuid.UUID,
    new: NewAssessment,
    ip: str | None = None,
    *,
    course: InCourse | None = None,
    estimate_source: EstimateSource = "user",
    today: date | None = None,
) -> AssessmentView:
    """Corrige une evaluation ouverte ; sa tache suit (titre, echeance, duree).

    `course` : son nouveau cours, ou aucun ; absent, elle garde le sien.
    """
    checked = _checked(new)
    # Le nouveau cours, puis l'evaluation, puis sa tache : le meme ordre que `delete_course`.
    wanted = None if course is None else await _hold_course(session, user_id, course.id)
    row, course_name = await _locked(session, assessment_id)
    if row.status != "open":
        raise AcademicError("Cette évaluation est déjà terminée.")
    course_id = row.course_id
    if course is not None:
        course_id, course_name = course.id, wanted
    # Deux jumelles peuvent exister (cours reunis par academic_0002) : corriger la duree de
    # l'une reste possible, en creer une nouvelle non.
    before = (row.course_id, row.title.lower(), row.due_on)
    if (course_id, checked.title.lower(), checked.due_on) != before:
        duplicate = await find_open_duplicate(
            session, course_id, checked.title, checked.due_on, except_id=row.id
        )
        if duplicate is not None:
            raise DuplicateAssessmentError
    row.course_id = course_id
    row.kind = checked.kind
    row.title = checked.title
    row.due_on = checked.due_on
    row.weight = checked.weight
    row.estimate_minutes = checked.estimate_minutes
    row.updated_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(row)
    await _sync_task(session, row, course_name, today, estimate_source)
    await audit(
        session,
        user_id,
        "academic.assessment_update",
        "success",
        ip,
        {"assessment_id": str(row.id)},
    )
    return _view(row, course_name)


async def give_date(
    session: AsyncSession,
    user_id: uuid.UUID,
    assessment_id: uuid.UUID,
    due_on: date,
    *,
    weight: Decimal | None = None,
    estimate_minutes: int | None = None,
    estimate_source: EstimateSource = "user",
    today: date | None = None,
) -> AssessmentView:
    """Donne sa date a une evaluation notee sans ; sa duree et son coefficient aussi, s'ils sont
    dits en meme temps. Refuse si elle en a deja une : ce n'est plus ce que la carte montrait."""
    row, course_name = await _locked(session, assessment_id)
    if row.due_on is not None:
        raise AcademicError("Cette évaluation a déjà une date.")
    await TASKS.steps(session, str(row.id), hold=True)  # sa duree ne change plus d'ici la fin
    new = NewAssessment(
        kind="exam" if row.kind == "exam" else "assignment",
        title=row.title,
        due_on=due_on,
        weight=row.weight if weight is None else weight,
        estimate_minutes=estimate_minutes or await known_minutes(session, _view(row, course_name)),
    )
    return await update_assessment(
        session, user_id, assessment_id, new, estimate_source=estimate_source, today=today
    )


async def complete_assessment(
    session: AsyncSession,
    user_id: uuid.UUID,
    assessment_id: uuid.UUID,
    now: datetime,
    ip: str | None = None,
    *,
    actual_minutes: int | None = None,
) -> AssessmentView:
    """Termine une evaluation et sa tache (par le port : aucun evenement en retour).

    `actual_minutes` : le temps reellement passe, s'il est donne ; il est note sur la tache.
    """
    row, course_name = await _locked(session, assessment_id)
    if row.status != "open":
        raise AcademicError("Cette évaluation est déjà terminée.")
    if actual_minutes is not None and not 1 <= actual_minutes <= MAX_ESTIMATE_MINUTES:
        raise AcademicError("Le temps passé va de 1 minute à 7 jours.")
    row.status = "done"
    row.completed_at = now
    row.updated_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(row)
    await TASKS.complete(session, str(row.id), now, actual_minutes=actual_minutes)
    await audit(
        session,
        user_id,
        "academic.assessment_complete",
        "success",
        ip,
        {"assessment_id": str(row.id)},
    )
    return _view(row, course_name)


async def reopen_assessment(
    session: AsyncSession, user_id: uuid.UUID, assessment_id: uuid.UUID, ip: str | None = None
) -> AssessmentView:
    """Remet a faire une evaluation terminee par erreur, et sa tache."""
    row, course_name = await _locked(session, assessment_id)
    if row.status != "done":
        raise AcademicError("Cette évaluation est déjà à faire.")
    await _check_room(session)
    if await find_open_duplicate(session, row.course_id, row.title, row.due_on) is not None:
        raise DuplicateAssessmentError
    try:
        await TASKS.reopen(session, str(row.id))
    except ReopenRefusedError as error:
        raise AcademicError(str(error)) from None
    row.status, row.completed_at, row.updated_at = "open", None, datetime.now(UTC)
    await session.flush()
    await session.refresh(row)
    await audit(
        session,
        user_id,
        "academic.assessment_reopen",
        "success",
        ip,
        {"assessment_id": str(row.id)},
    )
    return _view(row, course_name)


async def delete_assessment(
    session: AsyncSession, user_id: uuid.UUID, assessment_id: uuid.UUID, ip: str | None = None
) -> None:
    """Supprime une evaluation et sa tache."""
    row, _ = await _locked(session, assessment_id)
    await TASKS.delete(session, str(row.id))
    await session.execute(delete(Assessment).where(Assessment.id == row.id))
    await audit(
        session,
        user_id,
        "academic.assessment_delete",
        "success",
        ip,
        {"assessment_id": str(assessment_id)},
    )


async def on_task_completed(session: AsyncSession, owner_ref: str) -> bool:
    """L'utilisateur a termine la tache d'une evaluation : l'evaluation l'est aussi.

    L'evenement n'est qu'un signal : l'etat est relu dans le planning (la tache doit exister,
    etre a ce module et etre terminee). Rejouable sans effet (livraison au moins une fois) ;
    rend True si une evaluation vient d'etre terminee.
    """
    try:
        assessment_id = uuid.UUID(owner_ref)
    except ValueError:
        return False
    # L'evaluation d'abord, puis sa tache : une fin et un retour en arriere livres en meme temps
    # lisent chacun l'etat du moment, le dernier l'emporte.
    row = await session.get(Assessment, assessment_id, with_for_update=True)
    if row is None or row.status != "open":
        return False
    task = await TASKS.get(session, str(assessment_id))
    if task is None or task.status != "done" or task.completed_at is None:
        return False
    row.status = "done"
    row.completed_at = task.completed_at
    row.updated_at = datetime.now(UTC)
    await session.flush()
    return True


async def on_task_reopened(session: AsyncSession, owner_ref: str) -> bool:
    """L'utilisateur a remis a faire la tache d'une evaluation : l'evaluation l'est aussi. Memes
    regles que `on_task_completed` : etat relu dans le planning, rejouable sans effet."""
    try:
        assessment_id = uuid.UUID(owner_ref)
    except ValueError:
        return False
    row = await session.get(Assessment, assessment_id, with_for_update=True)
    if row is None or row.status != "done":
        return False
    task = await TASKS.get(session, str(assessment_id))
    if task is None or task.status != "open":
        return False
    row.status, row.completed_at, row.updated_at = "open", None, datetime.now(UTC)
    await session.flush()
    return True


async def on_task_moved(session: AsyncSession, owner_ref: str) -> bool:
    """L'utilisateur a change l'echeance de la tache d'une evaluation (PR 64b) : l'evaluation
    prend la meme, pour que sa page montre la bonne date et ne remette pas l'ancienne.
    L'evenement n'est qu'un signal : la date est relue dans le planning. Rejouable sans effet ;
    rend True si l'evaluation a change."""
    try:
        assessment_id = uuid.UUID(owner_ref)
    except ValueError:
        return False
    # L'evaluation d'abord, puis sa tache : le meme ordre que `update_assessment`, pour ne pas
    # lire une date qu'une correction en cours est en train de remplacer.
    row = await session.get(Assessment, assessment_id, with_for_update=True)
    if row is None or row.status != "open":
        return False
    task = await TASKS.get(session, str(assessment_id))
    if task is None or task.due_on is None or row.due_on == task.due_on:
        return False
    row.due_on = task.due_on
    row.updated_at = datetime.now(UTC)
    await session.flush()
    await _follow_sessions(session, row, same_day=False)
    return True


async def on_task_estimated(session: AsyncSession, owner_ref: str) -> bool:
    """L'utilisateur a donne la duree de la tache d'une evaluation (PR 49) : l'evaluation
    prend la meme. L'evenement n'est qu'un signal : la duree est relue dans le planning.
    Rejouable sans effet ; rend True si l'evaluation a change."""
    try:
        assessment_id = uuid.UUID(owner_ref)
    except ValueError:
        return False
    # L'evaluation d'abord, comme `on_task_moved`.
    row = await session.get(Assessment, assessment_id, with_for_update=True)
    if row is None or row.status != "open":
        return False
    task = await TASKS.get(session, str(assessment_id))
    if task is None or task.estimate_minutes in (None, row.estimate_minutes):
        return False
    row.estimate_minutes = task.estimate_minutes
    row.updated_at = datetime.now(UTC)
    await session.flush()
    await _follow_sessions(session, row, same_day=True)
    return True


async def on_step_deleted(session: AsyncSession, owner_ref: str, left: int | None) -> bool:
    """L'utilisateur a supprime une seance : elle ne revient plus. Celles qui restent gardent leur
    duree et se renumerotent. `left` : combien il en restait ; une modification faite avant cet
    evenement en a peut-etre remis une."""
    try:
        assessment_id = uuid.UUID(owner_ref)
    except ValueError:
        return False
    row = await session.get(Assessment, assessment_id, with_for_update=True)
    if row is None or row.status != "open" or row.sessions is None:
        return False
    row.sessions = "own"
    row.updated_at = datetime.now(UTC)
    await session.flush()
    await _follow_sessions(session, row, same_day=False, at_most=left)
    return True
