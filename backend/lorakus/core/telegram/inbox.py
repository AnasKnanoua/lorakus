"""Messages recus par le bot (P5, PR 54, scenario 5).

Regles, dans l'ordre :
- seules les discussions privees comptent ; les groupes, les canaux et les autres bots sont
  ignores sans reponse ;
- un code de liaison (« /start K7QM-2XPH », ou le code seul) lie la discussion au compte qui
  l'a demande ; 5 codes faux par discussion et par heure, puis plus aucune tentative ;
- une discussion non liee recoit une seule explication (comment lier), rien d'autre ;
- une discussion liee : « /aide » explique ; tout autre texte devient une idee (capture du
  module qui la declare, aujourd'hui projects), sous la RLS de l'utilisateur.

Texte libre (PR 61, D-M) : si le worker a le modele (`Understanding`), il comprend d'abord le
message. « bon je dors » ou « je suis debout » recoivent une politesse, sans aucun effet (D-T :
le sommeil ne retient plus rien) et sans finir dans la boite a idees ; une reponse au dernier
rappel notifie (12 h au plus) est jugee par les regles du Core (signals.replies) puis
formulee ; tout le reste reste une idee, rangee telle quelle. Le modele ne decide de rien : il
choisit une intention dans une liste fermee, et l'effet se limite au rappel (vu, repousse).
Sans modele (coupe, budget, erreur) : une idee, comme avant.

« Rappelle-moi de… » (PR 64a, ADR 0044) : le modele rend le texte et les mots du moment ; le
Core calcule l'instant, cree le rappel sans carte, et la reponse redit la date et l'heure.
« annule » (sans modele) retire le dernier rappel demande ici. S'il manque l'heure ou le texte,
une seule question est posee ; la reponse est lue avec la phrase d'origine, gardee dix minutes
en memoire du worker. Un message « rappelle-moi… » qui finit en idee le dit clairement.

Messages vocaux (PR 63, ADR 0045) : un message vocal d'une discussion liee est telecharge puis
transcrit (meme moteur que la dictee de l'application), et le texte suit exactement le chemin
d'un message ecrit (compris par le modele, ou range comme idee). La reponse commence par ce qui
a ete entendu, pour qu'une erreur de transcription se voie. Ni l'audio ni le texte ne sont
gardes en dehors de ce chemin. Sans transcription (cle absente, IA coupee) : une explication.
"""

import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Protocol

import structlog
from prometheus_client import Counter, Gauge

from lorakus.ai.speech import MAX_AUDIO_BYTES, MAX_SECONDS, SpeechRefusedError, Transcriber
from lorakus.core.account.service import user_timezone
from lorakus.core.capture import capture_text
from lorakus.core.modules.registry import ModuleRegistry
from lorakus.core.outbound import OutboundError
from lorakus.core.reminders import service as reminders
from lorakus.core.reminders.when import Problem, WhenError, resolve
from lorakus.core.signals.models import SignalRow
from lorakus.core.signals.postpone import task_urgency
from lorakus.core.signals.replies import (
    ReminderNotFoundError,
    answer,
    last_notified,
)
from lorakus.core.signals.urgency import Level
from lorakus.core.signals.verdict import Intent
from lorakus.core.telegram.bot import TelegramError, Update, Voice
from lorakus.core.telegram.service import link_chat, touch, user_for_chat
from lorakus.core.telegram.understand import Understanding, Understood
from lorakus.db.database import Database

log = structlog.get_logger("lorakus.telegram")

# « /start K7QM-2XPH », « /start@LorakusBot K7QM2XPH », ou le code seul.
CODE: Final = re.compile(
    r"^(?:/start(?:@\w+)?\s+)?([A-Za-z0-9]{4})[-\s]?([A-Za-z0-9]{4})$", re.ASCII
)
COMMAND: Final = re.compile(r"^/(\w+)(?:@\w+)?(?:\s|$)", re.ASCII)
MAX_CODE_ATTEMPTS: Final = 5
ATTEMPT_WINDOW_S: Final = 3600

