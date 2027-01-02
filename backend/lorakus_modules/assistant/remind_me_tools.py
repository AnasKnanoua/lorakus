"""Outils du chat « rappelle-moi de… » (PR 64a, ADR 0040 et 0044) : creer, deplacer, annuler.

Le modele donne le texte et les MOTS du moment (« demain », « 15:00 », « dans 20 minutes ») ;
l'instant est calcule et verifie par le Core (lorakus.core.reminders.when). La carte montre le
jour et la date absolue. Les arguments sont figes en date exacte avant la carte (`freeze`) :
« demain », confirme apres minuit, reste le jour affiche.

Heure absente ou deja passee : aucune carte. Le modele recoit la question a poser, jamais une
heure par defaut. La lecture des rappels a venir est dans `assistant.list_reminders`.
"""

import uuid
from datetime import date, datetime
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field

from lorakus.core.account.service import user_timezone
from lorakus.core.reminders import service as reminders
from lorakus.core.reminders.service import MAX_TEXT_CHARS, Reminder, ReminderError, spoken
from lorakus.core.reminders.when import Problem, Said, WhenError, exact, exact_moment, resolve
from lorakus.core.tools.spec import HourPassedError, Lasting, ToolCall, ToolError, ToolSpec

# Lu par le modele, et par l'utilisateur si l'appel vient de l'API.
PROBLEMS: Final[dict[Problem, str]] = {
    "no_hour": "Il manque l'heure. Demande « à quelle heure ? », une seule question courte, "
    "sans en proposer une toi-même.",
    "past": "Cette heure est déjà passée. Demande quel jour ou quelle heure, une seule question "
    "courte.",
    "bad_date": "Cette date n'existe pas. Demande laquelle, une seule question courte.",
    "too_far": "Un rappel se demande au plus un an à l'avance.",
}
TWICE: Final = (
    "Cette heure existe deux fois cette nuit-là (changement d'heure). Demande une autre heure, une "
    "seule question courte."
)


class SetIn(Said):
    text: str = Field(
        min_length=1,
        max_length=MAX_TEXT_CHARS,
        description="Ce qu'il faut lui rappeler, court, sans « rappelle-moi » ni la date "
        "(« Appeler le dentiste »).",
    )


class ReminderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reminder_id: uuid.UUID = Field(
        description="Identifiant donné par assistant.list_reminders, dans « à venir »."
    )


class MoveIn(Said):
    reminder_id: uuid.UUID = Field(
        description="Identifiant donné par assistant.list_reminders, dans « à venir »."
    )


async def _when(call: ToolCall, said: Said) -> datetime:
    try:
        return resolve(said, call.ports.clock(), await user_timezone(call.session))
    except WhenError as error:
        raise ToolError(PROBLEMS[error.problem]) from None


async def _spoken(call: ToolCall, moment: datetime) -> str:
    return spoken(moment, call.ports.clock(), await user_timezone(call.session))


async def _frozen(call: ToolCall, said: Said) -> Said:
    """L'instant dit, en date et heure exactes. La seule nuit ou une heure existe deux fois, la
    carte ne saurait pas dire laquelle : demander, plutot que notifier une heure trop tot."""
    tz, now = await user_timezone(call.session), call.ports.clock()
    moment = await _when(call, said)
    fixed = exact(moment, tz)
    try:
        same = resolve(fixed, now, tz) == moment
    except WhenError:
        same = False
    if not same:
        raise ToolError(TWICE)
    return fixed


async def _get(call: ToolCall, reminder_id: uuid.UUID) -> Reminder:
    try:
        return await reminders.get(call.session, reminder_id, call.ports.clock())
    except ReminderError as error:
        raise ToolError(str(error)) from None


# -------------------------------------------------------------------- creer
async def _freeze_set(call: ToolCall, args: SetIn) -> SetIn:
    fixed = await _frozen(call, args.said())
    return SetIn(text=args.text, **fixed.model_dump())


async def _set_summary(call: ToolCall, args: SetIn) -> str:
    moment = await _when(call, args.said())
    try:
        await reminders.check_new(call.session, args.text, moment, call.ports.clock())
    except ReminderError as error:
        raise ToolError(str(error)) from None
    return await _set_describe(call, args)


async def _set(call: ToolCall, args: SetIn) -> dict[str, Any]:
    moment = await _when(call, args.said())
    try:
        made = await reminders.add(
            call.session, call.user_id, args.text, moment, call.ports.clock(), "chat"
        )
    except ReminderError as error:
        raise ToolError(str(error)) from None
    return {"message": f"Rappel créé : {await _spoken(call, made.at)}.", "id": str(made.id)}


