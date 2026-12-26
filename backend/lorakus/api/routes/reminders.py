"""Page « Rappels » : /api/v1/reminders (D-AF, ADR 0044).

- `GET` : les rappels demandes encore a venir (chat ou Telegram), et les rappels reguliers des
  modules, en lecture. Un rappel deja parti est une carte de Ma journee, pas ici.
- `PATCH /{id}` : une autre date et une autre heure, dans le fuseau du compte. Le rappel rendu a
  un NOUVEL identifiant (l'ancien est retire, un autre est emis).
- `DELETE /{id}` : annule ; ni carte, ni notification.

Rien ne se cree ici : un rappel se demande dans le chat ou a Telegram. Les phrases (`when`,
`next_when`, `notice`, `detail`) sont ecrites par le code et montrees telles quelles.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any, Final, cast
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from lorakus.api.auth import current_user
from lorakus.core.account.service import user_timezone
from lorakus.core.identity.service import CurrentUser
from lorakus.core.modules.registry import ModuleRegistry
from lorakus.core.reminders.recurring import RecurringReminder, recurring
from lorakus.core.reminders.service import (
    Reminder,
    ReminderError,
    ReminderGoneError,
    can_ring,
    cancel,
    move,
    spoken,
    upcoming,
)
from lorakus.core.reminders.when import HOUR, WhenError, on_day
from lorakus.db.database import Database

router = APIRouter(prefix="/v1/reminders", tags=["reminders"])

NOTICE: Final = (
    "Aucune notification n'est activée : ces rappels s'afficheront seulement dans Ma journée."
)
PAST: Final = "Cette heure est déjà passée."
TOO_FAR: Final = "Choisis une date dans l'année qui vient."
REFUSALS: Final[dict[int | str, dict[str, Any]]] = {
    404: {"description": "Deja parti, annule ou inconnu (phrase a montrer dans `detail`)."},
    422: {"description": "Heure refusee (phrase a montrer dans `detail`)."},
}


def get_now() -> datetime:
    """L'instant present ; remplace dans les tests pour fixer « maintenant »."""
    return datetime.now(UTC)


def get_database(request: Request) -> Database:
    return cast(Database, request.app.state.database)


def get_registry(request: Request) -> ModuleRegistry:
    return cast(ModuleRegistry, request.app.state.registry)


User = Annotated[CurrentUser, Depends(current_user)]
Db = Annotated[Database, Depends(get_database)]
Registry = Annotated[ModuleRegistry, Depends(get_registry)]
Now = Annotated[datetime, Depends(get_now)]


class UpcomingReminderOut(BaseModel):
    """`at` : quand il partira ou reviendra (« Plus tard » compris) ; `date` et `time`, la meme
    heure dans le fuseau du compte. `when` dit aussi s'il revient sans notification."""

    id: uuid.UUID
    text: str
    at: datetime
    date: date
    time: str
    when: str


class RecurringReminderOut(BaseModel):
    """En lecture : il se regle dans la page `url` de l'application."""

    key: str
    text: str
    when: str
    next_when: str | None
    url: str


class RemindersOut(BaseModel):
    upcoming: list[UpcomingReminderOut]
    recurring: list[RecurringReminderOut]
    notice: str | None


class ReminderMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    time: str = Field(pattern=HOUR)


def _out(reminder: Reminder, now: datetime, tz: ZoneInfo) -> UpcomingReminderOut:
    local, when = reminder.at.astimezone(tz), spoken(reminder.at, now, tz)
    return UpcomingReminderOut(
        id=reminder.id,
        text=reminder.text,
        at=reminder.at,
        date=local.date(),
        time=f"{local:%H:%M}",
        when=when if reminder.silent is None else f"{when}, sans notification",
    )


def _recurring(reminder: RecurringReminder, now: datetime, tz: ZoneInfo) -> RecurringReminderOut:
    return RecurringReminderOut(
        key=reminder.key,
        text=reminder.text,
        when=reminder.when,
        next_when=None if reminder.next_at is None else spoken(reminder.next_at, now, tz),
        url=reminder.url,
    )


def _refused(error: ReminderError) -> HTTPException:
    gone = isinstance(error, ReminderGoneError)
    code = status.HTTP_404_NOT_FOUND if gone else status.HTTP_422_UNPROCESSABLE_CONTENT
    return HTTPException(code, str(error))


@router.get("")
async def list_reminders(user: User, database: Db, registry: Registry, now: Now) -> RemindersOut:
    async with database.transaction(user.id) as session:
        tz = await user_timezone(session)
        return RemindersOut(
            upcoming=[_out(r, now, tz) for r in await upcoming(session, now)],
            recurring=[_recurring(r, now, tz) for r in await recurring(registry, session, now)],
            notice=None if await can_ring(session) else NOTICE,
        )


@router.patch("/{reminder_id}", responses=REFUSALS)
async def move_reminder(
    reminder_id: uuid.UUID, body: ReminderMoveIn, user: User, database: Db, now: Now
) -> UpcomingReminderOut:
    try:
        async with database.transaction(user.id) as session:
            tz = await user_timezone(session)
            moment = on_day(body.date, body.time, now, tz)
            moved = await move(session, user.id, reminder_id, moment, now, "page")
            return _out(moved, now, tz)
    except WhenError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, TOO_FAR if error.problem == "too_far" else PAST
        ) from None
    except ReminderError as error:
        raise _refused(error) from None


@router.delete(
    "/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT, responses={404: REFUSALS[404]}
)
async def cancel_reminder(reminder_id: uuid.UUID, user: User, database: Db, now: Now) -> Response:
    try:
        async with database.transaction(user.id) as session:
            await cancel(session, user.id, reminder_id, now, "page")
    except ReminderError as error:
        raise _refused(error) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
