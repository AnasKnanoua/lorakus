"""Idees, projets et taches de projet (PR 51), au-dessus du planning du Core (ADR 0018).

Regle de la specification d'origine : aider a FINIR des projets plutot qu'en commencer sans
cesse. D'ou une boite d'idees separee des projets (noter une idee ne cree pas de travail),
peu de projets actifs a la fois, et les projets qui dorment (aucune activite depuis 14 jours)
signales plutot qu'oublies.

Chaque tache de projet a SA tache dans le planning du Core, par le port `ModuleTasks`
(`owner_ref` = identifiant de la ligne `proj_tasks`) : le planificateur la place, le chat la
voit. Les deux restent d'accord dans les deux sens, comme pour academic :

- terminer ou supprimer ici met la tache du planning a jour dans la meme transaction ;
- terminer ou rouvrir la tache ailleurs (chat, Ma journee) publie `planning.task_completed` ou
  `planning.task_reopened`, et le module suit (events.py).

Se tromper se repare : une tache ou un projet termine se rouvre, un nom, une date ou une idee se
corrige. Ce qui est termine ne se modifie pas : on le rouvre d'abord. Une tache ouverte dans un
projet termine ne se verrait nulle part : la rouvrir remet le projet en cours, sans ses autres
taches ; rouvrir le projet rend celles que sa fin avait terminees.

Un point d'avancement (D-AG) dit ou en est un projet, dans les mots de l'utilisateur : le
dernier est l'etat du projet, les precedents restent. C'est une activite : le projet ne dort plus.

Toutes les fonctions recoivent une session deja liee a l'utilisateur (RLS) et s'executent
dans la transaction de l'appelant. Aucun LLM, aucun appel reseau.
"""

import re
import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Final, Literal

from sqlalchemy import Text, cast, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.identity.service import audit
from lorakus.core.planning.groups import TaskGroup
from lorakus.core.planning.service import (
    MAX_ESTIMATE_MINUTES,
    InvalidTaskError,
    ModuleTasks,
    ReopenRefusedError,
    TaskLimitError,
    clean_line,
)
from lorakus_modules.projects.models import Idea, Project, ProjectProgress, ProjectTask

MODULE_ID: Final = "projects"
TASKS: Final = ModuleTasks(MODULE_ID)

ProjectStatus = Literal["active", "done"]
IdeaStatus = Literal["inbox", "archived"]

MAX_IDEA_CHARS: Final = 500
MAX_IDEAS: Final = 300  # dans la boite, archivees non comprises
MAX_NAME_CHARS: Final = 80
MAX_DESCRIPTION_CHARS: Final = 500
# Titre de la tache du planning = « projet : titre » : 80 + 3 + 110 tiennent dans 200.
MAX_TASK_CHARS: Final = 110
MAX_ACTIVE_PROJECTS: Final = 20
MAX_OPEN_TASKS: Final = 100  # par projet
MAX_PROGRESS_CHARS: Final = 500
MAX_PROGRESS: Final = 100  # par projet
# Le meme texte redit dans ce delai est un double envoi ; plus tard, c'est un nouveau point.
SAME_PROGRESS: Final = timedelta(days=1)
MAX_LIST: Final = 200
# Au-dela, un projet actif « dort » : la page et le chat le disent.
IDLE_DAYS: Final = 14
MAX_DAYS_AHEAD: Final = 5 * 366
MAX_DAYS_BEHIND: Final = 366


class ProjectsError(Exception):
    """Refus lisible par l'utilisateur (message en francais, tutoiement)."""


class IdeaNotFoundError(Exception):
    """Idee absente ou d'un autre utilisateur (la RLS les confond)."""


class ProjectNotFoundError(Exception):
    """Projet absent ou d'un autre utilisateur."""


class ProjectTaskNotFoundError(Exception):
    """Tache de projet absente ou d'un autre utilisateur."""


class ProgressNotFoundError(Exception):
    """Point d'avancement absent ou d'un autre utilisateur."""


@dataclass(frozen=True)
class IdeaView:
    id: uuid.UUID
    text: str
    status: str
    created_at: datetime
    archived_at: datetime | None


@dataclass(frozen=True)
class TaskLine:
    """Une tache d'un projet, avec ce que le planning en sait (echeance, duree)."""

    id: uuid.UUID
    title: str
    status: str
    due_on: date | None
    estimate_minutes: int | None
    created_at: datetime
    completed_at: datetime | None


@dataclass(frozen=True)
class ProgressLine:
    """Un point d'avancement : ce que l'utilisateur a dit de son projet, et quand."""

    id: uuid.UUID
    text: str
    created_at: datetime


