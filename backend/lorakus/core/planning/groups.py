"""Le cours ou le projet d'une tache, pour la montrer avec son nom et sa couleur (D-AC).

Le Core ne connait que `owner_module` et `owner_ref` : c'est le module qui sait a quel cours ou
projet appartient sa tache. Il le declare dans son manifeste (`task_groups`) ; le Core l'appelle
sous la RLS de l'utilisateur, et seulement si le module est actif. Lecture seule.
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.modules.models import UserModule
from lorakus.core.modules.registry import ModuleRegistry
from lorakus.core.planning.service import TaskView


@dataclass(frozen=True)
class TaskGroup:
    id: uuid.UUID
    name: str
    done: bool = False  # termine : rouvrir une de ses taches le remet en cours


# Signature attendue de ModuleManifest.task_groups (type libre dans le manifeste) : pour des
# `owner_ref` du module, leur groupe ; une reference inconnue est absente du resultat.
TaskGroups = Callable[[AsyncSession, Sequence[str]], Awaitable[Mapping[str, TaskGroup]]]


async def groups_of(
    session: AsyncSession, tasks: Mapping[str, TaskView], registry: ModuleRegistry
) -> dict[uuid.UUID, TaskGroup]:
    """Le groupe de chaque tache qui en a un ; une etape a celui de sa tache, si elle est dans
    `tasks` (MAX_LIST en laisse de cote au-dela de 200)."""
    refs: dict[str, set[str]] = {}
    for task in tasks.values():
        if task.owner_module is not None and task.owner_ref is not None:
            refs.setdefault(task.owner_module, set()).add(task.owner_ref)
    enabled = await session.scalars(
        select(UserModule.module_id).where(UserModule.enabled, UserModule.module_id.in_(refs))
    )
    found: dict[tuple[str, str], TaskGroup] = {}
    for module_id in enabled.all():
        manifest = registry.get(module_id)
        read: TaskGroups | None = manifest.task_groups if manifest is not None else None
        if read is not None:
            for ref, group in (await read(session, sorted(refs[module_id]))).items():
                found[module_id, ref] = group
    groups: dict[uuid.UUID, TaskGroup] = {}
    for task in tasks.values():
        owner = task if task.parent_id is None else tasks.get(str(task.parent_id), task)
        group = found.get((owner.owner_module or "", owner.owner_ref or ""))
        if group is not None:
            groups[task.id] = group
    return groups
