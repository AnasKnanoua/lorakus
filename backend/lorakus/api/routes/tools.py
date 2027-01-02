"""Outils et specialistes : /api/v1/tools/... et /api/v1/agents/..."""

from datetime import date, datetime
from typing import Annotated, Any, Self, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator

from lorakus.api.auth import REAUTH_REQUIRED, client_ip, current_user, get_identity
from lorakus.api.tools import get_tools
from lorakus.core.agents.contract import SpecialistReport
from lorakus.core.agents.service import AgentError, AgentService
from lorakus.core.identity.service import CurrentUser, IdentityService
from lorakus.core.tools.runtime import (
    MAX_GROUP,
    ConfirmationStatus,
    ToolError,
    ToolResult,
    ToolRuntime,
)

router = APIRouter(prefix="/v1", tags=["outils et specialistes"])
User = Annotated[CurrentUser, Depends(current_user)]
Identity = Annotated[IdentityService, Depends(get_identity)]


def get_agents(request: Request) -> AgentService:
    return cast(AgentService, request.app.state.agents)


Tools = Annotated[ToolRuntime, Depends(get_tools)]
Agents = Annotated[AgentService, Depends(get_agents)]


class ToolInfo(BaseModel):
    name: str
    description: str
    risk: str
    input_schema: dict[str, Any]


class ToolCallRequest(BaseModel):
    arguments: dict[str, Any] = {}


class ToolCallResponse(BaseModel):
    tool: str
    risk: str
    result: dict[str, Any] | None = None
    confirmation_id: UUID | None = None
    # Carte de confirmation (write et sensitive) : texte ecrit par l'outil, et echeance.
    summary: str | None = None
    expires_at: datetime | None = None


class DecideRequest(BaseModel):
    """Une liste validee d'un clic : les lignes cochees, puis celles qui sont refusees."""

    model_config = ConfigDict(extra="forbid")

    confirm: list[UUID] = Field(default=[], max_length=MAX_GROUP)
    refuse: list[UUID] = Field(default=[], max_length=MAX_GROUP)

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        ids = [*self.confirm, *self.refuse]
        if not 1 <= len(ids) <= MAX_GROUP:
            raise ValueError(f"de 1 a {MAX_GROUP} lignes")
        if len(set(ids)) != len(ids):
            raise ValueError("une ligne ne se decide qu'une fois")
        return self


class DecisionOut(BaseModel):
    confirmation_id: UUID
    # Etat reel de la ligne apres la demande ; `error` dit pourquoi ce qui etait demande n'a pas
    # eu lieu (texte a afficher).
    status: ConfirmationStatus
    error: str | None = None


class WaitingLineOut(BaseModel):
    """Un ajout qui attend la confirmation de l'utilisateur, decrit maintenant."""

    confirmation_id: UUID
    tool: str
    label: str
    summary: str
    created_at: datetime
    expires_at: datetime
    # D'ou elle vient (« conversation:<id> »), pour l'ouvrir.
    origin: str | None
    # Pourquoi elle ne peut plus etre confirmee (texte a afficher) ; null : elle le peut.
    problem: str | None
    # Son heure est passee : une autre peut etre choisie (`.../retime`).
    retimable: bool


class WaitingOut(BaseModel):
    lines: list[WaitingLineOut]
    more: int  # pas montrees


class RetimeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date = Field(ge=date(2020, 1, 1), lt=date(2100, 1, 1))
    hour: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class SpecialistInfo(BaseModel):
    name: str
    display_name: str
    intents: list[str]
    limits: str


class AskRequest(BaseModel):
    intent: str
    params: dict[str, Any] = {}


class AskResponse(BaseModel):
    specialist: str
    duration_ms: int
    report: SpecialistReport


def _response(result: ToolResult) -> ToolCallResponse:
    return ToolCallResponse(
        tool=result.tool,
        risk=result.risk,
        result=result.result,
        confirmation_id=result.confirmation_id,
        summary=result.summary,
        expires_at=result.expires_at,
    )


@router.get("/tools")
async def list_tools(tools: Tools, user: User) -> list[ToolInfo]:
    """Outils des modules actives."""
    return [
        ToolInfo(
            name=t.name,
            description=t.description,
            risk=t.risk,
            input_schema=t.input_model.model_json_schema(),
        )
        for t in await tools.available(user.id)
    ]


