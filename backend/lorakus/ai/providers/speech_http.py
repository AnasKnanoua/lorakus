"""Envoi d'un enregistrement a une API de transcription (commun a Groq et a Mistral, PR 63b).

Les deux API recoivent le meme formulaire multipart et rendent `{"text": ...}`. Ce qui touche
a la securite est donc ecrit une seule fois :

- une seule requete, sans nouvel essai ni redirection : la voix ne part qu'a l'adresse fixe de
  l'adaptateur, jamais chez un autre fournisseur ;
- delai total borne (la personne attend devant le bouton) et lecture arretee des que la
  reponse depasse la limite ;
- toute erreur devient SpeechError, sans la cle, ni l'audio, ni le corps de la reponse.
"""

import asyncio
from collections.abc import Mapping, Sequence
from typing import Final

import httpx2
from pydantic import BaseModel, ConfigDict, ValidationError

from lorakus.ai.speech import SpeechError

TIMEOUT_S: Final = 30.0
MAX_RESPONSE_BYTES: Final = 64 * 1024


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    text: str


def _check(status: int) -> None:
    """Leve SpeechError pour tout statut autre que 200."""
    if status in (401, 403):
        raise SpeechError("misconfigured", f"cle refusee ({status})")
    if status == 402:
        raise SpeechError("exhausted", "credit ou quota epuise (402)")
    if status == 429:
        raise SpeechError("rate_limited", "limite du fournisseur atteinte")
    if status in (400, 413, 415, 422):
        raise SpeechError("rejected", f"audio refuse ({status})")
    if status != 200:
        raise SpeechError("unavailable", f"reponse {status}")


async def _read(response: httpx2.Response) -> bytes:
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body += chunk
        if len(body) > MAX_RESPONSE_BYTES:
            raise SpeechError("unavailable", "reponse trop longue")
    return bytes(body)


async def post_audio(
    url: str,
    api_key: str,
    fields: Mapping[str, str | Sequence[str]],
    file: tuple[str, bytes, str],
    transport: httpx2.AsyncBaseTransport | None = None,
) -> str:
    """Le texte rendu par le fournisseur. Un champ dont la valeur est une liste est repete."""
    try:
        async with (
            asyncio.timeout(TIMEOUT_S),
            httpx2.AsyncClient(
                transport=transport, timeout=TIMEOUT_S, follow_redirects=False
            ) as client,
            client.stream(
                "POST",
                url,
                headers={"Authorization": f"Bearer {api_key}"},
                data=dict(fields),
                files={"file": file},
            ) as response,
        ):
            _check(response.status_code)
            body = await _read(response)
    except (TimeoutError, httpx2.TimeoutException):
        raise SpeechError("unavailable", "delai depasse") from None
    except httpx2.HTTPError:
        raise SpeechError("unavailable", "erreur reseau") from None
    except UnicodeError:  # cle saisie avec un caractere accentue : aucun envoi n'a eu lieu
        raise SpeechError("misconfigured", "cle illisible") from None
    try:
        return _Response.model_validate_json(body).text
    except ValidationError:
        raise SpeechError("unavailable", "reponse illisible") from None
