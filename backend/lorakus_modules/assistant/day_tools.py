"""Outils du chat pour organiser la journee (PR 49 et D-AD, ADR 0018 et 0040).

L'utilisateur dit quand il travaille, ou ne le dit pas : alors Lorakus choisit
(planning/proposal.py) et il en discute (« plutot ce soir », « pas avant 18 h », « moins »).
Le modele traduit ses mots en arguments ; le code choisit les heures, valide, ecrit la carte,
et rien n'est enregistre avant le clic. Le plan est toujours calcule par des regles, jamais
par le modele.

- `assistant.plan_today` (read) : ce qui est a rendre ce jour-la, toujours en premier ; les
  echeances proches ; le cadre du jour (donne, ou propose), le plan heure par heure, les durees
  supposees et ce qui attend. Trop long, il est raccourci par la fin et dit ce qui manque : un
  resultat refuse en entier laissait le modele sans rien (des 15 taches, le 2027-01-02). Avec
  des arguments, la proposition est recalculee selon ce que l'utilisateur vient de dire ; rien
  n'est ecrit.
- `assistant.set_day` (write) : le cadre d'aujourd'hui ou de demain.
- `assistant.set_estimate` (write) : la duree d'une tache, donnee par l'utilisateur ou
  estimee par Lorakus ; la carte dit laquelle des deux.

Titres de taches et de creneaux passes par inert() : ce sont des donnees.
"""

import uuid
from datetime import date, datetime, time, timedelta
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from lorakus.core.account.clock import local_today
from lorakus.core.account.dates import duration, french_date, relative_day
from lorakus.core.account.service import user_timezone
from lorakus.core.planning.day_card import KIND, day_card, next_day_card
from lorakus.core.planning.days import (
    DayFrame,
    InvalidFrameError,
    build_frame,
    check_not_over,
    current_day,
    day_off,
    frame_lines,
    get_frame,
)
from lorakus.core.planning.proposal import Wishes
from lorakus.core.planning.service import (
    MAX_ESTIMATE_MINUTES,
    InvalidTaskError,
    TaskNotFoundError,
    TaskStateError,
    TaskView,
    get_task,
    set_estimate,
)
from lorakus.core.planning.today import (
    UPCOMING_DAYS,
    due_between,
    last_day_due,
    read_day,
    without_date,
)
from lorakus.core.signals.starts import accept_day
from lorakus.core.tools.spec import ToolCall, ToolError, ToolSpec, fit
from lorakus_modules.assistant.announced import NO_CARD_YET
from lorakus_modules.assistant.prompts import inert

STUDIES: Final = "academic"  # devoirs et examens : sans date, on la demande (D-AP)
EXAM_SESSIONS: Final = "Si c'est un examen : des séances de révision, jusqu'à la veille"
ONE_DAY: Final = timedelta(days=1)
TITLE_CHARS: Final = 90  # un titre tres long ne prend pas la place des autres taches
TOMORROW_SHOWN: Final = 6
HOUR: Final = r"^([01]\d|2[0-3]):[0-5]\d$"


class PlanIn(BaseModel):
    """Vide : la journee telle quelle. Sinon, ce que l'utilisateur dit de la proposition."""

    model_config = ConfigDict(extra="forbid")

    day: Literal["aujourd_hui", "demain"] = Field(
        default="aujourd_hui", description="La journée à lire ou à proposer."
    )
    not_before: str | None = Field(
        default=None,
        pattern=HOUR,
        description="HH:MM. Seulement s'il l'a dit : « pas avant 18 h » : 18:00 ; « plutôt cet "
        "après-midi » : 14:00 ; « plutôt ce soir » : 18:00.",
    )
    not_after: str | None = Field(
        default=None, pattern=HOUR, description="HH:MM. Seulement s'il l'a dit : « fini à 20 h »."
    )
    work_minutes: int | None = Field(
        default=None,
        ge=30,
        le=16 * 60,
        description="Travail voulu, en minutes, seulement s'il le dit. « Moins » : la moitié "
        "du travail proposé ; « juste une heure » : 60. 30 au moins.",
    )


class PauseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["repas", "pause", "sport", "autre"] = Field(description="Nature de la pause.")
    start: str = Field(pattern=HOUR, description="HH:MM, début.")
    end: str = Field(pattern=HOUR, description="HH:MM, fin.")


class DayIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: Literal["aujourd_hui", "demain"] = Field(
        default="aujourd_hui",
        description="aujourd_hui : la journée en cours (celle de la veille tant qu'une nuit de "
        "travail n'est pas finie) ; demain : la suivante.",
    )
    no_work: bool = Field(
        default=False, description="true si l'utilisateur ne travaille pas ce jour-là."
    )
    start: str | None = Field(
        default=None, pattern=HOUR, description="HH:MM, début de la plage de travail."
    )
    end: str | None = Field(
        default=None,
        pattern=HOUR,
        description="HH:MM, fin de la plage ; plus tôt que le début : le lendemain (nuit).",
    )
    breaks: list[PauseIn] = Field(
        default_factory=list[PauseIn],
        max_length=6,
        description="Repas, sport ou pauses que l'utilisateur annonce dans la plage.",
    )
    # Pose par _freeze_day, jamais montre au modele : le jour exact ecrit sur la carte.
    on: SkipJsonSchema[date | None] = None


class EstimateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: uuid.UUID = Field(description="Identifiant donné par la liste des tâches ou le plan.")
    minutes: int = Field(ge=1, le=MAX_ESTIMATE_MINUTES, description="Durée de travail, en minutes.")
    estimate_by: Literal["utilisateur", "lorakus"] = Field(
        description="utilisateur : la durée qu'il a donnée ; lorakus : ton estimation, "
        "qu'il confirmera sur la carte."
    )


# ---------------------------------------------------------------- lecture
def _at(moment: datetime, tz: ZoneInfo, day: date) -> dict[str, Any]:
    local = moment.astimezone(tz)
    line: dict[str, Any] = {"heure": f"{local:%H:%M}"}
    if local.date() > day:
        line["lendemain"] = True
    return line


def _cut(title: str) -> str:
    return title if len(title) <= TITLE_CHARS else title[: TITLE_CHARS - 1] + "…"


async def _plan(call: ToolCall, args: PlanIn) -> dict[str, Any]:
    now = call.ports.clock()
    tz = await user_timezone(call.session)
    day = await _day_of(call, args.day)
    wishes = Wishes(
        None if args.not_before is None else _time(args.not_before),
        None if args.not_after is None else _time(args.not_after),
        args.work_minutes,
    )
    # Il demande sa journee : il est disponible maintenant. Pas pour « demain », qui a deja
    # commence quand il en parle pendant une nuit de travail.
    view = await read_day(
        call.session, now, day, wishes, asked=args.day == "aujourd_hui", undated_of=STUDIES
    )
    plan = view.plan
    titles = {key: inert(_cut(task.title)) for key, task in view.tasks.items()}
    result: dict[str, Any] = {
        "jour": french_date(day),
        "maintenant": f"{now.astimezone(tz):%H:%M}",
    }
    if view.note is not None:
        result["proposition"] = inert(view.note)
    if view.warning is not None:
        result["alerte"] = inert(view.warning)
    if plan.frame is not None and plan.frame.proposed:
        result["cadre"] = "choisi par Lorakus, pas encore confirmé"
        card = await day_card(call.session, view, tz, args.day)
        if card is not None:
            result["cadre_propose"] = card
    elif plan.frame is not None:
        result["cadre"] = frame_lines(plan.frame, tz)
    agenda = [
        {
            "titre": inert(_cut(e.title)),
            "debut": _at(e.starts_at, tz, day),
            "fin": _at(e.ends_at, tz, day),
        }
        for e in view.agenda
        if e.starts_at is not None and e.ends_at is not None
    ]
    blocks = [
        {
            "tache": titles[str(b.task_id)],
            "id": str(b.task_id),
            "debut": _at(b.start, tz, day),
            "fin": _at(b.end, tz, day),
        }
        for b in plan.blocks
    ]
    if view.following is not None and view.following.frame is not None:
        tomorrow = view.following.frame
        tomorrow_plan: dict[str, Any] = {
            "jour": french_date(tomorrow.day),
            "plan": [
                {
                    "tache": titles[str(b.task_id)],
                    "debut": f"{b.start.astimezone(tz):%H:%M}",
                    "fin": f"{b.end.astimezone(tz):%H:%M}",
                }
                for b in view.following.blocks[:TOMORROW_SHOWN]
            ],
        }
        if (more := len(view.following.blocks) - TOMORROW_SHOWN) > 0:
            tomorrow_plan["autres_creneaux"] = more
        # La carte dit « demain » par rapport a la journee en cours : pas pour le jour d'apres.
        tomorrow_card = next_day_card(view, tz) if args.day == "aujourd_hui" else None
        if tomorrow_card is not None:
            tomorrow_plan["cadre_propose"] = tomorrow_card
        result["demain"] = tomorrow_plan
    if "cadre_propose" in result or "cadre_propose" in result.get("demain", {}):
        result["carte"] = NO_CARD_YET
    result["travail_propose"] = duration(plan.planned_minutes)
    today = await _day_of(call, "aujourd_hui")

    def due(when: date | None) -> str:
        return "aucune" if when is None else f"{french_date(when)} ({relative_day(when, today)})"

    def dated(task: TaskView) -> dict[str, Any]:
        line = {
            "tache": titles[str(task.id)],
            "id": str(task.id),
            "echeance": due(task.due_on),
        }
        return line if task.owner_module is None else {**line, "module": task.owner_module}

    assumed = [
        {"tache": titles[str(c.task.id)], "id": str(c.task.id), "echeance": due(c.due_on)}
        for c in plan.unestimated
    ]
    # Dans une proposition, le reste n'est pas « sans place » : il attend son jour.
    waiting = "plus_tard" if plan.frame is None or plan.frame.proposed else "sans_place"
    left_over = [
        {
            "tache": titles[str(left.task_id)],
            "id": str(left.task_id),
            "reste": duration(left.minutes),
        }
        for left in plan.leftovers
    ]
    # Pour demain, ce qui est a rendre aujourd'hui n'est pas encore fait : il compte aussi.
    until = last_day_due(view)
    undated = without_date(view, STUDIES)
    last = day + timedelta(days=UPCOMING_DAYS)
    return fit(
        # En tete, avant meme le cadre : c'est ce que l'utilisateur ne doit jamais manquer.
        {
            "jour": result.pop("jour"),
            "maintenant": result.pop("maintenant"),
            "a_rendre": [],
            **result,
        },
        [
            ("a_rendre", [dated(t) for t in due_between(view, today, until)]),
            (
                "date_a_preciser",
                [{"tache": titles[str(t.id)], "id": str(t.id)} for t in undated],
            ),
            ("echeances_proches", [dated(t) for t in due_between(view, until + ONE_DAY, last)]),
            ("plan", blocks),
            ("agenda", agenda),
            (waiting, left_over),
            ("durees_supposees_1_h", assumed),
        ],
    )


