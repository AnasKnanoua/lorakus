"""Adaptateurs des fournisseurs d'IA. Importes uniquement par les racines de composition (api,
et worker depuis la PR 61 pour les messages Telegram).

ONNX Runtime (embeddings) n'est charge que par build_embedder : le worker n'en a pas besoin et
y gagne environ 26 Mo (mesure du 2026-12-13).

Le Core et les modules n'importent jamais ce paquet (import-linter) : ils passent par le
ModelRouter, qui ne connait que le port AIProvider.
"""

from collections.abc import Callable
from typing import Final, Literal

import structlog

from lorakus.ai.embeddings import Embedder, EmbeddingError, FakeEmbedder
from lorakus.ai.port import AIProvider
from lorakus.ai.providers.anthropic import AnthropicProvider
from lorakus.ai.providers.groq_speech import GroqSpeech
from lorakus.ai.providers.mistral_speech import MistralSpeech
from lorakus.ai.speech import FakeSpeech, SpeechToText
from lorakus.ai.testing import FakeProvider
from lorakus.settings import Settings

log = structlog.get_logger("lorakus.ai")

# Environnements ou le faux fournisseur peut repondre. Jamais staging ni production :
# une reponse inventee y passerait pour une vraie.
FAKE_ALLOWED = frozenset({"development", "test"})

SpeechEngine = Literal["mistral", "groq"]


def build_providers(settings: Settings) -> dict[str, AIProvider]:
    """Fournisseurs configures pour cet environnement, indexes par nom."""
    providers: dict[str, AIProvider] = {}
    key = settings.anthropic_api_key.get_secret_value()
    if key:
        providers["anthropic"] = AnthropicProvider(key)
    if settings.environment in FAKE_ALLOWED:
        providers["fake"] = FakeProvider()
    return providers


SPEECH_ADAPTERS: Final[dict[SpeechEngine, Callable[[str], SpeechToText]]] = {
    "mistral": MistralSpeech,
    "groq": GroqSpeech,
}
# Moteur de transcription quand LORAKUS_SPEECH_PROVIDER est vide : le premier dont la cle existe
# (D-P : Voxtral par defaut, Groq en second). Seul endroit ou ce choix est ecrit : pour changer
# de moteur par defaut, inverser cette ligne.
DEFAULT_SPEECH_ORDER: Final[tuple[SpeechEngine, ...]] = ("mistral", "groq")


def build_speech(settings: Settings) -> SpeechToText | None:
    """Fournisseur de transcription, choisi une fois au demarrage (PR 63 et 63b, ADR 0045).

    - Moteur nomme (LORAKUS_SPEECH_PROVIDER) : celui-la et aucun autre. Sans sa cle : erreur au
      journal et pas de transcription. L'application demarre quand meme : une cle de voix
      manquante ne doit pas arreter le chat ni les rappels.
    - Aucun moteur nomme : le premier de DEFAULT_SPEECH_ORDER dont la cle existe.
    - Aucune cle : transcription simulee en developpement et en test, aucune en staging et en
      production (pas de bouton micro ; un message vocal Telegram recoit une explication).

    Un seul fournisseur est rendu : aucune bascule vers l'autre pendant une panne.
    """
    keys: dict[SpeechEngine, str] = {
        "mistral": settings.mistral_api_key.get_secret_value(),
        "groq": settings.groq_api_key.get_secret_value(),
    }
    named = settings.speech_provider
    if named:
        if not keys[named]:
            log.error("speech_provider_key_missing", provider=named)
            return None
        log.info("speech_provider_selected", provider=named, choice="explicit")
        return SPEECH_ADAPTERS[named](keys[named])
    for engine in DEFAULT_SPEECH_ORDER:
        if keys[engine]:
            choice = "default" if engine == DEFAULT_SPEECH_ORDER[0] else "fallback"
            log.info("speech_provider_selected", provider=engine, choice=choice)
            return SPEECH_ADAPTERS[engine](keys[engine])
    if settings.environment in FAKE_ALLOWED:
        return FakeSpeech()
    return None


def build_embedder(settings: Settings) -> Embedder:
    """Modele d'embeddings local de cet environnement (appel bloquant : quelques secondes).

    Fichiers du modele presents : le vrai modele. Absents : faux modele en developpement et
    en test ; EmbeddingError en staging et en production, pour que l'API refuse de demarrer
    plutot que de chercher dans la memoire avec de faux vecteurs.
    """
    from lorakus.ai.providers.onnx_embedder import MODEL_FILE, OnnxEmbedder

    model_dir = settings.embedding_model_dir
    if (model_dir / MODEL_FILE).is_file():
        embedder = OnnxEmbedder.load(model_dir, threads=settings.embedding_threads)
        log.info("embedding_model_loaded", model=embedder.model_id)
        return embedder
    if settings.environment in FAKE_ALLOWED:
        log.warning("embedding_model_missing_fake_used", model_dir=str(model_dir))
        return FakeEmbedder()
    raise EmbeddingError(f"modele d'embeddings absent ({model_dir}) en {settings.environment}")
