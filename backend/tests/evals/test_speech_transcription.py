"""Banc : transcrire la voix (PR 63, ADR 0045), avec le vrai fournisseur a la demande.

Clips en voix synthetique (espeak-ng, fr), generes pour ce banc : aucune voix reelle dans le
depot. Ils sont plus difficiles qu'une vraie voix (prononciation robotique) ; la recette avec
la voix du proprietaire se fait a la main (PROJECT_STATE.md, PR 63).

Objectifs fixes avant mesure : taux d'erreur sur les mots (WER, compare sans casse, accents ni
ponctuation) de 20 % au plus en moyenne, et le silence jamais pris pour du texte (Whisper
invente des phrases sur un silence ; le Transcriber doit les refuser).

Avec le faux fournisseur, a chaque CI : le chemin complet (Transcriber, rapport) est rejoue.
Le rapport garde le texte brut de chaque reponse, ratee ou non.
"""

import json
import os
import time
import unicodedata
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from lorakus.ai.providers.groq_speech import MODEL, GroqSpeech
from lorakus.ai.speech import FakeSpeech, SpeechRefusedError, SpeechToText, Transcriber

pytestmark = pytest.mark.anyio

API_KEY = os.environ.get("LORAKUS_EVAL_GROQ_API_KEY", "")
WER_OBJECTIVE = 0.20  # fixe avant mesure
CLIPS = Path(__file__).parent / "speech"
CASES: list[dict[str, Any]] = json.loads((CLIPS / "cases.json").read_text("utf-8"))["cases"]
REPORT = os.environ.get("LORAKUS_SPEECH_EVAL_REPORT", "")


class Unlimited:
    async def allow(self, user_id: uuid.UUID) -> bool:
        return True


def words(text: str) -> list[str]:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    kept = "".join(c if c.isalnum() else " " for c in decomposed if not unicodedata.combining(c))
    return kept.split()


def wer(expected: str, heard: str) -> float:
    """Distance d'edition sur les mots, rapportee au nombre de mots attendus."""
    ref, hyp = words(expected), words(heard)
    previous = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        current = [i]
        for j, h in enumerate(hyp, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (r != h)))
        previous = current
    return previous[-1] / max(1, len(ref))


def test_word_error_rate_counts_words_not_accents() -> None:
    assert wer("C'est fait, j'ai fini.", "c est FAIT j ai fini") == 0
    assert wer("un deux trois quatre", "un trois quatre") == 0.25
    assert wer("un deux", "un deux trois quatre") == 1.0


def provider() -> tuple[str, SpeechToText]:
    if API_KEY:
        return f"groq:{MODEL}", GroqSpeech(API_KEY)
    # Faux fournisseur : il rend le texte attendu, et une phrase inventee pour le silence.
    replies = [
        case["expected"] or "Sous-titres réalisés par la communauté d'Amara.org" for case in CASES
    ]
    return "fake", FakeSpeech(replies)


async def test_transcription_bench() -> None:
    name, speech = provider()
    transcriber = Transcriber(speech, Unlimited())
    results: list[dict[str, Any]] = []
    for case in CASES:
        audio = (CLIPS / case["file"]).read_bytes()
        started = time.perf_counter()
        try:
            heard: str | None = await transcriber.transcribe(
                uuid.uuid4(), audio, "audio/ogg", "app"
            )
            refusal = None
        except SpeechRefusedError as refused:
            heard, refusal = None, refused.reason
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        expected = case["expected"]
        if expected is None:  # silence : doit etre refuse
            passed, score = refusal == "silence", None
        else:
            score = wer(expected, heard or "")
            passed = refusal is None and score <= WER_OBJECTIVE
        results.append(
            {
                "id": case["id"],
                "expected": expected,
                "heard": heard,
                "refusal": refusal,
                "wer": None if score is None else round(score, 3),
                "ms": elapsed_ms,
                "passed": passed,
            }
        )
    scored = [r["wer"] for r in results if r["wer"] is not None]
    mean = sum(scored) / len(scored)
    silence_ok = all(r["passed"] for r in results if r["expected"] is None)
    report = {
        "model": name,
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "mean_wer": round(mean, 3),
        "objective_wer": WER_OBJECTIVE,
        "silence_refused": silence_ok,
        "cases": results,
    }
    if REPORT:
        Path(REPORT).write_text(  # noqa: ASYNC240 (fin du banc, rien ne tourne en parallele)
            json.dumps(report, ensure_ascii=False, indent=2), "utf-8"
        )
    failed = [r for r in results if not r["passed"]]
    assert mean <= WER_OBJECTIVE and silence_ok, json.dumps(failed, ensure_ascii=False, indent=2)
