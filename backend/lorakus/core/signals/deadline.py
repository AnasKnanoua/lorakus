"""Les rappels d'une tache dont l'echeance change (PR 64b, ADR 0044).

Un rappel « a rendre demain » ou « en retard » vaut pour UNE date. Des que l'echeance change,
il est retire dans la meme transaction que le changement : la veille du Sergent ne passe que
toutes les 10 minutes, et une notification de l'ancienne date pourrait partir entre-temps.

Seulement les tables des signaux ici (aucun service) : le planning l'appelle, alors que les
services des signaux lisent deja le planning.

L'annonce du debut d'une tache prevue (`core.planned_start`) et la proposition du temps libre
(`core.free_time`) ne sont pas concernees : elles valent pour maintenant, pas pour une echeance.
"""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import Text, cast, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.signals.models import STARTERS, InterventionRow, SignalRow

DEADLINE_MOVED = "deadline_moved"


async def retire_task_reminders(session: AsyncSession, task_id: uuid.UUID) -> int:
    """Retire tout rappel encore vivant de cette tache, promesse de « Plus tard » comprise.

    La cle de la cause est liberee : si l'utilisateur revient ensuite a l'ancienne date,
    elle donnera de nouveau un rappel (sinon `emit` la croirait deja traitee, et il n'aurait rien).
    """
    retired = await session.execute(
        update(SignalRow)
        .where(
            SignalRow.subject_ref == f"task:{task_id}",
            SignalRow.name.not_in(STARTERS),
            SignalRow.status.in_(("active", "done")),
        )
        .values(
            status="withdrawn",
            outcome=DEADLINE_MOVED,
            next_check_at=None,
            locked_until=None,
            dedup_key=SignalRow.dedup_key + ":moved:" + cast(SignalRow.id, Text),
        )
        .returning(SignalRow.id)
    )
    return len(retired.all())


async def shown_task_reminders(
    session: AsyncSession, task_id: uuid.UUID, now: datetime
) -> Sequence[SignalRow]:
    """Rappels de cette tache que l'utilisateur a deja vus ou qui lui sont annonces."""
    rows = await session.scalars(
        select(SignalRow)
        .join(
            InterventionRow,
            (InterventionRow.signal_id == SignalRow.id) & (InterventionRow.level == 1),
        )
        .where(
            SignalRow.subject_ref == f"task:{task_id}",
            SignalRow.name.not_in(STARTERS),
            SignalRow.status.in_(("active", "done")),
            SignalRow.closed_at.is_(None),
            SignalRow.expires_at > now,
        )
        .order_by(SignalRow.next_check_at, SignalRow.id)
    )
    return rows.all()
