"""Outils du chat sur les taches (PR 44, ADR 0018 et 0040) : lister, ajouter, decaler (PR 64b),
terminer, remettre a faire (D-AH), supprimer.

Lister (read) s'execute tout de suite. Ajouter, decaler, terminer et remettre a faire (write),
supprimer (sensitive)
affichent une carte dont le texte est ecrit ici, a partir des arguments valides et des
donnees de l'utilisateur. La carte donne l'echeance en date ABSOLUE, calculee dans le fuseau
de l'utilisateur : si le modele a mal compris « vendredi », l'utilisateur le voit avant de
confirmer. Une date deja passee est refusee des la proposition.
"""

import uuid
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from lorakus.core.account.clock import local_today
from lorakus.core.account.dates import day_and_time, duration, french_date, relative_day
from lorakus.core.account.service import user_timezone
from lorakus.core.planning.effects import TaskChange
from lorakus.core.planning.service import (
    MAX_ESTIMATE_MINUTES,
    MAX_LIST,
    MAX_TITLE_CHARS,
    DuplicateTaskError,
    InvalidTaskError,
    MoveRefusedError,
    NewTask,
    ReopenRefusedError,
    TaskLimitError,
    TaskNotFoundError,
    TaskStateError,
    TaskView,
    add_task,
    check_move,
    check_reopen,
    clean_line,
    closed_with,
    complete_task,
    delete_task,
    find_open_duplicate,
    get_task,
    list_tasks,
    move_task,
    open_steps,
    reopen_task,
)
from lorakus.core.planning.spread import steps_for
from lorakus.core.signals.deadline import shown_task_reminders
from lorakus.core.signals.postpone import standing
from lorakus.core.tools.spec import Lasting, ToolCall, ToolError, ToolSpec, fit
from lorakus_modules.assistant.day_tools import STUDIES
from lorakus_modules.assistant.prompts import inert

# Une echeance plus lointaine est presque toujours une erreur de date du modele.
MAX_DAYS_AHEAD: Final = 5 * 366

Priority = Literal["haute", "normale", "basse"]
PRIORITY_VALUE: Final[dict[str, int]] = {"haute": 1, "normale": 2, "basse": 3}
# Etapes nommees sur la carte d'un decalage ; les autres sont comptees.
STEPS_NAMED: Final = 2
STEP_CHARS: Final = 40
PRIORITY_LABEL: Final[dict[int, str]] = {v: k for k, v in PRIORITY_VALUE.items()}


async def _today(call: ToolCall) -> date:
    return local_today(call.ports.clock(), await user_timezone(call.session))


def _error(error: Exception) -> ToolError:
    if isinstance(error, TaskNotFoundError):
        return ToolError("Cette tâche n'existe plus.")
    if isinstance(error, TaskLimitError):
        return ToolError(f"Trop de tâches : {error}.")
    if isinstance(error, TaskStateError):
        return ToolError(f"Impossible : {error}.")
    if isinstance(error, InvalidTaskError):
        return ToolError(f"Tâche refusée : {error}.")
    if isinstance(error, DuplicateTaskError):
        return ToolError("Cette tâche est déjà dans ta liste, avec la même échéance.")
    raise error


async def _task(call: ToolCall, task_id: uuid.UUID) -> TaskView:
    try:
        return await get_task(call.session, task_id)
    except TaskNotFoundError as error:
        raise _error(error) from None


class ListIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    which: Literal["ouvertes", "terminees"] = Field(
        default="ouvertes", description="Tâches à faire (par défaut) ou terminées."
    )


class AddIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(
        min_length=1, max_length=MAX_TITLE_CHARS, description="Intitulé court de la tâche."
    )
    due_on: date | None = Field(
        default=None,
        description="Échéance, date exacte AAAA-MM-JJ calculée depuis la date du jour donnée "
        "plus haut ; absente si l'utilisateur n'en donne pas.",
    )
    estimate_minutes: int | None = Field(
        default=None,
        ge=1,
        le=MAX_ESTIMATE_MINUTES,
        description="Durée estimée en minutes, seulement si l'utilisateur la donne.",
    )
    priority: Priority = Field(default="normale", description="Priorité.")


class TaskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: uuid.UUID = Field(description="Identifiant donné par la liste des tâches.")


class MoveIn(TaskIn):
    due_on: date = Field(
        description="Nouvelle échéance, date exacte AAAA-MM-JJ calculée depuis la date du jour "
        "donnée plus haut. Obligatoire : si l'utilisateur ne dit pas quand, demande-le au lieu "
        "d'en inventer une.",
    )


class CompleteIn(TaskIn):
    time_spent_minutes: int | None = Field(
        default=None,
        ge=1,
        le=MAX_ESTIMATE_MINUTES,
        description="Temps réellement passé, en minutes, seulement si l'utilisateur le donne.",
    )


# ------------------------------------------------------------------ lister
def _line(task: TaskView, today: date) -> dict[str, Any]:
    line: dict[str, Any] = {"id": str(task.id), "titre": inert(task.title)}
    if task.due_on is not None:
        line["echeance"] = task.due_on.isoformat()
        line["jour"] = f"{french_date(task.due_on)} ({relative_day(task.due_on, today)})"
        if task.overdue(today):
            line["en_retard"] = True
    elif task.owner_module == STUDIES and task.parent_id is None and task.status == "open":
        line["date_a_preciser"] = True  # devoir ou examen note sans date (D-AP)
    if task.estimate_minutes is not None:
        line["duree_estimee"] = duration(task.estimate_minutes)
        if task.estimate_source == "assistant":
            line["duree_estimee_par"] = "lorakus"
    if task.actual_minutes is not None:
        line["temps_passe"] = duration(task.actual_minutes)
    if task.priority != 2:
        line["priorite"] = PRIORITY_LABEL[task.priority]
    if task.parent_id is not None:
        line["sous_tache_de"] = str(task.parent_id)
    if task.spread_from is not None and task.subtasks:
        done = task.subtasks - task.open_subtasks
        line["seances_de_revision"] = f"{done} faites sur {task.subtasks}"
    elif task.open_subtasks:
        line["sous_taches_ouvertes"] = task.open_subtasks
    if task.owner_module is not None:
        line["module"] = task.owner_module
    return line


def _next_steps(tasks: Sequence[TaskView]) -> list[TaskView]:
    """Huit seances de revision par examen cacheraient le reste : seulement la prochaine."""
    steps: dict[uuid.UUID, list[TaskView]] = {}
    for task in tasks:
        if task.parent_id is not None:
            steps.setdefault(task.parent_id, []).append(task)
    later: set[uuid.UUID] = set()
    for task in tasks:
        mine = steps.get(task.id, [])
        later |= {step.id for step in mine} - {step.id for step in steps_for(task, mine, None)}
    return [task for task in tasks if task.id not in later]


async def _list(call: ToolCall, args: ListIn) -> dict[str, Any]:
    status = "open" if args.which == "ouvertes" else "done"
    today = await _today(call)
    tasks = await list_tasks(call.session, status, limit=MAX_LIST, undated_of=STUDIES)
    if status == "open":
        tasks = _next_steps(tasks)
    lines = [_line(t, today) for t in tasks]
    if status == "open":
        # De vieux retards ne cachent ni ce qui est a rendre aujourd'hui, ni un devoir sans date.
        due_today = today.isoformat()
        lines.sort(
            key=lambda line: (line.get("echeance") != due_today, "date_a_preciser" not in line)
        )
    return fit({"aujourd_hui": today.isoformat()}, [("taches", lines)])


# ----------------------------------------------------------------- ajouter
async def _checked_due(call: ToolCall, due_on: date | None) -> tuple[date | None, date]:
    today = await _today(call)
    if due_on is not None and due_on < today:
        raise ToolError(
            f"L'échéance proposée ({french_date(due_on)}) est déjà passée : vérifie le jour voulu."
        )
    if due_on is not None and due_on > today + timedelta(days=MAX_DAYS_AHEAD):
        raise ToolError("Échéance trop lointaine : vérifie l'année.")
    return due_on, today