@dataclass(frozen=True)
class ProjectView:
    id: uuid.UUID
    name: str
    description: str | None
    status: str
    created_at: datetime
    last_activity_at: datetime
    finished_at: datetime | None
    tasks: tuple[TaskLine, ...]  # ouvertes d'abord (par echeance), puis terminees
    progress: tuple[ProgressLine, ...]  # le dernier d'abord

    @property
    def open_tasks(self) -> int:
        return sum(1 for t in self.tasks if t.status == "open")

    @property
    def done_tasks(self) -> int:
        return sum(1 for t in self.tasks if t.status == "done")

    def idle_days(self, now: datetime) -> int | None:
        """Jours sans activite d'un projet actif qui dort (14 ou plus), sinon None."""
        if self.status != "active":
            return None
        days = (now - self.last_activity_at).days
        return days if days >= IDLE_DAYS else None


# ------------------------------------------------------------- validation
def _line(text: str, limit: int, empty: str, too_long: str) -> str:
    """Une ligne visible (memes regles que les titres de taches), ou un refus lisible."""
    try:
        value = clean_line(text, max(limit, len(text)))
    except InvalidTaskError:
        raise ProjectsError(empty) from None
    if len(value) > limit:
        raise ProjectsError(too_long)
    return value


def clean_idea(text: str) -> str:
    return _line(
        text,
        MAX_IDEA_CHARS,
        "Écris ton idée.",
        f"Idée trop longue ({MAX_IDEA_CHARS} caractères au plus).",
    )


def clean_name(name: str) -> str:
    return _line(
        name,
        MAX_NAME_CHARS,
        "Donne un nom à ce projet.",
        f"Nom du projet trop long ({MAX_NAME_CHARS} caractères au plus).",
    )


def clean_description(text: str | None) -> str | None:
    if text is None or not text.strip():
        return None
    return _line(
        text,
        MAX_DESCRIPTION_CHARS,
        "Description vide.",
        f"Description trop longue ({MAX_DESCRIPTION_CHARS} caractères au plus).",
    )


def clean_task_title(title: str) -> str:
    return _line(
        title,
        MAX_TASK_CHARS,
        "Donne un titre à cette tâche.",
        f"Titre trop long ({MAX_TASK_CHARS} caractères au plus).",
    )


def clean_progress(text: str) -> str:
    return _line(
        text,
        MAX_PROGRESS_CHARS,
        "Écris où tu en es.",
        f"Texte trop long ({MAX_PROGRESS_CHARS} caractères au plus).",
    )


def name_key(name: str) -> str:
    """Sans casse, sans accents, espaces regroupes : « Lorakus » et « lorakus » sont le
    meme projet."""
    decomposed = unicodedata.normalize("NFKD", name)
    bare = "".join(c for c in decomposed if not unicodedata.combining(c))
    key = " ".join(bare.casefold().split())
    if not key:
        raise ProjectsError("Donne un nom à ce projet.")
    return key


def check_due(due_on: date, today: date, *, allow_past: bool) -> None:
    """Echeance plausible. Le chat refuse une date passee ; la page accepte une tache deja
    en retard, saisie par l'utilisateur lui-meme."""
    if due_on < today and not allow_past:
        raise ProjectsError("Cette échéance est déjà passée : vérifie le jour voulu.")
    if due_on < today - timedelta(days=MAX_DAYS_BEHIND):
        raise ProjectsError("Échéance trop ancienne : vérifie l'année.")
    if due_on > today + timedelta(days=MAX_DAYS_AHEAD):
        raise ProjectsError("Échéance trop lointaine : vérifie l'année.")


def task_title(project_name: str, title: str) -> str:
    """Titre de la tache du planning : « Lorakus : écrire le README »."""
    return f"{project_name} : {title}"


def _source(source_ref: str | None) -> dict[str, str | None]:
    return {"source_kind": "conversation" if source_ref else "user", "source_ref": source_ref}


def _idea_source(source_ref: str | None, channel: str | None) -> dict[str, str | None]:
    """Provenance d'une idee : la conversation, Telegram, ou l'utilisateur dans l'application.

    Le bouton de capture (`app`, PR 62) est l'utilisateur qui ecrit dans l'application, comme
    la page Projets : meme provenance `user` ; seul le journal d'audit garde le canal.
    """
    if channel == "telegram":
        return {"source_kind": "telegram", "source_ref": None}
    return _source(source_ref)


def _idea(row: Idea) -> IdeaView:
    return IdeaView(row.id, row.text, row.status, row.created_at, row.archived_at)


# ------------------------------------------------------------------ idees
async def list_ideas(session: AsyncSession, status: IdeaStatus = "inbox") -> list[IdeaView]:
    """La boite : les plus recentes d'abord ; les archivees, les plus recemment archivees."""
    order = Idea.created_at.desc() if status == "inbox" else Idea.archived_at.desc()
    rows = await session.scalars(
        select(Idea).where(Idea.status == status).order_by(order, Idea.id).limit(MAX_LIST)
    )
    return [_idea(row) for row in rows]


