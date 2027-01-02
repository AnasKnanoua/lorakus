"""Rappels demandes par l'utilisateur (PR 64a, ADR 0044) : ajouter, lister, deplacer, annuler.

Un rappel est un signal du Core (`core.reminder`) dont la fenetre commence a l'heure dite :
aucune table ni aucun job de plus. La politique d'intervention fait le reste au passage de
`signals.dispatch` : la carte dans Ma journee, puis la notification dans la meme minute
(exceptions NOMMEES de policy.py), une seule fois par cause.

Annuler retire le signal ; deplacer le retire et en emet un autre. Le dispatch verrouille la
ligne et relit son etat : une annulation enregistree avant l'heure gagne toujours.

La cle dit d'ou vient la demande (`reminder:telegram:<id>`) : « annule », sur Telegram, ne vise
que ce qui a ete demande sur Telegram. Tout s'execute dans la transaction de l'appelant, sous la
RLS de l'utilisateur ; aucun modele de langage ici (contrat import-linter).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.dates import day_and_time, french_date
from lorakus.core.account.service import user_timezone
from lorakus.core.identity.service import audit
from lorakus.core.planning.service import InvalidTaskError, clean_line
from lorakus.core.signals.models import SignalRow
from lorakus.core.signals.policy import USER_REMINDER
from lorakus.core.signals.postpone import why_silent
from lorakus.core.signals.service import (
    Fact,
    SignalDraft,
    emit,
    list_devices,
    silent_return,
    withdraw,
)
from lorakus.core.telegram.service import notify_chat

MODULE: Final = "core"
MAX_TEXT_CHARS: Final = 120  # le texte est le titre de la notification
MAX_RAW_CHARS: Final = 5000  # au-dela d'un message Telegram (4096) : jamais atteint
MAX_PENDING: Final = 50
# La carte reste un jour ; au-dela, un rappel retenu (worker arrete, plafond) n'a plus de sens.
LIFETIME: Final = timedelta(hours=24)
SILENT: Final = (
    "Aucune notification n'est activée : il s'affichera seulement dans Ma journée (page "
    "Notifications pour l'activer)."
)
RULE: Final = (
    "Tu l'as demandé : la carte, puis une notification à l'heure que tu as dite, de jour comme "
    "de nuit, et une nouvelle si tu touches « Plus tard ». Jamais plus de dix "
    "notifications par jour, tous rappels confondus."
)

Source = Literal["chat", "telegram", "page"]
SOURCES: Final[dict[Source, str]] = {
    "chat": "Demandé dans le chat",
    "telegram": "Demandé à Telegram",
    "page": "Changé dans la page Rappels",
}


class ReminderError(ValueError):
    """Demande refusee ; le message est montre tel quel a l'utilisateur."""


class ReminderGoneError(ReminderError):
    """Le rappel n'est plus a venir : parti, annule, ou inconnu de cet utilisateur."""


@dataclass(frozen=True)
class Reminder:
    id: uuid.UUID
    text: str
    at: datetime  # UTC : quand il partira ou reviendra (« Plus tard » compris)
    silent: str | None = None  # repousse sans notification : pourquoi
    # Repousse par l'utilisateur : l'heure demandee. None sinon, meme si le plafond du jour l'a
    # retenu (ce n'est pas lui qui l'a repousse).
    postponed_from: datetime | None = None
    # Repousse un jour ou le plafond est atteint : sa carte revient a l'heure choisie, avant la
    # notification (`at`).
    card_at: datetime | None = None


def clean_text(text: str) -> str:
    """Le texte sur une ligne, sans caractere invisible, borne ; ReminderError s'il est vide."""
    try:
        line = clean_line(text, MAX_RAW_CHARS, "texte")
    except InvalidTaskError:
        raise ReminderError("Il manque ce qu'il faut te rappeler.") from None
    return line if len(line) <= MAX_TEXT_CHARS else line[: MAX_TEXT_CHARS - 1].rstrip() + "…"


def spoken(moment: datetime, now: datetime, tz: ZoneInfo) -> str:
    """« demain, samedi 26 décembre 2026, à 15:00 » : le jour relatif ET la date absolue."""
    local, today = moment.astimezone(tz), now.astimezone(tz).date()
    near = {0: "aujourd'hui", 1: "demain"}.get((local.date() - today).days)
    if near is None:
        return day_and_time(local, today)
    return f"{near}, {french_date(local.date())}, à {local:%H:%M}"


def _pending(now: datetime):
    """Pas encore partis : le dispatch n'a pas conclu. A l'heure dite passee de quelques
    secondes, un rappel que le worker n'a pas encore pris s'annule donc toujours. Ou repousses
    sans notification : sans eux, un rappel disparaitrait de partout jusqu'a son retour."""
    return (
        SignalRow.module == MODULE,
        SignalRow.name == USER_REMINDER,
        or_(SignalRow.status == "active", silent_return(now)),
        SignalRow.closed_at.is_(None),
        SignalRow.expires_at > now,
    )


async def upcoming(session: AsyncSession, now: datetime) -> list[Reminder]:
    """Les rappels a venir, le plus proche d'abord."""
    rows = await session.scalars(
        select(SignalRow)
        .where(*_pending(now))
        .order_by(
            func.greatest(SignalRow.not_before, SignalRow.next_check_at, SignalRow.snoozed_until),
            SignalRow.id,
        )
    )
    return [_view(row) for row in rows]


