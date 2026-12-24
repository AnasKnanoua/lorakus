"""Transcription de la voix (PR 63 et 63b, ADR 0045) : port SpeechToText et service Transcriber.

La voix arrive de deux endroits : le bouton micro de l'application (dictee dans le chat et
dans « Noter une idee ») et les messages vocaux du bot Telegram. Dans les deux cas, elle
devient du texte, puis suit exactement le chemin d'un texte tape : rien de nouveau ne se
decide a partir de la voix.

- Le port ne connait que des octets et un type MIME. L'adaptateur (Mistral ou Groq) est choisi
  au demarrage par les racines de composition (`build_speech`) : changer de fournisseur ne
  touche ni le Core ni les modules.
- Un seul fournisseur recoit la voix. S'il tombe en panne, la personne lit un message ; rien ne
  part chez l'autre (decision du proprietaire, 2026-12-24).
- Rien n'est garde : ni l'audio (jamais ecrit sur disque ni en base), ni le texte (rendu a
  l'appelant, jamais journalise). Les journaux et les metriques ne portent que la taille,
  le canal et l'issue.
- La voix est une donnee `personal` : elle peut aller a un fournisseur externe comme le
  texte du chat (ADR 0007). Aucune donnee `sensitive` ne passe par ici.
- Bornes : taille de l'enregistrement, rythme par utilisateur (compte en base, comme les
  appels au modele), coupure de l'IA (`ai_kill_switch` coupe aussi la transcription).
"""

import re
import time
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Final, Literal, Protocol

import structlog
from prometheus_client import Counter, Histogram

log = structlog.get_logger("lorakus.speech")

Channel = Literal["app", "telegram"]

# Types acceptes (type de base, sans parametre) et extension donnee au fournisseur. Chrome et
# Firefox enregistrent en WebM ou Ogg (Opus), Safari en MP4 (AAC) ; Telegram envoie de l'Ogg.
AUDIO_TYPES: Final[dict[str, str]] = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/x-m4a": "m4a",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
}
# Deux minutes d'Opus font environ 0,5 Mo, deux minutes d'AAC de Safari 1 a 2 Mo. Au-dela de
# 3 Mio, ce n'est plus une dictee. Caddy laisse passer 4 Mo sur cette seule route.
MAX_AUDIO_BYTES: Final = 3 * 1024 * 1024
# En dessous, l'enregistrement ne contient pas de voix (en-tete du conteneur seul).
MIN_AUDIO_BYTES: Final = 512
MAX_SECONDS: Final = 120  # duree maximale d'une dictee (bouton et messages vocaux)
MAX_TEXT_CHARS: Final = 4000
LANGUAGE: Final = "fr"

# Mots que les moteurs doivent savoir ecrire (Mistral : `context_bias` ; Groq : `prompt`, 224
# jetons au plus). Liste courte et fixe, dans un depot public : les noms de Lorakus et des mots
# courants de la vie etudiante. JAMAIS un nom de personne, un cours reel ni une donnee tiree
# d'un compte.
VOCABULARY: Final = (
    "Lorakus",
    "Majordome",
    "Sergent",
    "Telegram",
    "TP",
    "TD",
    "partiels",
    "contrôle continu",
    "emploi du temps",
)
# Autant de termes du vocabulaire, et rien d'autre : le moteur a recopie la liste sur un silence
# (defaut connu de Whisper avec `prompt`), personne n'a parle.
ECHO_MIN_TERMS: Final = 3

# Whisper invente ces phrases sur un silence (sous-titres de videos de son corpus
# d'entrainement). Comparees sans casse, sans accents ni ponctuation : c'est un silence.
HALLUCINATIONS: Final = frozenset(
    {
        "sous titres realises par la communaute d amara org",
        "sous titres realises para la communaute d amara org",
        "sous titrage st 501",
        "sous titrage societe radio canada",
        "merci d avoir regarde cette video",
        "merci d avoir regarde",
        "merci",
    }
)