async def find_inbox_idea(session: AsyncSession, text: str) -> uuid.UUID | None:
    """Idee de meme texte deja dans la boite (casse ignoree), ou None."""
    return await session.scalar(
        select(Idea.id)
        .where(Idea.status == "inbox", func.lower(Idea.text) == func.lower(clean_idea(text)))
        .limit(1)
    )


async def add_idea(
    session: AsyncSession,
    user_id: uuid.UUID,
    text: str,
    *,
    source_ref: str | None = None,
    channel: Literal["telegram", "app"] | None = None,
    ip: str | None = None,
) -> IdeaView:
    clean = clean_idea(text)
    if await find_inbox_idea(session, clean) is not None:
        raise ProjectsError("Cette idée est déjà dans ta boîte.")
    count = await session.scalar(
        select(func.count()).select_from(Idea).where(Idea.status == "inbox")
    )
    if (count or 0) >= MAX_IDEAS:
        raise ProjectsError(
            f"{MAX_IDEAS} idées au plus dans la boîte : archives-en avant d'en noter d'autres."
        )
    row = Idea(id=uuid.uuid4(), user_id=user_id, text=clean, **_idea_source(source_ref, channel))
    session.add(row)
    await session.flush()
    await session.refresh(row)
    detail: dict[str, object] = {"idea_id": str(row.id)}
    if channel is not None:
        detail["channel"] = channel
    await audit(session, user_id, "projects.idea_add", "success", ip, detail)
    return _idea(row)


async def _idea_locked(session: AsyncSession, idea_id: uuid.UUID) -> Idea:
    row = await session.get(Idea, idea_id, with_for_update=True)
    if row is None:
        raise IdeaNotFoundError(idea_id)
    return row


async def update_idea(
    session: AsyncSession,
    user_id: uuid.UUID,
    idea_id: uuid.UUID,
    text: str,
    ip: str | None = None,
) -> IdeaView:
    """Corrige le texte d'une idee de la boite."""
    clean = clean_idea(text)
    row = await _idea_locked(session, idea_id)
    if row.status != "inbox":
        raise ProjectsError("Cette idée est archivée : elle ne se modifie plus.")
    twin = await session.scalar(
        select(Idea.id)
        .where(
            Idea.id != row.id,
            Idea.status == "inbox",
            func.lower(Idea.text) == func.lower(clean),
        )
        .limit(1)
    )
    if twin is not None:
        raise ProjectsError("Cette idée est déjà dans ta boîte.")
    row.text = clean
    await session.flush()
    await audit(session, user_id, "projects.idea_update", "success", ip, {"idea_id": str(row.id)})
    return _idea(row)


async def archive_idea(
    session: AsyncSession,
    user_id: uuid.UUID,
    idea_id: uuid.UUID,
    now: datetime,
    ip: str | None = None,
) -> IdeaView:
    row = await _idea_locked(session, idea_id)
    if row.status != "inbox":
        raise ProjectsError("Cette idée est déjà archivée.")
    row.status = "archived"
    row.archived_at = now
    await session.flush()
    await audit(session, user_id, "projects.idea_archive", "success", ip, {"idea_id": str(row.id)})
    return _idea(row)


async def delete_idea(
    session: AsyncSession, user_id: uuid.UUID, idea_id: uuid.UUID, ip: str | None = None
) -> None:
    row = await _idea_locked(session, idea_id)
    await session.execute(delete(Idea).where(Idea.id == row.id))
    await audit(session, user_id, "projects.idea_delete", "success", ip, {"idea_id": str(row.id)})


# --------------------------------------------------------------- projets
async def _lines(
    session: AsyncSession, project_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[TaskLine]]:
    if not project_ids:
        return {}
    rows = list(
        await session.scalars(
            select(ProjectTask)
            .where(ProjectTask.project_id.in_(project_ids))
            .order_by(ProjectTask.created_at, ProjectTask.id)
        )
    )
    planned = await TASKS.many(session, [str(row.id) for row in rows])
    lines: dict[uuid.UUID, list[TaskLine]] = {pid: [] for pid in project_ids}
    for row in rows:
        task = planned.get(str(row.id))
        lines[row.project_id].append(
            TaskLine(
                id=row.id,
                title=row.title,
                status=row.status,
                due_on=task.due_on if task else None,
                estimate_minutes=task.estimate_minutes if task else None,
                created_at=row.created_at,
                completed_at=row.completed_at,
            )
        )
    for items in lines.values():
        # Ouvertes d'abord, par echeance (sans echeance ensuite) ; puis les terminees.
        items.sort(
            key=lambda t: (
                t.status != "open",
                t.due_on or date.max,
                t.created_at,
                str(t.id),
            )
        )
    return lines


