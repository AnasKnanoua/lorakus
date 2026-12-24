"""Transcription de la voix (PR 63 et 63b, ADR 0045) : bornes du Transcriber, silence, choix du
moteur, adaptateurs Mistral et Groq."""

import asyncio
import contextlib
import json
import time
import uuid
from collections.abc import AsyncIterator
from email.parser import BytesParser
from email.policy import HTTP
from typing import Any, get_args

import httpx2
import pytest
from prometheus_client import REGISTRY
from pydantic import SecretStr, ValidationError
from structlog.testing import capture_logs

from lorakus.ai.providers import (
    DEFAULT_SPEECH_ENGINE,
    build_speech,
    groq_speech,
    mistral_speech,
    speech_http,
)
from lorakus.ai.providers.groq_speech import GroqSpeech
from lorakus.ai.providers.mistral_speech import MistralSpeech
from lorakus.ai.speech import (
    AUDIO_TYPES,
    MAX_AUDIO_BYTES,
    MAX_TEXT_CHARS,
    MESSAGES,
    MIN_AUDIO_BYTES,
    VOCABULARY,
    FakeSpeech,
    RefusalReason,
    SpeechError,
    SpeechRefusedError,
    SpeechToText,
    Transcriber,
    base_type,
    is_silence,
)
from lorakus.api.routes.speech import STATUS
from lorakus.settings import Settings

USER = uuid.UUID(int=7)
AUDIO = b"\x1a\x45\xdf\xa3" + b"o" * 4000  # un WebM d'environ 4 Ko


class Quota:
    def __init__(self, allowed: bool = True) -> None:
        self.allowed = allowed
        self.asked: list[uuid.UUID] = []

    async def allow(self, user_id: uuid.UUID) -> bool:
        self.asked.append(user_id)
        return self.allowed


def counted(channel: str, outcome: str) -> float:
    value = REGISTRY.get_sample_value(
        "lorakus_speech_transcriptions_total", {"channel": channel, "outcome": outcome}
    )
    return value or 0.0


async def refused(transcriber: Transcriber, audio: bytes = AUDIO, mime: str = "audio/webm") -> str:
    with pytest.raises(SpeechRefusedError) as error:
        await transcriber.transcribe(USER, audio, mime, "app")
    return error.value.reason


# ------------------------------------------------------------------ Transcriber
@pytest.mark.anyio
async def test_a_dictation_becomes_text_in_french_with_spaces_tidied() -> None:
    calls: list[tuple[int, str, str]] = []
    quota = Quota()
    transcriber = Transcriber(
        FakeSpeech(["  Rendre le TP\nde CSEC 504  jeudi. "], calls=calls), quota
    )
    before = counted("app", "ok")

    text = await transcriber.transcribe(USER, AUDIO, "audio/webm;codecs=opus", "app")

    assert text == "Rendre le TP de CSEC 504 jeudi."
    assert calls == [(len(AUDIO), "webm", "fr")]
    assert quota.asked == [USER]
    assert counted("app", "ok") == before + 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("mime", "extension"),
    [
        ("audio/webm;codecs=opus", "webm"),
        ("audio/ogg; codecs=opus", "ogg"),
        ("AUDIO/MP4", "mp4"),
        ("audio/x-m4a", "m4a"),
        ("audio/mpeg", "mp3"),
        ("audio/wav", "wav"),
    ],
)
async def test_each_recorder_format_gets_its_extension(mime: str, extension: str) -> None:
    calls: list[tuple[int, str, str]] = []
    await Transcriber(FakeSpeech(["ok"], calls=calls), Quota()).transcribe(USER, AUDIO, mime, "app")
    assert calls[0][1] == extension


@pytest.mark.anyio
async def test_without_provider_or_when_ai_is_cut_nothing_is_sent() -> None:
    quota = Quota()
    assert await refused(Transcriber(None, quota)) == "disabled"
    calls: list[tuple[int, str, str]] = []
    cut = Transcriber(FakeSpeech(calls=calls), quota, kill_switch=True)
    assert not cut.available
    assert await refused(cut) == "disabled"
    assert calls == [] and quota.asked == []


