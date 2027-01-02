"""Ce qu'une nouvelle date ou une nouvelle duree change aussi dans un module, dit sur la carte avant
le clic (D-AQ).

Le chat ne voit qu'une tache : c'est son module qui sait si c'est un examen, et combien de seances
suivront. Il le declare dans son manifeste (`task_effects`) ; le Core l'appelle sous la RLS de
l'utilisateur, module actif ou non, comme les evenements qui feront ce changement. Lecture seule.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.modules.registry import ModuleRegistry
from lorakus.core.planning.service import TaskView


@dataclass(frozen=True)
class TaskChange:
    """Ce que la carte propose ; None : ne change pas."""

    due_on: date | None = None
    minutes: int | None = None


# Signature attendue de ModuleManifest.task_effects (type libre dans le manifeste) : pour un
# `owner_ref` du module, aujourd'hui et le changement propose, les lignes a ajouter a la carte.
TaskEffects = Callable[[AsyncSession, str, date, TaskChange], Awaitable[list[str]]]


async def effects_of(
    session: AsyncSession,
    task: TaskView,
    today: date,
    change: TaskChange,
    registry: ModuleRegistry,
) -> list[str]:
    """Les lignes du module de cette tache ; aucune pour une tache personnelle ou une etape."""
    if task.owner_module is None or task.owner_ref is None:
        return []
    manifest = registry.get(task.owner_module)
    read: TaskEffects | None = manifest.task_effects if manifest is not None else None
    return [] if read is None else await read(session, task.owner_ref, today, change)
