"""Rapports du Sergent (PR 50) : des regles, aucun LLM, chaque fait avec sa source.

Deux rapports, calcules a partir de la vue du jour du Core (planning/today.py), donc du
meme plan que la page « Ma journee » :

- `day_plan` : la journee en cours. Le cadre donne par l'utilisateur, ou celui que Lorakus
  propose ; le plan heure par heure, les cours, les retards, les durees supposees.
- `deadlines` : les retards et les echeances des sept prochains jours.

Chaque fait dit d'ou il vient (« Agenda », « Tâche », « Cours » pour une tache du module
academic, « Plan calculé par Lorakus ») et s'il est mesure (une echeance, un creneau de
l'agenda) ou estime (un creneau propose, une duree). Le rapport tient en 1 500 caracteres
(contrat, ADR 0026) : les faits sont ajoutes par ordre d'importance tant qu'il y a la place,
et le rapport devient « partiel » s'il en manque.

Aucune question (D-AD) : sans horaires, Lorakus en propose ; sans duree, il compte 1 h et le
dit. L'utilisateur corrige s'il le veut, au lieu de devoir choisir d'abord.
"""

import re
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from lorakus.core.account.dates import duration, french_date, relative_day
from lorakus.core.agents.contract import Confidence, Fact, SpecialistReport, SuggestedAction
from lorakus.core.planning.planner import BREAK_MINUTES, Block
from lorakus.core.planning.proposal import ADVICE
from lorakus.core.planning.service import AgendaView, TaskView
from lorakus.core.planning.today import TodayView

PLAN_SOURCE: Final = "Plan calculé par Lorakus (règles)"
# Outil du chat qui affiche la carte du cadre du jour.
DAY_TOOL: Final = "assistant.set_day"
FRAME_SOURCE: Final = "Ta journée, telle que tu l'as dite"
CONFIDENCE: Final = Confidence(
    level=1.0,
    reason="Calculé par des règles à partir de tes tâches, de ton agenda et de ta journée.",
)
_TITLE: Final = 70  # un titre trop long est coupe : le rapport doit tenir


def _short(text: str, limit: int = _TITLE) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _hour(moment: datetime, tz: ZoneInfo, day: date) -> str:
    local = moment.astimezone(tz)
    return f"{local:%H:%M}" + (" (le lendemain)" if local.date() > day else "")


def task_source(task: TaskView) -> str:
    """Ce qu'est une tache, d'apres le module qui l'a creee. Un devoir peut n'avoir aucun cours."""
    kind = {"academic": "Devoir ou examen", "projects": "Projet"}.get(
        task.owner_module or "", "Tâche"
    )
    return f"{kind} « {_short(task.title, 90)} »"


def _due(task: TaskView, today: date) -> str:
    if task.due_on is None:
        return "sans échéance"
    return f"pour le {french_date(task.due_on)} ({relative_day(task.due_on, today)})"


def _fit(
    summary: Callable[[int], str],
    facts: Sequence[Fact],
    freshness: datetime,
    actions: Sequence[SuggestedAction] = (),
) -> SpecialistReport:
    """Le rapport le plus complet qui respecte le contrat : les faits sont pris dans l'ordre
    (le plus important d'abord) tant que le rapport tient ; il est partiel s'il en manque.
    `summary(n)` ecrit le resume quand `n` faits n'ont pas trouve de place."""
    for kept in range(min(len(facts), 10), -1, -1):
        dropped = len(facts) - kept
        try:
            return SpecialistReport(
                status="ok" if dropped == 0 else "partial",
                summary=summary(dropped),
                facts=list(facts[:kept]),
                confidence=CONFIDENCE,
                freshness=freshness,
                suggested_actions=list(actions),
            )
        except ValidationError:
            continue
    raise ValueError("rapport impossible a faire tenir")  # le resume seul depasse : bug


def _quoted_as_one(note: str) -> str:
    """Le titre cite ne finit aucune phrase (« Lire chap. 4 ») : le contrat les compte."""
    return re.sub(r"«.*»", lambda m: re.sub(r"[.!?]+(?=\s)", "", m[0]), note, flags=re.DOTALL)


