"""Execution des outils : validation, confirmation, audit (ADR 0012, PR 38).

Toute action passe par ici, qu'elle vienne de l'API ou d'un modele dans le chat :

- read : executee tout de suite ;
- write et sensitive : mises en attente d'une confirmation a usage unique, valable
  10 minutes, aux arguments figes. La carte affiche le texte calcule par l'outil (summary).
  La confirmation n'arrive que par l'API, avec la session de l'utilisateur ; une action
  sensitive exige en plus une preuve d'identite recente (verifiee par la route), sauf un
  outil `proof_exempt` (une suppression confirmee par la carte seule, PR 62).

Confirmer reserve la ligne, execute l'outil et l'audite dans UNE transaction : si l'outil
echoue, rien n'est consomme (la carte reste en attente) ; deux clics simultanes n'executent
qu'une fois (le second attend le verrou, puis ne trouve plus de ligne libre).
Apres decision, les arguments sont effaces : la ligne ne garde que l'outil et l'issue.

Une meme action (meme outil, memes arguments valides, meme provenance) n'a jamais deux
confirmations en attente : la seconde demande renvoie la premiere (`already_pending`), sans
nouvelle carte. Le modele peut redemander ce qu'il a deja propose ; le code ne le montre
qu'une fois.

Plusieurs actions `write` se valident d'un seul clic (PR 64c, `decide`) : chaque ligne garde sa
confirmation, ses arguments figes, sa transaction et son audit ; une ligne refusee n'arrete pas
les autres. Seul un outil `groupable` passe par ce chemin : jamais une action `sensitive`, meme
`proof_exempt`, ni une suppression ; elles gardent leur carte, lue et confirmee seule.
"""

import unicodedata
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, Final, Literal

import structlog
from opentelemetry import trace
from pydantic import ValidationError
from sqlalchemy import func, insert, select, update

from lorakus.core.identity.service import audit
from lorakus.core.modules.service import ModuleService
from lorakus.core.planning.effects import effects_of
from lorakus.core.planning.groups import groups_of
from lorakus.core.reminders.recurring import recurring
from lorakus.core.tools.models import ToolConfirmation
from lorakus.core.tools.spec import (
    DIRECT,
    MAX_RESULT_CHARS,
    MAX_SUMMARY_CHARS,
    ToolCall,
    ToolError,
    ToolPorts,
    ToolSpec,
    result_chars,
)
from lorakus.db.database import Database

__all__ = [
    "CONFIRMATION_TTL",
    "MAX_GROUP",
    "ConfirmationStatus",
    "Decision",
    "ToolError",
    "ToolResult",
    "ToolRuntime",
]

CONFIRMATION_TTL: Final = timedelta(minutes=10)
MAX_GROUP: Final = 15  # lignes d'une liste validee d'un seul clic
# Noms, pour l'utilisateur, des informations communes aux outils (refus d'arguments).
_FIELD_NAMES: Final = {
    "due_on": "la date",
    "course": "le cours",
    "project": "le projet",
    "title": "le titre",
    "name": "le nom",
    "text": "le texte",
    "content": "le texte",
    "minutes": "la durée",
    "estimate_minutes": "la durée",
}
_CHANGED: Final = "Cette action n'est plus possible : sa fonction a changé ou a été désactivée."
_ALONE: Final = "Cette action se confirme seule, sur sa propre carte."
_FAILED: Final = "L'action a échoué. Réessaie dans un instant."
# Marques qui changent le sens de lecture : un texte externe s'en servirait pour se deguiser.
_BIDI: Final = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
_TRACER = trace.get_tracer("lorakus.tools")
log = structlog.get_logger("lorakus.tools")

ConfirmationStatus = Literal["pending", "confirmed", "cancelled", "expired"]


@dataclass(frozen=True)
class ToolResult:
    """Resultat d'un appel : execute (result) ou en attente de confirmation (confirmation_id)."""

    tool: str
    result: dict[str, Any] | None = None
    confirmation_id: uuid.UUID | None = None
    risk: str = "read"
    summary: str | None = None
    expires_at: datetime | None = None
    # La meme action attend deja une confirmation (meme provenance) : c'est celle-ci qui est
    # rendue, aucune nouvelle carte n'est creee.
    already_pending: bool = False
    undated: str | None = None  # ce que la carte laisse sans date (`ToolSpec.undated`)


@dataclass(frozen=True)
class Decision:
    """Issue d'une ligne d'une liste : son etat reel apres la demande, et la raison si ce que
    l'utilisateur a demande pour elle n'a pas eu lieu."""

    confirmation_id: uuid.UUID
    status: ConfirmationStatus
    error: str | None = None


