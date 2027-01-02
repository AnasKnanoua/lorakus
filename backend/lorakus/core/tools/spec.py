"""Outils : ce qu'un module permet de FAIRE, declare avec son niveau de risque (ADR 0012).

- read : lit seulement ; execute directement.
- button : le meme effet qu'un bouton de l'interface qui n'a pas de confirmation (PR 61 :
  rappel vu ou repousse) ; execute directement. Jamais une donnee de l'utilisateur (tache,
  souvenir, agenda...) : ce serait write.
- write : modifie les donnees de l'utilisateur ; exige sa confirmation.
- sensitive : argent, sante, suppression, envoi a un tiers... ; confirmation ET preuve
  d'identite recente (re-authentification de moins de 10 minutes), sauf pour un outil
  declare `proof_exempt` : une suppression qui se confirme par la carte seule (PR 62, ADR 0040).
  Par defaut, un nouvel outil sensitive exige la preuve : l'exemption est une decision ecrite.
Les arguments sont valides par un schema avant toute execution.

Un outil write ou sensitive fournit `summary` : le texte de la carte de confirmation, ecrit
par le CODE a partir des arguments valides (PR 38). Celui qui demande l'action (l'utilisateur
par l'API, ou un modele dans le chat) ne choisit jamais ce que la carte affiche.
"""

import json
import re
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Final, Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.memory.service import MemoryService
from lorakus.core.planning.effects import TaskChange
from lorakus.core.planning.groups import TaskGroup
from lorakus.core.planning.service import TaskView
from lorakus.core.reminders.recurring import ReadRecurring, RecurringReminder

Risk = Literal["read", "button", "write", "sensitive"]
# Executes sans carte de confirmation.
DIRECT: Final = frozenset({"read", "button"})
TOOL_NAME: Final = re.compile(r"^[a-z][a-z0-9_]{1,30}\.[a-z][a-z0-9_]{1,60}$")
MAX_RESULT_CHARS: Final = 4000
MAX_SUMMARY_CHARS: Final = 2000


# Garde pour dire ce qui n'a pas tenu (`fit`).
_REMARK_CHARS: Final = 250


def result_chars(result: Mapping[str, Any]) -> int:
    """La taille de ce que le modele recevra. Sans echappement, comme lui : une lettre accentuee
    compte pour un caractere, pas six, et un emoji pour un, pas douze."""
    return len(json.dumps(result, ensure_ascii=False, default=str))


def fit(
    found: Mapping[str, Any], lists: Sequence[tuple[str, Sequence[dict[str, Any]]]]
) -> dict[str, Any]:
    """`found` et ses listes, sous la limite des outils : un resultat trop long est refuse en
    entier, et le modele ne saurait alors plus rien. Les listes sont remplies dans l'ordre donne,
    la plus importante d'abord ; `non_montres` compte ce qui manque a chacune."""
    result: dict[str, Any] = dict(found)
    result.update((key, []) for key, _ in lists)
    size = result_chars(result)
    missing: dict[str, int] = {}
    for key, lines in lists:
        kept: list[dict[str, Any]] = []
        for line in lines:
            more = result_chars(line) + 2  # et sa virgule
            if size + more > MAX_RESULT_CHARS - _REMARK_CHARS:
                break
            size += more
            kept.append(line)
        result[key] = kept
        if len(kept) < len(lines):
            missing[key] = len(lines) - len(kept)
    if missing:
        result["non_montres"] = missing
    return result


def _utc_now() -> datetime:
    return datetime.now(UTC)


ReadGroups = Callable[
    [AsyncSession, Mapping[str, TaskView]], Awaitable[Mapping[uuid.UUID, TaskGroup]]
]


async def _no_groups(_: AsyncSession, __: Mapping[str, TaskView]) -> dict[uuid.UUID, TaskGroup]:
    return {}


ReadEffects = Callable[[AsyncSession, TaskView, date, TaskChange], Awaitable[list[str]]]


async def _no_effects(_: AsyncSession, __: TaskView, ___: date, ____: TaskChange) -> list[str]:
    return []


async def _no_recurring(_: AsyncSession, __: datetime) -> list[RecurringReminder]:
    return []


@dataclass(frozen=True)
class ToolPorts:
    """Services du Core qu'un outil peut utiliser (les modules n'en construisent aucun).

    clock : l'instant present (UTC), remplace dans les tests pour fixer « aujourd'hui ».
    recurring : les rappels reguliers des modules actifs, donnes par ToolRuntime.
    groups : le cours ou le projet de chaque tache (modules actifs), donnes par ToolRuntime.
    effects : ce qu'un changement de date ou de duree entraine dans le module de la tache.
    """

    memory: MemoryService | None = None
    clock: Callable[[], datetime] = _utc_now
    recurring: ReadRecurring = _no_recurring
    groups: ReadGroups = _no_groups
    effects: ReadEffects = _no_effects


@dataclass(frozen=True)
class ToolCall:
    """Contexte d'une execution : session liee a l'utilisateur (RLS), services, provenance.

    origin : d'ou vient la demande (ex. `conversation:<id>`), pour la provenance des donnees
    creees (ADR 0015) ; None pour un appel direct par l'API.
    """

    user_id: uuid.UUID
    session: AsyncSession
    ports: ToolPorts = field(default_factory=ToolPorts)
    origin: str | None = None
    # Ce que l'utilisateur vient d'ecrire, seul (chat) : said.py y lit s'il corrige une carte.
    said: str | None = None


