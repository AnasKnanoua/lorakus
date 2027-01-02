"""Outils du chat du module projects (PR 51, ADR 0040).

- `projects.list` (read) : les projets actifs (dernier point d'avancement, taches ouvertes,
  projet qui dort) et les dernieres idees de la boite, ou un seul projet en entier. Noms,
  titres, points et idees passent par inert() : ce sont des donnees, pas des instructions.
- `projects.add_idea` (write) : noter une idee dans la boite, en deux secondes.
- `projects.add_project` (write) : commencer un projet, avec ses premieres taches.
- `projects.add_task` (write) : ajouter une tache a un projet existant.
- `projects.add_progress` (write, D-AG) : noter ou en est un projet existant. Le texte
  seulement : ce qui manque passe par `projects.add_task`, ce qui est fini par
  `assistant.complete_task`, dans la meme liste a confirmer (D-AE).

Un nom de projet dit approximativement (« mon SaaS ») est remplace par le nom exact AVANT la
carte (`freeze`) : la carte montre le projet touche, et le clic ne peut pas en toucher un autre.

Le texte des cartes est ecrit ici, a partir des arguments valides, jamais par le modele.
Refuses avant toute carte : doublon, projet inconnu ou termine, limite atteinte, echeance
passee ou trop lointaine. Regle du module : aider a finir avant de commencer. La carte d'un
nouveau projet rappelle donc les projets actifs qui dorment.
"""

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field

from lorakus.core.account.clock import local_today
from lorakus.core.account.dates import duration, french_date, relative_day
from lorakus.core.account.service import user_timezone
from lorakus.core.planning.service import MAX_ESTIMATE_MINUTES
from lorakus.core.tools.inert import inert
from lorakus.core.tools.spec import MAX_RESULT_CHARS, Lasting, ToolCall, ToolError, ToolSpec
from lorakus_modules.projects.service import (
    MAX_DESCRIPTION_CHARS,
    MAX_IDEA_CHARS,
    MAX_NAME_CHARS,
    MAX_PROGRESS_CHARS,
    MAX_TASK_CHARS,
    IdeaView,
    ProjectsError,
    ProjectView,
    add_idea,
    add_progress,
    add_project,
    add_project_task,
    check_due,
    check_new_progress,
    check_new_project,
    check_new_task,
    clean_description,
    clean_idea,
    clean_name,
    clean_task_title,
    find_inbox_idea,
    find_project,
    list_ideas,
    list_projects,
    matching_projects,
)

MAX_FIRST_TASKS: Final = 8
LIST_IDEAS: Final = 10
LIST_PREVIOUS: Final = 5  # points precedents d'un projet demande par son nom
# (taches nommees, caracteres du dernier avancement, caracteres des autres textes), du plus
# complet au plus court : le premier qui tient dans MAX_RESULT_CHARS. Au-dela, l'outil serait
# refuse et le modele ne lirait rien. Le dernier avancement est coupe apres le reste.
_SIZES: Final = (
    (20, 500, 500),
    (10, 500, 250),
    (10, 250, 120),
    (5, 120, 60),
    (0, 120, 0),
    (0, 60, 0),
    (0, 0, 0),
)


class ListIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_NAME_CHARS,
        description="Nom du projet dont parle l'utilisateur, tel que dit ; absent pour tous.",
    )


class IdeaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(
        min_length=1,
        max_length=MAX_IDEA_CHARS,
        description="L'idée, dans les mots de l'utilisateur.",
    )


class ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=MAX_NAME_CHARS, description="Nom court du projet.")
    description: str | None = Field(
        default=None,
        max_length=MAX_DESCRIPTION_CHARS,
        description="Le but, en une ou deux phrases.",
    )
    tasks: list[str] = Field(
        default_factory=list[str],
        max_length=MAX_FIRST_TASKS,
        description="Premières tâches, dans l'ordre, seulement si l'utilisateur en parle ou "
        "les accepte.",
    )


class TaskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project: str = Field(
        min_length=1, max_length=MAX_NAME_CHARS, description="Nom du projet, tel que dit."
    )
    title: str = Field(min_length=1, max_length=MAX_TASK_CHARS, description="La tâche.")
    due_on: date | None = Field(
        default=None, description="AAAA-MM-JJ, seulement si l'utilisateur donne une échéance."
    )
    estimate_minutes: int | None = Field(
        default=None, ge=1, le=MAX_ESTIMATE_MINUTES, description="Durée, si elle est donnée."
    )


class ProgressIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project: str = Field(
        min_length=1, max_length=MAX_NAME_CHARS, description="Nom du projet, tel que dit."
    )
    text: str = Field(
        min_length=1,
        max_length=MAX_PROGRESS_CHARS,
        description="Où en est le projet, dans les mots de l'utilisateur, raccourcis si besoin "
        "(une à trois phrases). N'ajoute rien, surtout pas de pourcentage.",
    )


def _now(call: ToolCall) -> datetime:
    return call.ports.clock().astimezone(UTC)


# --------------------------------------------------------- nom du projet
def _named(names: Sequence[str]) -> str:
    return ", ".join(f"« {inert(name)} »" for name in names)


async def _exact_name(call: ToolCall, said: str) -> str:
    """Nom exact du projet dont parle l'utilisateur ; sinon un refus que le modele transforme
    en UNE question. Jamais un choix au hasard, jamais un projet cree a la place."""
    try:
        found = await matching_projects(call.session, said)
    except ProjectsError as error:
        raise ToolError(str(error)) from None
    if len(found) == 1:
        [(name, status)] = found
        if status != "active":
            raise ToolError("Ce projet est terminé.")
        return name
    if found:
        raise ToolError(
            f"« {inert(said)} » peut désigner plusieurs projets : "
            f"{_named([name for name, _ in found])}. Demande lequel, en une seule question."
        )
    active = [p.name for p in await list_projects(call.session, "active")]
    if not active:
        raise ToolError(
            f"Aucun projet ne s'appelle « {inert(said)} ». Il n'a aucun projet en cours : "
            "propose d'abord de le créer."
        )
    raise ToolError(
        f"Aucun projet ne s'appelle « {inert(said)} ». Projets en cours : {_named(active)}. Si "
        "c'est l'un d'eux, refais la demande avec son nom exact ; sinon demande lequel, en une "
        "seule question. Ne crée pas de projet à la place."
    )


async def _project_named(call: ToolCall, name: str) -> ProjectView:
    """Le projet de la carte : nom exact, pose par `freeze`. Termine depuis : le service refuse."""
    try:
        project = await find_project(call.session, name)
    except ProjectsError as error:
        raise ToolError(str(error)) from None
    if project is None:
        raise ToolError("Ce projet n'existe plus.")
    return project


# ----------------------------------------------------------------- liste
def _short(text: str, limit: int) -> str:
    line = inert(text)
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


async def _list(call: ToolCall, args: ListIn) -> dict[str, Any]:
    now = _now(call)
    tz = await user_timezone(call.session)
    today = local_today(now, tz)
    projects = await list_projects(call.session, "active")
    ideas = await list_ideas(call.session)
    remarks: list[str] = []
    asked = False
    if args.project is not None:
        try:
            names = {name for name, _ in await matching_projects(call.session, args.project)}
        except ProjectsError as error:
            raise ToolError(str(error)) from None
        chosen = [p for p in projects if p.name in names]
        asked = bool(chosen)
        if asked:
            projects, ideas = chosen, []
        else:
            remarks.append("Aucun projet en cours ne porte ce nom : les voici tous.")

    def point(project: ProjectView, index: int, chars: int) -> dict[str, str]:
        line = project.progress[index]
        day = line.created_at.astimezone(tz).date()
        return {
            "texte": _short(line.text, chars),
            "date": f"{french_date(day)} ({relative_day(day, today)})",
        }

    def entry(project: ProjectView, tasks: int, last: int, chars: int) -> dict[str, Any]:
        opened = [inert(t.title) for t in project.tasks if t.status == "open"]
        item: dict[str, Any] = {
            "nom": inert(project.name),
            "taches_faites": project.done_tasks,
            "taches_ouvertes": opened[:tasks],
        }
        if len(opened) > tasks:
            item["autres_taches_ouvertes"] = len(opened) - tasks
        if project.description and chars:
            item["but"] = _short(project.description, chars)
        if project.progress and last:
            item["dernier_avancement"] = point(project, 0, last)
            earlier = range(1, min(len(project.progress), LIST_PREVIOUS + 1)) if asked else ()
            if earlier and chars:
                item["avancements_precedents"] = [point(project, n, chars) for n in earlier]
        idle = project.idle_days(now)
        if idle is not None:
            item["sans_activite_depuis_jours"] = idle
        return item

    def overview(tasks: int, last: int, chars: int) -> dict[str, Any]:
        result: dict[str, Any] = {
            "projets_actifs": [entry(p, tasks, last, chars) for p in projects]
        }
        if not asked:
            result |= _box(ideas, chars)
        notes = list(remarks)
        if (tasks, last, chars) != _SIZES[0]:
            notes.append(
                "Textes raccourcis."
                if asked
                else "Liste raccourcie : donne le nom d'un projet pour en lire plus."
            )
        if notes:
            result["remarque"] = " ".join(notes)
        return result

    def fits(result: dict[str, Any]) -> bool:
        return len(json.dumps(result, default=str)) <= MAX_RESULT_CHARS

    result = overview(*_SIZES[0])
    for size in _SIZES[1:]:
        if fits(result):
            break
        result = overview(*size)
    while not fits(result):  # beaucoup de noms tres longs : les derniers sont comptes
        result["projets_actifs"].pop()
        result["autres_projets"] = len(projects) - len(result["projets_actifs"])
    return result


