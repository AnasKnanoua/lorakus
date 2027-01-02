"""Rapports du Sergent (PR 50) : des regles, aucun LLM, chaque fait avec sa source.

Deux rapports, calcules a partir de la vue du jour du Core (planning/today.py), donc du
meme plan que la page « Ma journee » :

- `day_plan` : la journee en cours. **Ce qui est a rendre aujourd'hui, toujours en premier** ;
  ce qui ne tient plus ; les devoirs sans date ; les retards ; les echeances de la semaine ;
  puis les evenements d'une journee entiere, le cadre (donne, ou propose par Lorakus), le plan
  heure par heure, les cours, les durees supposees.
- `deadlines` : a rendre aujourd'hui, les devoirs sans date, puis les devoirs et examens a venir,
  meme lointains, les retards et les autres echeances de la semaine.

Le 2027-01-02, un devoir du soir manquait a « j'ai quoi a faire » : il n'etait qu'un creneau
parmi d'autres, coupe quand le rapport debordait. Le resume, jamais coupe, le nomme donc aussi.

Chaque fait dit d'ou il vient (« Agenda », « Tâche », « Cours » pour une tache du module
academic, « Plan calculé par Lorakus ») et s'il est mesure (une echeance, un creneau de
l'agenda) ou estime (un creneau propose, une duree). Le rapport tient en 2 000 caracteres
(contrat, ADR 0026) : les faits sont ajoutes par ordre d'importance tant qu'il y a la place,
et le rapport devient « partiel » s'il en manque.

Aucune question (D-AD) : sans horaires, Lorakus en propose ; sans duree, il compte 1 h et le
dit. L'utilisateur corrige s'il le veut, au lieu de devoir choisir d'abord.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from lorakus.core.account.dates import duration, french_date, relative_day
from lorakus.core.agents.contract import Confidence, Fact, SpecialistReport, SuggestedAction
from lorakus.core.planning.planner import BREAK_MINUTES, Block
from lorakus.core.planning.proposal import ADVICE
from lorakus.core.planning.service import AgendaView, TaskView
from lorakus.core.planning.today import (
    UPCOMING_DAYS,
    TodayView,
    due_between,
    last_day_due,
    without_date,
)

PLAN_SOURCE: Final = "Plan calculé par Lorakus (règles)"
# Outil du chat qui affiche la carte du cadre du jour.
DAY_TOOL: Final = "assistant.set_day"
FRAME_SOURCE: Final = "Ta journée, telle que tu l'as dite"
CONFIDENCE: Final = Confidence(
    level=1.0,
    reason="Calculé par des règles à partir de tes tâches, de ton agenda et de ta journée.",
)
# Le module des devoirs et des examens : dits en premier, et meme plusieurs semaines avant.
STUDIES: Final = "academic"
STUDIES_DAYS: Final = 14  # dans le rapport du jour ; celui des echeances n'a pas de limite
ALL_DAY_NAMED: Final = 3
AGENDA_SOURCE: Final = "Agenda (calendrier importé)"
TASKS_SOURCE: Final = "Tes devoirs, tes examens et tes tâches"
# Dit, car un silence se verifie avec un outil. Des rendus seulement : un examen peut etre note
# dans l'agenda sans l'etre dans Cours.
NOTHING_DUE: Final = "Aucun rendu prévu aujourd'hui."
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


def _doing(view: TodayView, task: TaskView) -> str:
    """« travailler sur DM 3 », mais « réviser Maths : Partiel (2 sur 4) »."""
    whole = view.tasks.get(str(task.parent_id))
    if whole is not None and whole.spread_from is not None and task.title.startswith("Réviser "):
        return f"r{task.title[1:]}"
    return f"travailler sur {task.title}"


def _when(task: TaskView, today: date) -> str:
    """« vendredi 20 novembre, dans 2 jours » : court, mais avec la date."""
    if task.due_on is None:
        return "sans échéance"
    return f"{french_date(task.due_on).rsplit(' ', 1)[0]}, {relative_day(task.due_on, today)}"


def _studies_first(tasks: Sequence[TaskView]) -> list[TaskView]:
    """Devoirs et examens avant le reste ; l'ordre est garde dans chaque groupe."""
    return sorted(tasks, key=lambda task: task.owner_module != STUDIES)


