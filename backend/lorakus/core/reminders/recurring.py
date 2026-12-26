"""Rappels reguliers des modules, en lecture (D-AF) : la page « Rappels » et le chat les citent.

    async def recurring(session: AsyncSession, now: datetime) -> list[RecurringReminder]

Le Core ne connait aucun module : celui qui rappelle regulierement le declare dans son manifeste
(`recurring_reminders`), et le Core l'appelle sous la RLS de l'utilisateur, seulement si le module
est actif. Rien n'est regle ici : chaque rappel dit sa page, dans l'application.

Les manifestes arrivent en parametre, jamais le registre : il connait les outils, donc le moteur
d'IA, interdit aux rappels (contrat import-linter).
"""

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.modules.manifest import ModuleManifest
from lorakus.core.modules.models import UserModule


@dataclass(frozen=True)
class RecurringReminder:
    """Textes ecrits par le code du module, montres tels quels."""

    key: str
    text: str
    when: str  # « tous les jours, à 18:00 »
    next_at: datetime | None  # UTC ; None : aucun de prevu
    url: str  # chemin de l'application, la ou il se regle


# Signature attendue de ModuleManifest.recurring_reminders (type libre dans le manifeste).
ReadRecurring = Callable[[AsyncSession, datetime], Awaitable[list[RecurringReminder]]]


async def recurring(
    manifests: Iterable[ModuleManifest], session: AsyncSession, now: datetime
) -> list[RecurringReminder]:
    """Ceux des modules actifs de l'utilisateur, dans l'ordre des modules."""
    readers: dict[str, ReadRecurring] = {
        m.id: m.recurring_reminders for m in manifests if m.recurring_reminders is not None
    }
    enabled = set(
        await session.scalars(
            select(UserModule.module_id).where(
                UserModule.enabled, UserModule.module_id.in_(readers)
            )
        )
    )
    return [
        reminder
        for module_id, read in readers.items()
        if module_id in enabled
        for reminder in await read(session, now)
    ]
