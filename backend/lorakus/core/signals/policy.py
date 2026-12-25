"""InterventionPolicy (ADR 0014, 0019, 0029, 0042 et 0044) : le seul composant qui decide
d'interrompre l'utilisateur.

Des fonctions pures : elles recoivent l'etat d'un signal, ce qui l'entoure (urgence, agenda,
budget) et l'instant, et rendent une decision. Aucune base, aucun reseau,
aucun LLM : la decision est reproductible et se teste scenario par scenario, horloge fixe.

Deux niveaux (le niveau 3, les pactes, arrive en P12) :

- **Niveau 1, discret** : une carte dans l'application (« Ma journee »). Aucune notification,
  donc aucune autre condition : elle attend que l'utilisateur ouvre l'application.
- **Niveau 2, ferme** : une notification sur les appareils abonnes, une fois par cause,
  seulement si la carte n'a ete ni vue, ni fermee, ni repoussee.

Quand une notification peut partir (ADR 0044, remplace D1 : aucune plage de travail a
donner, aucune heure supposee) :

1. delai apres la carte selon l'urgence : 24 h (normale), 3 h (haute), aucun (critique) ;
   deux exceptions, nommees (NO_CARD_DELAY) : le rappel quotidien de revision et le rappel
   demande (« rappelle-moi de… »), dont l'utilisateur a choisi l'heure ;
2. pendant un creneau de l'agenda : attendre sa fin, sauf urgence critique, et sauf le rappel
   demande (ON_TIME) ;
3. 3 notifications par jour local ; une urgence critique passe au-dela (choix du proprietaire),
   le rappel demande aussi (ON_TIME) ;
4. plafond de surete : 10 par jour local, sans exception (seul un defaut l'atteint).

Le sommeil et l'inactivite ne retiennent rien (D-T, 2026-12-24) : une notification peut partir
la nuit. Aucune regle ne lit l'heure de la journee ni l'activite de l'utilisateur.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from lorakus.core.signals.urgency import NORMAL, Urgency

DAILY_PUSH_BUDGET: Final = 3
DAILY_PUSH_CEILING: Final = 10
LEVEL1_IGNORED_AFTER: Final = {
    "normal": timedelta(hours=24),
    "high": timedelta(hours=3),
    "critical": timedelta(0),
}
# Carte en attente : l'urgence change avec le temps, elle est recalculee au moins chaque heure.
PENDING_RECHECK: Final = timedelta(hours=1)
TEST_SIGNAL: Final = "core.push_test"
# Exception NOMMEE au delai apres la carte (ADR 0044, D-V) : l'utilisateur a choisi l'heure de
# ce rappel, attendre 24 h le ferait partir le lendemain. Par nom de signal, jamais pour une
# urgence ou un module entier ; liste figee par un test. Un signal de cette liste n'est jamais
# critique : il attend la fin d'un creneau et compte dans le budget, toujours.
USER_REMINDER: Final = "core.reminder"  # « rappelle-moi de… » (lorakus.core.reminders)
NO_CARD_DELAY: Final = frozenset({"revision.daily_session", USER_REMINDER})
# Second choix NOMME, distinct du premier (PR 64a) : ces signaux sonnent a l'heure dite meme
# pendant un creneau de l'agenda et au-dela des 3 notifications par jour. Retirer un nom d'ici
# suffit a le ramener aux regles communes. Le plafond de 10 s'applique toujours.
ON_TIME: Final = frozenset({USER_REMINDER})

Action = Literal["app", "push", "wait", "done", "expire"]


@dataclass(frozen=True)
class SignalState:
    """Ce que la politique sait d'un signal."""

    name: str
    data_class: str
    not_before: datetime
    expires_at: datetime
    seen_at: datetime | None = None
    closed_at: datetime | None = None
    snoozed_until: datetime | None = None
    level1_at: datetime | None = None  # carte creee (niveau 1)
    level2_done: bool = False  # notification deja decidee (niveau 2)


@dataclass(frozen=True)
class Surroundings:
    """Ce qui entoure la decision."""

    next_day_start: datetime  # debut du jour local suivant (instant UTC)
    pushes_today: int
    devices: int
    urgency: Urgency = NORMAL
    event_until: datetime | None = None  # fin du creneau d'agenda en cours, s'il y en a un


@dataclass(frozen=True)
class Decision:
    action: Action
    reason: str
    next_check: datetime | None = None  # pour « wait » : quand regarder de nouveau


def _wait(reason: str, at: datetime, signal: SignalState) -> Decision:
    # Jamais au-dela de l'expiration : a cet instant, le signal expire.
    return Decision("wait", reason, min(at, signal.expires_at))


def decide(signal: SignalState, around: Surroundings, now: datetime) -> Decision:
    """La decision pour ce signal, a l'instant `now`. Les regles, dans l'ordre :"""
    # 1. Une cause passee ne merite plus rien (la carte disparait aussi).
    if now >= signal.expires_at:
        return Decision("expire", "expired")
    # 2. Trop tot.
    if now < signal.not_before:
        return _wait("not_yet", signal.not_before, signal)
    # 3. Notification de test, demandee par l'utilisateur depuis la page Notifications :
    #    tout de suite, hors budget et hors silence (il vient de cliquer).
    if signal.name == TEST_SIGNAL:
        if signal.level2_done:
            return Decision("done", "tested")
        return Decision("push", "test") if around.devices else Decision("done", "no_device")
    # 4. Niveau 1 : la carte, des que la cause existe.
    if signal.level1_at is None:
        return Decision("app", "new")
    # 5. L'utilisateur a reagi a la carte : jamais d'escalade.
    if signal.closed_at is not None:
        return Decision("done", "closed")
    if signal.snoozed_until is not None:
        return Decision("done", "postponed")
    if signal.seen_at is not None:
        return Decision("done", "seen")
    # 6. Une notification par cause, jamais deux.
    if signal.level2_done:
        return Decision("done", "escalated")
    # 7. La carte a un delai pour etre vue, selon l'urgence (recalculee chaque heure), sauf
    #    pour les signaux nommes dans NO_CARD_DELAY.
    level = around.urgency.level
    chosen_time = signal.name in NO_CARD_DELAY
    on_time = signal.name in ON_TIME
    deadline = signal.level1_at + LEVEL1_IGNORED_AFTER[level]
    if not chosen_time and now < deadline:
        reason = "level1_pending_high" if level == "high" else "level1_pending"
        return _wait(reason, min(deadline, now + PENDING_RECHECK), signal)
    # 8. Rien de sensible hors de l'application, et rien sans appareil abonne.
    if signal.data_class == "sensitive":
        return Decision("done", "sensitive")
    if around.devices == 0:
        return Decision("done", "no_device")
    critical = level == "critical" and not chosen_time
    # 9. Creneau de l'agenda en cours : attendre sa fin, sauf urgence critique ou ON_TIME.
    if not critical and not on_time and around.event_until is not None and now < around.event_until:
        return _wait("in_event", around.event_until, signal)
    # 10. Plafond de surete, puis budget du jour (une urgence critique ou ON_TIME le depasse).
    if around.pushes_today >= DAILY_PUSH_CEILING:
        return _wait("ceiling", around.next_day_start, signal)
    if around.pushes_today >= DAILY_PUSH_BUDGET and not critical and not on_time:
        return _wait("budget", around.next_day_start, signal)
    if chosen_time:
        return Decision("push", "chosen_time")
    if critical:
        return Decision("push", "critical")
    return Decision("push", "ignored_3h" if level == "high" else "ignored_24h")
