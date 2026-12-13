"""Outils du chat pour repondre aux rappels (PR 61, ADR 0044, D-M).

L'utilisateur repond a un rappel dans le chat comme il parle (« non je sors avec des potes »,
« je m'y mets a 22 h », « c'est rendu »). Le modele comprend la phrase et la traduit en
arguments d'une liste fermee ; le verdict (accepter le report ou insister) est calcule par
le Core (lorakus.core.signals.verdict, des regles, aucun modele) ; le modele le formule
ensuite, sans pouvoir le changer.

- `assistant.list_reminders` (read) : les rappels ouverts, leur urgence et l'heure limite
  pour commencer. Titres passes par inert() : ce sont des donnees.
- `assistant.answer_reminder` (button) : la reponse de l'utilisateur. Effet limite au
  rappel, comme les boutons de sa carte (vu, repousse) ; jamais la tache.
- `assistant.declare_presence` (button) : « je vais dormir », « je suis debout » (comme les
  boutons de Ma journee).
"""

import uuid
from datetime import date, datetime
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from lorakus.core.account.dates import day_and_time, duration, french_date, relative_day
from lorakus.core.account.service import user_timezone
from lorakus.core.presence.rules import Declared
from lorakus.core.presence.service import declare
from lorakus.core.signals.replies import (
    ReminderNotFoundError,
    TaskUrgency,
    answer,
    answerable,
    local_instant,
)
from lorakus.core.signals.verdict import Intent, latest_start
from lorakus.core.tools.spec import ToolCall, ToolError, ToolSpec
from lorakus_modules.assistant.prompts import inert

HOUR: Final = r"^([01]\d|2[0-3]):[0-5]\d$"
INTENTS: Final[dict[str, Intent]] = {
    "reporter": "postpone",
    "fait": "done",
    "commence": "started",
    "pas_possible": "cannot",
}
URGENCY: Final = {"normal": "normale", "high": "haute", "critical": "critique"}
# Ce que le modele doit dire, verdict par verdict (le code a decide ; lui formule).
SAY: Final[dict[str, str]] = {
    "postponed": "report accepté : d'accord, sans le contredire.",
    "cannot_postponed": "report accepté, mais l'échéance ne change pas : pour la déplacer ou "
    "y renoncer, c'est l'utilisateur qui le fait dans Ma journée ou la page du cours.",
    "no_deadline": "report accepté.",
    "cannot_no_deadline": "report accepté.",
    "no_time": "refusé : il n'a plus assez de temps libre avant l'échéance. Insiste, avec "
    "bienveillance, pour qu'il s'y mette maintenant.",
    "overdue": "refusé : la tâche est déjà en retard. Insiste pour qu'il s'y mette dès que "
    "possible.",
    "too_late": "refusé : commencer à cette heure ne laisserait pas assez de temps. Donne "
    "l'heure limite pour commencer.",
    "after_deadline": "refusé : ce serait après l'échéance. Donne l'heure limite pour commencer.",
    "done_unverified": "la tâche n'est PAS cochée : propose de la terminer (outil "
    "assistant.complete_task, une carte), ne dis pas qu'elle l'est.",
    "started": "noté : plus de relance pour ce rappel. Encourage-le.",
}


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reminder_id: uuid.UUID = Field(description="Identifiant donné par assistant.list_reminders.")
    intent: Literal["reporter", "fait", "commence", "pas_possible"] = Field(
        description="reporter : il le fera plus tard (« en rentrant », « à 22 h ») ; fait : "
        "il dit l'avoir fini ou rendu ; commence : il s'y est mis ; pas_possible : il dit "
        "qu'il ne peut pas ou ne veut pas, sans heure."
    )
    hour: str | None = Field(
        default=None,
        pattern=HOUR,
        description="HH:MM, l'heure de reprise qu'il a dite ; null s'il n'en a dit aucune "
        "(n'en invente jamais).",
    )
    day: Literal["aujourd_hui", "demain"] | None = Field(
        default=None, description="Le jour de cette heure, s'il l'a dit."
    )


class PresenceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["dormir", "debout"] = Field(
        description="dormir : il va se coucher maintenant ; debout : il est réveillé."
    )


def _clock(moment: datetime, tz: ZoneInfo, today: date) -> str:
    return day_and_time(moment.astimezone(tz), today)