async def _add_summary(call: ToolCall, args: AddIn) -> str:
    try:
        clean_line(args.title, MAX_TITLE_CHARS)
    except InvalidTaskError as error:
        raise _error(error) from None
    await _checked_due(call, args.due_on)
    # Avant toute carte : une tache deja ouverte (meme titre, meme echeance) n'en montre pas.
    await _add_check(call, args)
    return await _add_describe(call, args)


async def _add_check(call: ToolCall, args: AddIn) -> None:
    """Au clic aussi. Une echeance passee entre-temps ne refuse rien : cette tache serait perdue."""
    title = clean_line(args.title, MAX_TITLE_CHARS)
    if await find_open_duplicate(call.session, title, args.due_on) is not None:
        raise _error(DuplicateTaskError(title))


async def _add_describe(call: ToolCall, args: AddIn) -> str:
    today = await _today(call)
    lines = [f"Ajouter une tâche : « {clean_line(args.title, MAX_TITLE_CHARS)} »"]
    if args.due_on is not None:
        near = "déjà passée" if args.due_on < today else relative_day(args.due_on, today)
        lines.append(f"Échéance : {french_date(args.due_on)} ({near})")
    if args.estimate_minutes is not None:
        lines.append(f"Durée estimée : {duration(args.estimate_minutes)}")
    if args.priority != "normale":
        lines.append(f"Priorité : {args.priority}")
    return "\n".join(lines)


async def _add(call: ToolCall, args: AddIn) -> dict[str, Any]:
    new = NewTask(
        title=args.title,
        due_on=args.due_on,
        estimate_minutes=args.estimate_minutes,
        priority=PRIORITY_VALUE[args.priority],
    )
    try:
        task = await add_task(
            call.session,
            call.user_id,
            new,
            source_kind="conversation" if call.origin else "user",
            source_ref=call.origin,
        )
    except (
        DuplicateTaskError,
        InvalidTaskError,
        TaskLimitError,
        TaskNotFoundError,
        TaskStateError,
    ) as error:
        raise _error(error) from None
    return {"message": "Tâche ajoutée.", "id": str(task.id)}


# ----------------------------------------------------------------- decaler
async def _movable(call: ToolCall, args: MoveIn) -> tuple[TaskView, date]:
    """La tache a decaler et aujourd'hui ; les memes refus avant la carte et au clic (une date
    d'avant minuit peut etre passee quand l'utilisateur confirme)."""
    task = await _task(call, args.task_id)
    if task.status == "done":
        raise ToolError("Cette tâche est déjà terminée.")
    _, today = await _checked_due(call, args.due_on)
    try:
        await check_move(call.session, task, args.due_on)
    except MoveRefusedError as error:
        raise ToolError(str(error)) from None
    return task, today


async def _reminder_line(call: ToolCall, task: TaskView, today: date) -> str | None:
    """Ce que devient le rappel deja vu ou annonce de l'ancienne echeance."""
    shown = await shown_task_reminders(call.session, task.id, call.ports.clock())
    if not shown:
        return None
    for row in shown:
        announced = standing(row)
        if announced is not None and announced.notify_at is not None:
            local = announced.notify_at.astimezone(await user_timezone(call.session))
            return f"Rappel annoncé {day_and_time(local, today)} : annulé (ancienne échéance)"
    return "Son rappel dans Ma journée : retiré (ancienne échéance)"


async def _steps_lines(
    call: ToolCall, task: TaskView, due_on: date, *, told: bool = False
) -> list[str]:
    """Ses etapes ouvertes : celles qui suivent, sauf si son module l'a deja dit (`told`), et celles
    qui resteraient datees apres."""
    steps = await open_steps(call.session, task.id)
    lines: list[str] = []
    following = sum(step.due_on is None for step in steps)
    if following and not told:
        lines.append(
            "Son étape sans date suit la nouvelle échéance"
            if following == 1
            else f"Ses {following} étapes sans date suivent la nouvelle échéance"
        )
    after = [(step, step.due_on) for step in steps if step.due_on and step.due_on > due_on]
    if after:
        named = ", ".join(
            f"« {_shortened(step.title)} » ({french_date(due)})"
            for step, due in after[:STEPS_NAMED]
        )
        if len(after) > STEPS_NAMED:
            named += f" et {len(after) - STEPS_NAMED} de plus"
        what = "étape garde sa date" if len(after) == 1 else "étapes gardent leur date"
        lines.append(f"Attention, {len(after)} {what}, après la nouvelle échéance : {named}")
    return lines