# « annule », « Annule le rappel. », « /annuler » : sans modele, donc toujours disponible.
CANCEL: Final = re.compile(
    r"^/?annule[rz]?(?:[- ](?:le|ça|ce rappel|le rappel|mon rappel|le dernier rappel))?\s*[.!]*$",
    re.IGNORECASE,
)
# Demande de rappel evidente : si elle finit en idee, il faut dire que rien ne partira.
ASKS_REMINDER: Final = re.compile(
    r"\b(?:rappel(?:le|les|er|ez)?|pr[ée]vien(?:s|t)?|pr[ée]venir)[- ]moi\b", re.IGNORECASE
)
# Une reponse a « à quelle heure ? » : courte, et qui parle d'un moment (« 15h », « à 9 », « le
# 3 »). Un nombre quelconque ne suffit pas : « acheter 3 pains » est une autre idee.
SAYS_WHEN: Final = re.compile(
    r"^\D{0,3}\d{1,2}\W*$|\d\s*(?:h\b|h\d|:\d|/\d|min\b|jours?\b)|\ble \d|\bà \d"
    r"|midi|minuit|heure|minute|demain|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche",
    re.IGNORECASE,
)
MAX_FOLLOW_UP_CHARS: Final = 60
QUESTION_TTL: Final = timedelta(minutes=10)

HELP: Final = (
    "Envoie-moi une idée, en un message écrit ou vocal : je la range dans ta boîte à idées "
    "de Lorakus. « Rappelle-moi d'appeler le dentiste demain à 15 h » crée un rappel ; "
    "« annule » retire le dernier. "
    "Les rappels peuvent aussi arriver ici, sans aucun détail, si tu l'as choisi dans "
    "Lorakus (page Notifications), de jour comme de nuit."
)
# « bon je dors », « je suis levé » : (issue, reponse). Aucun effet, et aucune promesse de silence.
GREETINGS: Final[dict[str, tuple[str, str]]] = {
    "dormir": ("good_night", "Bonne nuit. Un rappel peut quand même arriver pendant ton sommeil."),
    "debout": ("good_morning", "Bonjour."),
}
LINKED: Final = "C'est fait : ce compte Telegram est lié à Lorakus. " + HELP
BAD_CODE: Final = (
    "Ce code est invalide ou expiré. Crée-en un nouveau dans Lorakus, page Notifications."
)
NOT_LINKED: Final = (
    "Ce compte Telegram n'est lié à aucun compte Lorakus. Pour le lier : page Notifications, "
    "« Lier Telegram », puis envoie-moi le code."
)
TEXT_ONLY: Final = (
    "Je ne garde que le texte et les messages vocaux : envoie ton idée en un message."
)
VOICE_OFF: Final = (
    "Je ne sais pas encore écouter les messages vocaux sur ce compte : envoie ton idée par écrit."
)
VOICE_TOO_LONG: Final = (
    "Ce message vocal dure plus de deux minutes : envoie-le en plusieurs fois, ou par écrit."
)
VOICE_FAILED: Final = "Je n'ai pas pu récupérer ton message vocal. Réessaie dans un instant."
UNKNOWN_COMMAND: Final = "Commande inconnue. Envoie /aide."
FAILED: Final = "Je n'ai pas pu noter ton idée. Réessaie dans un instant."

ASK_WHEN: Final[dict[Problem, str]] = {
    "no_hour": "À quelle heure ?",
    "past": "Cette heure est déjà passée. Quel jour et à quelle heure ?",
    "bad_date": "Cette date n'existe pas. Quel jour et à quelle heure ?",
    "too_far": "C'est à plus d'un an. Quel jour et à quelle heure ?",
}
ASK_WHAT: Final = "Que faut-il te rappeler ?"
NOTHING_TO_CANCEL: Final = (
    "Aucun rappel demandé ici n'est à venir. Pour les autres, demande-le dans le chat de Lorakus."
)
FORGOTTEN: Final = "D'accord, j'oublie cette demande."
TOO_LATE: Final = "Trop tard : la notification vient de partir."
CANCEL_FAILED: Final = "Je n'ai pas pu annuler. Réessaie dans un instant."
NOT_A_REMINDER: Final = (
    "Attention : ce n'est pas un rappel, tu n'auras pas de notification. Redemande-le avec une "
    "heure."
)

UPDATES = Counter(
    "lorakus_telegram_updates_total", "Messages recus par le bot, par issue", ["outcome"]
)
CONFIGURED = Gauge(
    "lorakus_telegram_configured", "1 si le worker a un jeton de bot (la releve doit tourner)"
)
LAST_POLL = Gauge(
    "lorakus_telegram_poll_last_success_timestamp_seconds", "Dernier releve reussi du bot"
)


class Sender(Protocol):
    async def send(self, chat_id: int, message: str) -> None: ...


class Downloader(Protocol):
    async def download(self, file_id: str, max_bytes: int) -> bytes: ...


class Poller(Sender, Downloader, Protocol):
    async def updates(self, offset: int | None, wait_s: int) -> list[Update]: ...