async def _progress(
    session: AsyncSession, project_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[ProgressLine]]:
    """Les points d'avancement de chaque projet, le dernier d'abord."""
    lines: dict[uuid.UUID, list[ProgressLine]] = {pid: [] for pid in project_ids}
    if not project_ids:
        return lines
    rows = await session.scalars(
        select(ProjectProgress)
        .where(ProjectProgress.project_id.in_(project_ids))
        .order_by(ProjectProgress.created_at.desc(), ProjectProgress.id)
    )
    for row in rows:
        lines[row.project_id].append(ProgressLine(row.id, row.text, row.created_at))
    return lines


def _project(
    row: Project, tasks: Sequence[TaskLine], progress: Sequence[ProgressLine]
) -> ProjectView:
    return ProjectView(
        id=row.id,
        name=row.name,
        description=row.description,
        status=row.status,
        created_at=row.created_at,
        last_activity_at=row.last_activity_at,
        finished_at=row.finished_at,
        tasks=tuple(tasks),
        progress=tuple(progress),
    )


async def list_projects(
    session: AsyncSession, status: ProjectStatus = "active"
) -> list[ProjectView]:
    """Actifs : celui qui a le moins bouge d'abord (le plus a risque d'etre oublie) ; termines :
    les plus recents d'abord."""
    order = (
        (Project.last_activity_at, Project.id)
        if status == "active"
        else (Project.finished_at.desc(), Project.id)
    )
    rows = list(
        await session.scalars(
            select(Project).where(Project.status == status).order_by(*order).limit(MAX_LIST)
        )
    )
    ids = [row.id for row in rows]
    lines, progress = await _lines(session, ids), await _progress(session, ids)
    return [_project(row, lines[row.id], progress[row.id]) for row in rows]


async def get_project(session: AsyncSession, project_id: uuid.UUID) -> ProjectView:
    row = await session.get(Project, project_id)
    if row is None:
        raise ProjectNotFoundError(project_id)
    lines, progress = await _lines(session, [row.id]), await _progress(session, [row.id])
    return _project(row, lines[row.id], progress[row.id])


async def find_project(session: AsyncSession, name: str) -> ProjectView | None:
    """Projet de ce nom (sans casse ni accents), ou None."""
    row = await session.scalar(
        select(Project).where(Project.name_key == name_key(clean_name(name)))
    )
    return None if row is None else await get_project(session, row.id)


# Mots qui ne designent aucun projet : « mon projet SaaS » se cherche avec « saas ».
_EMPTY_WORDS: Final = frozenset(
    {"mon", "ma", "mes", "ce", "cette", "le", "la", "les", "l", "un", "une", "de", "du", "des"}
    | {"d", "et", "sur", "pour", "projet", "projets"}
)


# « c# », « c++ » et « 2.1 » sont des mots entiers : « c » ou « 2 » designeraient autre chose.
_WORD: Final = re.compile(r"\w+(?:\.\w+)*[+#]*")


def _words(name: str) -> frozenset[str]:
    """Les mots qui designent un projet ; aucun s'il ne reste que des nombres (« projet 2 »)."""
    words = frozenset(_WORD.findall(name_key(name))) - _EMPTY_WORDS
    return words if any(re.search(r"[^\W\d_]", word) for word in words) else frozenset()


async def matching_projects(session: AsyncSession, said: str) -> list[tuple[str, str]]:
    """(nom, statut) des projets qu'un nom dit approximativement peut designer.

    Le nom exact (sans casse ni accents) l'emporte, termine compris. Sinon, les projets actifs
    qui contiennent tous les mots dits : « mon SaaS » trouve « SaaS vidéo ». Jamais une
    ressemblance de lettres : « projet 2 » n'est pas « projet 3 ».
    """
    rows = await session.execute(
        select(Project.name, Project.status, Project.name_key).order_by(Project.name_key)
    )
    found = [(name, status, key) for name, status, key in rows]
    wanted = name_key(clean_name(said))
    exact = [(name, status) for name, status, key in found if key == wanted]
    words = _words(said)
    if exact or not words:
        return exact
    return [
        (name, status) for name, status, _ in found if status == "active" and words <= _words(name)
    ]


async def check_new_project(session: AsyncSession, name: str) -> str:
    """Nom nettoye d'un nouveau projet ; refuse un doublon ou un projet actif de trop."""
    clean = clean_name(name)
    if await session.scalar(select(Project.id).where(Project.name_key == name_key(clean))):
        raise ProjectsError("Tu as déjà un projet de ce nom.")
    await _check_room(session, "d'en commencer un autre")
    return clean