RefusalReason = Literal[
    "disabled",  # aucun fournisseur, ou IA coupee
    "unsupported",  # type audio inconnu, ou refuse par le fournisseur choisi
    "too_large",
    "empty_audio",
    "quota",  # rythme de l'utilisateur depasse
    "unavailable",  # le fournisseur n'a pas repondu
    "exhausted",  # credit ou quota epuise chez le fournisseur (402)
    "silence",  # rien d'intelligible
]

MESSAGES: Final[dict[RefusalReason, str]] = {
    "disabled": "La dictée n'est pas disponible pour le moment. Écris ton message.",
    "unsupported": (
        "Ce format audio n'est pas pris en charge. "
        "Écris ton message, ou mets ton navigateur à jour."
    ),
    "too_large": "L'enregistrement est trop long : deux minutes au plus.",
    "empty_audio": "L'enregistrement est vide.",
    "quota": "Trop de dictées d'affilée. Réessaie dans un moment.",
    "unavailable": "La transcription n'a pas répondu. Réessaie dans un instant.",
    "exhausted": "La transcription n'a plus de crédit pour le moment. Écris ton message.",
    "silence": "Je n'ai rien entendu. Réessaie en parlant plus près du micro.",
}

SPEECH_REQUESTS = Counter(
    "lorakus_speech_transcriptions_total",
    "Dictees et messages vocaux transcrits ou refuses (outcome : ok ou raison du refus)",
    ["channel", "outcome"],
)
SPEECH_DURATION = Histogram(
    "lorakus_speech_transcription_duration_seconds",
    "Duree d'une transcription chez le fournisseur",
    ["provider"],
    buckets=(0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 15.0, 30.0),
)


class SpeechError(Exception):
    """Echec d'un fournisseur de transcription, traduit depuis son API.

    kind : `unavailable` (panne, delai, reseau), `rate_limited`, `rejected` (audio refuse),
    `misconfigured` (cle refusee) ou `exhausted` (credit ou quota epuise : reessayer ne sert a
    rien). Le message ne contient jamais la cle.
    """

    def __init__(
        self,
        kind: Literal["unavailable", "rate_limited", "rejected", "misconfigured", "exhausted"],
        message: str,
    ) -> None:
        super().__init__(message)
        self.kind = kind


class SpeechToText(Protocol):
    """Port implemente par chaque adaptateur de transcription."""

    @property
    def name(self) -> str:
        """Identifiant court (journaux, metriques), ex. `groq`."""
        ...

    @property
    def extensions(self) -> frozenset[str]:
        """Formats acceptes par ce fournisseur (valeurs de AUDIO_TYPES). Aucune conversion :
        un autre format est refuse avant l'envoi."""
        ...

    async def transcribe(self, audio: bytes, extension: str, mime_type: str, language: str) -> str:
        """Texte prononce dans `audio`. Leve SpeechError."""
        ...


class SpeechQuota(Protocol):
    """Rythme des transcriptions d'un utilisateur (compte en base par le Core)."""

    async def allow(self, user_id: uuid.UUID) -> bool: ...


class SpeechRefusedError(Exception):
    """Transcription refusee ; `message` est montre tel quel a l'utilisateur."""

    def __init__(self, reason: RefusalReason) -> None:
        super().__init__(MESSAGES[reason])
        self.reason: RefusalReason = reason

    @property
    def message(self) -> str:
        return MESSAGES[self.reason]


def base_type(mime_type: str) -> str:
    """« audio/webm;codecs=opus » -> « audio/webm »."""
    return mime_type.split(";", 1)[0].strip().lower()