@router.get("/tools/confirmations")
async def waiting_confirmations(tools: Tools, user: User) -> WaitingOut:
    """Les ajouts dictes qui attendent encore sa confirmation (7 jours, D-AR) : rien n'est
    enregistre. Jamais une action qui modifie, supprime ou demande une preuve d'identite."""
    found = await tools.waiting(user.id)
    return WaitingOut(
        lines=[WaitingLineOut.model_validate(line, from_attributes=True) for line in found.lines],
        more=found.more,
    )


@router.post("/tools/{name}")
async def call_tool(
    name: str, body: ToolCallRequest, request: Request, response: Response, tools: Tools, user: User
) -> ToolCallResponse:
    """Outil read : execute (200). Outil write ou sensitive : confirmation requise (202)."""
    try:
        result = await tools.call(user.id, name, body.arguments, client_ip(request))
    except ToolError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    if result.confirmation_id is not None:
        response.status_code = status.HTTP_202_ACCEPTED
    return _response(result)


# Declaree avant `/tools/confirmations/{confirmation_id}`, qui prendrait « decide » pour un
# identifiant.
@router.post("/tools/confirmations/decide")
async def decide_tools(
    body: DecideRequest, request: Request, tools: Tools, user: User
) -> list[DecisionOut]:
    """Valide ou refuse plusieurs actions d'un seul clic (PR 64c), dans l'ordre recu ; une ligne
    en echec n'arrete pas les autres. Seules les cartes `groupable` y sont executees : jamais une
    action `sensitive` ni une suppression."""
    decisions = await tools.decide(user.id, body.confirm, body.refuse, client_ip(request))
    return [DecisionOut.model_validate(d, from_attributes=True) for d in decisions]


@router.post("/tools/confirmations/{confirmation_id}")
async def confirm_tool(
    confirmation_id: UUID, request: Request, tools: Tools, identity: Identity, user: User
) -> ToolCallResponse:
    """Execute une action en attente. Une action sensible exige une re-authentification recente,
    sauf une suppression que le clic sur la carte suffit a confirmer (PR 62, `proof_exempt`)."""
    try:
        if await tools.needs_identity_proof(
            user.id, confirmation_id
        ) and not identity.recently_authenticated(user):
            raise REAUTH_REQUIRED
        return _response(await tools.confirm(user.id, confirmation_id, client_ip(request)))
    except ToolError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None


@router.post("/tools/confirmations/{confirmation_id}/retime")
async def retime_tool(
    confirmation_id: UUID, body: RetimeRequest, request: Request, tools: Tools, user: User
) -> ToolCallResponse:
    """Une autre heure pour un rappel dont l'heure est passee : une nouvelle carte prend la place
    de l'ancienne. Rien n'est cree tant qu'elle n'est pas confirmee."""
    try:
        return _response(
            await tools.retime(user.id, confirmation_id, body.day, body.hour, client_ip(request))
        )
    except ToolError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None


@router.post(
    "/tools/confirmations/{confirmation_id}/cancel", status_code=status.HTTP_204_NO_CONTENT
)
async def cancel_tool(
    confirmation_id: UUID, request: Request, tools: Tools, user: User
) -> Response:
    """Refuse une action en attente : elle ne pourra plus etre confirmee."""
    try:
        await tools.cancel(user.id, confirmation_id, client_ip(request))
    except ToolError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/agents")
async def list_specialists(agents: Agents, user: User) -> list[SpecialistInfo]:
    """Specialistes des modules actives."""
    return [
        SpecialistInfo(
            name=p.name, display_name=p.display_name, intents=list(p.intents), limits=p.limits
        )
        for p in await agents.available(user.id)
    ]


@router.post("/agents/{name}/ask")
async def ask_specialist(name: str, body: AskRequest, agents: Agents, user: User) -> AskResponse:
    """Pose une question typee a un specialiste (API interne ; le Majordome arrive en P3)."""
    try:
        answer = await agents.ask(user.id, name, body.intent, body.params)
    except AgentError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None
    return AskResponse(
        specialist=answer.specialist, duration_ms=answer.duration_ms, report=answer.report
    )
