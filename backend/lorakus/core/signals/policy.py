"""InterventionPolicy (ADR 0014, 0019, 0029, 0042 et 0044) : le seul composant qui decide
d'interrompre l'utilisateur.

Des fonctions pures : elles recoivent l'etat d'un signal, ce qui l'entoure (urgence, budget)
et l'instant, et rendent une decision. Aucune base, aucun reseau, aucun LLM : la decision est
reproductible et se teste scenario par scenario, horloge fixe.

Deux niveaux (le niveau 3, les pactes, arrive en P12) :

- **Niveau 1, discret** : une carte dans l'application (« Ma journee »). Aucune notification,
  donc aucune autre condition : elle attend que l'utilisateur ouvre l'application.
- **Niveau 2, ferme** : une notification sur les appareils abonnes, une fois par cause,
  seulement si la carte n'a ete ni vue, ni fermee. « Plus tard » en demande une nouvelle, une
  seule, a l'heure annoncee (D-Y, postpone.py).

Quand une notification peut partir (ADR 0044, remplace D1 : aucune plage de travail a
donner, aucune heure supposee) :

1. delai apres la carte selon l'urgence : 24 h (normale), 3 h (haute), aucun (critique) ;
   trois exceptions, nommees (NO_CARD_DELAY) : le rappel quotidien de revision et le rappel
   demande (« rappelle-moi de… »), dont l'utilisateur a choisi l'heure, et le premier jour des
   revisions d'un examen, qui n'est vrai que ce jour-la ; aucun delai non plus
   pour un rappel repousse, dont l'heure a ete annoncee ;
2. 3 notifications par jour local ; une urgence critique passe au-dela (choix du proprietaire) ;
   une place promise a un rappel repousse n'est pas prise par un autre ; le rappel demande
   (ON_TIME) est hors budget : il part a l'heure dite et ne prend la place d'aucun autre ;
3. plafond de surete : 10 par jour local, sans exception, rappels demandes compris ;
4. l'annonce du debut d'une tache prevue (PLANNED_START, D-AJ) est a part, dans les deux sens :
   ni dans les 3, ni dans les 10, avec son propre plafond de 10 par jour. Leur nombre ne peut
   donc jamais retenir un rappel, ni l'inverse. Trop en retard (START_LATE), elle ne part pas ;
   et une tache ne donne pas deux notifications au meme moment (SAME_MOMENT) ;
5. la proposition du temps libre (FREE_TIME, D-AK) est a part de la meme facon : 3 par jour, a
   3 heures d'ecart. Elle seule cede toujours : tout autre rappel, a moins de 30 minutes avant ou
   apres, la fait attendre.

Le sommeil et l'inactivite ne retiennent rien (D-T, 2026-12-24) : une notification peut partir
la nuit. Un cours ou un rendez-vous non plus (D-X, 2026-12-25) : l'agenda ne sert plus qu'a
calculer le temps libre, donc l'urgence. Aucune regle ne lit l'heure de la journee, le creneau
en cours ni l'activite de l'utilisateur.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal

from lorakus.core.signals.models import FREE_TIME, PLANNED_START, STARTERS
from lorakus.core.signals.urgency import NORMAL, Urgency

DAILY_PUSH_BUDGET: Final = 3
DAILY_PUSH_CEILING: Final = 10
DAILY_START_CEILING: Final = 10  # annonces du plan : leur propre plafond (D-AJ)
DAILY_INVITE_CEILING: Final = 3  # propositions du temps libre : le leur (D-AK)
INVITE_SPACING: Final = timedelta(hours=3)
INVITE_RECHECK: Final = timedelta(minutes=5)  # un autre rappel passe d'abord
# « C'est l'heure » n'est vrai qu'a l'heure. 10 minutes couvrent un redemarrage du worker et un
# bail repris (2 min), et restent sous le quart d'heure de la grille du plan.
START_LATE: Final = timedelta(minutes=10)
# Le rappel d'echeance et l'annonce d'une meme tache, a moins de 30 minutes : un seul des deux
# (la duree du plus petit bloc de travail : il n'a pas encore eu le temps d'avancer).
SAME_MOMENT: Final = timedelta(minutes=30)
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
# critique : il compte dans le budget, sauf s'il est aussi dans ON_TIME.
USER_REMINDER: Final = "core.reminder"  # « rappelle-moi de… » (lorakus.core.reminders)
# Le premier jour des revisions d'un examen (D-AQ) n'est vrai que ce jour-la.
REVISION_START: Final = "academic.revision_start"
NO_CARD_DELAY: Final = frozenset(
    {"revision.daily_session", USER_REMINDER, REVISION_START, *STARTERS}
)
# Second choix NOMME, distinct du premier (D-AA) : ces signaux sont hors du budget de 3 par jour,
# dans les deux sens. Retirer un nom d'ici suffit a le ramener aux regles communes. Le plafond
# de 10 s'applique toujours.
ON_TIME: Final = frozenset({USER_REMINDER})
# Troisieme choix NOMME (D-AJ, D-AK, D-AQ) : jamais sur Telegram, dont le message ne dit pas de
# quoi il s'agit. « Un rappel t'attend », en double de la vraie notification, n'apprendrait rien.
# Telegram ne compte donc pas comme un appareil pour ces signaux, et une reponse faite la-bas ne
# les vise jamais.
WEB_PUSH_ONLY: Final = frozenset({REVISION_START, *STARTERS})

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
    level2_done: bool = False  # notification deja decidee, depuis le dernier report


@dataclass(frozen=True)
class Surroundings:
    """Ce qui entoure la decision."""

    next_day_start: datetime  # debut du jour local suivant (instant UTC)
    pushes_today: int  # toutes, pour le plafond
    budget_used: int  # celles qui comptent dans les 3 du jour (pas les rappels demandes)
    devices: int
    reserved_today: int = 0  # promises aux rappels repousses, pas encore parties
    urgency: Urgency = NORMAL
    starts_today: int = 0  # annonces du plan envoyees : comptees a part
    invites_today: int = 0  # propositions du temps libre envoyees : comptees a part
    # Pour une annonce : un rappel de la meme tache vient de partir, ou part maintenant. Pour une
    # proposition : un rappel quelconque, ou il part dans la demi-heure.
    told: bool = False
    # Pour un autre rappel : quand l'annonce de la meme tache est partie, il y a moins de
    # SAME_MOMENT.
    start_told_at: datetime | None = None
    # Pour le premier jour des revisions : la journee acceptee annonce ces examens ; quand
    # regarder de nouveau, ou maintenant si tout est annonce (starts.planned_until).
    planned_until: datetime | None = None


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
    #    Annonce d'une tache prevue : a l'heure, ou pas du tout ; et jamais en plus d'un autre
    #    rappel de la meme tache.
    start = signal.name == PLANNED_START
    if start and not signal.level2_done:
        if now >= (signal.snoozed_until or signal.not_before) + START_LATE:
            return Decision("expire", "too_late")
        if around.told and (signal.snoozed_until is None or now >= signal.snoozed_until):
            return Decision("done", "same_task")
    #    Proposition du temps libre : jamais collee a un autre rappel. Repoussee, son heure est
    #    promise ; elle aussi, a l'heure ou pas du tout.
    invite = signal.name == FREE_TIME
    if invite and not signal.level2_done:
        if signal.snoozed_until is None and around.told:
            return _wait("other_reminder", now + INVITE_RECHECK, signal)
        if signal.snoozed_until is not None and now >= signal.snoozed_until + START_LATE:
            return Decision("expire", "too_late")
    # 4. Niveau 1 : la carte, des que la cause existe.
    if signal.level1_at is None:
        return Decision("app", "new")
    # 5. L'utilisateur a reagi a la carte : jamais d'escalade, sauf « Plus tard », qui demande
    #    une nouvelle notification a l'heure annoncee, carte revue entre-temps ou non.
    if signal.closed_at is not None:
        return Decision("done", "closed")
    postponed = signal.snoozed_until is not None
    if signal.snoozed_until is not None and now < signal.snoozed_until:
        return _wait("postponed", signal.snoozed_until, signal)
    if signal.seen_at is not None and not postponed:
        return Decision("done", "seen")
    # 6. Une notification par cause et par report, jamais deux.
    if signal.level2_done:
        return Decision("done", "escalated")
    # 7. La carte a un delai pour etre vue, selon l'urgence (recalculee chaque heure), sauf
    #    pour les signaux nommes dans NO_CARD_DELAY et pour un rappel repousse.
    level = around.urgency.level
    chosen_time = signal.name in NO_CARD_DELAY
    deadline = signal.level1_at + LEVEL1_IGNORED_AFTER[level]
    if not chosen_time and not postponed and now < deadline:
        reason = "level1_pending_high" if level == "high" else "level1_pending"
        return _wait(reason, min(deadline, now + PENDING_RECHECK), signal)
    # 8. Rien de sensible hors de l'application, et rien sans appareil abonne.
    if signal.data_class == "sensitive":
        return Decision("done", "sensitive")
    if around.devices == 0:
        return Decision("done", "no_device")
    #    L'annonce du plan ne connait que son propre plafond ; l'heure passee, rien a attendre.
    if start:
        if around.starts_today >= DAILY_START_CEILING:
            return Decision("done", "starts_ceiling")
        return Decision("push", "postponed_due" if postponed else "planned")
    if invite:
        if around.invites_today >= DAILY_INVITE_CEILING:
            return Decision("done", "invites_ceiling")
        return Decision("push", "postponed_due" if postponed else "free_time")
    #    Cette tache vient d'etre annoncee : la meme, deux fois de suite, n'apporte rien. Sauf
    #    l'heure promise apres « Plus tard ».
    if around.start_told_at is not None and not postponed:
        return _wait("same_task", around.start_told_at + SAME_MOMENT, signal)
    #    La journee acceptee annonce deja ces seances, a leur heure : la carte suffit.
    #    Tant qu'une annonce est a venir, elle peut tomber : regarder de nouveau.
    if around.planned_until is not None and not postponed:
        if around.planned_until <= now:
            return Decision("done", "planned_today")
        again = min(around.planned_until, now + PENDING_RECHECK)
        return _wait("planned_today", again, signal)
    critical = level == "critical" and not chosen_time
    # 9. Plafond de surete, puis budget du jour (une urgence critique ou ON_TIME le depasse).
    if around.pushes_today >= DAILY_PUSH_CEILING:
        return _wait("ceiling", around.next_day_start, signal)
    #    Un rappel repousse a deja pris sa place dans le budget quand son heure a ete annoncee
    #    (postpone.py) : la verifier de nouveau ferait mentir l'ecran. Les autres comptent
    #    cette place comme prise.
    if postponed:
        return Decision("push", "postponed_due")
    taken = around.budget_used + around.reserved_today
    if taken >= DAILY_PUSH_BUDGET and not critical and signal.name not in ON_TIME:
        return _wait("budget", around.next_day_start, signal)
    if chosen_time:
        return Decision("push", "chosen_time")
    if critical:
        return Decision("push", "critical")
    return Decision("push", "ignored_3h" if level == "high" else "ignored_24h")
