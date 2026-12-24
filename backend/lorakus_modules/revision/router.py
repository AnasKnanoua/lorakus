"""Routes du module Révisions, montees sous /api/v1/revision.

Le Core ajoute la verification de session et d'activation du module. Le jour et l'heure sont
lus dans le fuseau du compte, avec l'horloge `get_now` (remplacable en test).
"""

from collections.abc import Callable
from datetime import UTC, datetime, time
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from lorakus.api.auth import current_user
from lorakus.api.connectors import get_connector_cipher
from lorakus.core.identity.crypto import FieldCipher
from lorakus.core.identity.service import CurrentUser
from lorakus.core.outbound.policy import MAX_URL_CHARS
from lorakus.db.database import Database
from lorakus_modules.revision.service import (
    RevisionError,
    SettingsView,
    mark_done,
    read_settings,
    save_settings,
)

router = APIRouter()
User = Annotated[CurrentUser, Depends(current_user)]


def get_now() -> datetime:
    """L'instant de la requete (remplacable en test)."""
    return datetime.now(UTC)


Now = Annotated[datetime, Depends(get_now)]


def _database(request: Request) -> Database:
    return cast(Database, request.app.state.database)


def _vault(request: Request) -> Callable[[], FieldCipher]:
    return lambda: get_connector_cipher(request)


class RevisionSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    remind_at: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    # Jours de la semaine ISO : 1 (lundi) a 7 (dimanche).
    days: list[Annotated[int, Field(ge=1, le=7)]] = Field(min_length=1, max_length=7)
    url: str | None = Field(default=None, max_length=MAX_URL_CHARS)


class RevisionSettingsOut(BaseModel):
    enabled: bool
    remind_at: str
    days: list[int]
    url: str | None
    done_today: bool
    next_at: datetime | None


def _out(view: SettingsView) -> RevisionSettingsOut:
    return RevisionSettingsOut(
        enabled=view.enabled,
        remind_at=f"{view.remind_at:%H:%M}",
        days=list(view.days),
        url=view.url,
        done_today=view.done_today,
        next_at=view.next_at,
    )


@router.get("/settings")
async def get_settings(request: Request, user: User, now: Now) -> RevisionSettingsOut:
    async with _database(request).transaction(user.id) as session:
        return _out(await read_settings(session, _vault(request), now))


@router.put("/settings")
async def put_settings(
    body: RevisionSettingsIn, request: Request, user: User, now: Now
) -> RevisionSettingsOut:
    try:
        async with _database(request).transaction(user.id) as session:
            view = await save_settings(
                session,
                user.id,
                body.enabled,
                time.fromisoformat(body.remind_at),
                body.days,
                body.url,
                _vault(request),
                now,
            )
    except RevisionError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    return _out(view)


@router.post("/done")
async def session_done(request: Request, user: User, now: Now) -> RevisionSettingsOut:
    """« Session faite » : plus de rappel ni de notification aujourd'hui."""
    async with _database(request).transaction(user.id) as session:
        return _out(await mark_done(session, user.id, _vault(request), now))
