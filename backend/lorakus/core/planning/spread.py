"""Etapes reparties jusqu'a une echeance (D-AQ, ADR 0018) : les seances de revision d'un examen.

Des fonctions pures : aucune base, aucun LLM, aucune horloge cachee. Rien n'est range dans un
calendrier : chaque lecture recompte ce qui devrait deja etre fait ce jour-la, et n'en propose que
ce qui manque. Une seance manquee n'est donc jamais « en retard », elle reste a faire.

- **Jours vises** (`slots`) : une etape tous les deux jours quand le temps le permet, la derniere
  toujours la veille. Moins de temps : plus serre, puis plusieurs le meme jour, surtout a la fin.
- **Part du jour** (`share`) : les etapes visees jusqu'a ce jour, moins celles deja faites ; au
  plus le reste divise par les jours qui restent, pour qu'un retard se rattrape sans une journee
  entiere de revision. Faite en avance, une etape retire la suivante de son jour, jamais la
  derniere.
- **Le jour meme** : une etape au plus, pour relire. Apres : plus rien.
"""

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Final

from lorakus.core.planning.service import MAX_SUBTASKS, TaskView

DAYS_PER_STEP: Final = 2


def _up(amount: int, by: int) -> int:
    return -(-amount // by)


def first_day(due: date, total: int, done: int, today: date) -> date:
    """Le premier jour de la repartition : deux jours par etape avant l'echeance. Trop tard pour
    cela, le reste se partage les jours qui restent, comme si le fait l'avait ete a temps."""
    days = max((due - today).days, 0)
    left = total - done
    span = DAYS_PER_STEP * total
    return due - timedelta(days=span if left <= 0 else min(span, _up(total * days, left)))


def slots(first: date, due: date, total: int) -> list[date]:
    """Le jour vise de chaque etape, dans l'ordre ; la derniere la veille de `due`."""
    days = max((due - first).days, 0)
    eve = due - timedelta(days=1)
    return [eve - timedelta(days=(total - n) * days // total) for n in range(1, total + 1)]


def share(first: date, due: date | None, total: int, done: int, day: date) -> int:
    """Combien d'etapes proposer le jour `day`."""
    left = total - done
    if due is None or left <= 0 or day > due:
        return 0
    if day == due:
        return 1
    wanted = sum(slot <= day for slot in slots(first, due, total)) - done
    return max(0, min(wanted, _up(left, (due - day).days)))


def share_of(task: TaskView, day: date | None) -> int | None:
    """La part du jour de cette tache ; None : elle ne se repartit pas. `day` None : aucun jour en
    vue, seulement la prochaine etape."""
    if task.spread_from is None or task.subtasks == 0:
        return None
    if day is None:
        return min(task.open_subtasks, 1)
    done = task.subtasks - task.open_subtasks
    return share(task.spread_from, task.due_on, task.subtasks, done, day)


def next_day(task: TaskView, today: date) -> date | None:
    """Le jour de la prochaine etape a proposer, des aujourd'hui ; None : aucune."""
    if task.spread_from is None or task.due_on is None:
        return None
    days = (today + timedelta(days=n) for n in range((task.due_on - today).days + 1))
    return next((day for day in days if share_of(task, day)), None)


def steps_for(task: TaskView, steps: Sequence[TaskView], day: date | None) -> list[TaskView]:
    """Parmi les etapes ouvertes de `task`, celles de ce jour ; toutes si elle ne se repartit pas.
    Une etape a qui l'utilisateur a donne sa propre date la garde."""
    part = share_of(task, day)
    if part is None:
        return list(steps)
    last = MAX_SUBTASKS + 1  # une etape sans rang : a la fin
    ordered = sorted(steps, key=lambda s: (s.step_number or last, s.created_at, str(s.id)))
    return [s for s in ordered if s.due_on is not None] + [s for s in ordered if s.due_on is None][
        :part
    ]