@dataclass
class Attempts:
    """Codes faux par discussion (memoire du worker) : ralentit qui devinerait un code."""

    window_s: int = ATTEMPT_WINDOW_S
    clock: Callable[[], float] = time.monotonic
    _seen: dict[int, list[float]] = field(default_factory=dict[int, list[float]])

    def blocked(self, chat_id: int) -> bool:
        now = self.clock()
        recent = [t for t in self._seen.get(chat_id, []) if now - t < self.window_s]
        self._seen[chat_id] = recent
        return len(recent) >= MAX_CODE_ATTEMPTS

    def failed(self, chat_id: int) -> None:
        self._seen.setdefault(chat_id, []).append(self.clock())


@dataclass
class Questions:
    """La demande de rappel incomplete de chaque discussion, le temps d'une reponse (memoire du
    worker, dix minutes). Reprise une seule fois : jamais deux questions de suite."""

    _asked: dict[int, tuple[str, bool, datetime]] = field(
        default_factory=dict[int, tuple[str, bool, datetime]]
    )

    def ask(self, chat_id: int, text: str, wants_time: bool, now: datetime) -> None:
        self._asked[chat_id] = (text, wants_time, now + QUESTION_TTL)

    def take(self, chat_id: int, reply: str, now: datetime) -> tuple[bool, str | None]:
        """(une question attendait, la demande completee par cette reponse ou None)."""
        text, wants_time, until = self._asked.pop(chat_id, ("", False, now))
        if now >= until:
            return False, None
        if wants_time and not (len(reply) <= MAX_FOLLOW_UP_CHARS and SAYS_WHEN.search(reply)):
            return True, None
        return True, f"{text}\n{reply}"


async def _capture(
    database: Database, registry: ModuleRegistry, user: uuid.UUID, text: str, now: datetime
) -> str:
    async with database.transaction(user) as session:
        await touch(session, now)  # un refus arrive avant toute ecriture : la releve reste
        return (await capture_text(session, registry, user, text, "telegram")).message


async def handle(
    database: Database,
    registry: ModuleRegistry,
    attempts: Attempts,
    update: Update,
    now: datetime,
    understanding: Understanding | None = None,
    *,
    downloader: Downloader | None = None,
    transcriber: Transcriber | None = None,
    questions: Questions | None = None,
) -> tuple[str, str | None]:
    """(issue, reponse a envoyer ou None)."""
    questions = questions if questions is not None else Questions()
    if update.chat_id is None or not update.private or update.from_bot:
        return "ignored", None
    chat = update.chat_id
    text = (update.text or "").strip()
    code = CODE.fullmatch(text)
    if code is not None and not attempts.blocked(chat):
        user = await link_chat(database, code.group(1) + code.group(2), chat, now)
        if user is not None:
            return "linked", LINKED
        attempts.failed(chat)
        # Un texte de 8 caracteres peut aussi etre une idee : seulement si le compte est lie.
        if await user_for_chat(database, chat) is None:
            return "bad_code", BAD_CODE
    user = await user_for_chat(database, chat)
    if user is None:
        if code is not None:
            return "blocked", None  # trop de codes faux : plus de reponse
        return "not_linked", NOT_LINKED
    if update.voice is not None and not text:
        heard = await _hear(user, update.voice, downloader, transcriber)
        if isinstance(heard, tuple):
            return heard
        outcome, reply = await _free_text(
            database, registry, user, heard, now, understanding, chat, questions, update.update_id
        )
        return f"voice_{outcome}", f"J'ai entendu : « {heard} »\n\n{reply}"
    if not text:
        return "not_text", TEXT_ONLY
    command = COMMAND.match(text)
    if command is not None and not CANCEL.fullmatch(text):
        name = command.group(1).lower()
        if name in ("aide", "help", "start"):
            return "help", HELP
        return "unknown_command", UNKNOWN_COMMAND
    return await _free_text(
        database, registry, user, text, now, understanding, chat, questions, update.update_id
    )