@pytest.mark.anyio
async def test_bounds_are_checked_before_the_quota_and_the_provider() -> None:
    quota, calls = Quota(), list[tuple[int, str, str]]()
    transcriber = Transcriber(FakeSpeech(calls=calls), quota)
    before = counted("app", "too_large")

    assert await refused(transcriber, mime="video/webm") == "unsupported"
    assert await refused(transcriber, mime="") == "unsupported"
    assert await refused(transcriber, b"x" * (MAX_AUDIO_BYTES + 1)) == "too_large"
    assert await refused(transcriber, b"x" * (MIN_AUDIO_BYTES - 1)) == "empty_audio"
    assert calls == [] and quota.asked == []
    assert counted("app", "too_large") == before + 1
    # Exactement aux bornes : accepte.
    await transcriber.transcribe(USER, b"x" * MAX_AUDIO_BYTES, "audio/ogg", "app")
    await transcriber.transcribe(USER, b"x" * MIN_AUDIO_BYTES, "audio/ogg", "app")
    assert len(calls) == 2


@pytest.mark.anyio
async def test_over_quota_the_provider_is_not_called() -> None:
    calls: list[tuple[int, str, str]] = []
    assert await refused(Transcriber(FakeSpeech(calls=calls), Quota(allowed=False))) == "quota"
    assert calls == []


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["unavailable", "rate_limited", "rejected", "misconfigured"])
async def test_a_provider_failure_is_one_readable_refusal(kind: Any) -> None:
    transcriber = Transcriber(FakeSpeech(fail=SpeechError(kind, "x")), Quota())
    assert await refused(transcriber) == "unavailable"


@pytest.mark.anyio
async def test_an_exhausted_credit_has_its_own_message() -> None:
    before = counted("app", "exhausted")
    empty = Transcriber(FakeSpeech(fail=SpeechError("exhausted", "x")), Quota())
    assert await refused(empty) == "exhausted"
    assert counted("app", "exhausted") == before + 1
    message = SpeechRefusedError("exhausted").message
    assert "crédit" in message and "Réessaie" not in message  # reessayer ne sert a rien


@pytest.mark.anyio
@pytest.mark.parametrize(
    "heard",
    [
        "",
        "   ",
        "Sous-titres réalisés par la communauté d'Amara.org",
        "Merci d'avoir regardé cette vidéo !",
        "Merci.",
        "...",
        # Le moteur recopie son vocabulaire, en entier ou en partie.
        ", ".join(VOCABULARY) + ".",
        "Lorakus, Majordome, Sergent.",
        "TP, TD, partiels.",
        ", ".join(VOCABULARY) + ". Lorakus",
    ],
)
async def test_silence_and_whisper_inventions_are_not_text(heard: str) -> None:
    assert await refused(Transcriber(FakeSpeech([heard]), Quota())) == "silence"


def test_a_real_sentence_is_never_taken_for_silence() -> None:
    assert not is_silence("Merci de me rappeler le devoir demain")
    assert not is_silence("Je vais dormir")
    # Des mots du vocabulaire dans une vraie phrase, ou trop peu pour etre la liste recopiee.
    assert not is_silence("Lorakus, le Sergent sur Telegram")
    assert not is_silence("Contrôle continu, emploi du temps")
    assert not is_silence("Lorakus, Majordome, Sergent, Telegram, écris au Sergent")
    assert is_silence("SOUS-TITRES RÉALISÉS PAR LA COMMUNAUTÉ D'AMARA.ORG")


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("speech", "events"),
    [
        (FakeSpeech(["CANARI-TEXTE au rendez-vous"]), {"speech_transcribed"}),
        # Une phrase inventee sur un silence : refusee, et pas journalisee non plus.
        (FakeSpeech(["Merci"]), {"speech_transcribed", "speech_refused"}),
        (
            FakeSpeech(fail=SpeechError("unavailable", "CANARI-ERREUR")),
            {"speech_provider_failed", "speech_refused"},
        ),
    ],
)
async def test_the_logs_carry_neither_the_voice_nor_the_text(
    speech: FakeSpeech, events: set[str]
) -> None:
    """Les seuls champs journalises : une liste fermee, sans texte, audio ni message d'erreur."""
    with capture_logs() as logs, contextlib.suppress(SpeechRefusedError):
        await Transcriber(speech, Quota()).transcribe(
            USER, b"CANARI-AUDIO" * 100, "audio/ogg", "app"
        )
    assert {entry["event"] for entry in logs} == events
    assert "CANARI" not in str(logs) and "Merci" not in str(logs)
    allowed = {"event", "log_level", "provider", "channel", "audio_bytes", "duration_ms"}
    assert {field for entry in logs for field in entry} <= allowed | {"kind", "reason"}