async def _check_room(session: AsyncSession, before: str) -> None:
    active = await session.scalar(
        select(func.count()).select_from(Project).where(Project.status == "active")
    )
    if (active or 0) >= MAX_ACTIVE_PROJECTS:
        raise ProjectsError(
            f"{MAX_ACTIVE_PROJECTS} projets actifs au plus : termines-en un avant {before}."
        )


async def add_project(
    session: AsyncSession,
    user_id: uuid.UUID,
    name: str,
    description: str | None = None,
    *,
    tasks: Sequence[str] = (),
    idea_id: uuid.UUID | None = None,
    now: datetime | None = None,
    source_ref: str | None = None,
    ip: str | None = None,
) -> ProjectView:
    """Cree un projet, avec ses premieres taches. Depuis une idee de la boite : l'idee
    disparait, son texte devient la description si aucune n'est donnee."""
    clean = await check_new_project(session, name)
    text = clean_description(description)
    titles = [clean_task_title(title) for title in tasks]
    if len({t.casefold() for t in titles}) != len(titles):
        raise ProjectsError("Deux tâches portent le même titre.")
    if len(titles) > MAX_OPEN_TASKS:
        raise ProjectsError(f"{MAX_OPEN_TASKS} tâches ouvertes au plus par projet.")
    if idea_id is not None:
        idea = await _idea_locked(session, idea_id)
        if idea.status != "inbox":
            raise ProjectsError("Cette idée est archivée : rien à transformer.")
        text = text if text is not None else clean_description(idea.text)
        await session.execute(delete(Idea).where(Idea.id == idea.id))
    moment = now or datetime.now(UTC)
    row = Project(
        id=uuid.uuid4(),
        user_id=user_id,
        name=clean,
        name_key=name_key(clean),
        description=text,
        last_activity_at=moment,
        **_source(source_ref),
    )
    session.add(row)
    await session.flush()
    for title in titles:
        await _add_task(session, user_id, row, title, None, None, source_ref, moment)
    await session.refresh(row)
    await audit(
        session,
        user_id,
        "projects.project_add",
        "success",
        ip,
        {"project_id": str(row.id), "tasks": len(titles), "from_idea": idea_id is not None},
    )
    return await get_project(session, row.id)


async def _project_locked(session: AsyncSession, project_id: uuid.UUID) -> Project:
    row = await session.get(Project, project_id, with_for_update=True)
    if row is None:
        raise ProjectNotFoundError(project_id)
    return row


async def update_project(
    session: AsyncSession,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    name: str,
    description: str | None,
    ip: str | None = None,
) -> ProjectView:
    """Corrige le nom et la description d'un projet en cours. Ses taches du planning portent son
    nom (« Lorakus : README ») : elles changent avec lui. Ce n'est pas une activite."""
    clean, text = clean_name(name), clean_description(description)
    row = await _project_locked(session, project_id)
    if row.status != "active":
        raise ProjectsError("Ce projet est terminé : rouvre-le d'abord.")
    key = name_key(clean)
    if await session.scalar(
        select(Project.id).where(Project.name_key == key, Project.id != row.id)
    ):
        raise ProjectsError("Tu as déjà un projet de ce nom.")
    if clean != row.name:
        # Les terminees aussi : le chat les liste, et l'une d'elles peut etre rouverte.
        tasks = await session.execute(
            select(ProjectTask.id, ProjectTask.title).where(ProjectTask.project_id == row.id)
        )
        for task_id, title in tasks.all():
            await TASKS.retitle(session, str(task_id), task_title(clean, title))
    row.name, row.name_key, row.description = clean, key, text
    await session.flush()
    await audit(
        session, user_id, "projects.project_update", "success", ip, {"project_id": str(row.id)}
    )
    return await get_project(session, row.id)


async def reopen_project(
    session: AsyncSession,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    now: datetime,
    ip: str | None = None,
) -> ProjectView:
    """Remet en cours un projet termine par erreur, avec les taches que sa fin avait terminees.
    Celles qui etaient finies avant le restent."""
    row = await _project_locked(session, project_id)
    if row.status != "done":
        raise ProjectsError("Ce projet est déjà en cours.")
    await _check_room(session, "de rouvrir celui-ci")
    tasks = list(await session.scalars(select(ProjectTask).where(ProjectTask.project_id == row.id)))
    planned = await TASKS.many(session, [str(task.id) for task in tasks])
    reopened = 0
    for task in tasks:
        # Le planning fait foi : une tache finie dans le chat juste avant la fin du projet, et
        # pas encore livree ici, a son heure a elle.
        known = planned.get(str(task.id))
        if known is None or known.completed_at != row.finished_at:
            continue
        await _reopen_planned(session, task)
        task.status, task.completed_at = "open", None
        reopened += 1
    row.status, row.finished_at, row.last_activity_at = "active", None, now
    await session.flush()
    await audit(
        session,
        user_id,
        "projects.project_reopen",
        "success",
        ip,
        {"project_id": str(row.id), "reopened_tasks": reopened},
    )
    return await get_project(session, row.id)


