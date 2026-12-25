"""Verdict d'une reponse a un rappel : des regles pures (PR 61, ADR 0044 et D-M).

L'utilisateur repond a un rappel comme il parle (« non je sors avec des potes », « je m'y
mets a 22 h », « c'est fait »). Un modele de langage comprend la phrase et la traduit en une
intention d'une liste fermee ; ICI, sans modele, le code decide s'il accepte ou s'il
insiste. Le modele ne fait ensuite que formuler ce verdict.

Le verdict n'agit que sur le rappel, comme les boutons de sa carte : vu, ou repousse jusqu'a
une heure bornee. Il ne touche jamais la tache (ni terminee, ni supprimee, ni deplacee) :
jamais d'abandon d'une echeance decide par le modele seul.

Regle du report : un report a l'instant T est accepte si, en commencant a T, le temps libre
qui reste avant la fin du jour d'echeance laisse encore l'urgence sous « critique » (meme
regle que urgency.assess). Sinon Lorakus insiste, et donne l'heure limite pour commencer.

| intention    | verdict                                                                   |
|--------------|---------------------------------------------------------------------------|
| done         | « confirm » : la tache n'est cochee que par l'utilisateur (carte, page) ; |
|              | rappel sans tache (revision du jour) : « noted », sa carte est fermee     |
| started      | « noted » : plus de relance pour ce rappel                                |
| postpone     | « accept » jusqu'a T (dite, sinon choisie : later.py), ou « insist »      |
| cannot       | comme postpone sans heure ; l'echeance ne change pas                      |
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from lorakus.core.planning.service import AgendaView
from lorakus.core.signals.urgency import Urgency, assess

Intent = Literal["postpone", "done", "started", "cannot"]
Decision = Literal["accept", "insist", "confirm", "noted"]

# Precision de l'heure limite proposee (« commence au plus tard a 21 h 35 »).
STEP: Final = timedelta(minutes=5)


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reason: str
    snooze_until: datetime | None = None  # carte repoussee jusqu'a cet instant
    latest_start: datetime | None = None  # heure limite pour commencer, si elle existe encore


def critical_at(
    moment: datetime, due_end: datetime, estimate: int | None, agenda: Sequence[AgendaView]
) -> bool:
    return assess(moment, due_end, estimate, agenda).level == "critical"


def latest_start(
    now: datetime, due_end: datetime, estimate: int | None, agenda: Sequence[AgendaView]
) -> datetime | None:
    """Le dernier instant (a 5 minutes pres, par defaut) ou commencer laisse l'urgence sous
    « critique » ; None s'il est deja trop tard maintenant.

    Le temps libre ne fait que baisser quand on commence plus tard : la recherche par
    dichotomie est donc exacte a STEP pres."""
    if critical_at(now, due_end, estimate, agenda):
        return None
    low, high = 0, max(0, int((due_end - now) / STEP))  # low : pas critique ; high : au-dela
    while high - low > 1:
        middle = (low + high) // 2
        if critical_at(now + middle * STEP, due_end, estimate, agenda):
            high = middle
        else:
            low = middle
    return now + low * STEP


def says_when(intent: Intent, requested: datetime | None, now: datetime) -> bool:
    """L'utilisateur a-t-il dit une heure qui compte ? Une heure deja passee ne dit rien, et
    « je ne peux pas » n'en promet aucune."""
    return intent == "postpone" and requested is not None and requested > now


def judge(
    intent: Intent,
    now: datetime,
    urgency: Urgency,
    due_end: datetime | None,
    estimate: int | None,
    agenda: Sequence[AgendaView],
    expires_at: datetime,
    requested: datetime | None,
    proposed: datetime | None,
    has_task: bool = True,
) -> Verdict:
    """Le verdict pour cette reponse, a l'instant `now`.

    `urgency` : l'urgence du rappel maintenant (urgency.assess, ou NORMAL sans tache) ;
    `due_end` : fin du jour d'echeance de la tache (None : rappel sans echeance) ;
    `requested` : l'heure de reprise dite par l'utilisateur, s'il en a dit une ; elle
    l'emporte sur `proposed`, celle que Lorakus a choisie (None : le rappel s'arrete avant) ;
    `has_task` : faux pour un rappel qui ne vise aucune tache (rien a cocher).
    """
    if intent == "done":
        if not has_task:
            return Verdict("noted", "done_closed")
        return Verdict("confirm", "done_unverified")
    if intent == "started":
        return Verdict("noted", "started")
    prefix = "cannot_" if intent == "cannot" else ""
    if not says_when(intent, requested, now):
        requested = None
    target = requested or proposed or expires_at
    if due_end is None:  # rappel sans echeance : rien ne presse
        return Verdict("accept", f"{prefix}no_deadline", min(target, expires_at))
    if urgency.level == "critical":
        return Verdict("insist", "overdue" if urgency.overdue else "no_time")
    latest = latest_start(now, due_end, estimate, agenda)
    if latest is None:  # urgence passee entre deux calculs : meme reponse que critique
        return Verdict("insist", "no_time")
    if target >= due_end:
        return Verdict("insist", "after_deadline", latest_start=latest)
    if target > latest:
        return Verdict("insist", "too_late", latest_start=latest)
    return Verdict("accept", f"{prefix}postponed", min(target, expires_at), latest)