def _facts(context: TaskUrgency, now: datetime) -> dict[str, Any]:
    urgency, tz = context.urgency, context.tz
    line: dict[str, Any] = {"urgence": URGENCY[urgency.level]}
    task = context.task
    if task is None or task.due_on is None or context.due_end is None:
        return line
    line["échéance"] = f"{french_date(task.due_on)} ({relative_day(task.due_on, context.today)})"
    if urgency.overdue:
        line["retard"] = True
    if urgency.minutes is not None:
        line["durée comptée"] = duration(urgency.minutes) + (
            " (supposée : aucune estimation)" if urgency.assumed else ""
        )
    if urgency.free_minutes is not None and not urgency.overdue:
        line["temps libre avant l'échéance"] = duration(max(urgency.free_minutes, 0))
    latest = latest_start(now, context.due_end, task.estimate_minutes, context.agenda)
    if latest is not None:
        line["commencer au plus tard"] = _clock(latest, tz, context.today)
    return line


async def _list(call: ToolCall, _: NoArgs) -> dict[str, Any]:
    now = call.ports.clock()
    reminders = await answerable(call.session, now)
    if not reminders:
        return {"rappels": [], "remarque": "Aucun rappel ouvert."}
    return {
        "rappels": [
            {
                "id": str(view.id),
                "titre": inert(view.title),
                "texte": inert(view.body),
                "notifié": view.notified,
                **_facts(view.context, now),
            }
            for view in reminders
        ]
    }


async def _answer(call: ToolCall, args: AnswerIn) -> dict[str, Any]:
    now = call.ports.clock()
    tz = await user_timezone(call.session)
    requested = local_instant(now, tz, args.hour, args.day)
    try:
        result = await answer(
            call.session,
            call.user_id,
            args.reminder_id,
            INTENTS[args.intent],
            requested,
            now,
            "chat",
        )
    except ReminderNotFoundError:
        raise ToolError("Ce rappel n'est plus ouvert : rien à répondre.") from None
    verdict, context = result.verdict, result.context
    today = context.today
    reply: dict[str, Any] = {
        "rappel": inert(result.title),
        "verdict": SAY[verdict.reason],
        "effet": "Rappel marqué vu : aucune notification ne suivra.",
        **_facts(context, now),
    }
    if verdict.snooze_until is not None:
        reply["effet"] += (
            f" Il revient dans Ma journée {_clock(verdict.snooze_until, context.tz, today)}."
        )
    if verdict.latest_start is not None and verdict.decision == "insist":
        reply["commencer au plus tard"] = _clock(verdict.latest_start, context.tz, today)
    if context.task is not None and verdict.decision == "confirm":
        reply["task_id"] = str(context.task.id)
    reply["consigne"] = (
        "Formule ce verdict en une ou deux phrases, en tutoyant. Ne le change pas, n'invente "
        "aucune heure, ne promets aucune nouvelle notification."
    )
    return reply


STATES: Final[dict[str, Declared]] = {"dormir": "asleep", "debout": "awake"}
PRESENCE_SAID: Final[dict[str, str]] = {
    "asleep": "Noté : il dort. Plus de notification jusqu'à son réveil, sauf urgence critique.",
    "awake": "Noté : il est debout. Les rappels peuvent de nouveau le notifier.",
}


async def _presence(call: ToolCall, args: PresenceIn) -> dict[str, Any]:
    state = STATES[args.state]
    await declare(call.session, call.user_id, state, "app", call.ports.clock())
    return {"message": PRESENCE_SAID[state]}


REMINDER_TOOLS: Final = [
    ToolSpec(
        "assistant.list_reminders",
        "Lit les rappels ouverts (cartes « À noter » : échéances proches, retards), avec leur "
        "urgence calculée et l'heure limite pour commencer. À lire avant de répondre quand "
        "l'utilisateur parle d'un rappel ou y répond.",
        "read",
        NoArgs,
        _list,
        activity="A regardé tes rappels",
    ),
    ToolSpec(
        "assistant.answer_reminder",
        "Enregistre la réponse de l'utilisateur à un rappel (« je le ferai en rentrant », "
        "« à 22 h », « je ne peux pas », « c'est fait », « je m'y suis mis »). Le verdict "
        "(report accepté ou refusé) est calculé par Lorakus et rendu ici : formule-le, ne le "
        "décide pas. Ne touche jamais la tâche elle-même.",
        "button",
        AnswerIn,
        _answer,
        activity="A noté ta réponse au rappel",
    ),
    ToolSpec(
        "assistant.declare_presence",
        "Enregistre que l'utilisateur va dormir maintenant (« bon je dors », « je vais me "
        "coucher ») ou qu'il est réveillé (« je suis debout »). Pas pour une intention future "
        "(« je dormirai tard ce soir »).",
        "button",
        PresenceIn,
        _presence,
        activity="A noté que tu dors ou que tu es debout",
    ),
]