async def _set_describe(call: ToolCall, args: SetIn) -> str:
    """La carte, meme quand son heure est passee : ses arguments ont une date et une heure
    exactes (`_freeze_set`). « Deja passee » est dit par `_set_check`, une seule fois."""
    tz = await user_timezone(call.session)
    moment = exact_moment(args, tz)
    if moment is None:
        return f"Te rappeler : « {args.text} »"
    now = call.ports.clock()
    text = reminders.clean_text(args.text)
    card = f"Te rappeler : « {text} »\nQuand : {spoken(moment, now, tz)}"
    return card if await reminders.can_ring(call.session) else f"{card}\n{reminders.SILENT}"


async def _set_check(call: ToolCall, args: SetIn) -> None:
    """Un rappel dont l'heure est passee ne part jamais tout seul au clic (D-AR)."""
    moment = exact_moment(args, await user_timezone(call.session))
    if moment is None:
        raise ToolError("Cette carte n'est plus valable : redemande-la.")
    if moment <= call.ports.clock():
        raise HourPassedError("Cette heure est déjà passée.")
    try:
        await reminders.check_new(call.session, args.text, moment, call.ports.clock())
    except ReminderError as error:
        raise ToolError(str(error)) from None


def _set_again(args: SetIn, day: date, hour: str) -> SetIn:
    return SetIn(text=args.text, hour=hour, date=f"{day:%d/%m/%Y}")


# ----------------------------------------------------------------- deplacer
async def _freeze_move(call: ToolCall, args: MoveIn) -> MoveIn:
    """« plutôt à 16 h » garde le jour du rappel ; « plutôt lundi » garde son heure."""
    tz = await user_timezone(call.session)
    known = exact((await _get(call, args.reminder_id)).at, tz)
    said = args.said()
    if said.in_minutes is None:
        if said.hour is None and not said.has_day:
            raise ToolError(PROBLEMS["no_hour"])
        if said.hour is None:
            said = said.model_copy(update={"hour": known.hour})
        elif not said.has_day:
            said = said.model_copy(update={"date": known.date})
    fixed = await _frozen(call, said)
    return MoveIn(reminder_id=args.reminder_id, **fixed.model_dump())


async def _move_summary(call: ToolCall, args: MoveIn) -> str:
    known = await _get(call, args.reminder_id)
    moment = await _when(call, args.said())
    if moment == known.at:
        raise ToolError("Ce rappel est déjà à cette heure.")
    return (
        f"Changer l'heure du rappel : « {known.text} »\n"
        f"Avant : {await _spoken(call, known.at)}\n"
        f"Après : {await _spoken(call, moment)}"
    )


async def _move(call: ToolCall, args: MoveIn) -> dict[str, Any]:
    moment = await _when(call, args.said())
    try:
        made = await reminders.move(
            call.session, call.user_id, args.reminder_id, moment, call.ports.clock(), "chat"
        )
    except ReminderError as error:
        raise ToolError(str(error)) from None
    return {"message": f"Rappel déplacé : {await _spoken(call, made.at)}.", "id": str(made.id)}


# ------------------------------------------------------------------ annuler
async def _cancel_summary(call: ToolCall, args: ReminderIn) -> str:
    known = await _get(call, args.reminder_id)
    return f"Annuler le rappel : « {known.text} »\nPrévu : {await _spoken(call, known.at)}"


async def _cancel(call: ToolCall, args: ReminderIn) -> dict[str, Any]:
    try:
        await reminders.cancel(
            call.session, call.user_id, args.reminder_id, call.ports.clock(), "chat"
        )
    except ReminderError as error:
        raise ToolError(str(error)) from None
    return {"message": "Rappel annulé."}


REMIND_ME_TOOLS: Final = [
    ToolSpec(
        "assistant.set_reminder",
        "Propose un rappel : une notification à l'heure dite. À utiliser chaque fois que "
        "l'utilisateur demande qu'on lui rappelle quelque chose (« rappelle-moi de… », "
        "« préviens-moi à… ») : jamais une tâche ni une idée à la place. Donne les mots "
        "du moment tels quels, sans calculer de date : Lorakus la calcule et l'écrit "
        "sur la carte. Rien n'est créé tant que l'utilisateur ne l'a pas confirmée.",
        "write",
        SetIn,
        _set,
        summary=_set_summary,
        freeze=_freeze_set,
        lasting=Lasting(lambda args: args.text, _set_describe, _set_check, retime=_set_again),
    ),
    ToolSpec(
        "assistant.move_reminder",
        "Propose de changer l'heure ou le jour d'un rappel à venir. Donne seulement ce qui "
        "change : le reste est gardé. Une carte s'affiche : rien ne change tant que "
        "l'utilisateur ne l'a pas confirmée.",
        "write",
        MoveIn,
        _move,
        summary=_move_summary,
        freeze=_freeze_move,
    ),
    ToolSpec(
        "assistant.cancel_reminder",
        "Propose d'annuler un rappel à venir. Une carte s'affiche : rien ne change tant que "
        "l'utilisateur ne l'a pas confirmée.",
        "write",
        ReminderIn,
        _cancel,
        summary=_cancel_summary,
        alone=True,  # une suppression : jamais une ligne parmi d'autres (PR 64c)
    ),
]
