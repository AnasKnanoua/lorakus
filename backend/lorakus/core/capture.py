"""Capture rapide (P5, scenario 5) : un texte venu du bot Telegram ou du bouton de capture de
l'application (PR 62), range par le module qui le declare dans son manifeste (`capture`), la
boite a idees de `projects` aujourd'hui.

Le Core recoit le message, retrouve l'utilisateur et appelle la capture du module, sous la RLS
de cet utilisateur ; il ne connait pas le module (aucun import). Le module rend la phrase de
confirmation, ou leve CaptureRefusedError avec la raison lisible (boite pleine, doublon...).

Le texte capture est une donnee externe : le module l'enregistre avec sa provenance et le
presente toujours au modele a travers inert() (ADR 0042, PR 54).
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.modules.models import UserModule
from lorakus.core.modules.registry import ModuleRegistry

Channel = Literal["telegram", "app"]

NO_BOX: Final = "La boîte à idées est désactivée (module Projets) : rien n'a été noté."


@dataclass(frozen=True)
class CaptureRequest:
    session: AsyncSession  # transaction de l'utilisateur (RLS)
    user_id: uuid.UUID
    text: str
    channel: Channel  # bot Telegram, ou bouton de capture de l'application


class CaptureRefusedError(Exception):
    """Capture refusee ; le message est montre tel quel a l'utilisateur."""


# Signature attendue de ModuleManifest.capture (type libre dans le manifeste) : la phrase de
# confirmation montree a l'utilisateur.
Capture = Callable[[CaptureRequest], Awaitable[str]]


@dataclass(frozen=True)
class CaptureOutcome:
    """Issue d'une capture : rangee, refusee par le module, ou aucun module pour la ranger."""

    kind: Literal["captured", "refused", "unavailable"]
    message: str  # montre tel quel a l'utilisateur


async def capture_text(
    session: AsyncSession,
    registry: ModuleRegistry,
    user_id: uuid.UUID,
    text: str,
    channel: Channel,
) -> CaptureOutcome:
    """Range `text` par le module de capture, s'il existe et si l'utilisateur l'a active.

    `session` est la transaction de l'utilisateur (RLS). Un refus arrive avant toute ecriture
    du module : le reste de la transaction de l'appelant n'est pas touche.
    """
    manifest = registry.capturing()
    capture: Capture | None = manifest.capture if manifest is not None else None
    if manifest is None or capture is None:
        return CaptureOutcome("unavailable", NO_BOX)
    enabled = await session.scalar(
        select(UserModule.enabled).where(UserModule.module_id == manifest.id)
    )
    if not enabled:
        return CaptureOutcome("unavailable", NO_BOX)
    try:
        message = await capture(CaptureRequest(session, user_id, text, channel))
    except CaptureRefusedError as refused:
        return CaptureOutcome("refused", str(refused))
    return CaptureOutcome("captured", message)
