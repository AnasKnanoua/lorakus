"""Cartes qui attendent 7 jours (D-AR, ADR 0040) : lecture, remplacement et effacement.

Une seule carte vivante par devoir : une nouvelle carte qui complete ou corrige une ancienne prend
sa place des sa creation (`replaced_by`). Creer une carte durable prend un verrou par provenance,
puis les cartes vivantes par identifiant croissant, et relit tout ensuite ; retirer une
provenance suit le meme ordre. Confirmer et refuser ne verrouillent que leur carte.
"""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

import structlog
from sqlalchemy import ColumnElement, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.tools.models import ToolConfirmation
from lorakus.db.database import Database

LASTING_TTL: Final = timedelta(days=7)
MAX_LASTING: Final = 100  # cartes durables en attente, par utilisateur
PAGE: Final = 15  # lignes montrees a la fois : autant que `decide` en accepte
log = structlog.get_logger("lorakus.tools")


@dataclass(frozen=True)
class WaitingLine:
    """Une ligne de la liste « a confirmer ». `problem` : pourquoi elle ne peut plus l'etre."""

    confirmation_id: uuid.UUID
    tool: str
    label: str
    summary: str
    created_at: datetime
    expires_at: datetime
    origin: str | None
    problem: str | None
    retimable: bool


@dataclass(frozen=True)
class WaitingList:
    lines: Sequence[WaitingLine]
    more: int  # celles qui ne sont pas montrees


def alive() -> tuple[ColumnElement[bool], ...]:
    """Ni decidee, ni expiree."""
    return (
        ToolConfirmation.used_at.is_(None),
        ToolConfirmation.cancelled_at.is_(None),
        ToolConfirmation.expires_at > func.now(),
    )


async def lock_origin(session: AsyncSession, user_id: uuid.UUID, origin: str | None) -> None:
    """Une creation a la fois par provenance, jusqu'a la fin de la transaction."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"tool_cards:{user_id}:{origin or ''}"},
    )


async def lock_alive(
    session: AsyncSession, tool: str, origin: str | None
) -> list[tuple[uuid.UUID, dict[str, Any]]]:
    """Les cartes vivantes de cet outil et de cette provenance, verrouillees ; les plus anciennes
    d'abord."""
    rows = await session.execute(
        select(ToolConfirmation.id, ToolConfirmation.arguments, ToolConfirmation.created_at)
        .where(
            ToolConfirmation.tool == tool,
            ToolConfirmation.origin.is_not_distinct_from(origin),
            *alive(),
        )
        .order_by(ToolConfirmation.id)
        .with_for_update()
    )
    found = sorted(rows, key=lambda row: (row.created_at, row.id))
    return [(row.id, dict(row.arguments)) for row in found]


async def overtaken(session: AsyncSession, tool: str, origin: str | None) -> set[uuid.UUID]:
    """Les cartes vivantes plus anciennes qu'une autre, d'ici, qu'il a deja decidee (ou laissee
    expirer) : « non, vendredi » parle peut-etre de celle-la."""
    here = (ToolConfirmation.tool == tool, ToolConfirmation.origin.is_not_distinct_from(origin))
    decided = (
        ToolConfirmation.used_at.is_not(None)
        | ToolConfirmation.cancelled_at.is_not(None)
        | (ToolConfirmation.expires_at <= func.now())
    )
    last = (
        select(func.max(ToolConfirmation.created_at))
        .where(*here, ToolConfirmation.replaced_by.is_(None), decided)
        .scalar_subquery()
    )
    found = await session.scalars(
        select(ToolConfirmation.id).where(*here, *alive(), ToolConfirmation.created_at < last)
    )
    return set(found)


async def replace(session: AsyncSession, old: uuid.UUID, new: uuid.UUID) -> None:
    """`new` existe deja. Arguments effaces dans la meme ecriture."""
    await session.execute(
        update(ToolConfirmation)
        .where(ToolConfirmation.id == old)
        .values(cancelled_at=func.now(), replaced_by=new, arguments={})
    )


async def count_alive(session: AsyncSession, tools: Collection[str]) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(ToolConfirmation)
            .where(ToolConfirmation.tool.in_(tools), *alive())
        )
        or 0
    )


async def retire_origin(session: AsyncSession, user_id: uuid.UUID, origin: str) -> None:
    """Source supprimee (ex. une conversation), dans la transaction de sa suppression : ses
    actions en attente sont annulees et les arguments de toutes ses confirmations effaces. Le
    reste (outil, issue) demeure."""
    await lock_origin(session, user_id, origin)
    of_origin = ToolConfirmation.origin == origin
    await session.execute(
        select(ToolConfirmation.id).where(of_origin).order_by(ToolConfirmation.id).with_for_update()
    )
    await session.execute(
        update(ToolConfirmation)
        .where(
            of_origin, ToolConfirmation.used_at.is_(None), ToolConfirmation.cancelled_at.is_(None)
        )
        .values(cancelled_at=func.now())
    )
    await session.execute(update(ToolConfirmation).where(of_origin).values(arguments={}))


async def erase_expired(database: Database) -> int:
    """Efface les arguments des cartes expirees depuis plus d'une heure, utilisateur par
    utilisateur. Un echec n'arrete pas les autres."""
    async with database.transaction(None) as session:
        users = list(
            await session.scalars(
                text("SELECT user_id FROM lorakus.core_users_with_expired_cards()")
            )
        )
    erased = 0
    for user in users:
        try:
            async with database.transaction(user) as session:
                # Une carte tenue ailleurs (sa conversation se supprime) attendra le tour suivant.
                free = (
                    select(ToolConfirmation.id)
                    .where(
                        ToolConfirmation.arguments != {},
                        ToolConfirmation.expires_at < func.now() - timedelta(hours=1),
                    )
                    .order_by(ToolConfirmation.id)
                    .with_for_update(skip_locked=True)
                )
                rows = await session.scalars(
                    update(ToolConfirmation)
                    .where(ToolConfirmation.id.in_(free))
                    .values(arguments={})
                    .returning(ToolConfirmation.id)
                )
                erased += len(rows.all())
        except Exception:
            log.exception("expired_cards_erase_crashed")
    return erased