# ------------------------------------------------------------ cadre du jour
def _time(raw: str) -> time:
    return time.fromisoformat(raw)


async def _day_of(call: ToolCall, said: Literal["aujourd_hui", "demain"]) -> date:
    tz = await user_timezone(call.session)
    day = await current_day(call.session, call.ports.clock(), tz)
    return day + timedelta(days=1) if said == "demain" else day


async def _frame(call: ToolCall, args: DayIn) -> tuple[DayFrame, DayFrame | None, ZoneInfo]:
    """Le cadre propose (valide) et l'actuel ; ToolError avec un message pour le modele."""
    now = call.ports.clock()
    tz = await user_timezone(call.session)
    day = args.on or await _day_of(call, args.day)
    if args.no_work:
        if args.start or args.end or args.breaks:
            raise ToolError(
                "Un jour sans travail n'a ni horaire ni pause : choisis l'un ou l'autre."
            )
        frame = day_off(day)
    else:
        hours = {"start": "l'heure de début", "end": "l'heure de fin"}
        missing = [name for name in hours if getattr(args, name) is None]
        if missing:
            raise ToolError(
                f"Il manque {' et '.join(hours[name] for name in missing)} "
                f"({', '.join(missing)}). Prends les heures que l'utilisateur a "
                "dites, ou celles que propose l'outil du plan du jour ; n'en invente pas."
            )
        try:
            frame = build_frame(
                day,
                tz,
                _time(args.start or ""),
                _time(args.end or ""),
                [(KIND[p.kind], _time(p.start), _time(p.end)) for p in args.breaks],
            )
            check_not_over(frame, now)
        except InvalidFrameError as error:
            raise ToolError(str(error)) from None
    return frame, await get_frame(call.session, day), tz


async def _freeze_day(call: ToolCall, args: DayIn) -> DayIn:
    """« Demain » devient sa date avant la carte : confirmee apres minuit, elle garde le jour
    affiche (ADR 0040). Ce que le modele aurait mis dans `on` est remplace."""
    return args.model_copy(update={"on": await _day_of(call, args.day)})


async def _day_summary(call: ToolCall, args: DayIn) -> str:
    frame, before, tz = await _frame(call, args)
    if frame == before:
        raise ToolError("C'est déjà le cadre de ce jour.")
    lines = [f"Ta journée du {french_date(frame.day)}", *frame_lines(frame, tz)]
    if before is not None:
        lines.append("Remplace : " + " ; ".join(frame_lines(before, tz)))
    return "\n".join(lines)