def _clean_summary(text: str) -> str:
    """Texte de carte : sans caractere de controle (sauf saut de ligne) ni d'inversion du sens de
    lecture. Jamais coupe : l'utilisateur confirmerait ce qu'il ne voit pas."""
    kept = "".join(
        c for c in text if c == "\n" or (unicodedata.category(c) != "Cc" and c not in _BIDI)
    ).strip()
    if not kept:
        raise ToolError("action impossible a decrire")
    if len(kept) > MAX_SUMMARY_CHARS:
        raise ToolError("Trop long pour une seule carte : propose-le en plusieurs fois.")
    return kept


def _invalid(error: ValidationError, known: Collection[str]) -> str:
    """Ce qui manque, pour l'utilisateur ; puis le nom des champs, pour le modele. Jamais une
    valeur recue, ni un nom de champ inconnu."""
    missing: dict[str, None] = {}
    wrong: dict[str, None] = {}
    for problem in error.errors(include_url=False, include_context=False):
        name = str(problem["loc"][0]) if problem["loc"] else ""
        if name not in known:
            name = "autre"
        absent = problem["type"] == "missing" or problem["input"] is None
        (missing if absent and len(problem["loc"]) == 1 else wrong)[name] = None
    first = next(iter(missing or wrong))
    said = _FIELD_NAMES.get(first, "une information")
    start = f"Il manque {said}." if missing else f"Je n'ai pas compris {said}."
    return f"{start} Champs à revoir : {', '.join([*missing, *wrong])}."