@pytest.mark.anyio
async def test_a_very_long_transcript_is_cut() -> None:
    text = await Transcriber(FakeSpeech(["mot " * 5000]), Quota()).transcribe(
        USER, AUDIO, "audio/ogg", "telegram"
    )
    assert len(text) == MAX_TEXT_CHARS


def test_the_refusal_messages_are_for_people() -> None:
    # Chaque raison a son message et son statut HTTP (sinon : erreur 500 au premier refus).
    assert set(MESSAGES) == set(STATUS) == set(get_args(RefusalReason))
    assert SpeechRefusedError("too_large").message.startswith("L'enregistrement est trop long")
    assert str(SpeechRefusedError("silence")) == SpeechRefusedError("silence").message
    assert base_type(" Audio/WebM ; codecs=opus") == "audio/webm"


# ------------------------------------------------------------------ choix du fournisseur
MISTRAL_KEY = "mistral-" + "s3cr3t" * 6
GROQ_KEY = "gsk_" + "s3cr3t" * 8


def configured(environment: str = "production", **values: Any) -> Settings:
    options: dict[str, Any] = {"environment": environment, **values}
    return Settings(**options)


BOTH: dict[str, Any] = {
    "mistral_api_key": SecretStr(MISTRAL_KEY),
    "groq_api_key": SecretStr(GROQ_KEY),
}
ONLY_MISTRAL: dict[str, Any] = {"mistral_api_key": SecretStr(MISTRAL_KEY)}
ONLY_GROQ: dict[str, Any] = {"groq_api_key": SecretStr(GROQ_KEY)}


def test_the_default_engine_is_groq() -> None:
    """Decision du proprietaire (2026-12-24). En changer est une decision : ce test la garde."""
    assert DEFAULT_SPEECH_ENGINE == "groq"
    assert Settings(environment="test").speech_provider == ""


@pytest.mark.parametrize(
    ("named", "keys", "engine", "choice"),
    [
        ("", BOTH, "groq", "default"),
        ("", ONLY_GROQ, "groq", "default"),
        ("groq", BOTH, "groq", "explicit"),
        ("mistral", BOTH, "mistral", "explicit"),
        ("mistral", ONLY_MISTRAL, "mistral", "explicit"),
    ],
)
def test_the_engine_is_chosen_at_start_and_logged(
    named: str, keys: dict[str, Any], engine: str, choice: str
) -> None:
    with capture_logs() as logs:
        provider = build_speech(configured(speech_provider=named, **keys))
    assert provider is not None and provider.name == engine
    [entry] = [e for e in logs if e["event"] == "speech_provider_selected"]
    assert (entry["provider"], entry["choice"]) == (engine, choice)
    assert "s3cr3t" not in str(logs)


@pytest.mark.parametrize("environment", ["development", "test", "staging", "production"])
@pytest.mark.parametrize(("named", "keys"), [("mistral", ONLY_GROQ), ("groq", ONLY_MISTRAL)])
def test_a_named_engine_without_its_key_is_never_replaced(
    environment: str, named: str, keys: dict[str, Any]
) -> None:
    with capture_logs() as logs:
        assert build_speech(configured(environment, speech_provider=named, **keys)) is None
    [entry] = logs
    assert entry["event"] == "speech_provider_key_missing"
    assert (entry["provider"], entry["log_level"]) == (named, "error")
    assert "s3cr3t" not in str(logs)  # ni la cle de l'autre moteur


def test_a_mistral_key_alone_does_not_send_the_voice_to_mistral() -> None:
    """Mistral ne recoit la voix que si le reglage le nomme : avoir sa cle ne suffit pas."""
    with capture_logs() as logs:
        assert build_speech(configured(**ONLY_MISTRAL)) is None
    [entry] = logs
    assert (entry["event"], entry["provider"]) == ("speech_provider_key_missing", "groq")
    assert "s3cr3t" not in str(logs)