async def _day(call: ToolCall, args: DayIn) -> dict[str, Any]:
    frame, _, _ = await _frame(call, args)
    await accept_day(call.session, call.user_id, frame, call.ports.clock(), source_ref=call.origin)
    return {
        "message": "Journée enregistrée. Relis le plan avec l'outil du plan du jour avant "
        "d'en parler."
    }


# ------------------------------------------------------------------ duree
def _task_error(error: Exception) -> ToolError:
    if isinstance(error, TaskNotFoundError):
        return ToolError("Cette tâche n'existe plus.")
    if isinstance(error, TaskStateError):
        return ToolError("Cette tâche est déjà terminée.")
    if isinstance(error, InvalidTaskError):
        return ToolError(f"Durée refusée : {error}.")
    raise error


def may_be_an_exam(task: TaskView) -> bool:
    """Un devoir ou un examen sans seance : le chat ne sait pas lequel, la tache ne le dit pas."""
    return task.owner_module == STUDIES and task.subtasks == 0


async def _estimate_summary(call: ToolCall, args: EstimateIn) -> str:
    try:
        task = await get_task(call.session, args.task_id)
    except TaskNotFoundError as error:
        raise _task_error(error) from None
    if task.status != "open":
        raise ToolError("Cette tâche est déjà terminée.")
    if task.estimate_minutes == args.minutes:
        raise ToolError(f"C'est déjà sa durée : {duration(args.minutes)}.")
    by = " (estimation de Lorakus)" if args.estimate_by == "lorakus" else ""
    before = "aucune" if task.estimate_minutes is None else duration(task.estimate_minutes)
    lines = [
        f"Durée de « {task.title} » : {duration(args.minutes)}{by}",
        f"Actuellement : {before}",
    ]
    today = local_today(call.ports.clock(), await user_timezone(call.session))
    if task.spread_from is not None:
        # Le chat ne sait pas qui a decoupe la tache : celles de l'utilisateur ne changent pas.
        lines.append("Révisions : si Lorakus a posé les séances, leur nombre suit cette durée")
    elif task.due_on is not None and task.due_on > today and may_be_an_exam(task):
        lines.append(EXAM_SESSIONS)
    return "\n".join(lines)


async def _estimate(call: ToolCall, args: EstimateIn) -> dict[str, Any]:
    source: Literal["user", "assistant"] = "assistant" if args.estimate_by == "lorakus" else "user"
    try:
        await set_estimate(call.session, call.user_id, args.task_id, args.minutes, source)
    except (TaskNotFoundError, TaskStateError, InvalidTaskError) as error:
        raise _task_error(error) from None
    return {"message": "Durée enregistrée : le plan du jour en tient compte."}


DAY_TOOLS: Final = [
    ToolSpec(
        "assistant.plan_today",
        "Lit la journée : ce qui est à rendre (a_rendre, à dire en premier), les devoirs sans "
        "date (date_a_preciser), l'agenda, ce qui manque ici faute de place (non_montres) et le "
        "plan de travail heure par heure, dans les horaires de l'utilisateur ou, s'il n'en a pas "
        "donné, dans ceux que Lorakus choisit. À lire avant de parler de la journée, sauf si un "
        "rapport du Sergent la donne. Quand il discute la proposition (« plutôt ce soir », "
        "« pas avant 18 h », « moins », « demain plutôt »), rappelle cet outil avec ses "
        "arguments : le plan est recalculé.",
        "read",
        PlanIn,
        _plan,
        activity="A regardé ta journée",
    ),
    ToolSpec(
        "assistant.set_day",
        "Propose d'enregistrer le cadre d'une journée : les heures que l'utilisateur donne "
        "(« je bosse de 15 h à 3 h », « nuit blanche jusqu'à 6 h », « je mange vers 22 h », "
        "« rien aujourd'hui »), ou celles que l'outil du plan du jour a choisies "
        "(cadre_propose, recopiée telle quelle). Ça ne vaut que pour ce jour. Une carte "
        "s'affiche : rien n'est enregistré tant qu'il ne l'a pas confirmée.",
        "write",
        DayIn,
        _day,
        summary=_day_summary,
        freeze=_freeze_day,
    ),
    ToolSpec(
        "assistant.set_estimate",
        "Propose d'enregistrer la durée de travail d'une tâche : celle que l'utilisateur "
        "donne, ou ton estimation s'il te la demande. Une carte s'affiche : rien n'est "
        "enregistré tant qu'il ne l'a pas confirmée. Un appel par tâche.",
        "write",
        EstimateIn,
        _estimate,
        summary=_estimate_summary,
    ),
]
