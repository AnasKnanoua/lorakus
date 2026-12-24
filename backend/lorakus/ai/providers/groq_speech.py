"""Adaptateur Groq (Whisper large-v3) derriere le port SpeechToText (PR 63 et 63b, ADR 0045).

Une seule requete HTTPS vers une adresse fixe (api.groq.com) : aucune adresse ne vient d'un
utilisateur, donc pas de risque de SSRF ; le client sortant du Core n'est pas necessaire (et
le moteur IA ne peut pas l'importer). Pas de SDK : un formulaire multipart suffit.

- Version complete de Whisper depuis la PR 63b : la version turbo se trompait sur 25 % des mots
  de la vraie voix du proprietaire (2026-12-21).
- Langue imposee (`fr`) et temperature 0 : Whisper devine moins et invente moins.
- Vocabulaire de Lorakus par `prompt` (224 jetons au plus), dans la langue de l'enregistrement.
"""

from typing import Final

import httpx2

from lorakus.ai.providers.speech_http import post_audio
from lorakus.ai.speech import VOCABULARY

URL: Final = "https://api.groq.com/openai/v1/audio/transcriptions"
MODEL: Final = "whisper-large-v3"
PROMPT: Final = ", ".join(VOCABULARY) + "."


class GroqSpeech:
    """Transcription par l'API de Groq (compatible OpenAI)."""

    def __init__(self, api_key: str, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        if not api_key:
            raise ValueError("cle Groq vide")
        self._key = api_key
        self._transport = transport

    @property
    def name(self) -> str:
        return "groq"

    @property
    def extensions(self) -> frozenset[str]:
        # https://console.groq.com/docs/speech-to-text (lu le 2026-12-24)
        return frozenset({"webm", "ogg", "mp4", "m4a", "mp3", "wav"})

    async def transcribe(self, audio: bytes, extension: str, mime_type: str, language: str) -> str:
        return await post_audio(
            URL,
            self._key,
            {
                "model": MODEL,
                "language": language,
                "response_format": "json",
                "temperature": "0",
                "prompt": PROMPT,
            },
            (f"voice.{extension}", audio, mime_type),
            self._transport,
        )