def _more(dropped: int) -> str:
    """Ce qui n'a pas tenu dans le rapport : dit, jamais cache."""
    if dropped == 0:
        return ""
    plural = "s" if dropped > 1 else ""
    return f" {dropped} autre{plural} élément{plural} non détaillé{plural}."


# ---------------------------------------------------------------- journee
def _sittings(blocks: Sequence[Block]) -> list[tuple[datetime, datetime, Block]]:
    """(debut, fin, premier bloc) : les blocs d'une meme tache que seule la pause separe ne
    font qu'une ligne. Sinon, avec des blocs d'une heure, le plan ne tient pas dans le
    rapport."""
    found: list[tuple[datetime, datetime, Block]] = []
    for block in blocks:
        if found:
            start, end, first = found[-1]
            if first.task_id == block.task_id and block.start - end == timedelta(
                minutes=BREAK_MINUTES
            ):
                found[-1] = (start, block.end, first)
                continue
        found.append((block.start, block.end, block))
    return found


def day_report(view: TodayView, card: dict[str, Any] | None = None) -> SpecialistReport:
    """Ce qu'il y a a faire dans la journee en cours. `card` : la carte du cadre propose, pour
    le code seulement (le modele ne lit que les faits)."""
    tz = ZoneInfo(view.timezone)
    plan, day = view.plan, view.day
    frame = plan.frame
    facts: list[Fact] = []

    # 1. Le cadre : ce que l'utilisateur a dit de sa journee, ou ce que Lorakus propose.
    if frame is not None:
        if frame.off or frame.start is None or frame.end is None:
            text = "pas de travail aujourd'hui"
        else:
            text = f"travail de {_hour(frame.start, tz, day)} à {_hour(frame.end, tz, day)}"
            if frame.proposed:
                text = f"proposé par Lorakus, pas encore confirmé : {text}"
            if frame.breaks:
                text += ", pauses : " + ", ".join(
                    f"{_hour(p.start, tz, day)} - {_hour(p.end, tz, day)}" for p in frame.breaks
                )
        facts.append(
            Fact(
                label="Ta journée",
                value=_short(text, 200),
                data_class="personal",
                source=PLAN_SOURCE if frame.proposed else FRAME_SOURCE,
                measured=not frame.proposed,
            )
        )

    # Rien aujourd'hui : ce que Lorakus propose pour demain.
    following = view.following.frame if view.following is not None else None
    if following is not None and following.start is not None and following.end is not None:
        said = "proposé par Lorakus, pas encore confirmé : " if following.proposed else ""
        span = f"{following.start.astimezone(tz):%H:%M} à {following.end.astimezone(tz):%H:%M}"
        facts.append(
            Fact(
                label="Demain",
                value=f"{said}travail de {span}",
                data_class="personal",
                source=PLAN_SOURCE if following.proposed else FRAME_SOURCE,
                measured=not following.proposed,
            )
        )

    # Ce qui est a rendre tres vite et ne tient plus : avant le plan, pour ne jamais etre coupe.
    if view.warning is not None:
        lacking = _short(view.warning.removesuffix(ADVICE).rstrip(), 200)
        for label, value in (("Attention", lacking), ("Quoi faire", ADVICE)):
            facts.append(
                Fact(
                    label=label,
                    value=value,
                    data_class="personal",
                    source=PLAN_SOURCE,
                    measured=False,
                )
            )

    # 2. Le plan et l'agenda horaire, dans l'ordre du temps : si le rapport deborde, les heures
    # a annoncer restent.
    moments: list[tuple[datetime, Fact]] = []
    for start, end, block in _sittings(plan.blocks):
        task = view.tasks[str(block.task_id)]
        rested = ", pauses comprises" if end != block.end else ""
        moments.append(
            (
                start,
                Fact(
                    label=f"{_hour(start, tz, day)} - {_hour(end, tz, day)}",
                    value=f"{_short(f'travailler sur {task.title}')}{rested}",
                    data_class="personal",
                    source=PLAN_SOURCE,
                    measured=False,  # une proposition, pas un fait
                ),
            )
        )
    for entry in view.agenda:
        if entry.starts_at is None or entry.ends_at is None:
            continue
        moments.append(
            (entry.starts_at, _agenda_fact(entry, entry.starts_at, entry.ends_at, tz, day))
        )
    moments.sort(key=lambda pair: pair[0])
    facts.extend(fact for _, fact in moments)

    # 3. Les retards (le plan commence deja par eux, en general).
    for task in view.overdue[:3]:
        facts.append(
            Fact(
                label="En retard",
                value=_short(f"{task.title}, {_due(task, day)}", 200),
                data_class="personal",
                source=task_source(task),
                measured=True,
            )
        )

    # 4. Les durees supposees.
    for candidate in plan.unestimated[:2]:
        facts.append(
            Fact(
                label="Durée supposée (1 h)",
                value=_short(f"{candidate.task.title}, {_due(candidate.task, day)}", 200),
                data_class="personal",
                source=task_source(candidate.task),
                measured=True,
            )
        )

    left = sum(item.minutes for item in plan.leftovers)

    def summary(dropped: int) -> str:
        if view.note is not None:  # Lorakus propose, ou dit pourquoi il ne propose rien
            opening = _short(_quoted_as_one(view.note), 300)
        elif frame is None or frame.off:
            opening = "Jour sans travail : rien n'est proposé."
        elif plan.blocks:
            opening = f"Plan proposé : {duration(plan.planned_minutes)} de travail."
        else:
            opening = "Rien à placer dans ta plage de travail."
        counts: list[str] = []
        if view.overdue:
            counts.append(f"{len(view.overdue)} en retard")
        if plan.unestimated:
            counts.append(f"{len(plan.unestimated)} de durée supposée")
        # Dans une proposition, le reste attend son jour.
        if left and plan.window is not None and frame is not None and not frame.proposed:
            counts.append(f"{duration(left)} sans place aujourd'hui")
        if not counts:
            return f"{opening}{_more(dropped)}"
        # Une seule phrase apres la proposition, qui en fait deja deux : trois au plus.
        rest = f" ;{_more(dropped)}" if dropped else "."
        return f"{opening} Tâches : {', '.join(counts)}{rest}"

    why = "Le cadre que Lorakus propose, à confirmer."
    actions = [] if card is None else [SuggestedAction(tool=DAY_TOOL, arguments=card, why=why)]
    return _fit(summary, facts, view.now, actions)


