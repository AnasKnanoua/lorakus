"""Le rappel quotidien de révision : des regles, sans modele de langage (D-M, D-V).

Un seul job (`revision.remind`, chaque minute) pour tous les utilisateurs qui ont le module
active ; chacun est traite sous sa propre RLS. Le signal est emis a l'heure due, jamais a
l'avance : « Session faite » et un changement de réglage comptent donc jusqu'au dernier
moment. La cle du signal est le jour local : jamais deux rappels le meme jour.

Le module ne notifie jamais lui-meme : la politique d'intervention du Core decide. Elle ne
fait pas attendre 24 h ce seul signal (policy.NO_CARD_DELAY, ADR 0044) ; le budget et le plafond
s'appliquent comme a tous.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import day_bounds, local_today
from lorakus.core.account.dates import french_date
from lorakus.core.account.service import user_timezone
from lorakus.core.jobs.port import JobContext, periodic
from lorakus.core.reminders.recurring import RecurringReminder
from lorakus.core.signals.service import Fact, SignalDraft, emit
from lorakus.db.database import Database
from lorakus_modules.revision.models import RevisionSettings
from lorakus_modules.revision.service import (
    MODULE,
    SIGNAL,
    dedup_key,
    due_at,
    locked_settings,
    next_at,
)

log = structlog.get_logger("lorakus.revision")

DAY_NAMES: Final = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
# Duree de vie minimale : regle a 23 h 59, le rappel expirerait a minuit, parfois avant le
# passage suivant de signals.dispatch (chaque minute lui aussi).
MIN_LIFETIME: Final = timedelta(minutes=10)
RULE: Final = (
    "Révisions : un seul rappel par jour choisi, à l'heure choisie, sauf si la session est "
    "déjà faite. La notification suit la carte sans attendre 24 h, mais "
    "jamais au-delà de trois notifications par jour."
)


def days_label(days: list[int]) -> str:
    if len(days) == len(DAY_NAMES):
        return "tous les jours"
    return ", ".join(DAY_NAMES[day - 1] for day in sorted(days))


async def read_recurring(session: AsyncSession, now: datetime) -> list[RecurringReminder]:
    """Le rappel quotidien, pour la page « Rappels » et le chat (manifeste :
    `recurring_reminders`) ; rien s'il est coupe. Jamais le lien de la page de révision."""
    row = await session.scalar(select(RevisionSettings).where(RevisionSettings.enabled))
    if row is None:
        return []
    return [
        RecurringReminder(
            key="revision.daily",
            text="Session de révision",
            when=f"{days_label(row.days)}, à {row.remind_at:%H:%M}",
            next_at=await next_at(session, row, now),
            url="/revisions",
        )
    ]


def draft(row: RevisionSettings, day: date, due: datetime, end_of_day: datetime) -> SignalDraft:
    """Le signal du jour ; textes fixes, et jamais le lien (ni ici ni dans les faits)."""
    return SignalDraft(
        name=SIGNAL,
        kind="scheduled",
        strength=0.5,
        data_class="personal",
        dedup_key=dedup_key(day),
        title="Ta session de révision de 5 minutes t'attend",
        body="Ouvre tes révisions, puis touche « Session faite ».",
        rule=RULE,
        url="/revisions",
        not_before=due,
        expires_at=max(end_of_day, due + MIN_LIFETIME),
        facts=(
            Fact("Jour", french_date(day), "Révisions"),
            Fact("Heure choisie", f"{row.remind_at:%H:%M}", "Révisions"),
            Fact("Jours choisis", days_label(row.days), "Révisions"),
            Fact("Session du jour", "pas encore faite", "Révisions"),
        ),
    )


async def remind(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> bool:
    """Emet le rappel du jour s'il est du ; True s'il est nouveau. Rejouer ne change rien."""
    row = await locked_settings(session)
    if row is None:
        return False
    tz = await user_timezone(session)
    today = local_today(now, tz)
    due = due_at(row, today, tz)
    if due is None or now < due:
        return False
    return await emit(session, user_id, MODULE, draft(row, today, due, day_bounds(today, tz)[1]))


async def remind_all(database: Database, now: datetime) -> dict[str, int]:
    """Tous les utilisateurs du module, chacun sous sa RLS ; un echec n'arrete pas les autres."""
    async with database.transaction(None) as session:
        users = list(
            await session.scalars(
                text("SELECT user_id FROM lorakus.core_users_with_module(:module)"),
                {"module": MODULE},
            )
        )
    totals = {"users": len(users), "emitted": 0, "crashed": 0}
    for user in users:
        try:
            async with database.transaction(user) as session:
                emitted = await remind(session, user, now)
        except Exception:
            log.exception("revision_remind_crashed")
            totals["crashed"] += 1
            continue
        totals["emitted"] += emitted
    return totals


@periodic("revision.remind", cron="* * * * *")
async def revision_remind(ctx: JobContext, payload: dict[str, Any]) -> None:
    totals = await remind_all(ctx.database, datetime.now(UTC))
    if totals["emitted"] or totals["crashed"]:
        log.info("revision_remind_round", **totals)
