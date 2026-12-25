"""Comprendre un message Telegram et formuler la reponse (PR 61, ADR 0044, D-M).

Deux appels courts au modele, de part et d'autre d'une decision prise par des regles :

1. **Comprendre** (`telegram.understand`) : le message devient une intention d'une liste
   fermee (rappel, reporter, fait, commence, pas possible, dormir, debout, idee, autre) et,
   peut-etre, les mots d'un moment (« demain », « 15:00 ») et le texte d'un rappel demande.
   Aucune date n'est calculee ici : c'est le Core (reminders.when). Le modele recoit le
   message, l'heure locale et la presence d'un rappel recent avec son urgence : jamais le titre
   de la tache ni aucun autre contenu.
2. Le verdict est calcule par le Core (signals.verdict), sans modele.
3. **Formuler** (`telegram.reply`) : une ou deux phrases qui disent ce verdict. Le modele ne
   recoit toujours aucun titre : la reponse passe par les serveurs de Telegram, elle ne peut
   donc rien reveler du rappel (ADR 0042). Une reponse trop longue, avec un lien, ou si le
   modele est indisponible : un texte fixe, ecrit ici.

Modele coupe, budget atteint, reponse invalide : `understand` rend None, et le message est
traite comme avant la PR 61 (une idee). Rien n'est jamais perdu.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal
from zoneinfo import ZoneInfo

import structlog
from prometheus_client import Counter
from pydantic import Field

from lorakus.ai.port import ChatMessage, ChatRequest, TextDelta
from lorakus.ai.router import AIInterruptedError, AIRefusedError, AIUnavailableError, ModelRouter
from lorakus.ai.structured import StructuredOutputError, complete_structured
from lorakus.core.account.dates import day_and_time, french_date
from lorakus.core.reminders.when import Said
from lorakus.core.signals.postpone import Comeback, describe
from lorakus.core.signals.urgency import Level
from lorakus.core.signals.verdict import Verdict
from lorakus.core.telegram.prompts import REPLY_SYSTEM, UNDERSTAND_SYSTEM
from lorakus.core.tools.inert import inert

log = structlog.get_logger("lorakus.telegram")

UNDERSTAND_TASK: Final = "telegram.understand"
REPLY_TASK: Final = "telegram.reply"
MAX_REPLY_CHARS: Final = 300
UNDERSTAND_MAX_TOKENS: Final = 300

UNDERSTOOD = Counter(
    "lorakus_telegram_understood_total",
    "Messages Telegram compris par le modele, par intention (failed : repli sur une idee)",
    ["intent"],
)
REPLIES = Counter(
    "lorakus_telegram_replies_total",
    "Reponses aux rappels sur Telegram : formulees par le modele ou texte fixe",
    ["source"],
)

TgIntent = Literal[
    "rappel", "reporter", "fait", "commence", "pas_possible", "dormir", "debout", "idee", "autre"
]


class Understood(Said):
    """Une intention, les mots du moment (Said), et pour « rappel », ce qu'il faut rappeler."""

    intent: TgIntent
    text: str | None = Field(default=None, max_length=300)


# Ce que veut dire chaque verdict, pour le modele (et le sens des textes fixes ci-dessous).
MEANING: Final[dict[str, str]] = {
    "postponed": "report accepté : d'accord pour plus tard.",
    "cannot_postponed": "report accepté, mais l'échéance ne change pas : pour la déplacer ou y "
    "renoncer, c'est à lui de le faire dans le chat de l'application.",
    "no_deadline": "report accepté.",
    "cannot_no_deadline": "report accepté.",
    "no_time": "refusé : il n'a plus assez de temps libre avant l'échéance, il doit s'y mettre "
    "maintenant.",
    "overdue": "refusé : c'est déjà en retard, il doit s'y mettre dès que possible.",
    "too_late": "refusé : à cette heure, il n'aurait plus assez de temps ; donne l'heure limite "
    "pour commencer.",
    "after_deadline": "refusé : ce serait après l'échéance ; donne l'heure limite pour commencer.",
    "done_unverified": "bravo ; mais la tâche n'est pas cochée : il doit la cocher dans Ma "
    "journée pour que le rappel s'arrête.",
    "done_closed": "bravo : le dernier rappel est terminé ; s'il parlait d'une tâche, elle "
    "n'est pas cochée : c'est à lui de le faire dans Ma journée.",
    "started": "bien : plus de relance pour ce rappel.",
}


def _clock(moment: datetime, now: datetime, tz: ZoneInfo) -> str:
    """« à 23:00 » aujourd'hui, « demain à 09:00 », sinon la date (jamais rien du rappel)."""
    found = day_and_time(moment.astimezone(tz), now.astimezone(tz).date())
    return found.removeprefix("aujourd'hui ")