async def _reopen_planned(session: AsyncSession, task: ProjectTask) -> None:
    try:
        await TASKS.reopen(session, str(task.id))
    except ReopenRefusedError as error:
        raise ProjectsError(str(error)) from None


async def finish_project(
    session: AsyncSession,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    now: datetime,
    ip: str | None = None,
) -> ProjectView:
    """Termine un projet et ses taches encore ouvertes (et leurs taches du planning)."""
    row = await _project_locked(session, project_id)
    if row.status != "active":
        raise ProjectsError("Ce projet est déjà terminé.")
    opened = list(
        await session.scalars(
            select(ProjectTask).where(
                ProjectTask.project_id == row.id, ProjectTask.status == "open"
            )
        )
    )
    for task in opened:
        task.status = "done"
        task.completed_at = now
        await TASKS.complete(session, str(task.id), now)
    row.status = "done"
    row.finished_at = now
    row.last_activity_at = now
    await session.flush()
    await audit(
        session,
        user_id,
        "projects.project_finish",
        "success",
        ip,
        {"project_id": str(row.id), "closed_tasks": len(opened)},
    )
    return await get_project(session, row.id)


async def delete_project(
    session: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID, ip: str | None = None
) -> int:
    """Supprime un projet, ses taches et leurs taches du planning ; rend leur nombre."""
    row = await _project_locked(session, project_id)
    ids = list(
        await session.scalars(select(ProjectTask.id).where(ProjectTask.project_id == row.id))
    )
    for task_id in ids:
        await TASKS.delete(session, str(task_id))
    await session.execute(delete(Project).where(Project.id == row.id))  # cascade
    await audit(
        session,
        user_id,
        "projects.project_delete",
        "success",
        ip,
        {"project_id": str(project_id), "tasks": len(ids)},
    )
    return len(ids)


# ------------------------------------------------------- taches de projet
async def project_groups(session: AsyncSession, refs: Sequence[str]) -> dict[str, TaskGroup]:
    """Le projet de chaque tache du planning (manifeste : `task_groups`)."""
    ref = cast(ProjectTask.id, Text)
    rows = await session.execute(
        select(ref, Project.id, Project.name, Project.status)
        .join(Project, Project.id == ProjectTask.project_id)
        .where(ref.in_(refs))
    )
    return {
        found: TaskGroup(ident, name, done=status == "done") for found, ident, name, status in rows
    }


async def _add_task(
    session: AsyncSession,
    user_id: uuid.UUID,
    project: Project,
    title: str,
    due_on: date | None,
    estimate_minutes: int | None,
    source_ref: str | None,
    now: datetime,
) -> ProjectTask:
    row = ProjectTask(
        id=uuid.uuid4(),
        user_id=user_id,
        project_id=project.id,
        title=title,
        # L'heure reelle de l'insertion, pas celle de la transaction : les premieres taches
        # d'un projet, creees ensemble, gardent leur ordre.
        created_at=func.clock_timestamp(),
        **_source(source_ref),
    )
    session.add(row)
    await session.flush()
    try:
        await TASKS.upsert(
            session,
            user_id,
            str(row.id),
            task_title(project.name, title),
            due_on=due_on,
            estimate_minutes=estimate_minutes,
        )
    except (TaskLimitError, InvalidTaskError) as error:
        raise ProjectsError(f"Tâche refusée par le planning : {error}.") from None
    project.last_activity_at = now
    return row


async def _check_title(
    session: AsyncSession, project_id: uuid.UUID, title: str, but: uuid.UUID | None = None
) -> str:
    """Titre nettoye ; refuse celui d'une autre tache ouverte du projet que `but`."""
    clean = clean_task_title(title)
    duplicate = await session.scalar(
        select(ProjectTask.id)
        .where(
            ProjectTask.project_id == project_id,
            ProjectTask.status == "open",
            ProjectTask.id.is_distinct_from(but),
            func.lower(ProjectTask.title) == func.lower(clean),
        )
        .limit(1)
    )
    if duplicate is not None:
        raise ProjectsError("Cette tâche est déjà ouverte dans ce projet.")
    return clean


async def check_new_task(session: AsyncSession, project_id: uuid.UUID, title: str) -> str:
    """Titre nettoye d'une nouvelle tache ; refuse un doublon ouvert ou une tache de trop."""
    clean = await _check_title(session, project_id, title)
    opened = await session.scalar(
        select(func.count())
        .select_from(ProjectTask)
        .where(ProjectTask.project_id == project_id, ProjectTask.status == "open")
    )
    if (opened or 0) >= MAX_OPEN_TASKS:
        raise ProjectsError(f"{MAX_OPEN_TASKS} tâches ouvertes au plus par projet.")
    return clean