def _normalized(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    letters = "".join(c if c.isalnum() else " " for c in decomposed if not unicodedata.combining(c))
    return " ".join(letters.split())


_TERM: Final = "|".join(re.escape(_normalized(term)) for term in VOCABULARY)
_VOCABULARY_ECHO: Final = re.compile(rf"(?:{_TERM})(?: (?:{_TERM})){{{ECHO_MIN_TERMS - 1},}}")


def _is_echo(normalized: str) -> bool:
    return _VOCABULARY_ECHO.fullmatch(normalized) is not None


def is_silence(text: str) -> bool:
    """Vrai si la transcription ne contient rien d'utile (vide, phrase inventee, ou vocabulaire
    recopie)."""
    normalized = _normalized(text)
    return normalized == "" or normalized in HALLUCINATIONS or _is_echo(normalized)


@dataclass(frozen=True)
class Transcriber:
    """Bornes, mesures et journal autour d'un fournisseur. Une instance par processus."""

    provider: SpeechToText | None
    quota: SpeechQuota
    kill_switch: bool = False

    @property
    def available(self) -> bool:
        return self.provider is not None and not self.kill_switch

    async def transcribe(
        self, user_id: uuid.UUID, audio: bytes, mime_type: str, channel: Channel
    ) -> str:
        """Le texte prononce, sans espaces autour. Leve SpeechRefusedError."""
        try:
            text = await self._transcribe(user_id, audio, mime_type, channel)
        except SpeechRefusedError as refused:
            SPEECH_REQUESTS.labels(channel=channel, outcome=refused.reason).inc()
            log.info(
                "speech_refused", channel=channel, reason=refused.reason, audio_bytes=len(audio)
            )
            raise
        SPEECH_REQUESTS.labels(channel=channel, outcome="ok").inc()
        return text

    async def _transcribe(
        self, user_id: uuid.UUID, audio: bytes, mime_type: str, channel: Channel
    ) -> str:
        provider = self.provider
        if provider is None or self.kill_switch:
            raise SpeechRefusedError("disabled")
        extension = AUDIO_TYPES.get(base_type(mime_type))
        if extension is None or extension not in provider.extensions:
            raise SpeechRefusedError("unsupported")
        if len(audio) > MAX_AUDIO_BYTES:
            raise SpeechRefusedError("too_large")
        if len(audio) < MIN_AUDIO_BYTES:
            raise SpeechRefusedError("empty_audio")
        # Compte avant l'appel : un client qui insiste reste bloque, meme si l'appel echoue.
        if not await self.quota.allow(user_id):
            raise SpeechRefusedError("quota")
        started = time.perf_counter()
        try:
            text = await provider.transcribe(audio, extension, base_type(mime_type), LANGUAGE)
        except SpeechError as error:
            log.warning("speech_provider_failed", provider=provider.name, kind=error.kind)
            reason = "exhausted" if error.kind == "exhausted" else "unavailable"
            raise SpeechRefusedError(reason) from None
        elapsed = time.perf_counter() - started
        SPEECH_DURATION.labels(provider=provider.name).observe(elapsed)
        log.info(
            "speech_transcribed",
            provider=provider.name,
            channel=channel,
            audio_bytes=len(audio),
            duration_ms=round(elapsed * 1000),
        )
        text = " ".join(text.split())
        if is_silence(text):
            raise SpeechRefusedError("silence")
        return text[:MAX_TEXT_CHARS]


@dataclass
class FakeSpeech:
    """Transcription simulee : developpement sans cle et tests (jamais en production)."""

    replies: list[str] | None = None
    fail: SpeechError | None = None
    calls: list[tuple[int, str, str]] | None = None

    @property
    def name(self) -> str:
        return "fake"

    @property
    def extensions(self) -> frozenset[str]:
        return frozenset(AUDIO_TYPES.values())

    async def transcribe(self, audio: bytes, extension: str, mime_type: str, language: str) -> str:
        if self.calls is not None:
            self.calls.append((len(audio), extension, language))
        if self.fail is not None:
            raise self.fail
        if self.replies:
            return self.replies.pop(0)
        return f"Dictée simulée en développement ({len(audio)} octets reçus)."