async def get(session: AsyncSession, reminder_id: uuid.UUID, now: datetime) -> Reminder:
    """Un rappel a venir ; ReminderError s'il est parti, annule ou inconnu."""
    return _view(await _row(session, reminder_id, now))


async def check_new(session: AsyncSession, text: str, at: datetime, now: datetime) -> str:
    """Ce qui empecherait d'ajouter ce rappel, verifie aussi avant de montrer une carte ; rend
    le texte nettoye."""
    line = clean_text(text)
    if at <= now:
        raise ReminderError("Cette heure est déjà passée.")
    pending = await upcoming(session, now)
    if any(r.at == at and r.text.casefold() == line.casefold() for r in pending):
        raise ReminderError("Ce rappel existe déjà, à la même heure.")
    if len(pending) >= MAX_PENDING:
        raise ReminderError(f"Tu as déjà {MAX_PENDING} rappels à venir : annules-en d'abord.")
    return line


async def add(
    session: AsyncSession,
    user_id: uuid.UUID,
    text: str,
    at: datetime,
    now: datetime,
    source: Source,
    request: str | None = None,
) -> Reminder:
    """Cree le rappel. `at` vient de when.resolve : jamais d'un modele de langage. `request`
    identifie la demande (numero du message Telegram) : relue apres un redemarrage du worker,
    « dans 20 minutes » ne donne pas un second rappel."""
    line = await check_new(session, text, at, now)
    key = f"reminder:{source}:{request or uuid.uuid4()}"
    if not await _emit(session, user_id, line, at, source, key):
        raise ReminderError("Cette demande a déjà été traitée.")
    await _audit(session, user_id, "reminder.add", source)
    row = await session.scalar(select(SignalRow).where(SignalRow.dedup_key == key))
    if row is None:  # impossible : la ligne vient d'etre ecrite
        raise RuntimeError("rappel non enregistre")
    return _view(row)


async def cancel(
    session: AsyncSession,
    user_id: uuid.UUID,
    reminder_id: uuid.UUID,
    now: datetime,
    source: Source,
) -> Reminder:
    """Annule un rappel a venir : ni carte, ni notification."""
    row = await _row(session, reminder_id, now, lock=True)
    gone = _view(row)  # avant le retrait, qui efface l'heure
    await withdraw(session, MODULE, row.dedup_key, "cancelled")
    await _audit(session, user_id, "reminder.cancel", source)
    return gone


async def move(
    session: AsyncSession,
    user_id: uuid.UUID,
    reminder_id: uuid.UUID,
    at: datetime,
    now: datetime,
    source: Source,
) -> Reminder:
    """Change l'heure : l'ancien rappel est retire, un autre prend sa place, avec un autre
    identifiant. Une heure refusee laisse tout en l'etat : la transaction est annulee."""
    row = await _row(session, reminder_id, now, lock=True)
    await withdraw(session, MODULE, row.dedup_key, "moved")
    return await add(session, user_id, row.title, at, now, source)


async def can_ring(session: AsyncSession) -> bool:
    """Un appareil abonne, ou les rappels acceptes sur Telegram. Sinon le rappel ne sera qu'une
    carte dans Ma journee, et il faut le dire en le creant."""
    return bool(await list_devices(session)) or await notify_chat(session) is not None


async def last_from_telegram(session: AsyncSession, now: datetime) -> Reminder | None:
    """Le dernier rappel demande sur Telegram et encore a venir (« annule »)."""
    row = await session.scalar(
        select(SignalRow)
        .where(*_pending(now), SignalRow.dedup_key.startswith("reminder:telegram:"))
        .order_by(SignalRow.created_at.desc(), SignalRow.id)
        .limit(1)
    )
    return None if row is None else _view(row)


def _view(row: SignalRow) -> Reminder:
    at = max(m for m in (row.not_before, row.next_check_at, row.snoozed_until) if m is not None)
    silent = why_silent(row.outcome) if row.status == "done" else None
    if not row.postponements:
        return Reminder(row.id, row.title, at, silent)
    card_at = row.snoozed_until if row.snoozed_until != at else None
    return Reminder(row.id, row.title, at, silent, row.not_before, card_at)


async def _row(
    session: AsyncSession, reminder_id: uuid.UUID, now: datetime, *, lock: bool = False
) -> SignalRow:
    query = select(SignalRow).where(SignalRow.id == reminder_id, *_pending(now))
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise ReminderGoneError("Ce rappel n'est plus à venir : il est déjà parti ou a été annulé.")
    return row


async def _emit(
    session: AsyncSession, user_id: uuid.UUID, line: str, at: datetime, source: Source, key: str
) -> bool:
    tz = await user_timezone(session)
    local = at.astimezone(tz)
    when = f"{french_date(local.date())} à {local:%H:%M}"
    return await emit(
        session,
        user_id,
        MODULE,
        SignalDraft(
            name=USER_REMINDER,
            kind="scheduled",
            strength=1.0,
            data_class="personal",
            dedup_key=key,
            title=line,
            body=f"Tu m'as demandé de te le rappeler {when}.",
            rule=RULE,
            url="/today",
            not_before=at,
            expires_at=at + LIFETIME,
            facts=(
                Fact(
                    "Heure choisie", f"{french_date(local.date())} à {local:%H:%M}", SOURCES[source]
                ),
            ),
        ),
    )


async def _audit(session: AsyncSession, user_id: uuid.UUID, action: str, source: Source) -> None:
    """Au journal : l'action et sa provenance, jamais le texte ni l'heure."""
    await audit(session, user_id, action, "success", None, {"source": source})