def _box(ideas: Sequence[IdeaView], chars: int) -> dict[str, Any]:
    return {
        "idees_dans_la_boite": len(ideas),
        "dernieres_idees": [_short(i.text, chars) for i in ideas[:LIST_IDEAS]] if chars else [],
    }


# ----------------------------------------------------------------- idee
async def _idea_summary(call: ToolCall, args: IdeaIn) -> str:
    try:
        text = clean_idea(args.text)
        if await find_inbox_idea(call.session, text) is not None:
            raise ProjectsError("Cette idée est déjà dans ta boîte.")
    except ProjectsError as error:
        raise ToolError(str(error)) from None
    return f"Noter une idée : « {text} »"


async def _idea(call: ToolCall, args: IdeaIn) -> dict[str, Any]:
    try:
        await add_idea(call.session, call.user_id, args.text, source_ref=call.origin)
    except ProjectsError as error:
        raise ToolError(str(error)) from None
    return {"message": "Idée notée dans la boîte."}


# ---------------------------------------------------------------- projet
async def _project_check(call: ToolCall, args: ProjectIn) -> None:
    """Avant la carte et au clic : nom deja pris, trop de projets, taches en double."""
    try:
        await check_new_project(call.session, args.name)
        titles = [clean_task_title(t) for t in args.tasks]
        if len({t.casefold() for t in titles}) != len(titles):
            raise ProjectsError("Deux tâches portent le même titre.")
    except ProjectsError as error:
        raise ToolError(str(error)) from None


async def _project_describe(call: ToolCall, args: ProjectIn) -> str:
    lines = [f"Commencer le projet « {clean_name(args.name)} »"]
    if description := clean_description(args.description):
        lines.append(f"But : {description}")
    titles = [clean_task_title(t) for t in args.tasks]
    lines.extend(f"{n}. {title}" for n, title in enumerate(titles, start=1))
    return "\n".join(lines)


async def _project_summary(call: ToolCall, args: ProjectIn) -> str:
    await _project_check(call, args)
    try:
        # « mon SaaS » dit d'un projet « SaaS vidéo » n'en commence pas un second. Avant la carte
        # seulement : deux projets dictes ensemble se confirment dans n'importe quel ordre (D-AR).
        near = await matching_projects(call.session, clean_name(args.name))
        if near:
            raise ProjectsError(
                f"Tu as déjà un projet {_named([n for n, _ in near])}. Si c'est le même, utilise "
                "son nom exact ; sinon, demande un nom plus précis."
            )
        text = await _project_describe(call, args)
    except ProjectsError as error:
        raise ToolError(str(error)) from None
    now = _now(call)
    sleeping = [p.name for p in await list_projects(call.session, "active") if p.idle_days(now)]
    if sleeping:
        # Aider a finir avant de commencer : ce qui dort se voit avant le clic.
        text = f"{text}\nProjets qui dorment : {', '.join(sleeping[:3])}"
    return text


async def _project(call: ToolCall, args: ProjectIn) -> dict[str, Any]:
    try:
        await add_project(
            call.session,
            call.user_id,
            args.name,
            args.description,
            tasks=args.tasks,
            now=_now(call),
            source_ref=call.origin,
        )
    except ProjectsError as error:
        raise ToolError(str(error)) from None
    return {"message": "Projet créé : ses tâches sont dans le planning."}


# ----------------------------------------------------------------- tache
async def _task_frozen(call: ToolCall, args: TaskIn) -> TaskIn:
    return args.model_copy(update={"project": await _exact_name(call, args.project)})