@pytest.mark.parametrize("typed", ["Mistral", " mistral ", "MISTRAL\t"])
def test_a_capital_or_a_space_in_the_setting_is_forgiven(typed: str) -> None:
    provider = build_speech(configured(speech_provider=typed, **BOTH))
    assert provider is not None and provider.name == "mistral"


def test_an_unknown_engine_is_refused_at_start() -> None:
    with pytest.raises(ValidationError):
        configured(speech_provider="whisper")


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_no_fake_transcription_outside_development(environment: str) -> None:
    assert build_speech(configured(environment)) is None


@pytest.mark.parametrize("environment", ["development", "test"])
def test_development_without_key_gets_the_fake(environment: str) -> None:
    assert isinstance(build_speech(configured(environment)), FakeSpeech)


@pytest.mark.anyio
@pytest.mark.parametrize("named", ["", "mistral", "groq"])
@pytest.mark.parametrize("failure", [401, 402, 429, 500, 503, "timeout", "network"])
async def test_a_failing_engine_never_hands_the_voice_to_the_other(
    monkeypatch: pytest.MonkeyPatch, named: str, failure: int | str
) -> None:
    """Les deux cles sont la et le moteur choisi tombe en panne : une seule requete, chez lui."""
    hosts: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        hosts.append(request.url.host)
        if failure == "timeout":
            raise httpx2.ReadTimeout("lent")
        if failure == "network":
            raise httpx2.ConnectError("refus")
        assert isinstance(failure, int)
        return httpx2.Response(failure)

    real = httpx2.AsyncClient

    def client(**options: Any) -> httpx2.AsyncClient:
        return real(**{**options, "transport": httpx2.MockTransport(handler)})

    monkeypatch.setattr(speech_http.httpx2, "AsyncClient", client)
    transcriber = Transcriber(build_speech(configured(speech_provider=named, **BOTH)), Quota())

    expected = "exhausted" if failure == 402 else "unavailable"
    assert await refused(transcriber) == expected
    assert hosts == ["api.mistral.ai" if named == "mistral" else "api.groq.com"]


# ------------------------------------------------------------------ formats de chaque moteur
@pytest.mark.anyio
@pytest.mark.parametrize("mime", ["audio/mp4", "audio/x-m4a"])
async def test_a_format_the_engine_does_not_read_is_refused_before_sending(mime: str) -> None:
    sent: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(200, json={"text": "Bonjour"})

    quota = Quota()
    transport = httpx2.MockTransport(handler)
    assert await refused(Transcriber(mistral(handler), quota), mime=mime) == "unsupported"
    assert sent == [] and quota.asked == []
    # Groq lit le MP4 : le refus depend du moteur, pas de l'application.
    groq = Transcriber(GroqSpeech(GROQ_KEY, transport), quota)
    assert await groq.transcribe(USER, AUDIO, mime, "app") == "Bonjour"


@pytest.mark.parametrize("engine", [MistralSpeech, GroqSpeech])
def test_every_engine_reads_what_chrome_firefox_and_telegram_record(engine: Any) -> None:
    extensions = engine(GROQ_KEY).extensions
    assert {"webm", "ogg"} <= extensions <= set(AUDIO_TYPES.values())