def _shortened(title: str) -> str:
    return title if len(title) <= STEP_CHARS else title[: STEP_CHARS - 1].rstrip() + "…"


async def _parent_due(call: ToolCall, task: TaskView) -> date | None:
    return None if task.parent_id is None else (await _task(call, task.parent_id)).due_on


async def _move_summary(call: ToolCall, args: MoveIn) -> str:
    task, today = await _movable(call, args)
    if task.due_on is not None:
        before = f"{french_date(task.due_on)} ({relative_day(task.due_on, today)})"
    elif (parent_due := await _parent_due(call, task)) is not None:
        before = f"celle de sa tâche, {french_date(parent_due)}"
    else:
        before = "aucune échéance"
    lines = [
        f"Changer l'échéance : « {task.title} »",
        f"Avant : {before}",
        f"Après : {french_date(args.due_on)} ({relative_day(args.due_on, today)})",
    ]
    reminder = await _reminder_line(call, task, today)
    if reminder is not None:
        lines.append(reminder)
    effects = await call.ports.effects(call.session, task, today, TaskChange(due_on=args.due_on))
    lines += await _steps_lines(call, task, args.due_on, told=bool(effects))
    return "\n".join([*lines, *effects])


async def _move(call: ToolCall, args: MoveIn) -> dict[str, Any]:
    await _movable(call, args)
    try:
        await move_task(call.session, call.user_id, args.task_id, args.due_on)
    except MoveRefusedError as error:
        raise ToolError(str(error)) from None
    except (TaskNotFoundError, TaskStateError) as error:
        raise _error(error) from None
    return {"message": "Échéance changée."}


# ---------------------------------------------------------------- terminer
async def _complete_summary(call: ToolCall, args: CompleteIn) -> str:
    task = await _task(call, args.task_id)
    if task.status == "done":
        raise ToolError("Cette tâche est déjà terminée.")
    text = f"Marquer comme terminée : « {task.title} »"
    if task.open_subtasks:
        text += f"\n(et ses {task.open_subtasks} sous-tâches encore ouvertes)"
    if args.time_spent_minutes is not None:
        text += f"\nTemps passé : {duration(args.time_spent_minutes)}"
        if task.estimate_minutes is not None:
            text += f" (prévu : {duration(task.estimate_minutes)})"
    return text


async def _complete(call: ToolCall, args: CompleteIn) -> dict[str, Any]:
    try:
        closed = await complete_task(
            call.session,
            call.user_id,
            args.task_id,
            call.ports.clock(),
            actual_minutes=args.time_spent_minutes,
        )
    except (InvalidTaskError, TaskNotFoundError, TaskStateError) as error:
        raise _error(error) from None
    return {"message": "Tâche terminée.", "taches_closes": closed}


# --------------------------------------------------------- remettre a faire
async def _reopenable(call: ToolCall, args: TaskIn) -> TaskView:
    """La tache terminee, si elle peut redevenir a faire."""
    task = await _task(call, args.task_id)
    if task.status != "done":
        raise ToolError("Cette tâche est déjà à faire.")
    try:
        await check_reopen(call.session, task)
    except ReopenRefusedError as error:
        raise ToolError(str(error)) from None
    return task


async def _reopen_summary(call: ToolCall, args: TaskIn) -> str:
    task = await _reopenable(call, args)
    lines = [f"Remettre à faire : « {task.title} »"]
    steps = await closed_with(call.session, task)
    if steps:
        lines.append(
            "(et son étape terminée avec elle)"
            if steps == 1
            else f"(et ses {steps} étapes terminées avec elle)"
        )
    if task.due_on is not None:
        today = await _today(call)
        lines.append(f"Échéance : {french_date(task.due_on)} ({relative_day(task.due_on, today)})")
    if task.actual_minutes is not None:
        lines.append(f"Temps passé noté ({duration(task.actual_minutes)}) : effacé")
    # Une tache ouverte dans un projet termine ne se verrait nulle part : le module le rouvre.
    group = (await call.ports.groups(call.session, {str(task.id): task})).get(task.id)
    if group is not None and group.done:
        lines.append(f"« {group.name} » était terminé : il redevient en cours")
    return "\n".join(lines)


