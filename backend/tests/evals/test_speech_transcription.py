"""Banc : transcrire la voix (PR 63 et 63b, ADR 0045), avec les vrais moteurs a la demande.

Un passage et un rapport par moteur dont la cle d'evaluation existe. Un moteur sans cle ou sans
credit (402) est « non mesure » : saute, et le resume du job le dit. Sauf le moteur par defaut :
sans mesure de lui, le job echoue.

Clips en voix synthetique (espeak-ng, fr), generes pour ce banc : aucune voix reelle dans le
depot. Ils sont plus difficiles qu'une vraie voix (prononciation robotique) ; la recette avec
la voix du proprietaire se fait a la main (PROJECT_STATE.md, PR 63).

Objectifs fixes avant mesure : taux d'erreur sur les mots (WER, compare sans casse, accents ni
ponctuation) de 20 % au plus en moyenne, et le silence jamais pris pour du texte (Whisper
invente des phrases sur un silence ; le Transcriber doit les refuser).

Avec le faux fournisseur, a chaque CI : le chemin complet (Transcriber, rapport) est rejoue.
Le rapport garde le texte brut de chaque reponse, ratee ou non.

Le vocabulaire fourni aux moteurs contient des mots courants (« TP », « partiels ») presents
dans deux clips : le banc mesure le reglage de la production, vocabulaire compris.
"""

import json
import os
import time
import unicodedata
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from lorakus.ai.providers import DEFAULT_SPEECH_ENGINE, groq_speech, mistral_speech
from lorakus.ai.providers.groq_speech import GroqSpeech
from lorakus.ai.providers.mistral_speech import MistralSpeech
from lorakus.ai.speech import (
    FakeSpeech,
    SpeechError,
    SpeechRefusedError,
    SpeechToText,
    Transcriber,
)

pytestmark = pytest.mark.anyio

# Moteur -> (cle d'evaluation, modele, adaptateur). Memes noms que LORAKUS_SPEECH_PROVIDER.
ENGINES: dict[str, tuple[str, str, Callable[[str], SpeechToText]]] = {
    "mistral": (
        os.environ.get("LORAKUS_EVAL_MISTRAL_API_KEY", ""),
        mistral_speech.MODEL,
        MistralSpeech,
    ),
    "groq": (os.environ.get("LORAKUS_EVAL_GROQ_API_KEY", ""), groq_speech.MODEL, GroqSpeech),
}
WER_OBJECTIVE = 0.20  # fixe avant mesure
CLIPS = Path(__file__).parent / "speech"
CASES: list[dict[str, Any]] = json.loads((CLIPS / "cases.json").read_text("utf-8"))["cases"]
# Dossier des rapports : un fichier <moteur>.json par moteur mesure.
REPORTS = os.environ.get("LORAKUS_SPEECH_EVAL_REPORTS", "")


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


class NoCreditError(Exception):
    """Le fournisseur refuse faute de credit : le moteur n'est pas mesure."""


async def evaluate(name: str, speech: SpeechToText) -> dict[str, Any]:
    """Passage complet du banc pour un moteur : WER moyen, silence, detail de chaque clip."""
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
            if refused.reason == "exhausted":
                raise NoCreditError from None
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
    return {
        "model": name,
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "mean_wer": round(mean, 3),
        "objective_wer": WER_OBJECTIVE,
        "silence_refused": silence_ok,
        "passed": mean <= WER_OBJECTIVE and silence_ok,
        "cases": results,
    }


def failures(report: dict[str, Any]) -> str:
    failed = [r for r in report["cases"] if not r["passed"]]
    return json.dumps(failed, ensure_ascii=False, indent=2)


async def test_the_bench_itself_with_a_fake_engine() -> None:
    """A chaque CI : le texte attendu passe, une phrase inventee sur le silence est refusee."""
    invented = "Sous-titres réalisés par la communauté d'Amara.org"
    report = await evaluate("fake", FakeSpeech([c["expected"] or invented for c in CASES]))
    assert report["passed"], failures(report)
    assert report["mean_wer"] == 0

    # Un moteur qui entend autre chose, ou du texte dans le silence, rate le banc.
    wrong = await evaluate("fake", FakeSpeech(["tout autre chose"] * len(CASES)))
    assert not wrong["passed"] and not wrong["silence_refused"]
    assert wrong["cases"][0]["heard"] == "tout autre chose"  # texte brut garde
    talkative = [c["expected"] or "Je vous écoute." for c in CASES]
    assert not (await evaluate("fake", FakeSpeech(talkative)))["passed"]


async def measure(engine: str, model: str, speech: SpeechToText, folder: Path | None) -> str:
    """Mesure un moteur, ecrit son rapport et verifie les objectifs. Rend la raison pour laquelle
    il n'est pas mesure, ou une chaine vide."""

    def write(report: dict[str, Any]) -> None:
        if folder is not None:
            text = json.dumps(report, ensure_ascii=False, indent=2)
            (folder / f"{engine}.json").write_text(text, "utf-8")

    try:
        report = await evaluate(f"{engine}:{model}", speech)
    except NoCreditError:
        reason = "pas de credits (402)"
        write({"model": f"{engine}:{model}", "unmeasured": reason})
        assert engine != DEFAULT_SPEECH_ENGINE, f"moteur par defaut non mesure : {reason}"
        return reason
    write(report)
    assert report["passed"], failures(report)
    return ""


async def test_an_engine_without_credit_is_not_measured(tmp_path: Path) -> None:
    broke = SpeechError("exhausted", "402")
    reason = await measure("mistral", "m", FakeSpeech(fail=broke), tmp_path)
    assert reason == "pas de credits (402)"
    report = json.loads((tmp_path / "mistral.json").read_text("utf-8"))
    assert report == {"model": "mistral:m", "unmeasured": reason}
    with pytest.raises(AssertionError, match="non mesure"):  # lui doit etre mesure
        await measure(DEFAULT_SPEECH_ENGINE, "m", FakeSpeech(fail=broke), tmp_path)
    # Une autre panne n'est pas « non mesure » : c'est un echec du banc.
    with pytest.raises(AssertionError, match="unavailable"):
        await measure("mistral", "m", FakeSpeech(fail=SpeechError("unavailable", "x")), tmp_path)


@pytest.mark.parametrize("engine", sorted(ENGINES))
async def test_a_real_engine_meets_the_objectives(engine: str) -> None:
    key, model, adapter = ENGINES[engine]
    if not key:
        pytest.skip(f"{engine} non mesure : cle d'evaluation absente (model-eval.yml)")
    unmeasured = await measure(engine, model, adapter(key), Path(REPORTS) if REPORTS else None)
    if unmeasured:
        pytest.skip(f"{engine} non mesure : {unmeasured}")
