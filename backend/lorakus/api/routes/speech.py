"""Dictee depuis l'application : /api/v1/speech (PR 63, ADR 0045).

Le bouton micro (chat et « Noter une idee ») enregistre la voix dans le navigateur, envoie
l'enregistrement ici et recoit le texte, qu'il place dans le champ : la personne le relit et
l'envoie elle-meme. Rien n'est garde ni ecrit : la route rend le texte, c'est tout.

- GET : la dictee est-elle disponible (fournisseur configure, IA non coupee) ? Sinon le
  bouton n'apparait pas.
- POST /transcriptions : le corps est l'audio brut, son type dans Content-Type
  (« audio/webm;codecs=opus »...). 200 et le texte ; 413 trop gros ; 415 format inconnu ;
  422 vide ou rien entendu ; 429 trop de dictees (Retry-After) ; 503 indisponible.
"""

from typing import Annotated, Final, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from lorakus.ai.speech import (
    MAX_AUDIO_BYTES,
    MAX_SECONDS,
    RefusalReason,
    SpeechRefusedError,
    Transcriber,
)
from lorakus.api.auth import current_user
from lorakus.core.identity.service import CurrentUser

router = APIRouter(prefix="/v1/speech", tags=["speech"])

User = Annotated[CurrentUser, Depends(current_user)]

STATUS: Final[dict[RefusalReason, int]] = {
    "disabled": status.HTTP_503_SERVICE_UNAVAILABLE,
    "unsupported": status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    "too_large": status.HTTP_413_CONTENT_TOO_LARGE,
    "empty_audio": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "quota": status.HTTP_429_TOO_MANY_REQUESTS,
    "unavailable": status.HTTP_503_SERVICE_UNAVAILABLE,
    "exhausted": status.HTTP_503_SERVICE_UNAVAILABLE,
    "silence": status.HTTP_422_UNPROCESSABLE_CONTENT,
}
QUOTA_RETRY_S: Final = "60"


class SpeechStatus(BaseModel):
    available: bool
    max_seconds: int


class TranscriptOut(BaseModel):
    text: str


def _transcriber(request: Request) -> Transcriber:
    return cast(Transcriber, request.app.state.transcriber)


def _refuse(reason: RefusalReason) -> HTTPException:
    headers = {"Retry-After": QUOTA_RETRY_S} if reason == "quota" else None
    return HTTPException(STATUS[reason], SpeechRefusedError(reason).message, headers=headers)


async def _read_audio(request: Request) -> bytes:
    """Le corps, sans jamais garder plus que la limite en memoire : la lecture s'arrete des
    qu'elle la depasse, quelle que soit la longueur annoncee."""
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_AUDIO_BYTES:
            raise _refuse("too_large")
        chunks.append(chunk)
    return b"".join(chunks)


@router.get("")
async def speech_status(request: Request, user: User) -> SpeechStatus:
    return SpeechStatus(available=_transcriber(request).available, max_seconds=MAX_SECONDS)


@router.post(
    "/transcriptions",
    # Le corps est l'audio brut : decrit dans le contrat pour le client TypeScript.
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"audio/*": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
    responses={
        413: {"description": "Enregistrement trop gros."},
        415: {"description": "Format audio inconnu."},
        422: {"description": "Enregistrement vide, ou rien d'intelligible."},
        429: {"description": "Trop de dictees (Retry-After)."},
        503: {"description": "Dictee indisponible (fournisseur absent, coupe ou en panne)."},
    },
)
async def transcribe(request: Request, user: User) -> TranscriptOut:
    audio = await _read_audio(request)
    mime_type = request.headers.get("content-type", "")
    try:
        text = await _transcriber(request).transcribe(user.id, audio, mime_type, "app")
    except SpeechRefusedError as refused:
        raise _refuse(refused.reason) from None
    return TranscriptOut(text=text)