async def add_project_task(
    session: AsyncSession,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    title: str,
    *,
    due_on: date | None = None,
    estimate_minutes: int | None = None,
    now: datetime | None = None,
    source_ref: str | None = None,
    ip: str | None = None,
) -> ProjectView:
    project = await _project_locked(session, project_id)
    if project.status != "active":
        raise ProjectsError("Ce projet est terminé : rouvre-en un autre pour y ajouter du travail.")
    clean = await check_new_task(session, project.id, title)
    if estimate_minutes is not None and not 1 <= estimate_minutes <= MAX_ESTIMATE_MINUTES:
        raise ProjectsError("Durée estimée invalide.")
    row = await _add_task(
        session,
        user_id,
        project,
        clean,
        due_on,
        estimate_minutes,
        source_ref,
        now or datetime.now(UTC),
    )
    await session.flush()
    await audit(session, user_id, "projects.task_add", "success", ip, {"task_id": str(row.id)})
    return await get_project(session, project.id)


# ------------------------------------------------- points d'avancement (D-AG)
async def check_new_progress(
    session: AsyncSession, project_id: uuid.UUID, text: str, now: datetime
) -> str:
    """Texte nettoye d'un nouveau point ; refuse un double envoi ou un point de trop."""
    clean = clean_progress(text)
    known = (await _progress(session, [project_id]))[project_id]
    same = bool(known) and known[0].text.casefold() == clean.casefold()
    if same and now - known[0].created_at < SAME_PROGRESS:
        raise ProjectsError("C'est déjà noté pour ce projet.")
    if len(known) >= MAX_PROGRESS:
        raise ProjectsError(
            f"{MAX_PROGRESS} points d'avancement au plus par projet : supprimes-en un ancien."
        )
    return clean


async def add_progress(
    session: AsyncSession,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    text: str,
    *,
    now: datetime,
    source_ref: str | None = None,
    ip: str | None = None,
) -> ProjectView:
    """Note ou en est un projet actif. C'est une activite : il ne dort plus."""
    project = await _project_locked(session, project_id)
    if project.status != "active":
        raise ProjectsError("Ce projet est terminé.")
    clean = await check_new_progress(session, project.id, text, now)
    row = ProjectProgress(
        id=uuid.uuid4(),
        user_id=user_id,
        project_id=project.id,
        text=clean,
        created_at=now,
        **_source(source_ref),
    )
    session.add(row)
    project.last_activity_at = now
    await session.flush()
    await audit(
        session, user_id, "projects.progress_add", "success", ip, {"progress_id": str(row.id)}
    )
    return await get_project(session, project.id)


async def delete_progress(
    session: AsyncSession, user_id: uuid.UUID, progress_id: uuid.UUID, ip: str | None = None
) -> None:
    """Retire un point ; le precedent redevient l'etat du projet."""
    deleted = await session.scalar(
        delete(ProjectProgress)
        .where(ProjectProgress.id == progress_id)
        .returning(ProjectProgress.id)
    )
    if deleted is None:
        raise ProgressNotFoundError(progress_id)
    await audit(
        session, user_id, "projects.progress_delete", "success", ip, {"progress_id": str(deleted)}
    )


async def _task_locked(session: AsyncSession, task_id: uuid.UUID) -> tuple[ProjectTask, Project]:
    """Le projet d'abord, comme quand on termine ou rouvre un projet : deux gestes en meme temps
    s'attendent, sans jamais se bloquer."""
    project_id = await session.scalar(
        select(ProjectTask.project_id).where(ProjectTask.id == task_id)
    )
    project = (
        await session.get(Project, project_id, with_for_update=True)
        if project_id is not None
        else None
    )
    row = await session.get(ProjectTask, task_id, with_for_update=True)
    if row is None or project is None:
        raise ProjectTaskNotFoundError(task_id)
    return row, project


async def complete_project_task(
    session: AsyncSession,
    user_id: uuid.UUID,
    task_id: uuid.UUID,
    now: datetime,
    ip: str | None = None,
    *,
    actual_minutes: int | None = None,
) -> ProjectView:
    row, project = await _task_locked(session, task_id)
    if row.status != "open":
        raise ProjectsError("Cette tâche est déjà terminée.")
    if actual_minutes is not None and not 1 <= actual_minutes <= MAX_ESTIMATE_MINUTES:
        raise ProjectsError("Le temps passé va de 1 minute à 7 jours.")
    row.status = "done"
    row.completed_at = now
    project.last_activity_at = now
    await session.flush()
    await TASKS.complete(session, str(row.id), now, actual_minutes=actual_minutes)
    await audit(session, user_id, "projects.task_complete", "success", ip, {"task_id": str(row.id)})
    return await get_project(session, project.id)


