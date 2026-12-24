"""Transcription de la voix (PR 63, ADR 0045) : bornes du Transcriber, silence, adaptateur Groq."""

import json
import uuid
from email.parser import BytesParser
from email.policy import HTTP
from typing import Any

import httpx2
import pytest
from prometheus_client import REGISTRY
from pydantic import SecretStr

from lorakus.ai.providers import build_speech
from lorakus.ai.providers.groq_speech import MODEL, URL, GroqSpeech
from lorakus.ai.speech import (
    MAX_AUDIO_BYTES,
    MAX_TEXT_CHARS,
    MIN_AUDIO_BYTES,
    FakeSpeech,
    SpeechError,
    SpeechRefusedError,
    Transcriber,
    base_type,
    is_silence,
)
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
@pytest.mark.parametrize(
    "heard",
    [
        "",
        "   ",
        "Sous-titres réalisés par la communauté d'Amara.org",
        "Merci d'avoir regardé cette vidéo !",
        "Merci.",
        "...",
    ],
)
async def test_silence_and_whisper_inventions_are_not_text(heard: str) -> None:
    assert await refused(Transcriber(FakeSpeech([heard]), Quota())) == "silence"


def test_a_real_sentence_is_never_taken_for_silence() -> None:
    assert not is_silence("Merci de me rappeler le devoir demain")
    assert not is_silence("Je vais dormir")
    assert is_silence("SOUS-TITRES RÉALISÉS PAR LA COMMUNAUTÉ D'AMARA.ORG")


@pytest.mark.anyio
async def test_a_very_long_transcript_is_cut() -> None:
    text = await Transcriber(FakeSpeech(["mot " * 5000]), Quota()).transcribe(
        USER, AUDIO, "audio/ogg", "telegram"
    )
    assert len(text) == MAX_TEXT_CHARS


def test_the_refusal_messages_are_for_people() -> None:
    assert SpeechRefusedError("too_large").message.startswith("L'enregistrement est trop long")
    assert str(SpeechRefusedError("silence")) == SpeechRefusedError("silence").message
    assert base_type(" Audio/WebM ; codecs=opus") == "audio/webm"


# ------------------------------------------------------------------ choix du fournisseur
@pytest.mark.parametrize("environment", ["staging", "production"])
def test_no_fake_transcription_outside_development(environment: str) -> None:
    settings = Settings(environment=environment)  # pyright: ignore[reportArgumentType]
    assert build_speech(settings) is None
    with_key = Settings(environment=environment, groq_api_key=SecretStr("gsk_test"))  # pyright: ignore[reportArgumentType]
    assert isinstance(build_speech(with_key), GroqSpeech)


@pytest.mark.parametrize("environment", ["development", "test"])
def test_development_without_key_gets_the_fake(environment: str) -> None:
    settings = Settings(environment=environment)  # pyright: ignore[reportArgumentType]
    assert isinstance(build_speech(settings), FakeSpeech)


# ------------------------------------------------------------------ adaptateur Groq
KEY = "gsk_" + "s3cr3t" * 8


def groq(handler: Any) -> GroqSpeech:
    return GroqSpeech(KEY, transport=httpx2.MockTransport(handler))


def form(request: httpx2.Request) -> dict[str, tuple[str | None, str | None, bytes]]:
    """Champs du formulaire multipart : nom -> (nom de fichier, type, contenu)."""
    head = f"Content-Type: {request.headers['content-type']}\r\n\r\n".encode()
    message = BytesParser(policy=HTTP).parsebytes(head + request.content)
    fields: dict[str, tuple[str | None, str | None, bytes]] = {}
    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        payload = part.get_payload(decode=True)
        assert isinstance(name, str) and isinstance(payload, bytes)
        fields[name] = (part.get_filename(), part.get_content_type(), payload)
    return fields


@pytest.mark.anyio
async def test_groq_receives_the_audio_the_model_and_the_language() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json={"text": " Bonjour Lorakus ", "x_groq": {"id": "r"}})

    text = await groq(handler).transcribe(AUDIO, "ogg", "audio/ogg", "fr")

    assert text == " Bonjour Lorakus "
    [request] = seen
    assert str(request.url) == URL and request.method == "POST"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    fields = form(request)
    assert fields["file"] == ("voice.ogg", "audio/ogg", AUDIO)
    assert fields["model"][2] == MODEL.encode()
    assert fields["language"][2] == b"fr"
    assert fields["temperature"][2] == b"0"
    assert fields["response_format"][2] == b"json"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, "misconfigured"),
        (403, "misconfigured"),
        (429, "rate_limited"),
        (400, "rejected"),
        (413, "rejected"),
        (415, "rejected"),
        (500, "unavailable"),
        (503, "unavailable"),
        (302, "unavailable"),
    ],
)
async def test_groq_refusals_are_translated_without_the_key(status: int, kind: str) -> None:
    provider = groq(lambda request: httpx2.Response(status, text=f"echo {KEY}"))
    with pytest.raises(SpeechError) as error:
        await provider.transcribe(AUDIO, "ogg", "audio/ogg", "fr")
    assert error.value.kind == kind
    assert KEY not in str(error.value)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "answer",
    [b"pas du json", json.dumps({"texte": "x"}).encode(), json.dumps({"text": 3}).encode()],
)
async def test_an_unreadable_groq_answer_is_a_failure(answer: bytes) -> None:
    provider = groq(lambda request: httpx2.Response(200, content=answer))
    with pytest.raises(SpeechError) as error:
        await provider.transcribe(AUDIO, "ogg", "audio/ogg", "fr")
    assert error.value.kind == "unavailable"


@pytest.mark.anyio
async def test_an_oversized_groq_answer_is_a_failure() -> None:
    provider = groq(lambda request: httpx2.Response(200, json={"text": "x" * 70_000}))
    with pytest.raises(SpeechError):
        await provider.transcribe(AUDIO, "ogg", "audio/ogg", "fr")


@pytest.mark.anyio
@pytest.mark.parametrize(
    "failure", [httpx2.ConnectTimeout("lent"), httpx2.ConnectError(f"refus {KEY}")]
)
async def test_network_failures_never_carry_the_key(failure: Exception) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise failure

    with pytest.raises(SpeechError) as error:
        await groq(handler).transcribe(AUDIO, "ogg", "audio/ogg", "fr")
    assert error.value.kind == "unavailable"
    assert KEY not in str(error.value) and error.value.__cause__ is None


def test_an_empty_key_is_refused_at_start() -> None:
    with pytest.raises(ValueError):
        GroqSpeech("")


@pytest.mark.anyio
@pytest.mark.parametrize("status", [201, 301, 302, 307])
async def test_only_a_200_is_a_transcript_even_if_it_looks_like_one(status: int) -> None:
    """Une redirection ou un autre statut n'est jamais lu comme un texte."""
    provider = groq(lambda request: httpx2.Response(status, json={"text": "piège"}))
    with pytest.raises(SpeechError) as error:
        await provider.transcribe(AUDIO, "ogg", "audio/ogg", "fr")
    assert error.value.kind == "unavailable"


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