async def _free_text(
    database: Database,
    registry: ModuleRegistry,
    user: uuid.UUID,
    text: str,
    now: datetime,
    understanding: Understanding | None,
    chat: int,
    questions: Questions,
    message: int,
) -> tuple[str, str]:
    """Un texte libre (ecrit, ou entendu dans un message vocal) : compris par le modele s'il
    est la, sinon range comme idee."""
    waiting, completed = questions.take(chat, text, now)
    if CANCEL.fullmatch(text):
        if waiting:  # il renonce a la demande en cours, pas a un rappel deja cree
            return "question_dropped", FORGOTTEN
        try:
            return await _cancel(database, user, now)
        except reminders.ReminderError:  # il est parti entre la lecture et le verrou
            return "cancel_too_late", TOO_LATE
        except Exception:
            log.exception("telegram_cancel_crashed")
            return "crashed", CANCEL_FAILED
    if understanding is not None:
        try:
            if completed is not None:
                made = await _completed(database, understanding, user, completed, now, message)
                if made is not None:
                    return made
            understood = await _understood(
                database, understanding, user, text, now, chat, questions, message
            )
        except Exception:
            log.exception("telegram_understand_crashed")
            understood = None  # rien n'est perdu : le message devient une idee
        if understood is not None:
            return understood
    try:
        reply = await _capture(database, registry, user, text, now)
    except Exception:
        log.exception("telegram_capture_crashed")
        return "crashed", FAILED
    if waiting or ASKS_REMINDER.search(text):
        reply = f"{reply}\n{NOT_A_REMINDER}"
    return "captured", reply


async def _cancel(database: Database, user: uuid.UUID, now: datetime) -> tuple[str, str]:
    """« annule » : le dernier rappel demande sur Telegram, s'il est encore a venir."""
    async with database.transaction(user) as session:
        await touch(session, now)
        last = await reminders.last_from_telegram(session, now)
        if last is None:
            return "nothing_to_cancel", NOTHING_TO_CANCEL
        gone = await reminders.cancel(session, user, last.id, now, "telegram")
        tz = await user_timezone(session)
    when = reminders.spoken(gone.at, now, tz)
    return "reminder_cancelled", f"Annulé : « {gone.text} », prévu {when}."


async def _completed(
    database: Database,
    understanding: Understanding,
    user: uuid.UUID,
    text: str,
    now: datetime,
    message: int,
) -> tuple[str, str] | None:
    """La demande d'origine et la reponse a la question, lues ensemble ; None si cela ne donne
    toujours pas un rappel complet : la reponse est alors lue seule, sans autre question."""
    async with database.transaction(user) as session:
        tz = await user_timezone(session)
    understood = await understanding.understand(user, text, now, tz, None)
    if understood is None or understood.intent != "rappel":
        return None
    found = await _remind(database, user, understood, now, message)
    return None if isinstance(found, str) else found


async def _remind(
    database: Database, user: uuid.UUID, understood: Understood, now: datetime, message: int
) -> tuple[str, str] | str:
    """Cree le rappel demande : (issue, reponse), ou la question a poser s'il manque quelque
    chose. Le modele n'a donne que des mots : l'instant est calcule et verifie ici."""
    if understood.text is None or not understood.text.strip():
        return ASK_WHAT
    async with database.transaction(user) as session:
        tz = await user_timezone(session)
        try:
            moment = resolve(understood.said(), now, tz)
        except WhenError as error:
            return ASK_WHEN[error.problem]
        try:
            made = await reminders.add(
                session, user, understood.text, moment, now, "telegram", str(message)
            )
        except reminders.ReminderError as refused:
            return "reminder_refused", str(refused)
        silent = "" if await reminders.can_ring(session) else f"\n{reminders.SILENT}"
    return "reminder_set", (
        f"Rappel prévu {reminders.spoken(made.at, now, tz)} : « {made.text} ».{silent}\n"
        "Pour l'annuler, réponds « annule »."
    )


async def _hear(
    user: uuid.UUID,
    voice: Voice,
    downloader: Downloader | None,
    transcriber: Transcriber | None,
) -> str | tuple[str, str]:
    """Le texte d'un message vocal, ou (issue, reponse) s'il ne peut pas etre entendu.
    Aucune transaction n'est ouverte pendant le telechargement ni la transcription."""
    if downloader is None or transcriber is None or not transcriber.available:
        return "voice_off", VOICE_OFF
    # Duree et taille annoncees par Telegram : refusees avant tout telechargement.
    if voice.duration > MAX_SECONDS or (voice.file_size or 0) > MAX_AUDIO_BYTES:
        return "voice_too_long", VOICE_TOO_LONG
    try:
        audio = await downloader.download(voice.file_id, MAX_AUDIO_BYTES)
    except OutboundError as error:
        log.warning("telegram_voice_download_failed", reason=error.reason)
        if error.reason == "too_large":
            return "voice_too_long", VOICE_TOO_LONG
        return "voice_failed", VOICE_FAILED
    except TelegramError as error:
        log.warning("telegram_voice_download_failed", reason=error.reason)
        return "voice_failed", VOICE_FAILED
    try:
        return await transcriber.transcribe(user, audio, voice.mime_type, "telegram")
    except SpeechRefusedError as refused:
        return f"voice_{refused.reason}", refused.message


