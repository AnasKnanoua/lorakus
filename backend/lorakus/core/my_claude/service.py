"""Qui fait repondre « Mon Claude » dans le chat, et dans quel etat il est (ADR 0047).

L'etat est en base, pas en memoire : on n'apprend qu'a la fin d'une reponse que l'usage payant a
commence. Un redemarrage de l'API qui l'oublierait ferait payer un message de plus.

L'abonnement est celui du proprietaire : un autre compte ne s'en sert jamais, quoi qu'il choisisse.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Literal, cast

from sqlalchemy import and_, case, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.ai.port import Exhausted
from lorakus.ai.router import Access, Closed, ClosedReason
from lorakus.core.identity.models import User
from lorakus.core.identity.service import audit
from lorakus.core.my_claude.models import MyClaudeRow
from lorakus.db.database import Database

Choice = Literal["my_claude", "api_key"]
Status = Literal["untried", "ok", "limit", "refused", "down"]

OWNER: Final = "owner"
# Limite sans heure de retour (ou une heure impossible) : un essai apres ce delai.
RETRY: Final = timedelta(minutes=30)
# Le meme delai quand l'usage payant a commence : chaque essai se paie. La duree de la plus courte
# fenetre de l'abonnement.
PAID_RETRY: Final = timedelta(hours=5)
# La plus longue fenetre d'un abonnement est d'une semaine : une heure plus lointaine est fausse.
LONGEST: Final = timedelta(days=8)


@dataclass(frozen=True)
class MyClaude:
    allowed: bool = False  # le compte du proprietaire
    choice: Choice = "my_claude"
    status: Status = "untried"
    closed_until: datetime | None = None
    status_at: datetime | None = None

    def limited(self, now: datetime) -> bool:
        """Ferme : avant l'heure donnee, sinon le temps d'un nouvel essai."""
        if self.status != "limit" or self.status_at is None:
            return False
        return now < (self.closed_until or self.status_at + RETRY)


async def my_claude(session: AsyncSession, user_id: uuid.UUID) -> MyClaude:
    row = (
        await session.execute(
            select(User.role, MyClaudeRow)
            .outerjoin(MyClaudeRow, MyClaudeRow.user_id == User.id)
            .where(User.id == user_id)
        )
    ).one_or_none()
    if row is None:
        return MyClaude()
    role, stored = cast(tuple[str, MyClaudeRow | None], tuple(row))
    if stored is None:
        return MyClaude(allowed=role == OWNER)
    return MyClaude(
        allowed=role == OWNER,
        choice=cast(Choice, stored.choice),
        status=cast(Status, stored.status),
        closed_until=stored.closed_until,
        status_at=stored.status_at,
    )


async def choose(
    session: AsyncSession, user_id: uuid.UUID, choice: Choice, ip: str | None = None
) -> None:
    """L'etat connu reste vrai. Il sera redit : le choix vient d'etre refait."""
    await session.execute(
        pg_insert(MyClaudeRow)
        .values(user_id=user_id, choice=choice)
        .on_conflict_do_update(
            index_elements=[MyClaudeRow.user_id], set_={"choice": choice, "announced": False}
        )
    )
    await audit(session, user_id, "account.chat_ai_update", "success", ip, {"choice": choice})


class MyClaudeGate:
    """Le choix et l'etat, pour le ModelRouter (port SubscriptionGate)."""

    def __init__(
        self, database: Database, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._db = database
        self._clock = clock

    async def access(self, user_id: uuid.UUID) -> Access:
        async with self._db.transaction(user_id) as session:
            state = await my_claude(session, user_id)
        if not state.allowed or state.choice != "my_claude":
            return Access(chosen=False)
        if state.limited(self._clock()):
            return Access(chosen=True, closed=Closed("limit", state.closed_until))
        known = state.status if state.status in ("refused", "down") else None
        return Access(chosen=True, trouble=known)

    async def answered(self, user_id: uuid.UUID, exhausted: Exhausted | None) -> None:
        if exhausted is not None:
            until = self._usable(exhausted.until) or self._clock() + PAID_RETRY
            await self._set(user_id, "limit", until)
        else:
            await self._set(user_id, "ok", None)

    async def failed(self, user_id: uuid.UUID, closed: Closed) -> None:
        until = self._usable(closed.until) if closed.reason == "limit" else None
        if until is None and closed.paid:
            until = self._clock() + PAID_RETRY
        await self._set(user_id, closed.reason, until)

    def _usable(self, until: datetime | None) -> datetime | None:
        """Une heure passee ou trop lointaine ne vaut rien."""
        now = self._clock()
        return until if until is not None and now < until <= now + LONGEST else None

    async def _set(self, user_id: uuid.UUID, status: Status, until: datetime | None) -> None:
        now = self._clock()
        same = and_(
            MyClaudeRow.status == status, MyClaudeRow.closed_until.is_not_distinct_from(until)
        )
        # Deux reponses peuvent finir ensemble : une limite en cours ne s'ouvre jamais plus tot.
        # Seule une limite qui ferme plus tard la remplace.
        later = (until or now + RETRY) if status == "limit" else now
        end = func.coalesce(MyClaudeRow.closed_until, MyClaudeRow.status_at + RETRY)
        async with self._db.transaction(user_id) as session:
            await session.execute(
                pg_insert(MyClaudeRow)
                .values(user_id=user_id, status=status, closed_until=until, status_at=now)
                .on_conflict_do_update(
                    index_elements=[MyClaudeRow.user_id],
                    set_={
                        "status": status,
                        "closed_until": until,
                        "status_at": now,
                        "announced": case((same, MyClaudeRow.announced), else_=False),
                    },
                    where=(MyClaudeRow.status != "limit") | (end <= later),
                )
            )

    async def announce(self, user_id: uuid.UUID) -> Closed | None:
        async with self._db.transaction(user_id) as session:
            row = (
                await session.execute(
                    update(MyClaudeRow)
                    .where(
                        MyClaudeRow.user_id == user_id,
                        MyClaudeRow.choice == "my_claude",
                        MyClaudeRow.status.in_(("limit", "refused", "down")),
                        MyClaudeRow.announced.is_(False),
                    )
                    .values(announced=True)
                    .returning(MyClaudeRow.status, MyClaudeRow.closed_until)
                )
            ).one_or_none()
        return None if row is None else Closed(cast(ClosedReason, row.status), row.closed_until)