def fixed_reply(
    verdict: Verdict, comeback: Comeback | None, now: datetime, tz: ZoneInfo, app_url: str
) -> str:
    """Le texte fixe d'un verdict : sans le modele, et sans aucun detail du rappel."""
    reason = verdict.reason
    again = describe(comeback, now, tz) if comeback is not None else ""
    latest = _clock(verdict.latest_start, now, tz) if verdict.latest_start else None
    if reason in ("postponed", "no_deadline", "cannot_no_deadline"):
        return f"D'accord, plus tard. {again}".rstrip()
    if reason == "cannot_postponed":
        return (
            f"D'accord, plus tard. {again} L'échéance ne bouge pas : pour la déplacer ou y "
            "renoncer, c'est dans le chat de l'application."
        )
    if reason == "no_time":
        return (
            "Non : il ne te reste plus assez de temps avant l'échéance. Mets-t'y maintenant. "
            f"{again}"
        ).rstrip()
    if reason == "overdue":
        return f"Non : c'est déjà en retard. Mets-t'y dès que tu peux. {again}".rstrip()
    if reason in ("too_late", "after_deadline"):
        if latest is None:
            return f"Non : ce serait trop tard. Mets-t'y maintenant. {again}".rstrip()
        return f"Trop tard : commence au plus tard {latest} pour finir à temps. {again}".rstrip()
    if reason == "done_unverified":
        return (
            f"Bravo. Coche-la dans Ma journée pour que je ne te la rappelle plus : {app_url}/today"
        )
    if reason == "done_closed":
        return "Bravo ! Le dernier rappel est terminé. Une tâche à cocher ? C'est dans Ma journée."
    return "Noté : je ne te relance plus pour ce rappel."


def _reply_ok(text: str) -> bool:
    return (
        0 < len(text) <= MAX_REPLY_CHARS
        and "http" not in text.lower()
        and "www." not in text.lower()
        and text.count("\n") <= 2
    )


@dataclass(frozen=True)
class Understanding:
    """Le modele, pour les messages Telegram (worker). Absent : tout texte reste une idee."""

    router: ModelRouter
    app_url: str  # « https://app.lorakus.app »

    async def understand(
        self,
        user_id: uuid.UUID,
        text: str,
        now: datetime,
        tz: ZoneInfo,
        reminder: Level | None,
    ) -> Understood | None:
        """L'intention du message, ou None si le modele ne peut pas repondre."""
        local = now.astimezone(tz)
        context = (
            f"Rappel en cours : oui, urgence {reminder}."
            if reminder is not None
            else "Rappel en cours : aucun."
        )
        request = ChatRequest(
            system=UNDERSTAND_SYSTEM,
            messages=[
                ChatMessage(
                    role="user",
                    content=(
                        f"Il est {local:%H:%M}, {french_date(local.date())}.\n{context}\n"
                        f"<message>\n{inert(text)}\n</message>"
                    ),
                )
            ],
            # 2026-12-13 : le vrai modele raisonnait d'abord (raisonnement invisible, compte
            # dans la limite) et etait coupe 7 fois sur 13 a 80 tokens, encore 1 fois a 300.
            # Classer une phrase ne demande pas de raisonnement : coupe.
            max_output_tokens=UNDERSTAND_MAX_TOKENS,
            reasoning="off",
        )
        try:
            understood, _ = await complete_structured(
                self.router,
                user_id,
                task=UNDERSTAND_TASK,
                data_class="personal",
                request=request,
                schema=Understood,
            )
        except (AIUnavailableError, AIRefusedError, AIInterruptedError) as error:
            log.info("telegram_understand_skipped", reason=getattr(error, "reason", "interrupted"))
            UNDERSTOOD.labels(intent="failed").inc()
            return None
        except StructuredOutputError:
            log.warning("telegram_understand_invalid")
            UNDERSTOOD.labels(intent="failed").inc()
            return None
        UNDERSTOOD.labels(intent=understood.intent).inc()
        return understood

    async def phrase(
        self,
        user_id: uuid.UUID,
        text: str,
        verdict: Verdict,
        comeback: Comeback | None,
        urgency: Level,
        now: datetime,
        tz: ZoneInfo,
    ) -> str:
        """Le verdict formule par le modele ; le texte fixe s'il ne peut pas, ou s'il ecrit
        trop, ou un lien."""
        fixed = fixed_reply(verdict, comeback, now, tz, self.app_url)
        facts = [f"Verdict : {MEANING.get(verdict.reason, 'noté.')}", f"Urgence : {urgency}."]
        if verdict.latest_start is not None and verdict.decision == "insist":
            facts.append(f"Heure limite pour commencer : {_clock(verdict.latest_start, now, tz)}.")
        request = ChatRequest(
            system=REPLY_SYSTEM,
            messages=[
                ChatMessage(
                    role="user",
                    content="\n".join(
                        [*facts, f"<message>\n{inert(text)}\n</message>", "Ta réponse :"]
                    ),
                )
            ],
            max_output_tokens=160,
            reasoning="off",  # une ou deux phrases : pas de raisonnement (meme cause)
        )
        parts: list[str] = []
        try:
            stream = self.router.chat_stream(
                user_id, task=REPLY_TASK, data_class="personal", request=request
            )
            try:
                async for event in stream:
                    if isinstance(event, TextDelta):
                        parts.append(event.text)
                        if sum(len(p) for p in parts) > MAX_REPLY_CHARS * 2:
                            break
            finally:
                await stream.aclose()
        except (AIUnavailableError, AIRefusedError, AIInterruptedError):
            REPLIES.labels(source="fixed").inc()
            return fixed
        reply = re.sub(r"[ \t]+", " ", "".join(parts)).strip()
        if not _reply_ok(reply):
            REPLIES.labels(source="fixed").inc()
            return fixed
        if verdict.reason == "done_unverified":
            reply += f" {self.app_url}/today"  # le lien est ajoute par le code, jamais ecrit
        if comeback is not None:  # l'heure annoncee aussi : le modele pourrait se tromper
            reply += f" {describe(comeback, now, tz)}"
        REPLIES.labels(source="model").inc()
        return reply
