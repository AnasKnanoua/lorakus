"""Les seances de revision d'un examen (D-AQ) : combien, et leur titre. Des regles, sans IA.

Le nombre par defaut est un CHOIX, pas une mesure : 2 pour un quiz ou une interro, 8 pour un
partiel ou un final, 4 pour tout le reste. La duree que l'utilisateur donne passe avant. Ce module
ne dit ni le jour (lorakus.core.planning.spread) ni l'heure (le planificateur).
"""

import re
import unicodedata
from collections.abc import Sequence
from datetime import date
from typing import Final

from lorakus.core.account.dates import french_date
from lorakus.core.planning.service import MAX_SUBTASKS, MAX_TITLE_CHARS

SESSION_MINUTES: Final = 60
SHORTEST_MINUTES: Final = 15
USUAL: Final = 4
_BY_WORD: Final = (
    (re.compile(r"\b(quiz+|qcm|interros?|interrogations?)\b"), 2),
    (re.compile(r"\b(partiels?|finale?s?)\b"), 8),
)


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn").lower()


def minutes_of(title: str, estimate_minutes: int | None) -> list[int]:
    """Les minutes de chaque seance, dans l'ordre : 1 h, la derniere plus courte s'il le faut. Un
    reste de moins de 15 min, ou une duree trop longue pour 20 seances, les allonge."""
    if estimate_minutes is None:
        plain = _plain(title)
        count = next((n for word, n in _BY_WORD if word.search(plain)), USUAL)
        return [SESSION_MINUTES] * count
    whole, rest = divmod(estimate_minutes, SESSION_MINUTES)
    count = min(max(whole + (rest >= SHORTEST_MINUTES), 1), MAX_SUBTASKS)
    each = max(SESSION_MINUTES, -(-estimate_minutes // count))
    return [min(each, estimate_minutes - each * n) for n in range(count)]


def titles_of(subject: str, count: int) -> list[str]:
    """« Réviser Maths : Partiel (2 sur 8) » : lisible seul, dans le plan ou une notification."""
    titles: list[str] = []
    for number in range(1, count + 1):
        rank = f" ({number} sur {count})"
        room = MAX_TITLE_CHARS - len("Réviser ") - len(rank)
        short = subject if len(subject) <= room else subject[: room - 1] + "…"
        titles.append(f"Réviser {short}{rank}")
    return titles


def revision_line(
    counts: Sequence[int], first: date, today: date, *, whose: str = "", left: bool = False
) -> str:
    """« Révisions : 4 séances, à partir de demain », pour une carte. `left` : d'autres sont deja
    faites."""
    near = {0: "d'aujourd'hui", 1: "de demain"}.get((first - today).days)
    when = near or f"du {french_date(first).rsplit(' ', 1)[0]}"
    size = "séance" if max(counts) == 1 else "séances"
    many = str(min(counts)) if len(set(counts)) == 1 else f"{min(counts)} à {max(counts)}"
    each = " chacun" if len(counts) > 1 else ""
    return f"Révisions{whose} : {'encore ' if left else ''}{many} {size}{each}, à partir {when}"
