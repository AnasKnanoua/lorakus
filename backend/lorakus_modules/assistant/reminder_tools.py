"""Outils du chat pour repondre aux rappels (PR 61, ADR 0044, D-M).

L'utilisateur repond a un rappel dans le chat comme il parle (« non je sors avec des potes »,
« je m'y mets a 22 h », « c'est rendu »). Le modele comprend la phrase et la traduit en
arguments d'une liste fermee ; le verdict (accepter le report ou insister) est calcule par
le Core (lorakus.core.signals.verdict, des regles, aucun modele) ; le modele le formule
ensuite, sans pouvoir le changer.

- `assistant.list_reminders` (read) : les rappels ouverts, leur urgence et l'heure limite
  pour commencer ; et ceux que l'utilisateur a demandes et qui partiront plus tard (PR 64a,
  remind_me_tools.py). Titres passes par inert() : ce sont des donnees.
- `assistant.answer_reminder` (button) : la reponse de l'utilisateur. Effet limite au
  rappel, comme les boutons de sa carte (vu, repousse) ; jamais la tache.
"""

import json
import uuid
from datetime import date, datetime
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from lorakus.core.account.clock import local_instant
from lorakus.core.account.dates import day_and_time, duration, french_date, relative_day
from lorakus.core.account.service import user_timezone
from lorakus.core.reminders.service import spoken, upcoming
from lorakus.core.signals.postpone import TaskUrgency, describe
from lorakus.core.signals.replies import (
    ReminderNotFoundError,
    ReminderView,
    answer,
    answerable,
)
from lorakus.core.signals.verdict import Intent, latest_start
from lorakus.core.tools.spec import MAX_RESULT_CHARS, ToolCall, ToolError, ToolSpec
from lorakus_modules.assistant.prompts import inert

# Rappels a venir montres au modele : 10 au plus, et tant que le resultat reste sous la limite
# des outils (une lettre accentuee y compte pour six) ; le compte des autres est donne.
MAX_UPCOMING: Final = 10
REMARK_CHARS: Final = 200  # place gardee pour la remarque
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
    "cannot_postponed": "report accepté, mais l'échéance ne change pas : s'il "
    "demande de la déplacer, utilise assistant.move_task (une carte), sans le décider à sa place.",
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
    "done_closed": "noté : ce rappel ne vise aucune tâche, sa carte est fermée. Félicite-le ; "
    "ne propose rien à cocher.",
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


def _sent(view: ReminderView, now: datetime) -> dict[str, Any]:
    """Ou en sont ses notifications. Pour un rappel repousse, seule la suite compte : dire aussi
    qu'une notification est partie a deja fait repondre « c'est envoyé », sans l'heure."""
    if view.later is None:
        return {"notifié": view.notified}
    comeback, tz = view.later.comeback, view.context.tz
    line: dict[str, Any] = {
        "repoussé": True,
        "prochaine notification": f"aucune : {view.later.silent}"
        if comeback.notify_at is None
        else spoken(comeback.notify_at, now, tz),
    }
    if comeback.at is not None and comeback.at > now and comeback.at != comeback.notify_at:
        line["revient dans Ma journée"] = spoken(comeback.at, now, tz)
    return line


def _fitting(found: dict[str, Any], key: str, lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Les premieres lignes, tant que le resultat reste sous la limite des outils."""
    kept: list[dict[str, Any]] = []
    for line in lines:
        size = len(json.dumps({**found, key: [*kept, line]}, default=str))
        if size > MAX_RESULT_CHARS - REMARK_CHARS:
            break
        kept.append(line)
    return kept


async def _list(call: ToolCall, _: NoArgs) -> dict[str, Any]:
    """Les rappels ouverts, puis ceux demandes encore a venir, le plus proche d'abord. Un rappel
    demande puis repousse n'est montre que dans les seconds, a sa nouvelle heure, avec celle qui
    etait demandee. Les reguliers (la révision) n'ont pas d'identifiant : le chat ne les
    change pas."""
    now = call.ports.clock()
    pending = await upcoming(call.session, now)
    views = await answerable(call.session, now, {r.id for r in pending})
    cards = [
        {
            "id": str(view.id),
            "titre": inert(view.title),
            "texte": inert(view.body),
            **_sent(view, now),
            **_facts(view.context, now),
        }
        for view in views
    ]
    tz = await user_timezone(call.session)
    regular = [
        {
            "texte": inert(r.text),
            "quand": inert(r.when),
            "prochain": "aucun" if r.next_at is None else spoken(r.next_at, now, tz),
            "page": r.url,
        }
        for r in await call.ports.recurring(call.session, now)
    ]
    found: dict[str, Any] = {"réguliers": regular} if regular else {}
    found["rappels"] = _fitting(found, "rappels", cards)
    remarks: list[str] = []
    if len(found["rappels"]) < len(cards):
        remarks.append(f"{len(cards)} ouverts, seuls les {len(found['rappels'])} premiers sont là.")
    if pending:
        lines = [
            {
                "id": str(r.id),
                "texte": inert(r.text),
                "quand": spoken(r.at, now, tz),
                **(
                    {"repoussé": True, "prévu d'abord": spoken(r.postponed_from, now, tz)}
                    if r.postponed_from
                    else {}
                ),
                **(
                    {"revient dans Ma journée": spoken(r.card_at, now, tz)}
                    if r.card_at and r.card_at > now
                    else {}
                ),
                **({"notification": f"aucune : {r.silent}"} if r.silent else {}),
            }
            for r in pending[:MAX_UPCOMING]
        ]
        found["à venir"] = _fitting(found, "à venir", lines)
        if (shown := len(found["à venir"])) < len(pending):
            remarks.append(f"{len(pending)} à venir, seuls les {shown} premiers sont listés.")
    elif not views and not regular:
        remarks.append("Aucun rappel ouvert.")
    return {**found, "remarque": " ".join(remarks)} if remarks else found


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
        "effet": "Rappel marqué vu : aucune notification ne suivra."
        if result.comeback is None
        else describe(result.comeback, now, context.tz),
        **_facts(context, now),
    }
    if verdict.latest_start is not None and verdict.decision == "insist":
        reply["commencer au plus tard"] = _clock(verdict.latest_start, context.tz, today)
    if context.task is not None and verdict.decision == "confirm":
        reply["task_id"] = str(context.task.id)
    reply["consigne"] = (
        "Formule ce verdict en une ou deux phrases, en tutoyant. Ne le change pas, n'invente "
        "aucune heure, et n'annonce une notification que si « effet » en donne l'heure."
    )
    return reply


REMINDER_TOOLS: Final = [
    ToolSpec(
        "assistant.list_reminders",
        "Lit les rappels ouverts (cartes « À noter » : échéances proches, retards), avec leur "
        "urgence calculée et l'heure limite pour commencer, et ceux qu'il a demandés et qui "
        "viendront plus tard (« à venir »). « réguliers » : ils se règlent dans leur `page`. "
        "Un rappel repoussé donne sa prochaine notification, "
        "ou pourquoi il n'y en aura pas : dis-le. À lire avant de répondre quand l'utilisateur "
        "parle d'un rappel ou y répond, et avant d'en déplacer ou d'en annuler un.",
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
]