@dataclass(frozen=True)
class _Line:
    """Un fait, et le nombre de choses dont il parle : s'il est coupe, elles sont comptees."""

    fact: Fact
    items: int = 1


def _grouped(
    label: str, tasks: Sequence[TaskView], write: Callable[[TaskView], str], most: int
) -> list[_Line]:
    """Les taches, plusieurs par fait, dans `most` faits au plus. Le dernier compte la suite."""
    lines: list[_Line] = []
    waiting = list(tasks)
    while waiting and len(lines) < most:
        last = len(lines) == most - 1
        value, taken = "", 0
        for number, task in enumerate(waiting, start=1):
            longer = f"{value} ; {write(task)}" if value else write(task)
            rest = len(waiting) - number
            room = 200 - (len(f" ; et {rest} autres") if last and rest else 0)
            if value and len(longer) > room:
                break
            value, taken = _short(longer, room), number
        named, waiting = waiting[:taken], waiting[taken:]
        if last and waiting:
            value += f" ; et {len(waiting)} autre{'s' if len(waiting) > 1 else ''}"
        source = task_source(named[0]) if len(named) == 1 else TASKS_SOURCE
        fact = Fact(label=label, value=value, data_class="personal", source=source, measured=True)
        lines.append(_Line(fact, len(named) + (len(waiting) if last else 0)))
    return lines


def _today_lines(view: TodayView) -> tuple[list[TaskView], list[_Line]]:
    """Ce qui est a rendre ce jour-la, devoirs et examens d'abord, et les faits qui le nomment."""
    until = last_day_due(view)
    tasks = _studies_first(due_between(view, view.day, until))
    if until > view.day:  # apres minuit, pendant une nuit de travail : chacun avec sa date

        def dated(task: TaskView) -> str:
            day = task.due_on or until
            return f"{_short(task.title, 60)} ({french_date(day).rsplit(' ', 1)[0]})"

        return tasks, _grouped("Pour aujourd'hui", tasks, dated, most=2)
    label = f"Pour aujourd'hui, {french_date(view.day)}"
    return tasks, _grouped(label, tasks, lambda task: _short(task.title), most=2)


def _undated_lines(view: TodayView) -> tuple[int, list[_Line]]:
    """Devoirs et examens notes sans date (D-AP) : nommes, pour que leur date soit demandee. Rien
    d'autre ne les rappellerait."""
    tasks = without_date(view, STUDIES)
    return len(tasks), _grouped("Date à préciser", tasks, lambda t: _short(t.title, 60), most=1)


def _undated_count(number: int) -> str:
    plural = "s" if number > 1 else ""
    return f"{number} devoir{plural} ou examen{plural} sans date"


def _today_sentence(tasks: Sequence[TaskView]) -> str:
    """« Pour aujourd'hui : « Maths : DM 3 » et 2 autres. » ; vide s'il n'y a rien."""
    if not tasks:
        return ""
    more = len(tasks) - 1
    others = f" et {more} autre{'s' if more > 1 else ''}" if more else ""
    return _quoted_as_one(f"Pour aujourd'hui : « {_short(tasks[0].title, 50)} »{others}.")