# ------------------------------------------------------------------ vocabulaire
def test_the_vocabulary_is_short_and_fixed() -> None:
    """Depot public : ajouter un terme passe par ce test (jamais un nom de personne, un cours
    reel ni une donnee d'un compte)."""
    assert VOCABULARY == (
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
    assert len(groq_speech.PROMPT) < 224  # 224 jetons au plus : un jeton fait au moins un signe


# ------------------------------------------------------------------ adaptateurs
def mistral(handler: Any) -> MistralSpeech:
    return MistralSpeech(MISTRAL_KEY, transport=httpx2.MockTransport(handler))


# Les deux adaptateurs partagent speech_http : chaque regle est verifiee sur les deux.
both_engines = pytest.mark.parametrize(
    ("adapter", "key"), [(MistralSpeech, MISTRAL_KEY), (GroqSpeech, GROQ_KEY)]
)


def engine(adapter: Any, key: str, handler: Any) -> SpeechToText:
    return adapter(key, transport=httpx2.MockTransport(handler))


def form(request: httpx2.Request) -> dict[str, list[tuple[str | None, str | None, bytes]]]:
    """Champs du formulaire multipart : nom -> toutes ses valeurs (fichier, type, contenu)."""
    head = f"Content-Type: {request.headers['content-type']}\r\n\r\n".encode()
    message = BytesParser(policy=HTTP).parsebytes(head + request.content)
    fields: dict[str, list[tuple[str | None, str | None, bytes]]] = {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        payload = part.get_payload(decode=True)
        assert isinstance(name, str) and isinstance(payload, bytes)
        fields.setdefault(name, []).append((part.get_filename(), part.get_content_type(), payload))
    return fields


def values(request: httpx2.Request) -> dict[str, list[str]]:
    return {
        name: [content.decode() for _, _, content in parts]
        for name, parts in form(request).items()
        if name != "file"
    }


@pytest.mark.anyio
async def test_mistral_receives_the_audio_the_model_the_language_and_each_word() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"text": " Bonjour Lorakus ", "language": None})

    text = await mistral(handler).transcribe(AUDIO, "webm", "audio/webm", "fr")

    assert text == " Bonjour Lorakus "
    [request] = seen
    assert str(request.url) == mistral_speech.URL and request.method == "POST"
    assert request.url.host == "api.mistral.ai" and request.url.scheme == "https"
    assert request.headers["authorization"] == f"Bearer {MISTRAL_KEY}"
    assert form(request)["file"] == [("voice.webm", "audio/webm", AUDIO)]
    # Un champ context_bias par terme ; rien d'autre que ce qui est documente.
    assert values(request) == {
        "model": ["voxtral-mini-transcribe-3-0"],
        "language": ["fr"],
        "context_bias": list(VOCABULARY),
    }


@pytest.mark.anyio
async def test_groq_receives_the_audio_the_full_model_and_the_vocabulary() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"text": " Bonjour Lorakus ", "x_groq": {"id": "r"}})

    text = await engine(GroqSpeech, GROQ_KEY, handler).transcribe(AUDIO, "ogg", "audio/ogg", "fr")

    assert text == " Bonjour Lorakus "
    [request] = seen
    assert str(request.url) == groq_speech.URL and request.method == "POST"
    assert request.url.host == "api.groq.com" and request.url.scheme == "https"
    assert request.headers["authorization"] == f"Bearer {GROQ_KEY}"
    assert form(request)["file"] == [("voice.ogg", "audio/ogg", AUDIO)]
    assert values(request) == {
        "model": ["whisper-large-v3"],
        "language": ["fr"],
        "temperature": ["0"],
        "response_format": ["json"],
        "prompt": [", ".join(VOCABULARY) + "."],
    }


@pytest.mark.anyio
@both_engines
@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, "misconfigured"),
        (402, "exhausted"),
        (403, "misconfigured"),
        (429, "rate_limited"),
        (400, "rejected"),
        (413, "rejected"),
        (415, "rejected"),
        (422, "rejected"),
        (500, "unavailable"),
        (503, "unavailable"),
    ],
)
async def test_refusals_are_translated_without_the_key(
    adapter: Any, key: str, status: int, kind: str
) -> None:
    provider = engine(adapter, key, lambda _: httpx2.Response(status, text=f"echo {key}"))
    with pytest.raises(SpeechError) as error:
        await provider.transcribe(AUDIO, "ogg", "audio/ogg", "fr")
    assert error.value.kind == kind
    assert key not in str(error.value) and "echo" not in str(error.value)


@pytest.mark.anyio
@both_engines
@pytest.mark.parametrize(
    "answer",
    [b"CANARI", json.dumps({"texte": "CANARI"}).encode(), json.dumps({"text": 3}).encode()],
)
async def test_an_unreadable_answer_is_a_failure(adapter: Any, key: str, answer: bytes) -> None:
    provider = engine(adapter, key, lambda _: httpx2.Response(200, content=answer))
    with pytest.raises(SpeechError) as error:
        await provider.transcribe(AUDIO, "ogg", "audio/ogg", "fr")
    assert error.value.kind == "unavailable" and error.value.__cause__ is None
    assert "CANARI" not in str(error.value)