class ToolRuntime:
    """Point de passage unique de toute action, qu'elle vienne de l'API ou d'un LLM."""

    def __init__(
        self, database: Database, modules: ModuleService, ports: ToolPorts | None = None
    ) -> None:
        self._db = database
        self._modules = modules
        self._ports = replace(
            ports or ToolPorts(),
            recurring=partial(recurring, modules.registry),
            groups=partial(groups_of, registry=modules.registry),
            effects=partial(effects_of, registry=modules.registry),
        )
        self._tools: dict[str, tuple[str, ToolSpec]] = {
            tool.name: (manifest.id, tool)
            for manifest in modules.registry
            for tool in manifest.tools
        }

    def spec(self, name: str) -> ToolSpec | None:
        found = self._tools.get(name)
        return found[1] if found else None

    async def available(self, user_id: uuid.UUID) -> list[ToolSpec]:
        enabled = {s.manifest.id for s in await self._modules.states(user_id) if s.enabled}
        return [tool for module_id, tool in self._tools.values() if module_id in enabled]

    async def call(
        self,
        user_id: uuid.UUID,
        name: str,
        arguments: dict[str, Any],
        ip: str | None = None,
        *,
        origin: str | None = None,
    ) -> ToolResult:
        """Execute un outil read ; met un outil write ou sensitive en attente de confirmation."""
        with _TRACER.start_as_current_span("tool.call", attributes={"lorakus.tool": name}) as span:
            result = await self._call(user_id, name, arguments, ip, origin)
            outcome = "pending" if result.confirmation_id else "done"
            span.set_attribute(
                "lorakus.tool.outcome", "already_pending" if result.already_pending else outcome
            )
            return result

    async def _call(
        self,
        user_id: uuid.UUID,
        name: str,
        arguments: dict[str, Any],
        ip: str | None,
        origin: str | None,
    ) -> ToolResult:
        tool, validated = await self._prepare(user_id, name, arguments)
        if tool.risk in DIRECT:
            result = await self._execute(user_id, tool, validated, ip, origin)
            return ToolResult(tool.name, result, risk=tool.risk)
        if tool.summary is None:  # impossible : ToolSpec l'exige pour write et sensitive
            raise ToolError(f"outil {tool.name} : carte non decrite")
        confirmation_id = uuid.uuid4()
        expires_at = datetime.now(UTC) + CONFIRMATION_TTL
        async with self._db.transaction(user_id) as session:
            context = ToolCall(user_id, session, self._ports, origin)
            if tool.freeze is not None:
                validated = await tool.freeze(context, validated)
            arguments = validated.model_dump(mode="json")
            summary = _clean_summary(await tool.summary(context, validated))
            undated = tool.undated(validated) if tool.undated is not None else None
            waiting = (
                await session.execute(
                    select(ToolConfirmation.id, ToolConfirmation.expires_at)
                    .where(
                        ToolConfirmation.tool == tool.name,
                        ToolConfirmation.origin.is_not_distinct_from(origin),
                        ToolConfirmation.arguments == arguments,
                        ToolConfirmation.used_at.is_(None),
                        ToolConfirmation.cancelled_at.is_(None),
                        ToolConfirmation.expires_at > func.now(),
                    )
                    .order_by(ToolConfirmation.created_at)
                    .limit(1)
                )
            ).first()
            if waiting is not None:
                return ToolResult(
                    tool.name,
                    confirmation_id=waiting.id,
                    risk=tool.risk,
                    summary=summary,
                    expires_at=waiting.expires_at,
                    already_pending=True,
                    undated=undated,
                )
            await session.execute(
                insert(ToolConfirmation).values(
                    id=confirmation_id,
                    user_id=user_id,
                    tool=tool.name,
                    arguments=arguments,
                    origin=origin,
                    expires_at=expires_at,
                )
            )
            await audit(session, user_id, "tools.request", "success", ip, {"tool": tool.name})
        return ToolResult(
            tool.name,
            confirmation_id=confirmation_id,
            risk=tool.risk,
            summary=summary,
            expires_at=expires_at,
            undated=undated,
        )

    async def needs_identity_proof(self, user_id: uuid.UUID, confirmation_id: uuid.UUID) -> bool:
        """Vrai si confirmer cette action demande une preuve d'identite recente."""
        async with self._db.transaction(user_id) as session:
            name = await session.scalar(
                select(ToolConfirmation.tool).where(ToolConfirmation.id == confirmation_id)
            )
        if name is None or name not in self._tools:
            raise ToolError("confirmation inconnue")
        tool = self._tools[name][1]
        return tool.risk == "sensitive" and not tool.proof_exempt

    async def confirm(
        self, user_id: uuid.UUID, confirmation_id: uuid.UUID, ip: str | None = None
    ) -> ToolResult:
        """Execute une action confirmee : une seule fois, avant expiration, arguments d'origine.

        Reservation, execution et audit dans la meme transaction (voir l'en-tete du fichier).
        """
        with _TRACER.start_as_current_span("tool.confirm"):
            return await self._confirm(user_id, confirmation_id, ip)

    async def decide(
        self,
        user_id: uuid.UUID,
        confirm: Sequence[uuid.UUID],
        refuse: Sequence[uuid.UUID],
        ip: str | None = None,
    ) -> list[Decision]:
        """Liste validee d'un clic (PR 64c) : refuse les unes, execute les autres dans l'ordre
        recu, une transaction par ligne.

        Une ligne en echec, bogue compris, n'arrete pas les suivantes : celles d'avant sont deja
        faites, l'utilisateur doit savoir lesquelles. L'etat rendu est relu en base : renvoyer
        la meme liste (reseau coupe) n'execute rien deux fois et dit ce qui a ete fait.
        """
        wanted: dict[uuid.UUID, ConfirmationStatus] = {
            **dict.fromkeys(refuse, "cancelled"),
            **dict.fromkeys(confirm, "confirmed"),
        }
        if len(wanted) != len(confirm) + len(refuse) or len(wanted) > MAX_GROUP:
            raise ToolError("liste de confirmations invalide")
        errors: dict[uuid.UUID, str] = {}
        with _TRACER.start_as_current_span("tool.decide"):
            for confirmation_id, choice in wanted.items():
                try:
                    if choice == "confirmed":
                        await self._confirm(user_id, confirmation_id, ip, grouped=True)
                    else:
                        await self.cancel(user_id, confirmation_id, ip)
                except ToolError as error:
                    errors[confirmation_id] = str(error)
                except Exception:
                    log.exception("tool_group_line_failed", confirmation_id=str(confirmation_id))
                    errors[confirmation_id] = _FAILED
            states = await self.statuses(user_id, list(wanted))
        found: list[Decision] = []
        for confirmation_id, choice in wanted.items():
            status = states.get(confirmation_id, "expired")
            error = None if status == choice else errors.get(confirmation_id, _FAILED)
            found.append(Decision(confirmation_id, status, error))
        return found

    async def _confirm(
        self,
        user_id: uuid.UUID,
        confirmation_id: uuid.UUID,
        ip: str | None,
        *,
        grouped: bool = False,
    ) -> ToolResult:
        async with self._db.transaction(user_id) as session:
            # FOR UPDATE : un second clic simultane attend ici, puis ne trouve plus la ligne libre.
            row = (
                await session.execute(
                    select(
                        ToolConfirmation.tool, ToolConfirmation.arguments, ToolConfirmation.origin
                    )
                    .where(
                        ToolConfirmation.id == confirmation_id,
                        ToolConfirmation.used_at.is_(None),
                        ToolConfirmation.cancelled_at.is_(None),
                        ToolConfirmation.expires_at > func.now(),
                    )
                    .with_for_update()
                )
            ).one_or_none()
            if row is None:
                raise ToolError("Cette action n'est plus disponible (déjà traitée ou expirée).")
            try:
                tool, validated = await self._prepare(user_id, row.tool, dict(row.arguments))
            except ToolError:
                # Module desactive ou schema change depuis la carte : une phrase pour
                # l'utilisateur, pas le nom de l'outil.
                raise ToolError(_CHANGED) from None
            if grouped and not tool.groupable:
                raise ToolError(_ALONE)
            result = await self._run(session, user_id, tool, validated, ip, row.origin)
            await session.execute(
                update(ToolConfirmation)
                .where(ToolConfirmation.id == confirmation_id)
                .values(used_at=func.now(), arguments={})
            )
        return ToolResult(tool.name, result, risk=tool.risk)

    async def cancel(
        self, user_id: uuid.UUID, confirmation_id: uuid.UUID, ip: str | None = None
    ) -> None:
        """Annule une action en attente : elle ne pourra plus etre confirmee."""
        async with self._db.transaction(user_id) as session:
            name = await session.scalar(
                update(ToolConfirmation)
                .where(
                    ToolConfirmation.id == confirmation_id,
                    ToolConfirmation.used_at.is_(None),
                    ToolConfirmation.cancelled_at.is_(None),
                )
                .values(cancelled_at=func.now(), arguments={})
                .returning(ToolConfirmation.tool)
            )
            if name is None:
                raise ToolError("Cette action n'est plus disponible (déjà traitée ou annulée).")
            await audit(session, user_id, "tools.cancel", "success", ip, {"tool": name})

    async def statuses(
        self, user_id: uuid.UUID, confirmation_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, ConfirmationStatus]:
        """Etat de chaque confirmation (celles d'un autre utilisateur sont invisibles : RLS)."""
        if not confirmation_ids:
            return {}
        async with self._db.transaction(user_id) as session:
            rows = await session.execute(
                select(
                    ToolConfirmation.id,
                    ToolConfirmation.used_at,
                    ToolConfirmation.cancelled_at,
                    ToolConfirmation.expires_at <= func.now(),
                ).where(ToolConfirmation.id.in_(list(confirmation_ids)))
            )
            found: dict[uuid.UUID, ConfirmationStatus] = {}
            for confirmation_id, used_at, cancelled_at, expired in rows:
                if used_at is not None:
                    found[confirmation_id] = "confirmed"
                elif cancelled_at is not None:
                    found[confirmation_id] = "cancelled"
                elif expired:
                    found[confirmation_id] = "expired"
                else:
                    found[confirmation_id] = "pending"
            return found

    async def retire_origin(self, user_id: uuid.UUID, origin: str) -> None:
        """Source supprimee (ex. une conversation) : ses actions en attente sont annulees et
        les arguments de toutes ses confirmations effaces. Le reste (outil, issue) demeure."""
        async with self._db.transaction(user_id) as session:
            await session.execute(
                update(ToolConfirmation)
                .where(
                    ToolConfirmation.origin == origin,
                    ToolConfirmation.used_at.is_(None),
                    ToolConfirmation.cancelled_at.is_(None),
                )
                .values(cancelled_at=func.now())
            )
            await session.execute(
                update(ToolConfirmation)
                .where(ToolConfirmation.origin == origin)
                .values(arguments={})
            )

    async def _prepare(
        self, user_id: uuid.UUID, name: str, arguments: dict[str, Any]
    ) -> tuple[ToolSpec, Any]:
        found = self._tools.get(name)
        if found is None or not await self._modules.is_enabled(user_id, found[0]):
            raise ToolError(f"outil indisponible : {name}")
        tool = found[1]
        try:
            return tool, tool.input_model.model_validate(arguments)
        except ValidationError as error:
            # `from None` : l'erreur de pydantic cite les valeurs recues, et partirait en trace.
            raise ToolError(_invalid(error, tool.input_model.model_fields)) from None

    async def _execute(
        self,
        user_id: uuid.UUID,
        tool: ToolSpec,
        validated: Any,
        ip: str | None,
        origin: str | None,
    ) -> dict[str, Any]:
        async with self._db.transaction(user_id) as session:
            return await self._run(session, user_id, tool, validated, ip, origin)

    async def _run(
        self,
        session: Any,
        user_id: uuid.UUID,
        tool: ToolSpec,
        validated: Any,
        ip: str | None,
        origin: str | None,
    ) -> dict[str, Any]:
        result = await tool.handler(ToolCall(user_id, session, self._ports, origin), validated)
        if result_chars(result) > MAX_RESULT_CHARS:
            raise ToolError(f"resultat de {tool.name} trop volumineux")
        await audit(
            session,
            user_id,
            "tools.execute",
            "success",
            ip,
            {"tool": tool.name, "risk": tool.risk},
        )
        return result
