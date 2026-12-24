"""Adaptateur Groq (Whisper large-v3 turbo) derriere le port SpeechToText (PR 63, ADR 0045).

Une seule requete HTTPS vers une adresse fixe (api.groq.com) : aucune adresse ne vient d'un
utilisateur, donc pas de risque de SSRF ; le client sortant du Core n'est pas necessaire (et
le moteur IA ne peut pas l'importer). Pas de SDK : un formulaire multipart suffit.

- Langue imposee (`fr`) et temperature 0 : Whisper devine moins et invente moins.
- Le corps de la reponse est lu par un schema strict ; un texte manquant est une panne.
- Toute erreur devient SpeechError ; le message ne contient ni la cle ni l'audio.
- Delai total borne : la personne attend devant le bouton.
"""

from typing import Final

import httpx2
from pydantic import BaseModel, ConfigDict, ValidationError

from lorakus.ai.speech import SpeechError

URL: Final = "https://api.groq.com/openai/v1/audio/transcriptions"
MODEL: Final = "whisper-large-v3-turbo"
TIMEOUT_S: Final = 30.0
MAX_RESPONSE_BYTES: Final = 64 * 1024


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    text: str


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

    async def transcribe(self, audio: bytes, extension: str, mime_type: str, language: str) -> str:
        try:
            async with httpx2.AsyncClient(
                transport=self._transport, timeout=TIMEOUT_S, follow_redirects=False
            ) as client:
                response = await client.post(
                    URL,
                    headers={"Authorization": f"Bearer {self._key}"},
                    data={
                        "model": MODEL,
                        "language": language,
                        "response_format": "json",
                        "temperature": "0",
                    },
                    files={"file": (f"voice.{extension}", audio, mime_type)},
                )
        except httpx2.TimeoutException:
            raise SpeechError("unavailable", "delai depasse") from None
        except httpx2.HTTPError:
            raise SpeechError("unavailable", "erreur reseau") from None
        status = response.status_code
        if status in (401, 403):
            raise SpeechError("misconfigured", f"cle refusee ({status})")
        if status == 429:
            raise SpeechError("rate_limited", "limite du fournisseur atteinte")
        if status in (400, 413, 415, 422):
            raise SpeechError("rejected", f"audio refuse ({status})")
        if status != 200:
            raise SpeechError("unavailable", f"reponse {status}")
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise SpeechError("unavailable", "reponse trop longue")
        try:
            return _Response.model_validate_json(response.content).text
        except ValidationError:
            raise SpeechError("unavailable", "reponse illisible") from None