ToolHandler = Callable[[ToolCall, Any], Awaitable[dict[str, Any]]]
ToolSummary = Callable[[ToolCall, Any], Awaitable[str]]
ToolFreeze = Callable[[ToolCall, Any], Awaitable[BaseModel]]
ToolUndated = Callable[[Any], str | None]


@dataclass(frozen=True)
class WaitingCard:
    """Une carte durable encore vivante de la meme conversation et du meme outil (D-AR)."""

    id: uuid.UUID
    arguments: Any
    overtaken: bool = False  # il en a confirme ou refuse une plus recente depuis


@dataclass(frozen=True)
class Revision:
    """Une nouvelle carte, comparee a celles qui attendent : ses arguments (elle peut reprendre ce
    que l'ancienne disait), celle qu'elle remplace, et ce qu'elle en dit."""

    arguments: BaseModel
    replaces: uuid.UUID | None = None
    note: str | None = None


@dataclass(frozen=True)
class Lasting:
    """Une carte qui attend 7 jours au lieu de 10 minutes (D-AR, ADR 0040). Seulement pour des
    ajouts nommes, figes par un test.

    label : son nom court (« maths : Devoir »).
    describe : tout son texte, sans jamais refuser : une date passee s'y lit.
    check : au clic, ce qui rendrait l'action fausse (ToolError). Lit, ne change rien.
    revise : compare une nouvelle carte a celles qui attendent.
    retime : les memes arguments a un autre moment, choisi a l'ecran.
    """

    label: Callable[[Any], str]
    describe: ToolSummary
    check: Callable[[ToolCall, Any], Awaitable[None]]
    revise: Callable[[ToolCall, Any, Sequence[WaitingCard]], Awaitable[Revision]] | None = None
    retime: Callable[[Any, date, str], BaseModel] | None = None


@dataclass(frozen=True)
class ToolSpec:
    """Declaration d'un outil dans le manifeste d'un module.

    activity : courte phrase affichee quand un outil read a servi (ex. « A consulté ta
    mémoire ») ; par defaut, la description.
    proof_exempt : outil sensitive confirme par le seul clic sur sa carte, sans preuve
    d'identite recente (PR 62 : les suppressions de souvenirs et de taches).
    freeze : remplace, avant la carte, des arguments relatifs (« demain », « dans 20 minutes »)
    par leur valeur exacte, du meme schema (PR 64a). Ce sont eux qui sont gardes et executes :
    confirmer dix minutes plus tard, ou apres minuit, donne ce que la carte affichait.
    alone : action `write` qui retire quelque chose (annuler un rappel) : elle garde sa carte,
    hors d'une liste validee d'un clic (PR 64c). Voir `groupable`.
    undated : ce que la carte laisse sans date alors qu'il en faut une (« maths : 2 devoirs »), lu
    dans ses arguments ; None : rien. Le chat demande cette date lui-meme si le modele l'oublie.
    lasting : sa carte attend 7 jours (Lasting).
    """

    name: str
    description: str
    risk: Risk
    input_model: type[BaseModel]
    handler: ToolHandler
    summary: ToolSummary | None = None
    activity: str | None = None
    proof_exempt: bool = False
    freeze: ToolFreeze | None = None
    alone: bool = False
    undated: ToolUndated | None = None
    lasting: Lasting | None = None

    @property
    def groupable(self) -> bool:
        """Peut etre une ligne d'une liste validee d'un clic. Jamais une action `sensitive`,
        meme `proof_exempt` : une suppression se lit et se confirme seule (ADR 0040)."""
        return self.risk == "write" and not self.alone

    def __post_init__(self) -> None:
        if not TOOL_NAME.fullmatch(self.name):
            raise ValueError(f"nom d'outil invalide : {self.name} (forme module.action)")
        if not self.description.strip():
            raise ValueError(f"outil {self.name} : description obligatoire")
        if self.risk not in DIRECT and self.summary is None:
            raise ValueError(
                f"outil {self.name} : une action {self.risk} decrit sa carte (summary)"
            )
        if self.proof_exempt and self.risk != "sensitive":
            raise ValueError(f"outil {self.name} : seule une action sensitive peut etre exemptee")
        if self.freeze is not None and self.risk in DIRECT:
            raise ValueError(f"outil {self.name} : freeze ne sert qu'a une action avec carte")
        if self.alone and self.risk != "write":
            raise ValueError(f"outil {self.name} : alone ne sert qu'a une action write")
        if self.undated is not None and self.risk in DIRECT:
            raise ValueError(f"outil {self.name} : undated ne sert qu'a une action avec carte")
        if self.lasting is not None and not self.groupable:
            raise ValueError(f"outil {self.name} : seul un ajout (write) peut attendre 7 jours")


class ToolError(Exception):
    """Appel refuse : outil inconnu ou indisponible, arguments invalides, confirmation perimee.

    Le message est montre a l'utilisateur (et au modele dans le chat) : en francais, sans
    detail technique. La premiere phrase se suffit : le chat la montre seule quand le modele n'a
    rien dit du refus ; ce qui suit peut s'adresser au modele.
    """


class HourPassedError(ToolError):
    """L'heure d'une carte durable est passee : elle seule peut en recevoir une autre (D-AR)."""


class ToldToolError(ToolError):
    """Un refus que le chat ecrit toujours lui-meme, meme si le modele a repondu : le taire
    perdrait ce que l'utilisateur vient de dicter."""