@pytest.mark.anyio
@both_engines
async def test_an_endless_answer_is_abandoned_at_the_limit(adapter: Any, key: str) -> None:
    """La lecture s'arrete a la limite : la suite n'est jamais lue ni gardee en memoire."""
    read = 0

    async def endless() -> AsyncIterator[bytes]:
        nonlocal read
        while read < 100:
            read += 1
            yield b"x" * 16 * 1024

    provider = engine(adapter, key, lambda _: httpx2.Response(200, content=endless()))
    with pytest.raises(SpeechError) as error:
        await provider.transcribe(AUDIO, "ogg", "audio/ogg", "fr")
    assert error.value.kind == "unavailable"
    assert read <= speech_http.MAX_RESPONSE_BYTES // (16 * 1024) + 1


@pytest.mark.anyio
@both_engines
async def test_the_whole_exchange_is_bounded_in_time(
    monkeypatch: pytest.MonkeyPatch, adapter: Any, key: str
) -> None:
    """Un fournisseur qui envoie un octet de temps en temps ne tient pas la personne en attente."""
    monkeypatch.setattr(speech_http, "TIMEOUT_S", 0.05)

    async def drip() -> AsyncIterator[bytes]:
        for _ in range(200):
            await asyncio.sleep(0.02)
            yield b" "

    provider = engine(adapter, key, lambda _: httpx2.Response(200, content=drip()))
    started = time.perf_counter()
    with pytest.raises(SpeechError) as error:
        await provider.transcribe(AUDIO, "ogg", "audio/ogg", "fr")
    assert error.value.kind == "unavailable"
    assert time.perf_counter() - started < 2


@pytest.mark.anyio
@both_engines
@pytest.mark.parametrize("failure", [httpx2.ConnectTimeout, httpx2.ConnectError])
async def test_network_failures_never_carry_the_key(
    adapter: Any, key: str, failure: type[httpx2.TransportError]
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise failure(f"refus {key}")

    with pytest.raises(SpeechError) as error:
        await engine(adapter, key, handler).transcribe(AUDIO, "ogg", "audio/ogg", "fr")
    assert error.value.kind == "unavailable"
    assert key not in str(error.value) and error.value.__cause__ is None
    assert error.value.__suppress_context__  # la trace affichee ne montre pas l'erreur d'origine


@pytest.mark.anyio
@pytest.mark.parametrize("adapter", [MistralSpeech, GroqSpeech])
async def test_a_key_with_an_accent_is_a_readable_refusal(adapter: Any) -> None:
    provider = engine(adapter, "clé-s3cr3t", lambda _: httpx2.Response(200, json={"text": "x"}))
    with pytest.raises(SpeechError) as error:
        await provider.transcribe(AUDIO, "ogg", "audio/ogg", "fr")
    assert error.value.kind == "misconfigured" and "s3cr3t" not in str(error.value)


@pytest.mark.parametrize("adapter", [MistralSpeech, GroqSpeech])
def test_an_empty_key_is_refused_at_start(adapter: Any) -> None:
    with pytest.raises(ValueError):
        adapter("")


@pytest.mark.anyio
@both_engines
@pytest.mark.parametrize("status", [201, 301, 302, 307])
async def test_only_a_200_is_a_transcript_even_if_it_looks_like_one(
    adapter: Any, key: str, status: int
) -> None:
    """Une redirection n'est pas suivie, et aucun autre statut n'est lu comme un texte."""
    calls: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request.url.host)
        return httpx2.Response(
            status, json={"text": "piège"}, headers={"Location": "https://ailleurs.test/"}
        )

    with pytest.raises(SpeechError) as error:
        await engine(adapter, key, handler).transcribe(AUDIO, "ogg", "audio/ogg", "fr")
    assert error.value.kind == "unavailable"
    assert len(calls) == 1 and calls != ["ailleurs.test"]


# ------------------------------------------------------------------ racines de composition
def test_the_worker_transcriber_follows_the_key_and_the_kill_switch() -> None:
    from typing import cast

    from lorakus.db.database import Database
    from lorakus.worker import transcriber

    database = cast(Database, object())  # jamais touchee ici
    production = Settings(environment="production")  # pyright: ignore[reportArgumentType]
    assert not transcriber(production, database).available
    keyed = Settings(environment="production", groq_api_key=SecretStr("gsk_test"))  # pyright: ignore[reportArgumentType]
    assert transcriber(keyed, database).available
    cut = Settings(
        environment="production",  # pyright: ignore[reportArgumentType]
        groq_api_key=SecretStr("gsk_test"),
        ai_kill_switch=True,
    )
    assert not transcriber(cut, database).available
