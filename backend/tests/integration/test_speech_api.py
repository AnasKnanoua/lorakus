"""Dictee de l'application (PR 63, ADR 0045) : /api/v1/speech de bout en bout.

Sur PostgreSQL (rythme compte en base, sous la RLS) ; le fournisseur est FakeSpeech. Rien
n'est ecrit en base a part les compteurs de rythme : ni l'audio, ni le texte.
"""

import asyncio
from typing import Any, cast

import pytest
from conftest import (
    BASE_URL,
    OWNER_EMAIL,
    OWNER_PASSWORD,
    create_user_sync,
    migrator_sql,
    wipe_identity,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY
from test_academic_api import other_user
from test_chat_tools import owner as owner

from lorakus.ai.speech import MAX_AUDIO_BYTES, MAX_SECONDS, FakeSpeech, SpeechError, Transcriber
from lorakus.api.app import create_app
from lorakus.core.ratelimit.service import RateLimiter, SpeechCallQuota
from lorakus.settings import get_settings

pytestmark = pytest.mark.integration

BASE = "/api/v1/speech"
TRANSCRIBE = f"{BASE}/transcriptions"
AUDIO = b"\x1a\x45\xdf\xa3" + b"v" * 6000
WEBM = {"Content-Type": "audio/webm;codecs=opus"}


def provide(
    client: TestClient,
    speech: FakeSpeech | None,
    *,
    per_minute: int = 10,
    kill_switch: bool = False,
) -> None:
    """Remplace la transcription de l'application (meme limiteur, en base)."""
    app = cast(FastAPI, client.app)
    limiter = cast(RateLimiter, app.state.rate_limiter)
    app.state.transcriber = Transcriber(
        speech,
        SpeechCallQuota(limiter, per_minute=per_minute, per_day=150),
        kill_switch=kill_switch,
    )


def speech_refusals(reason: str) -> float:
    value = REGISTRY.get_sample_value(
        "lorakus_speech_transcriptions_total", {"channel": "app", "outcome": reason}
    )
    return value or 0.0


def sql(query: str) -> list[tuple[Any, ...]]:
    return asyncio.run(migrator_sql(query))


def test_a_dictation_comes_back_as_text_and_nothing_is_stored(owner: TestClient) -> None:
    calls: list[tuple[int, str, str]] = []
    provide(owner, FakeSpeech(["Rappelle-moi le TP de CSEC 504 jeudi."], calls=calls))

    response = owner.post(TRANSCRIBE, content=AUDIO, headers=WEBM)

    assert response.status_code == 200
    assert response.json() == {"text": "Rappelle-moi le TP de CSEC 504 jeudi."}
    assert calls == [(len(AUDIO), "webm", "fr")]
    counters = "SELECT bucket, hits FROM lorakus.core_rate_limits WHERE bucket LIKE 'speech.%'"
    assert sorted(sql(counters)) == [("speech.day", 1), ("speech.minute", 1)]
    # Aucune trace du texte (journal d'audit, idees, conversations, memoire).
    for table in ("core_audit_events", "proj_ideas", "asst_messages", "core_memory_facts"):
        rows = sql(f"SELECT count(*) FROM lorakus.{table} t WHERE t::text LIKE '%CSEC%'")  # noqa: S608 (noms fixes)
        assert rows == [(0,)], table


def test_the_status_says_whether_the_button_should_appear(owner: TestClient) -> None:
    assert owner.get(BASE).json() == {"available": True, "max_seconds": MAX_SECONDS}
    provide(owner, None)
    assert owner.get(BASE).json() == {"available": False, "max_seconds": MAX_SECONDS}
    provide(owner, FakeSpeech(), kill_switch=True)
    assert owner.get(BASE).json()["available"] is False
    refused = owner.post(TRANSCRIBE, content=AUDIO, headers=WEBM)
    assert refused.status_code == 503
    assert refused.json() == {
        "detail": "La dictée n'est pas disponible pour le moment. Écris ton message."
    }


def test_formats_and_sizes_are_checked(owner: TestClient) -> None:
    calls: list[tuple[int, str, str]] = []
    provide(owner, FakeSpeech(calls=calls))
    assert (
        owner.post(TRANSCRIBE, content=AUDIO, headers={"Content-Type": "video/mp4"}).status_code
        == 415
    )
    assert owner.post(TRANSCRIBE, content=AUDIO).status_code == 415  # aucun type
    empty = owner.post(TRANSCRIBE, content=b"", headers=WEBM)
    assert empty.status_code == 422 and empty.json()["detail"] == "L'enregistrement est vide."
    big = owner.post(TRANSCRIBE, content=b"x" * (MAX_AUDIO_BYTES + 1), headers=WEBM)
    assert big.status_code == 413
    assert big.json()["detail"].startswith("L'enregistrement est trop long")
    assert calls == []
    # Arrete pendant la lecture, avant le Transcriber (qui compte ses propres refus).
    refused_by_transcriber = speech_refusals("too_large")
    lying = owner.post(
        TRANSCRIBE,
        content=iter([b"x" * MAX_AUDIO_BYTES, b"x"]),
        headers=WEBM,
    )
    assert lying.status_code == 413
    assert speech_refusals("too_large") == refused_by_transcriber
    assert calls == []


def test_silence_and_provider_failures_are_readable(owner: TestClient) -> None:
    provide(owner, FakeSpeech(["Sous-titres réalisés par la communauté d'Amara.org"]))
    silent = owner.post(TRANSCRIBE, content=AUDIO, headers=WEBM)
    assert silent.status_code == 422
    assert silent.json()["detail"].startswith("Je n'ai rien entendu")
    provide(owner, FakeSpeech(fail=SpeechError("unavailable", "panne")))
    down = owner.post(TRANSCRIBE, content=AUDIO, headers=WEBM)
    assert down.status_code == 503
    assert down.json()["detail"] == "La transcription n'a pas répondu. Réessaie dans un instant."


def test_too_many_dictations_wait_a_minute(owner: TestClient) -> None:
    calls: list[tuple[int, str, str]] = []
    provide(owner, FakeSpeech(calls=calls), per_minute=2)
    assert [owner.post(TRANSCRIBE, content=AUDIO, headers=WEBM).status_code for _ in range(2)] == [
        200,
        200,
    ]
    third = owner.post(TRANSCRIBE, content=AUDIO, headers=WEBM)
    assert third.status_code == 429
    assert third.headers["retry-after"] == "60"
    assert third.json()["detail"] == "Trop de dictées d'affilée. Réessaie dans un moment."
    assert len(calls) == 2


def test_a_dictation_needs_a_session_and_the_app_origin(owner: TestClient) -> None:
    calls: list[tuple[int, str, str]] = []
    provide(owner, FakeSpeech(calls=calls))
    stranger = TestClient(cast(FastAPI, owner.app), base_url=BASE_URL)
    assert stranger.get(BASE).status_code == 401
    assert stranger.post(TRANSCRIBE, content=AUDIO, headers=WEBM).status_code == 401
    elsewhere = owner.post(
        TRANSCRIBE, content=AUDIO, headers={**WEBM, "Origin": "https://evil.example"}
    )
    assert elsewhere.status_code == 403
    assert calls == []


def test_the_quota_is_counted_per_user(owner: TestClient) -> None:
    """Le compteur est sous la RLS : un autre compte a son propre rythme."""
    provide(owner, FakeSpeech(), per_minute=1)
    assert owner.post(TRANSCRIBE, content=AUDIO, headers=WEBM).status_code == 200
    assert owner.post(TRANSCRIBE, content=AUDIO, headers=WEBM).status_code == 429
    other = other_user(owner)
    assert other.post(TRANSCRIBE, content=AUDIO, headers=WEBM).status_code == 200


def test_the_ai_kill_switch_also_cuts_dictation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Configuration reelle de l'application (create_app), sans remplacement du Transcriber."""
    monkeypatch.setenv("LORAKUS_AI_KILL_SWITCH", "true")
    get_settings.cache_clear()
    asyncio.run(wipe_identity())
    with TestClient(create_app(), base_url=BASE_URL) as client:
        create_user_sync()
        login = {"email": OWNER_EMAIL, "password": OWNER_PASSWORD}
        assert client.post("/api/v1/auth/login", json=login).status_code == 204
        assert client.get(BASE).json()["available"] is False
        assert client.post(TRANSCRIBE, content=AUDIO, headers=WEBM).status_code == 503
