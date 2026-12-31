"""Reglages du compte : /api/v1/account/... (PR 44, ADR 0018).

Le fuseau horaire : l'interface envoie le fuseau du navigateur et propose de le changer s'il
differe ; jamais de changement silencieux, car les travaux de nuit (sans navigateur) lisent ce
reglage. Et deux notifications a couper ici : le debut de chaque tache d'une journee acceptee
(D-AJ), et une chose a commencer pendant le temps libre (D-AK).
"""

from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.api.auth import client_ip, current_user
from lorakus.core.account.clock import DEFAULT_TIMEZONE, MAX_TZ_CHARS, InvalidTimezoneError
from lorakus.core.account.service import (
    free_time_invites,
    planned_starts,
    set_free_time_invites,
    set_planned_starts,
    set_timezone,
    timezone_name,
)
from lorakus.core.identity.service import CurrentUser
from lorakus.db.database import Database

router = APIRouter(prefix="/v1/account", tags=["compte"])


def get_database(request: Request) -> Database:
    return cast(Database, request.app.state.database)


User = Annotated[CurrentUser, Depends(current_user)]
Db = Annotated[Database, Depends(get_database)]


class AccountSettingsOut(BaseModel):
    timezone: str
    default_timezone: str
    planned_starts: bool  # notification au debut de chaque tache d'une journee acceptee
    free_time_invites: bool  # sans journee acceptee : une chose a commencer, du temps libre


class TimezoneIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timezone: str = Field(min_length=1, max_length=MAX_TZ_CHARS)


class SwitchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


async def _settings(session: AsyncSession) -> AccountSettingsOut:
    return AccountSettingsOut(
        timezone=await timezone_name(session),
        default_timezone=DEFAULT_TIMEZONE,
        planned_starts=await planned_starts(session),
        free_time_invites=await free_time_invites(session),
    )


@router.get("/settings")
async def read_settings(user: User, database: Db) -> AccountSettingsOut:
    async with database.transaction(user.id) as session:
        return await _settings(session)


@router.put("/timezone")
async def update_timezone(
    body: TimezoneIn, request: Request, user: User, database: Db
) -> AccountSettingsOut:
    try:
        async with database.transaction(user.id) as session:
            await set_timezone(session, user.id, body.timezone, client_ip(request))
            return await _settings(session)
    except InvalidTimezoneError:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Fuseau horaire inconnu."
        ) from None


@router.put("/planned-starts")
async def update_planned_starts(
    body: SwitchIn, request: Request, user: User, database: Db
) -> AccountSettingsOut:
    """Les annonces deja pretes sont relues a leur heure : coupe, aucune ne part ; remis, celles
    dont l'heure est passee ne repartent pas."""
    async with database.transaction(user.id) as session:
        await set_planned_starts(session, user.id, body.enabled, client_ip(request))
        return await _settings(session)


@router.put("/free-time-invites")
async def update_free_time_invites(
    body: SwitchIn, request: Request, user: User, database: Db
) -> AccountSettingsOut:
    """Relu au moment d'envoyer : coupe, plus rien ne part, une heure deja annoncee comprise."""
    async with database.transaction(user.id) as session:
        await set_free_time_invites(session, user.id, body.enabled, client_ip(request))
        return await _settings(session)
