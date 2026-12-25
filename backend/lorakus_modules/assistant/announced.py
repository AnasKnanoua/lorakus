"""Une carte annoncee existe (ADR 0040) : le texte du modele est compare a ce qui est affiche.

Le vrai modele a ecrit « La carte du plan est ci-dessous » sans avoir appele l'outil qui
l'affiche. L'utilisateur la cherche, et ne peut rien confirmer. Une consigne ne suffit pas a
l'empecher : apres la reponse, le service

- affiche lui-meme la carte du plan qu'il vient de lire, avec les heures exactes du code ;
- sinon, ecrit qu'aucune carte n'est affichee.

Des regles sur le texte, aucun modele. Une erreur de lecture est sans danger : une carte de plus
n'execute rien sans clic, et la phrase ajoutee est toujours vraie.
"""

import json
import re
from typing import Any, Final, cast

# Dit avec le plan, au moment ou le modele choisit entre ecrire et appeler l'outil de la carte.
NO_CARD_YET: Final = (
    "Aucune carte n'est affichée. Pour en montrer une, appelle d'abord l'outil du cadre du jour "
    "avec cadre_propose ; sinon, n'en annonce pas."
)
NO_CARD_SHOWN: Final = (
    "Aucune carte n'est affichée pour l'instant. Redis-moi ce que tu veux, et je te la montrerai."
)

_SENTENCE: Final = re.compile(r"[^.!?\n]+")
_NONE: Final = re.compile(r"\b(aucune|pas de|sans|no|any) (carte|card)\b", re.IGNORECASE)
_SHOWN: Final = re.compile(
    r"\b(carte|card|confirm\w*)\b.*\b(ci-dessous|en dessous|plus bas|below)\b|"
    r"\b(ci-dessous|en dessous|plus bas|below)\b.*\b(carte|card|confirm\w*)\b|"
    r"\b(voici|voilà|here is|here's) (la|ta|une|the|your|a) (nouvelle |new )?(carte|card)\b|"
    r"\bcarte\b.*\b(est|reste) affichée\b",
    re.IGNORECASE,
)
_AGREED: Final = re.compile(r"\bça te (va|convient)\s*\?", re.IGNORECASE)


def announces_card(text: str) -> bool:
    """Le texte dit qu'une carte est affichee (« confirme ci-dessous », « voici la carte »)."""
    sentences = _SENTENCE.findall(text.replace("\u2019", "'"))
    return any(_SHOWN.search(s) and not _NONE.search(s) for s in sentences)


def asks_to_confirm_plan(text: str) -> bool:
    """Apres la lecture d'un plan propose : « Ça te va ? » attend aussi une carte a confirmer."""
    return announces_card(text) or _AGREED.search(text) is not None


def plan_card(result: str) -> dict[str, Any] | None:
    """Les arguments de la carte du plan lu (celui de demain si rien n'est possible aujourd'hui),
    ecrits par le code dans le resultat de `assistant.plan_today` ; None : rien a proposer."""
    try:
        read = json.loads(result)
    except ValueError:
        return None
    if not isinstance(read, dict):
        return None
    plan = cast(dict[str, Any], read)
    tomorrow = cast(dict[str, Any], plan.get("demain") or {})
    found: Any = plan.get("cadre_propose") or tomorrow.get("cadre_propose")
    return cast(dict[str, Any], found) if isinstance(found, dict) else None
