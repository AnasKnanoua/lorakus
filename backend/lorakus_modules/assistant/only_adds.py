"""Un message qui ne fait qu'ajouter des choses n'a pas besoin du rapport d'un specialiste.

« Un TP a rendre pour vendredi, note-le » contient « a rendre » : le routage consultait le
Sergent, et le modele parlait ensuite d'un autre devoir, lu dans son rapport. Sans rapport, il
ne perd rien : les taches, l'agenda et le plan restent lisibles par ses outils.

Des regles sur le texte, aucun modele. Une erreur de lecture est sans danger : un rapport joint
pour rien, comme avant, ou une lecture de plus par un outil.
"""

import re
from typing import Final

from lorakus.core.agents.routing import fold

# Textes lus sans accents ni ponctuation (`fold`). « TP noté » se lit « note » : le mot seul ne
# compte pas, il faut « note-le » ou « que tu la notes ».
_ADDS: Final = re.compile(
    r"\b(ajoute[rsz]?|retiens|(note[rsz]?|enregistre[rsz]?) (le|la|les|ca|moi)|"
    r"tu (peux )?(le|la|les) (note[rsz]?|enregistre[rsz]?)|previens moi|"
    r"rappelle moi(?! (ce qu|mes\b|les?\b|la\b|l'|quand\b)))\b"
)
# Il demande aussi quelque chose. « Quand » n'y est pas : « je sais plus pour quand » accompagne
# un ajout.
_ASKS: Final = re.compile(
    r"\b(qu.est ce|c.est quand|quoi|combien|quels?|quelles?|montre|(dis|donne|liste) moi|"
    r"resume|journee|(re)?(organise|planifie)[rsz]?|programme|planning|je commence)\b|"
    r"\brappelle moi (ce qu|mes\b|les?\b|la\b|l'|quand\b)"
)


def only_adds(message: str) -> bool:
    """Des choses a ajouter ou a retenir, et aucune question ni demande sur sa journee."""
    text = fold(message)
    return "?" not in message and bool(_ADDS.search(text)) and not _ASKS.search(text)
