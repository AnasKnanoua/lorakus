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
from lorakus.ai.providers.claude_code import ClaudeCodeProvider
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
    if settings.claude_gateway_url:
        providers["claude_code"] = ClaudeCodeProvider(settings.claude_gateway_url)
    if settings.environment in FAKE_ALLOWED:
        providers["fake"] = FakeProvider()
    return providers


SPEECH_ADAPTERS: Final[dict[SpeechEngine, Callable[[str], SpeechToText]]] = {
    "mistral": MistralSpeech,
    "groq": GroqSpeech,
}
# Moteur de transcription quand LORAKUS_SPEECH_PROVIDER est vide. Seul endroit ou ce choix est
# ecrit (decision du proprietaire, 2026-12-24 : l'API de Mistral est payante, et la retention
# zero est deja activee chez Groq).
DEFAULT_SPEECH_ENGINE: Final[SpeechEngine] = "groq"


def build_speech(settings: Settings) -> SpeechToText | None:
    """Fournisseur de transcription, choisi une fois au demarrage (PR 63 et 63b, ADR 0045).

    Le moteur est celui de LORAKUS_SPEECH_PROVIDER, sinon DEFAULT_SPEECH_ENGINE. Jamais un
    autre : ni au demarrage si sa cle manque, ni pendant une panne.

    Sans sa cle : erreur au journal et pas de transcription (pas de bouton micro ; un message
    vocal Telegram recoit une explication). L'application demarre quand meme : une cle de voix
    manquante ne doit pas arreter le chat ni les rappels. En developpement et en test, sans
    moteur nomme ni cle, la transcription est simulee.
    """
    keys: dict[SpeechEngine, str] = {
        "mistral": settings.mistral_api_key.get_secret_value(),
        "groq": settings.groq_api_key.get_secret_value(),
    }
    named = settings.speech_provider
    engine: SpeechEngine = named if named else DEFAULT_SPEECH_ENGINE
    choice = "explicit" if named else "default"
    if keys[engine]:
        log.info("speech_provider_selected", provider=engine, choice=choice)
        return SPEECH_ADAPTERS[engine](keys[engine])
    if not named and settings.environment in FAKE_ALLOWED:
        return FakeSpeech()
    log.error("speech_provider_key_missing", provider=engine, choice=choice)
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
