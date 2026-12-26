"""Réglages du rappel quotidien de révision, et « Session faite ».

Tout s'execute dans la transaction de l'appelant, sous la RLS de l'utilisateur. Les fonctions
qui ecrivent verrouillent d'abord la ligne de réglages, comme le job du rappel : « Session
faite » et l'emission du rappel ne se croisent jamais.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import local_today
from lorakus.core.account.service import user_timezone
from lorakus.core.identity.crypto import FieldCipher
from lorakus.core.outbound.policy import InvalidUrlError, parse_public_url
from lorakus.core.signals.service import comes_back_at, emitted, live_keys, withdraw
from lorakus_modules.revision.models import RevisionSettings

MODULE: Final = "revision"
SIGNAL: Final = "revision.daily_session"
DEFAULT_TIME: Final = time(18, 0)
EVERY_DAY: Final = (1, 2, 3, 4, 5, 6, 7)


# La cle n'est demandee que s'il y a un lien a chiffrer ou a dechiffrer.
Vault = Callable[[], FieldCipher]


class RevisionError(ValueError):
    """Réglage refuse : le message est montre a l'utilisateur (jamais le lien lui-meme)."""


@dataclass(frozen=True)
class SettingsView:
    enabled: bool
    remind_at: time
    days: Sequence[int]
    url: str | None
    done_today: bool
    next_at: datetime | None  # prochain rappel prevu, ou None


def dedup_key(day: date) -> str:
    """Une cause par jour local : un seul rappel ce jour-la, meme si l'heure change."""
    return f"{SIGNAL}:{day.isoformat()}"


def check_url(raw: str) -> str:
    """Le lien de la page de révision, verifie par la regle des adresses du Core : https, un
    domaine public, ni identifiant ni caractere interdit. Rendu tel quel, ancre comprise :
    Lorakus ne le visite jamais, seul le navigateur de l'utilisateur l'ouvre."""
    url = raw.strip()
    try:
        parse_public_url(url)
    except InvalidUrlError as error:
        raise RevisionError(f"Lien refusé : {error}.") from None
    return "https://" + url[len("https://") :]


def _context(user_id: uuid.UUID) -> bytes:
    """Le chiffre ne vaut que pour CET utilisateur (copie inutilisable)."""
    return f"revision:{user_id}".encode()


def _open_url(row: RevisionSettings, vault: Vault) -> str | None:
    if row.url_ciphertext is None:
        return None
    try:
        return vault().decrypt(row.url_ciphertext, _context(row.user_id)).decode()
    except ValueError:  # cle changee : le lien est a saisir de nouveau, la page reste lisible
        return None


def due_at(row: RevisionSettings, day: date, tz: ZoneInfo) -> datetime | None:
    """L'instant du rappel de ce jour local ; None si ce jour n'en a pas."""
    if not row.enabled or day.isoweekday() not in row.days or row.last_done_on == day:
        return None
    due = datetime.combine(day, row.remind_at, tzinfo=tz).astimezone(UTC)
    # Reglage fait apres l'heure : rien aujourd'hui (jamais un rappel a une autre heure que
    # celle choisie). A la minute pres : « 15:00 » choisi a 15 h 00 min 20 s compte.
    if due < row.scheduled_at.replace(second=0, microsecond=0):
        return None
    return due


async def _locked(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> RevisionSettings:
    """La ligne de l'utilisateur, creee au besoin (rappel desactive), verrouillee."""
    await session.execute(
        insert(RevisionSettings)
        .values(
            user_id=user_id,
            enabled=False,
            remind_at=DEFAULT_TIME,
            days=list(EVERY_DAY),
            scheduled_at=now,
        )
        .on_conflict_do_nothing(index_elements=[RevisionSettings.user_id])
    )
    row = await locked_settings(session)
    if row is None:  # impossible : la ligne vient d'etre creee, ou existait
        raise RuntimeError("reglages introuvables")
    return row


async def locked_settings(session: AsyncSession) -> RevisionSettings | None:
    return await session.scalar(select(RevisionSettings).with_for_update())


async def next_at(session: AsyncSession, row: RevisionSettings, now: datetime) -> datetime | None:
    """Le prochain rappel prevu, celui du jour s'il est repousse ; None s'il n'y en a aucun."""
    tz = await user_timezone(session)
    today = local_today(now, tz)
    if (back := await comes_back_at(session, MODULE, dedup_key(today), now)) is not None:
        return back
    # Un rappel deja emis aujourd'hui (meme retire) n'aura pas de second. 8 jours : le meme
    # jour de la semaine suivante, si celui d'aujourd'hui est passe.
    first = 1 if await emitted(session, MODULE, dedup_key(today)) else 0
    upcoming = [due_at(row, today + timedelta(days=n), tz) for n in range(first, 8)]
    return next((due for due in upcoming if due is not None and due > now), None)


async def _view(
    session: AsyncSession, row: RevisionSettings, vault: Vault, now: datetime
) -> SettingsView:
    today = local_today(now, await user_timezone(session))
    return SettingsView(
        enabled=row.enabled,
        remind_at=row.remind_at,
        days=sorted(row.days),
        url=_open_url(row, vault),
        done_today=row.last_done_on == today,
        next_at=await next_at(session, row, now),
    )


async def read_settings(session: AsyncSession, vault: Vault, now: datetime) -> SettingsView:
    row = await session.scalar(select(RevisionSettings))
    if row is None:
        return SettingsView(False, DEFAULT_TIME, EVERY_DAY, None, False, None)
    return await _view(session, row, vault, now)


async def save_settings(
    session: AsyncSession,
    user_id: uuid.UUID,
    enabled: bool,
    remind_at: time,
    days: Sequence[int],
    url: str | None,
    vault: Vault,
    now: datetime,
) -> SettingsView:
    """Enregistre les réglages. Rappel arrete, ou jour retire : celui du jour disparait."""
    chosen = sorted(set(days))
    if not chosen or not set(chosen) <= set(EVERY_DAY):
        raise RevisionError("Choisis au moins un jour.")
    link = check_url(url) if url is not None and url.strip() else None
    if enabled and link is None:
        raise RevisionError("Ajoute le lien de ta page de révision pour activer le rappel.")
    row = await _locked(session, user_id, now)
    if (row.enabled, row.remind_at, sorted(row.days)) != (enabled, remind_at, chosen):
        row.scheduled_at = now
    row.enabled, row.remind_at, row.days = enabled, remind_at, chosen
    row.url_ciphertext = vault().encrypt(link.encode(), _context(user_id)) if link else None
    await session.flush()
    today = local_today(now, await user_timezone(session))
    if not enabled or today.isoweekday() not in chosen:
        await _withdraw_all(session, "reminder_off")
    return await _view(session, row, vault, now)


async def _withdraw_all(session: AsyncSession, reason: str) -> None:
    """Tout rappel encore vivant, pas seulement celui du jour : apres un changement de fuseau,
    celui qui reste peut porter la date de la veille ou du lendemain."""
    for key in await live_keys(session, MODULE, SIGNAL):
        await withdraw(session, MODULE, key, reason)


async def mark_done(
    session: AsyncSession, user_id: uuid.UUID, vault: Vault, now: datetime
) -> SettingsView:
    """« Session faite » : retire le rappel du jour, et empeche celui qui n'est pas parti."""
    row = await _locked(session, user_id, now)
    row.last_done_on = local_today(now, await user_timezone(session))
    await session.flush()
    await _withdraw_all(session, "session_done")
    return await _view(session, row, vault, now)
