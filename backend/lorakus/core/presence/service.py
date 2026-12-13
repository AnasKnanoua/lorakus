"""Lecture de l'activite et des declarations, sous la RLS de l'utilisateur (ADR 0044).

Activite = le dernier passage dans l'application (`core_sessions.last_seen_at`, reecrit au
plus toutes les 5 minutes) et le dernier message au bot Telegram. Rien d'autre n'est garde :
pas d'historique, seulement les derniers instants.
"""

import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.identity.models import AuthSession
from lorakus.core.identity.service import audit
from lorakus.core.presence.models import PresenceRow
from lorakus.core.presence.rules import (
    CLOCK_TOLERANCE,
    Declaration,
    Declared,
    Presence,
    estimate,
)
from lorakus.core.telegram.models import TelegramLink

Source = Literal["app", "telegram"]


async def last_activity(session: AsyncSession, now: datetime) -> datetime | None:
    """Derniere activite observee (application ou Telegram) jusqu'a `now`, sans les
    declarations. Un instant au-dela de `now` (plus la tolerance d'horloge) ne compte pas, et
    ne doit pas masquer les autres : il est ecarte avant le maximum."""
    horizon = now + CLOCK_TOLERANCE
    web = await session.scalar(
        select(func.max(AuthSession.last_seen_at)).where(AuthSession.last_seen_at <= horizon)
    )
    telegram = await session.scalar(
        select(TelegramLink.last_message_at).where(TelegramLink.last_message_at <= horizon)
    )
    return max((moment for moment in (web, telegram) if moment), default=None)


async def declaration(session: AsyncSession) -> Declaration | None:
    row = await session.scalar(select(PresenceRow))
    if row is None or row.state not in ("asleep", "awake"):
        return None
    state: Declared = "asleep" if row.state == "asleep" else "awake"
    return Declaration(state, row.declared_at)


async def read_presence(session: AsyncSession, now: datetime) -> Presence:
    return estimate(now, await last_activity(session, now), await declaration(session))


async def declare(
    session: AsyncSession, user_id: uuid.UUID, state: Declared, source: Source, now: datetime
) -> Presence:
    """« Je vais dormir » ou « je suis debout » : remplace la declaration precedente."""
    await session.execute(
        insert(PresenceRow)
        .values(user_id=user_id, state=state, declared_at=now, source=source)
        .on_conflict_do_update(
            index_elements=[PresenceRow.user_id],
            set_={"state": state, "declared_at": now, "source": source},
        )
    )
    await audit(
        session, user_id, "presence.declare", "success", None, {"state": state, "source": source}
    )
    return await read_presence(session, now)