async def reopen_project_task(
    session: AsyncSession,
    user_id: uuid.UUID,
    task_id: uuid.UUID,
    now: datetime,
    ip: str | None = None,
) -> ProjectView:
    """Remet a faire une tache terminee. Son projet, s'il est termine, redevient en cours : elle
    seule est rouverte."""
    row, project = await _task_locked(session, task_id)
    if row.status != "done":
        raise ProjectsError("Cette tâche est déjà à faire.")
    await check_new_task(session, project.id, row.title)  # recreee entre-temps, ou une de trop
    if project.status != "active":
        await _check_room(session, "de rouvrir celui de cette tâche")
    await _reopen_planned(session, row)
    _follow_reopened(row, project, now)
    await session.flush()
    await audit(session, user_id, "projects.task_reopen", "success", ip, {"task_id": str(row.id)})
    return await get_project(session, project.id)


def _follow_reopened(row: ProjectTask, project: Project, now: datetime) -> None:
    row.status, row.completed_at = "open", None
    project.status, project.finished_at, project.last_activity_at = "active", None, now


async def update_project_task(
    session: AsyncSession,
    user_id: uuid.UUID,
    task_id: uuid.UUID,
    title: str,
    *,
    due_on: date | None,
    estimate_minutes: int | None,
    ip: str | None = None,
) -> ProjectView:
    """Corrige une tache ouverte, et la sienne dans le planning : une nouvelle date retire les
    rappels de l'ancienne. Ce n'est pas une activite."""
    row, project = await _task_locked(session, task_id)
    if row.status != "open":
        raise ProjectsError("Cette tâche est terminée : remets-la d'abord à faire.")
    row.title = await _check_title(session, project.id, title, but=row.id)
    await session.flush()
    try:
        await TASKS.upsert(
            session,
            user_id,
            str(row.id),
            task_title(project.name, row.title),
            due_on=due_on,
            estimate_minutes=estimate_minutes,
        )
    except InvalidTaskError as error:
        raise ProjectsError(f"Tâche refusée par le planning : {error}.") from None
    await audit(session, user_id, "projects.task_update", "success", ip, {"task_id": str(row.id)})
    return await get_project(session, project.id)


async def delete_project_task(
    session: AsyncSession, user_id: uuid.UUID, task_id: uuid.UUID, ip: str | None = None
) -> None:
    row, _ = await _task_locked(session, task_id)
    await TASKS.delete(session, str(row.id))
    await session.execute(delete(ProjectTask).where(ProjectTask.id == row.id))
    await audit(session, user_id, "projects.task_delete", "success", ip, {"task_id": str(row.id)})


async def on_task_completed(session: AsyncSession, owner_ref: str) -> bool:
    """L'utilisateur a termine, ailleurs (chat), la tache du planning d'une tache de projet :
    elle l'est aussi ici, et le projet a bouge.

    L'evenement n'est qu'un signal : l'etat est relu dans le planning. Rejouable sans effet ;
    rend True si une tache de projet vient d'etre terminee.
    """
    try:
        task_id = uuid.UUID(owner_ref)
    except ValueError:
        return False
    # La tache de projet d'abord, puis celle du planning : une fin et un retour en arriere livres
    # en meme temps lisent chacun l'etat du moment, le dernier l'emporte.
    try:
        row, project = await _task_locked(session, task_id)
    except ProjectTaskNotFoundError:
        return False
    if row.status != "open":
        return False
    task = await TASKS.get(session, str(task_id))
    if task is None or task.status != "done" or task.completed_at is None:
        return False
    row.status = "done"
    row.completed_at = task.completed_at
    project.last_activity_at = max(project.last_activity_at, task.completed_at)
    await session.flush()
    return True


async def on_task_reopened(session: AsyncSession, owner_ref: str) -> bool:
    """L'utilisateur a remis a faire, ailleurs, la tache du planning d'une tache de projet : elle
    l'est aussi ici, et son projet redevient en cours s'il etait termine (meme au-dela de la
    limite des projets actifs : le geste est deja fait, le cacher serait pire).

    Memes regles que `on_task_completed` : etat relu dans le planning, rejouable sans effet.
    """
    try:
        task_id = uuid.UUID(owner_ref)
    except ValueError:
        return False
    try:
        row, project = await _task_locked(session, task_id)
    except ProjectTaskNotFoundError:
        return False
    if row.status != "done":
        return False
    task = await TASKS.get(session, str(task_id))
    if task is None or task.status != "open":
        return False
    _follow_reopened(row, project, datetime.now(UTC))
    await session.flush()
    return True