def _fit(
    summary: Callable[[int], str],
    lines: Sequence[_Line],
    freshness: datetime,
    actions: Sequence[SuggestedAction] = (),
) -> SpecialistReport:
    """Le rapport le plus complet qui respecte le contrat : les faits sont pris dans l'ordre
    (le plus important d'abord) tant que le rapport tient ; il est partiel s'il en manque.
    `summary(n)` ecrit le resume quand `n` elements n'ont pas trouve de place."""
    for kept in range(min(len(lines), 10), -1, -1):
        dropped = sum(line.items for line in lines[kept:])
        try:
            return SpecialistReport(
                status="ok" if dropped == 0 else "partial",
                summary=summary(dropped),
                facts=[line.fact for line in lines[:kept]],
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


def _one_sentence(note: str) -> str:
    """« Il est trop tard ; demain, commence à 10 h. » : le contrat compte trois phrases."""
    first, *others = re.split(r"(?<=\.)\s+", _quoted_as_one(note).strip())
    parts = [first.rstrip("."), *(p[:1].lower() + p[1:].rstrip(".") for p in others)]
    return " ; ".join(parts) + "."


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
    # 1. A rendre aujourd'hui : avant tout, jamais derriere un plan qui deborde.
    due_today, lines = _today_lines(view)

    # 2. Ce qui est a rendre tres vite et ne tient plus : avant le plan, pour ne jamais etre coupe.
    advice: list[_Line] = []
    if view.warning is not None:
        lacking = _short(view.warning.removesuffix(ADVICE).rstrip(), 200)
        alert, advice = (
            [
                _Line(
                    Fact(
                        label=label,
                        value=value,
                        data_class="personal",
                        source=PLAN_SOURCE,
                        measured=False,
                    )
                )
            ]
            for label, value in (("Attention", lacking), ("Quoi faire", ADVICE))
        )
        lines += alert

    # Puis ceux dont la date manque : c'est peut-etre pour aujourd'hui.
    undated, unknown = _undated_lines(view)
    lines += unknown

    def dated(task: TaskView) -> str:
        return f"{_short(task.title, 50)} ({_when(task, day)})"

    # Puis les retards, nommes : places apres les heures, ils etaient les premiers coupes d'un
    # rapport plein, qui disait « 1 en retard » sans dire lequel. Une etape n'est pas dite en plus
    # de sa tache.
    due = {task.id: task.due_on for task in view.tasks.values()}
    late = [t for t in view.overdue if t.parent_id is None or due.get(t.parent_id) != t.due_on]
    lines += [*_grouped("En retard", _studies_first(late), dated, most=1), *advice]

    # 3. Les echeances proches, en un fait : un devoir ou un examen se prepare de plus loin.
    tomorrow = last_day_due(view) + timedelta(days=1)
    ahead = due_between(view, tomorrow, day + timedelta(days=STUDIES_DAYS))
    week = day + timedelta(days=UPCOMING_DAYS)
    soon = [t for t in ahead if t.owner_module == STUDIES or (t.due_on and t.due_on <= week)]

    lines += _grouped("Bientôt", _studies_first(soon), dated, most=1)
    lines += _all_day(view.agenda)
    facts: list[Fact] = []

    # 4. Le cadre : ce que l'utilisateur a dit de sa journee, ou ce que Lorakus propose.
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

    # 5. Le plan et l'agenda horaire, dans l'ordre du temps : si le rapport deborde, les heures
    # a annoncer restent. Un cours deja fini ne prend pas leur place : il passe a la fin.
    moments: list[tuple[datetime, Fact]] = []
    finished: list[Fact] = []
    for start, end, block in _sittings(plan.blocks):
        task = view.tasks[str(block.task_id)]
        rested = ", pauses comprises" if end != block.end else ""
        moments.append(
            (
                start,
                Fact(
                    label=f"{_hour(start, tz, day)} - {_hour(end, tz, day)}",
                    value=f"{_short(_doing(view, task))}{rested}",
                    data_class="personal",
                    source=PLAN_SOURCE,
                    measured=False,  # une proposition, pas un fait
                ),
            )
        )
    for entry in view.agenda:
        if entry.starts_at is None or entry.ends_at is None:
            continue
        shown = _agenda_fact(entry, entry.starts_at, entry.ends_at, tz, day)
        if entry.ends_at <= view.now:
            finished.append(shown)
        else:
            moments.append((entry.starts_at, shown))
    moments.sort(key=lambda pair: pair[0])
    facts.extend(fact for _, fact in moments)

    # 6. Les durees supposees, en un fait.
    assumed = [candidate.task for candidate in plan.unestimated]
    guessed = _grouped("Durée supposée (1 h)", assumed, lambda t: _short(t.title, 60), most=1)
    left = sum(item.minutes for item in plan.leftovers)

    def summary(dropped: int) -> str:
        if view.note is not None:  # Lorakus propose, ou dit pourquoi il ne propose rien
            opening = _short(_quoted_as_one(view.note), 220)
        elif frame is None or frame.off:
            opening = "Jour sans travail : rien n'est proposé."
        elif plan.blocks:
            opening = f"Plan proposé : {duration(plan.planned_minutes)} de travail."
        else:
            opening = "Rien à placer dans ta plage de travail."
        if view.tasks:
            # Une seule phrase : il en reste une pour les comptes.
            opening = f"{_today_sentence(due_today) or NOTHING_DUE} {_one_sentence(opening)}"
        counts: list[str] = []
        if late:
            counts.append(f"{len(late)} en retard")
        if undated:
            counts.append(_undated_count(undated))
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
    hours, ended = ([_Line(fact) for fact in group] for group in (facts, finished))
    return _fit(summary, [*lines, *hours, *guessed, *ended], view.now, actions)


def _all_day(agenda: Sequence[AgendaView]) -> list[_Line]:
    """Les evenements sans heure (un examen, un jour ferie) : un fait, avant le cadre."""
    titles = [_short(entry.title, 50) for entry in agenda if entry.starts_at is None]
    if not titles:
        return []
    more = len(titles) - ALL_DAY_NAMED
    rest = f" ; et {more} autre{'s' if more > 1 else ''}" if more > 0 else ""
    fact = Fact(
        label="Toute la journée",
        value=" ; ".join(titles[:ALL_DAY_NAMED]) + rest,
        data_class="personal",
        source=AGENDA_SOURCE,
        measured=True,
    )
    return [_Line(fact, len(titles))]


def _agenda_fact(
    entry: AgendaView, start: datetime, end: datetime, tz: ZoneInfo, day: date
) -> Fact:
    where = f" ({entry.location})" if entry.location else ""
    return Fact(
        label=f"{_hour(start, tz, day)} - {_hour(end, tz, day)}",
        value=_short(f"{entry.title}{where}"),
        data_class="personal",
        source=AGENDA_SOURCE,
        measured=True,
    )


# -------------------------------------------------------------- echeances
def deadlines_report(view: TodayView) -> SpecialistReport:
    """A rendre aujourd'hui, les devoirs et examens a venir (sans limite de date), les retards,
    puis les autres echeances des sept prochains jours."""
    day = view.day
    due_today, lines = _today_lines(view)
    tomorrow = last_day_due(view) + timedelta(days=1)
    later = due_between(view, tomorrow)
    studies = [task for task in later if task.owner_module == STUDIES]
    last = day + timedelta(days=UPCOMING_DAYS)
    others = [
        task
        for task in later
        if task.owner_module != STUDIES and task.due_on is not None and task.due_on <= last
    ]

    def dated(task: TaskView) -> str:
        size = task.estimate_minutes
        work = "" if size is None else f", {duration(size)} de travail"
        return f"{_short(task.title, 60)} ({_when(task, day)}{work})"

    undated, unknown = _undated_lines(view)
    lines = [
        *lines,
        *unknown,
        *_grouped("Devoirs et examens", studies, dated, most=3),
        *_grouped("En retard", view.overdue, dated, most=2),
        *_grouped("Autres échéances de la semaine", others, dated, most=2),
    ]
    week = len(due_today) + len(due_between(view, tomorrow, last))
    beyond = sum(1 for task in studies if task.due_on is not None and task.due_on > last)

    def summary(dropped: int) -> str:
        parts = [
            f"{week} échéance{'s' if week > 1 else ''} d'ici une semaine"
            if week
            else "Aucune échéance d'ici une semaine"
        ]
        if beyond:
            plural = "s" if beyond > 1 else ""
            parts.append(f"{beyond} devoir{plural} ou examen{plural} plus tard")
        if undated:
            parts.append(_undated_count(undated))
        parts.append(f"{len(view.overdue)} en retard" if view.overdue else "rien en retard")
        opening = _today_sentence(due_today)
        return f"{opening} {', '.join(parts)}.{_more(dropped)}".strip()

    return _fit(summary, lines, view.now)