def _agenda_fact(
    entry: AgendaView, start: datetime, end: datetime, tz: ZoneInfo, day: date
) -> Fact:
    where = f" ({entry.location})" if entry.location else ""
    return Fact(
        label=f"{_hour(start, tz, day)} - {_hour(end, tz, day)}",
        value=_short(f"{entry.title}{where}"),
        data_class="personal",
        source="Agenda (calendrier importé)",
        measured=True,
    )


# -------------------------------------------------------------- echeances
def deadlines_report(view: TodayView) -> SpecialistReport:
    """Retards et echeances des sept prochains jours."""
    day = view.day
    facts = [
        Fact(
            label="En retard",
            value=_short(f"{task.title}, {_due(task, day)}", 200),
            data_class="personal",
            source=task_source(task),
            measured=True,
        )
        for task in view.overdue
    ]
    for task in view.upcoming:
        size = (
            f", durée estimée {duration(task.estimate_minutes)}"
            if task.estimate_minutes is not None
            else ", durée inconnue"
        )
        facts.append(
            Fact(
                label="Échéance",
                value=_short(f"{task.title}, {_due(task, day)}{size}", 200),
                data_class="personal",
                source=task_source(task),
                measured=True,
            )
        )

    def summary(dropped: int) -> str:
        if not view.overdue and not view.upcoming:
            text = "Aucune échéance d'ici une semaine, et rien en retard."
        else:
            text = (
                f"{len(view.upcoming)} échéance{'s' if len(view.upcoming) > 1 else ''} "
                f"d'ici une semaine, {len(view.overdue)} en retard."
            )
        return text + _more(dropped)

    return _fit(summary, facts, view.now)