async def _reopen(call: ToolCall, args: TaskIn) -> dict[str, Any]:
    try:  # reopen_task refait au clic les controles de la carte
        count = await reopen_task(call.session, call.user_id, args.task_id)
    except ReopenRefusedError as error:
        raise ToolError(str(error)) from None
    except TaskStateError:
        raise ToolError("Cette tâche est déjà à faire.") from None
    except TaskNotFoundError as error:
        raise _error(error) from None
    return {"message": "Tâche remise à faire.", "taches_rouvertes": count}


# --------------------------------------------------------------- supprimer
async def _delete_summary(call: ToolCall, args: TaskIn) -> str:
    task = await _task(call, args.task_id)
    if task.owner_module is not None:
        raise ToolError(
            f"Cette tâche vient du module {task.owner_module} : supprime-la depuis sa page."
        )
    text = f"Supprimer la tâche : « {task.title} »"
    if task.open_subtasks:
        text += f"\n(et ses {task.open_subtasks} sous-tâches)"
    return text


async def _delete(call: ToolCall, args: TaskIn) -> dict[str, Any]:
    try:
        await delete_task(call.session, call.user_id, args.task_id)
    except (TaskNotFoundError, TaskStateError) as error:
        raise _error(error) from None
    return {"message": "Tâche supprimée."}


TASK_TOOLS: Final = [
    ToolSpec(
        "assistant.list_tasks",
        "Liste les tâches de l'utilisateur (à faire par défaut, ou terminées), avec leur "
        "échéance, leur retard éventuel et leur identifiant. date_a_preciser : devoir sans date ; "
        "non_montres : ce qui manque ici faute de place.",
        "read",
        ListIn,
        _list,
        activity="A consulté tes tâches",
    ),
    ToolSpec(
        "assistant.add_task",
        "Propose d'ajouter une tâche. Une carte s'affiche avec la date exacte : rien n'est "
        "enregistré tant que l'utilisateur ne l'a pas confirmée.",
        "write",
        AddIn,
        _add,
        summary=_add_summary,
        lasting=Lasting(lambda args: args.title, _add_describe, _add_check),
    ),
    ToolSpec(
        "assistant.move_task",
        "Propose de changer l'échéance d'une tâche, d'un devoir ou d'un examen déjà noté, quand "
        "l'utilisateur le demande (« décale l'exposé à lundi », « le TP est repoussé à "
        "vendredi »). Identifiant donné par la liste des tâches. Pas pour l'heure d'un rappel. "
        "Une carte s'affiche : rien ne change tant que l'utilisateur ne l'a pas confirmée.",
        "write",
        MoveIn,
        _move,
        summary=_move_summary,
    ),
    ToolSpec(
        "assistant.complete_task",
        "Propose de marquer une tâche comme terminée (identifiant donné par la liste), avec "
        "le temps réellement passé s'il le donne. Une carte s'affiche : rien ne change tant "
        "que l'utilisateur ne l'a pas confirmée.",
        "write",
        CompleteIn,
        _complete,
        summary=_complete_summary,
    ),
    ToolSpec(
        "assistant.reopen_task",
        "Propose de remettre à faire une tâche, un devoir ou une étape marqués terminés à tort "
        "(« en fait j'ai pas fini l'exposé », « remets le TP à faire »). Identifiant donné par la "
        "liste des tâches terminées. Ne recrée jamais une tâche à la place. Une carte s'affiche : "
        "rien ne change tant que l'utilisateur ne l'a pas confirmée.",
        "write",
        TaskIn,
        _reopen,
        summary=_reopen_summary,
    ),
    ToolSpec(
        "assistant.delete_task",
        "Propose de supprimer une tâche personnelle (identifiant donné par la liste). Une "
        "carte s'affiche : rien n'est effacé tant que l'utilisateur ne l'a pas confirmée.",
        "sensitive",
        TaskIn,
        _delete,
        summary=_delete_summary,
        proof_exempt=True,  # une suppression : le clic sur la carte suffit (PR 62)
    ),
]
