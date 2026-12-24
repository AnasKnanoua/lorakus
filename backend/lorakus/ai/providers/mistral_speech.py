"""Adaptateur Mistral (Voxtral Mini Transcribe) derriere le port SpeechToText (PR 63b, ADR 0045).

Une seule requete HTTPS vers une adresse fixe (api.mistral.ai), sans SDK, comme pour Groq. Sert
seulement si LORAKUS_SPEECH_PROVIDER=mistral : l'API est payante (402 sans credits).

- Modele nomme par sa version exacte, jamais par un alias (`-3`, `-latest`) : il ne change que
  par une PR, apres un passage du banc.
- Langue imposee (`fr`). `temperature` n'est pas envoyee : la documentation ne la decrit pas.
- Vocabulaire de Lorakus par `context_bias`, champ repete une fois par terme.
"""

from typing import Final

import httpx2

from lorakus.ai.providers.speech_http import post_audio
from lorakus.ai.speech import VOCABULARY

URL: Final = "https://api.mistral.ai/v1/audio/transcriptions"
MODEL: Final = "voxtral-mini-transcribe-3-0"


class MistralSpeech:
    """Transcription par l'API de Mistral."""

    def __init__(self, api_key: str, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        if not api_key:
            raise ValueError("cle Mistral vide")
        self._key = api_key
        self._transport = transport

    @property
    def name(self) -> str:
        return "mistral"

    @property
    def extensions(self) -> frozenset[str]:
        # https://docs.mistral.ai/resources/known-limitations (lu le 2026-12-24) : WAV, MP3,
        # FLAC, OGG, WEBM. MP4/AAC (anciens Safari) n'y est pas : refuse avant tout envoi.
        return frozenset({"webm", "ogg", "mp3", "wav"})

    async def transcribe(self, audio: bytes, extension: str, mime_type: str, language: str) -> str:
        return await post_audio(
            URL,
            self._key,
            {"model": MODEL, "language": language, "context_bias": list(VOCABULARY)},
            (f"voice.{extension}", audio, mime_type),
            self._transport,
        )