REMINDER_INTENTS: Final[dict[str, Intent]] = {
    "reporter": "postpone",
    "fait": "done",
    "commence": "started",
    "pas_possible": "cannot",
}


async def _understood(
    database: Database,
    understanding: Understanding,
    user: uuid.UUID,
    text: str,
    now: datetime,
    chat: int,
    questions: Questions,
    message: int,
) -> tuple[str, str] | None:
    """Le message compris par le modele et son effet ; None : c'est une idee (ou le modele
    n'a pas pu repondre). Aucune transaction n'est ouverte pendant un appel au modele."""
    async with database.transaction(user) as session:
        await touch(session, now)
        tz = await user_timezone(session)
        reminder = await last_notified(session, now)
        level: Level | None = None
        if reminder is not None:
            row = await session.get(SignalRow, reminder)
            if row is not None:
                level = (await task_urgency(session, row, now)).urgency.level
    understood = await understanding.understand(user, text, now, tz, level)
    if understood is None:
        return None
    if understood.intent in GREETINGS:
        return GREETINGS[understood.intent]
    if understood.intent == "rappel":
        found = await _remind(database, user, understood, now, message)
        if isinstance(found, str):
            questions.ask(chat, text, found != ASK_WHAT, now)
            return "reminder_asked", found
        return found
    intent = REMINDER_INTENTS.get(understood.intent)
    if intent is None or reminder is None:
        return None  # une idee, ou une « reponse » sans rappel recent : rangee telle quelle
    try:
        requested = resolve(understood.said(), now, tz)
    except WhenError:
        requested = None  # sans heure, ou heure passee : le report par defaut (verdict.judge)
    try:
        async with database.transaction(user) as session:
            result = await answer(session, user, reminder, intent, requested, now, "telegram")
    except ReminderNotFoundError:
        return None  # rappel ferme entre-temps : le message reste une idee
    reply = await understanding.phrase(
        user, text, result.verdict, result.comeback, result.context.urgency.level, now, tz
    )
    return f"reminder_{result.verdict.decision}", reply


@dataclass
class PollState:
    """Ce que le worker garde entre deux releves : le prochain numero a demander (les
    precedents sont alors acquittes par Telegram), les tentatives de code et la question posee
    sur un rappel incomplet."""

    offset: int | None = None
    attempts: Attempts = field(default_factory=Attempts)
    questions: Questions = field(default_factory=Questions)


async def poll_round(
    database: Database,
    bot: Poller,
    registry: ModuleRegistry,
    state: PollState,
    now: Callable[[], datetime],
    budget_s: float = 45.0,
    clock: Callable[[], float] = time.monotonic,
    understanding: Understanding | None = None,
    transcriber: Transcriber | None = None,
) -> dict[str, int]:
    """Releve et traite les messages pendant `budget_s` secondes au plus (le job tourne chaque
    minute : jamais deux releves en meme temps, sinon Telegram refuse le second)."""
    counts: dict[str, int] = {}
    deadline = clock() + budget_s
    while True:
        remaining = deadline - clock()
        if remaining < 12:
            break
        try:
            updates = await bot.updates(state.offset, int(min(20, remaining - 10)))
        except (OutboundError, TelegramError) as error:
            reason = error.reason
            log.warning("telegram_poll_failed", reason=reason)
            counts[f"poll_{reason}"] = counts.get(f"poll_{reason}", 0) + 1
            break
        LAST_POLL.set_to_current_time()
        for update in updates:
            # Avance d'abord : un message qui ferait echouer le traitement n'est pas rejoue
            # sans fin. Un message traite deux fois (redemarrage) donne « deja dans ta boite »
            # ou « deja traitee » ; seul « annule » pourrait retirer aussi le rappel d'avant,
            # et sa reponse dit lequel.
            state.offset = update.update_id + 1
            outcome, reply = await handle(
                database,
                registry,
                state.attempts,
                update,
                now(),
                understanding,
                downloader=bot,
                transcriber=transcriber,
                questions=state.questions,
            )
            UPDATES.labels(outcome=outcome).inc()
            counts[outcome] = counts.get(outcome, 0) + 1
            if reply is not None and update.chat_id is not None:
                try:
                    await bot.send(update.chat_id, reply)
                except (OutboundError, TelegramError) as error:
                    log.warning("telegram_reply_failed", reason=error.reason)
    return counts