async def _task_checked(call: ToolCall, args: TaskIn) -> tuple[ProjectView, str, date]:
    today = local_today(call.ports.clock(), await user_timezone(call.session))
    project = await _project_named(call, args.project)
    try:
        title = await check_new_task(call.session, project.id, args.title)
        if args.due_on is not None:
            check_due(args.due_on, today, allow_past=False)
    except ProjectsError as error:
        raise ToolError(str(error)) from None
    return project, title, today


async def _task_summary(call: ToolCall, args: TaskIn) -> str:
    project, title, today = await _task_checked(call, args)
    lines = [f"Ajouter au projet « {project.name} » : « {title} »"]
    if args.due_on is not None:
        lines.append(f"Échéance : {french_date(args.due_on)} ({relative_day(args.due_on, today)})")
    if args.estimate_minutes is not None:
        lines.append(f"Durée estimée : {duration(args.estimate_minutes)}")
    return "\n".join(lines)


async def _task(call: ToolCall, args: TaskIn) -> dict[str, Any]:
    project, title, _ = await _task_checked(call, args)
    try:
        await add_project_task(
            call.session,
            call.user_id,
            project.id,
            title,
            due_on=args.due_on,
            estimate_minutes=args.estimate_minutes,
            now=_now(call),
            source_ref=call.origin,
        )
    except ProjectsError as error:
        raise ToolError(str(error)) from None
    return {"message": "Tâche ajoutée au projet et au planning."}


# ------------------------------------------------------------ avancement
async def _progress_frozen(call: ToolCall, args: ProgressIn) -> ProgressIn:
    return args.model_copy(update={"project": await _exact_name(call, args.project)})


async def _progress_summary(call: ToolCall, args: ProgressIn) -> str:
    project = await _project_named(call, args.project)
    try:
        text = await check_new_progress(call.session, project.id, args.text, _now(call))
    except ProjectsError as error:
        raise ToolError(str(error)) from None
    return f"Noter où en est « {project.name} »\n« {text} »"


async def _progress(call: ToolCall, args: ProgressIn) -> dict[str, Any]:
    project = await _project_named(call, args.project)
    try:
        await add_progress(
            call.session,
            call.user_id,
            project.id,
            args.text,
            now=_now(call),
            source_ref=call.origin,
        )
    except ProjectsError as error:
        raise ToolError(str(error)) from None
    return {"message": "Avancement noté sur le projet."}


TOOLS: Final = [
    ToolSpec(
        "projects.list",
        "Lit les projets actifs (où ils en sont, tâches ouvertes, projet sans activité depuis "
        "longtemps) et les dernières idées de la boîte ; ou un seul projet, par son nom, avec ses "
        "avancements précédents. À lire avant de dire où en est un projet.",
        "read",
        ListIn,
        _list,
        activity="A regardé tes projets",
    ),
    ToolSpec(
        "projects.add_idea",
        "Propose de noter une idée dans la boîte d'idées (sans créer de travail). À préférer "
        "à un projet tant que l'utilisateur ne dit pas vouloir s'y mettre. Une carte s'affiche : "
        "rien n'est noté sans sa confirmation.",
        "write",
        IdeaIn,
        _idea,
        summary=_idea_summary,
    ),
    ToolSpec(
        "projects.add_project",
        "Propose de commencer un projet, avec ses premières tâches si l'utilisateur les donne "
        "ou les accepte. Aide à finir avant de commencer : si des projets dorment, dis-le. Une "
        "carte s'affiche : rien n'est créé sans sa confirmation.",
        "write",
        ProjectIn,
        _project,
        summary=_project_summary,
        lasting=Lasting(lambda args: args.name, _project_describe, _project_check),
    ),
    ToolSpec(
        "projects.add_task",
        "Propose d'ajouter une tâche à un projet existant (nom du projet tel que dit). Une "
        "carte s'affiche : rien n'est ajouté sans sa confirmation.",
        "write",
        TaskIn,
        _task,
        summary=_task_summary,
        freeze=_task_frozen,
    ),
    ToolSpec(
        "projects.add_progress",
        "Propose de noter où en est un projet existant, quand l'utilisateur raconte son "
        "avancement (« j'ai bien avancé sur… », « j'en suis à… »). Le texte dit seulement où il "
        "en est. Dans la même réponse, ce qu'il reste à faire (« il manque… ») s'ajoute aux "
        "tâches du projet, une par chose, et une tâche du projet qu'il dit finie se termine avec "
        "l'outil des tâches. Ne crée jamais un projet pour cela. Une carte s'affiche : rien "
        "n'est noté sans sa confirmation.",
        "write",
        ProgressIn,
        _progress,
        summary=_progress_summary,
        freeze=_progress_frozen,
    ),
]
