"""Capture rapide depuis l'application : /api/v1/capture (PR 62).

Le bouton toujours visible en bas a droite envoie ici le texte tape ; le Core le confie au
module qui declare la capture (la boite a idees de `projects`), comme un message au bot
Telegram (PR 54). L'interface ne connait donc aucun module : la dictee (PR 63) passera par la
meme route.

- 201 : rangee ; `message` est la phrase du module (« Idee notee dans ta boite : ... »).
- 422 : refusee par le module (vide, trop longue, doublon, boite pleine), raison lisible.
- 409 : aucun module de capture active pour ce compte.
"""

from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from lorakus.api.auth import current_user
from lorakus.core.capture import capture_text
from lorakus.core.identity.service import CurrentUser
from lorakus.core.modules.registry import ModuleRegistry
from lorakus.db.database import Database

router = APIRouter(prefix="/v1/capture", tags=["capture"])

# Borne de la requete seulement ; le module applique sa propre limite (500 pour une idee) et
# la dit dans son refus.
MAX_CAPTURE_CHARS = 4096

User = Annotated[CurrentUser, Depends(current_user)]


class CaptureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_CAPTURE_CHARS)


class CaptureOut(BaseModel):
    message: str


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {"description": "Aucun module de capture active."},
        422: {"description": "Refusee par le module (raison lisible dans `detail`)."},
    },
)
async def capture(body: CaptureIn, request: Request, user: User) -> CaptureOut:
    database = cast(Database, request.app.state.database)
    registry = cast(ModuleRegistry, request.app.state.registry)
    async with database.transaction(user.id) as session:
        outcome = await capture_text(session, registry, user.id, body.text, "app")
    if outcome.kind == "unavailable":
        raise HTTPException(status.HTTP_409_CONFLICT, outcome.message)
    if outcome.kind == "refused":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, outcome.message)
    return CaptureOut(message=outcome.message)
