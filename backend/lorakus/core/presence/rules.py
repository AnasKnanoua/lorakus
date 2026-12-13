"""Eveil estime : des regles pures, sans base ni horloge (ADR 0044).

Rien ne depend de l'heure de la journee : une nuit blanche active reste « awake », une sieste
silencieuse devient « silent ». Seules comptent l'activite recente et la derniere declaration.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

State = Literal["asleep", "awake", "silent"]
Declared = Literal["asleep", "awake"]

# Une activite dans ce delai : l'utilisateur est reveille.
AWAKE_WINDOW: Final = timedelta(hours=3)
# Apres « je vais dormir », l'application peut encore appeler l'API un instant (requetes
# deja parties, onglet qui se ferme) : ce n'est pas un reveil.
SLEEP_GRACE: Final = timedelta(minutes=15)
# Une activite datee de plus d'une minute apres `now` (horloges decalees, donnees fausses) ne
# prouve rien : ignoree.
CLOCK_TOLERANCE: Final = timedelta(minutes=1)


@dataclass(frozen=True)
class Declaration:
    state: Declared
    at: datetime


@dataclass(frozen=True)
class Presence:
    state: State
    last_activity: datetime | None  # la plus recente des activites connues (declaration comprise)


def estimate(now: datetime, activity: datetime | None, declaration: Declaration | None) -> Presence:
    """L'eveil a l'instant `now`.

    `activity` : derniere activite observee (application, Telegram), sans les declarations.
    """
    horizon = now + CLOCK_TOLERANCE
    if activity is not None and activity > horizon:
        activity = None
    if declaration is not None and declaration.at > horizon:
        declaration = None
    latest = max(
        (moment for moment in (activity, declaration.at if declaration else None) if moment),
        default=None,
    )
    if declaration is not None and declaration.state == "asleep":
        woke = activity is not None and activity > declaration.at + SLEEP_GRACE
        if not woke:
            return Presence("asleep", latest)
    if latest is not None and now - latest <= AWAKE_WINDOW:
        return Presence("awake", latest)
    return Presence("silent", latest)
