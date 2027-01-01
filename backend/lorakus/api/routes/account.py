"""Reglages du compte : /api/v1/account/... (PR 44, ADR 0018).

Qui repond dans le chat : « Mon Claude » ou la cle API (ADR 0047), et si chacun marche.

Le fuseau horaire : l'interface envoie le fuseau du navigateur et propose de le changer s'il
differe ; jamais de changement silencieux, car les travaux de nuit (sans navigateur) lisent ce
reglage. Et deux notifications a couper ici : le debut de chaque tache d'une journee acceptee
(D-AJ), et une chose a commencer pendant le temps libre (D-AK).
"""

from datetime import UTC, datetime
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.ai.router import ModelRouter
from lorakus.api.ai import get_ai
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
from lorakus.core.my_claude.service import Choice, MyClaude, choose, my_claude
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


MyClaudeState = Literal["connected", "untried", "limited", "reconnect", "down", "absent", "paused"]
KeyState = Literal["ready", "capped", "absent", "paused"]
# Tache dont la reponse est lue dans le chat (routing.toml).
CHAT_TASK = "chat"


class ChatAIOut(BaseModel):
    """answering : qui repond vraiment au prochain message, d'apres le dernier etat connu."""

    choice: Choice
    answering: Choice | None
    my_claude: MyClaudeState
    limited_until: datetime | None  # heure donnee par Anthropic, si elle est connue
    api_key: KeyState


class ChatAIIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choice: Choice


def _my_claude_state(state: MyClaude, now: datetime) -> MyClaudeState:
    if state.status == "ok":
        return "connected"
    if state.status == "limit":
        return "limited" if state.limited(now) else "untried"
    if state.status == "refused":
        return "reconnect"
    return "down" if state.status == "down" else "untried"


async def _chat_ai(user: CurrentUser, database: Database, ai: ModelRouter) -> ChatAIOut:
    async with database.transaction(user.id) as session:
        stored = await my_claude(session, user.id)
    overview = await ai.overview(user.id, CHAT_TASK)
    mine: MyClaudeState = _my_claude_state(stored, datetime.now(UTC))
    key: KeyState = "capped" if overview.capped else "ready"
    if overview.paused:
        mine = key = "paused"
    if not overview.subscription or not stored.allowed:
        mine = "absent"
    if not overview.metered:
        key = "absent"
    answering: Choice | None = "api_key" if key == "ready" else None
    if stored.choice == "my_claude" and mine in ("connected", "untried"):
        answering = "my_claude"
    return ChatAIOut(
        choice=stored.choice,
        answering=answering,
        my_claude=mine,
        limited_until=stored.closed_until if mine == "limited" else None,
        api_key=key,
    )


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


@router.get("/chat-ai")
async def read_chat_ai(
    user: User, database: Db, ai: Annotated[ModelRouter, Depends(get_ai)]
) -> ChatAIOut:
    """Rien ne part vers « Mon Claude » ici : son etat est celui du dernier message."""
    return await _chat_ai(user, database, ai)


@router.put("/chat-ai")
async def update_chat_ai(
    body: ChatAIIn,
    request: Request,
    user: User,
    database: Db,
    ai: Annotated[ModelRouter, Depends(get_ai)],
) -> ChatAIOut:
    async with database.transaction(user.id) as session:
        await choose(session, user.id, body.choice, client_ip(request))
    return await _chat_ai(user, database, ai)
