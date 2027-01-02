"""Le Sergent prend les devants (P5, ADR 0042) : un seul rappel avant une echeance.

Regle (scenario 4) : une tache ouverte a rendre dans 3 jours ou moins, dont aucune etape n'est
terminee, donne UN signal `focus.deadline_soon`. Le Sergent ne notifie jamais lui-meme : la
politique d'intervention du Core montre d'abord une carte (niveau 1), puis, seulement si elle
n'a pas ete vue dans le delai de son urgence, une notification (niveau 2, ADR 0044).

- Un seul job (`focus.deadline_watch`, toutes les 10 minutes) pour tous les utilisateurs qui
  ont le Sergent active (MODULE_SYSTEM.md §11) ; chacun est traite sous sa propre RLS.
- Une cause = une tache ET son echeance : la cle ne change pas d'un passage a l'autre (aucun
  doublon), et une echeance deplacee est une nouvelle cause. Le planning retire le rappel de
  l'ancienne date des que l'echeance change (`core/signals/deadline.py`), sans attendre ce job.
- Une tache commencee (une etape terminee), terminee, supprimee ou repoussee au-dela de 3 jours
  retire son signal : sa carte disparait.
- Un examen et ses seances de revision (D-AQ) : commencer ne suffit pas. Le rappel reste tant qu'il
  manque une seance, dit combien, et son texte suit sans qu'une nouvelle notification parte.
- « Commencee » ne se voit que par les etapes : sans decoupage, Lorakus ne peut pas savoir que
  tu as commence. La carte se ferme d'un geste (« OK »), et alors rien d'autre ne suit.

Retards (PR 60, ADR 0044) : une tache ouverte dont l'echeance est passee depuis 5 jours au plus
donne UN signal `focus.overdue` (cause distincte du rappel d'avant l'echeance), retire si la
tache est terminee, supprimee ou repoussee. Son urgence est critique : la politique du Core
peut alors prevenir tout de suite.

Des regles, sans LLM ni table : le rappel part meme si le fournisseur d'IA est coupe.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import day_bounds, local_today
from lorakus.core.account.dates import duration, french_date, relative_day
from lorakus.core.account.service import user_timezone
from lorakus.core.jobs.port import JobContext, periodic
from lorakus.core.planning.service import MAX_LIST, TaskView, hold_due_dates, list_tasks
from lorakus.core.signals.service import Fact, SignalDraft, emit, live_keys, reword, withdraw
from lorakus.db.database import Database

log = structlog.get_logger("lorakus.focus")

SIGNAL: Final = "focus.deadline_soon"
EXAM: Final = "Examen"  # debut du titre quand des seances de revision sont posees
OVERDUE: Final = "focus.overdue"
WATCH_DAYS: Final = 3
# 5 jours : la fonction core_users_with_tasks_due voit les echeances de now.date() - 6 a
# now.date() + 4 (UTC) ; 5 jours locaux y tiennent quel que soit le fuseau (marge d'un jour).
OVERDUE_DAYS: Final = 5
RULE: Final = (
    "Sergent : une tâche à rendre dans 3 jours ou moins, sans étape terminée, donne un seul "
    "rappel ; un examen, tant qu'il reste une séance. Notification si la carte n'est pas vue : "
    "après 24 h, 3 h si l'échéance approche, tout de suite si le temps manque."
)
OVERDUE_RULE: Final = (
    "Sergent : une tâche dont l'échéance est passée depuis 5 jours au plus donne un seul "
    "rappel, critique : une notification peut suivre tout de suite si la carte n'est pas vue."
)
SOURCES: Final = {"academic": "Cours", "projects": "Projets"}


def started(task: TaskView) -> bool:
    """Une etape au moins est terminee : la tache est commencee. Des seances de revision, non :
    l'examen approche toujours, il se rappelle tant qu'il en reste."""
    if task.spread_from is not None and task.open_subtasks:
        return False
    return task.subtasks > task.open_subtasks


def key(task: TaskView, due: date, name: str = SIGNAL) -> str:
    return f"{name}:{task.id}:{due.isoformat()}"


def draft(
    task: TaskView, due: date, today: date, now: datetime, end_of_due_day: datetime
) -> SignalDraft:
    """Le signal d'une tache ; textes ecrits ici, avec la date absolue."""
    days = (due - today).days
    when = relative_day(due, today)
    absolute = french_date(due)
    source = SOURCES.get(task.owner_module or "", "Tâches")
    minutes = task.minutes_left
    estimate = duration(minutes) if minutes is not None else "inconnue"
    firm = f"Toujours pas commencé : « {task.title} » est à rendre {when} ({absolute})."
    if task.estimate_minutes is not None:
        firm += f" Il te faut environ {estimate}."
    title, body = f"À rendre {when}", f"{task.title} · {absolute}. Pas encore commencé."
    progress, sessions = "aucune étape terminée", ""
    if task.spread_from is not None and task.subtasks:
        left = f"{task.open_subtasks} séance{'s' if task.open_subtasks > 1 else ''}"
        sessions = f"Il reste {left} de révision sur {task.subtasks}."
        title, body = f"{EXAM} {when}", f"{task.title} · {absolute}. {sessions}"
        firm = f"« {task.title} » : {when} ({absolute}). {sessions}"
        done = task.subtasks - task.open_subtasks
        progress = f"{done} séance{'s' if done > 1 else ''} faite{'s' if done > 1 else ''}"
        progress += f" sur {task.subtasks}"
    return SignalDraft(
        name=SIGNAL,
        kind="scheduled",
        # Plus l'echeance est proche, plus la carte passe devant les autres.
        strength=round(1 - days / (WATCH_DAYS + 1), 2),
        data_class="personal",
        dedup_key=key(task, due),
        subject_ref=f"task:{task.id}",
        title=title,
        body=body,
        firm_body=firm,
        rule=RULE,
        url="/today",
        not_before=now,
        expires_at=end_of_due_day,
        facts=(
            Fact("Tâche", task.title, source),
            Fact("Échéance", f"{absolute} ({when})", source),
            Fact("Avancement", progress, "Planning"),
            Fact(
                "Travail restant" if sessions else "Durée estimée",
                estimate,
                "Planning",
                measured=task.estimate_source != "assistant" and not sessions,
            ),
        ),
    )


def overdue_draft(
    task: TaskView, due: date, today: date, now: datetime, until: datetime
) -> SignalDraft:
    """Le signal d'une tache en retard ; textes ecrits ici, avec la date absolue."""
    late = (today - due).days
    absolute = french_date(due)
    source = SOURCES.get(task.owner_module or "", "Tâches")
    since = "hier" if late == 1 else f"il y a {late} jours"
    return SignalDraft(
        name=OVERDUE,
        kind="scheduled",
        strength=1.0,
        data_class="personal",
        dedup_key=key(task, due, OVERDUE),
        subject_ref=f"task:{task.id}",
        title="En retard",
        body=f"{task.title} · à rendre {since} ({absolute}).",
        firm_body=f"En retard : « {task.title} » était à rendre {since} ({absolute}).",
        rule=OVERDUE_RULE,
        url="/today",
        not_before=now,
        expires_at=until,
        facts=(
            Fact("Tâche", task.title, source),
            Fact("Échéance", f"{absolute} ({since})", source),
        ),
    )


async def reconcile(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> dict[str, int]:
    """Met les signaux de l'utilisateur en accord avec ses taches : emet les nouveaux,
    retire ceux qui n'ont plus de raison d'etre. Rejouer ne change rien."""
    tz = await user_timezone(session)
    today = local_today(now, tz)
    soon: dict[str, tuple[TaskView, date]] = {}
    late: dict[str, tuple[TaskView, date]] = {}
    for task in await list_tasks(session, "open", MAX_LIST):
        due = task.due_on
        if due is None or task.parent_id is not None:
            continue  # une etape suit sa tache ; sans echeance, rien a rappeler
        days = (due - today).days
        if 0 <= days <= WATCH_DAYS and not started(task):
            soon[key(task, due)] = (task, due)
        elif -OVERDUE_DAYS <= days < 0:
            # En retard, commencee ou non : elle n'est toujours pas rendue.
            late[key(task, due, OVERDUE)] = (task, due)
    # L'echeance peut changer pendant ce passage : un rappel n'est emis que pour la date encore
    # vraie, figee jusqu'a la fin de la transaction (sinon, l'ancienne date reviendrait).
    due_now = await hold_due_dates(session, [t.id for t, _ in (*soon.values(), *late.values())])
    counts = {"emitted": 0, "withdrawn": 0}
    for name, wanted in ((SIGNAL, soon), (OVERDUE, late)):
        for gone in await live_keys(session, "focus", name) - wanted.keys():
            if await withdraw(session, "focus", gone, "no_longer_due"):
                counts["withdrawn"] += 1
    for task, due in soon.values():
        if due_now.get(task.id) != due:
            continue
        end = day_bounds(due, tz)[1]
        signal = draft(task, due, today, now, end)
        if await emit(session, user_id, "focus", signal):
            counts["emitted"] += 1
        elif task.spread_from is not None:
            await reword(session, "focus", signal)
        else:  # un examen corrige en devoir ne parle plus de revisions
            await reword(session, "focus", signal, titled=EXAM)
    for task, due in late.values():
        if due_now.get(task.id) != due:
            continue
        until = day_bounds(due + timedelta(days=OVERDUE_DAYS), tz)[1]
        if await emit(session, user_id, "focus", overdue_draft(task, due, today, now, until)):
            counts["emitted"] += 1
    return counts


async def watch_deadlines(database: Database, now: datetime) -> dict[str, int]:
    """Tous les utilisateurs concernes, chacun sous sa RLS ; un echec n'arrete pas les autres."""
    # Marge d'un jour : le fuseau de chacun n'est connu qu'une fois sous sa RLS.
    until = now.date() + timedelta(days=WATCH_DAYS + 1)
    async with database.transaction(None) as session:
        users = list(
            await session.scalars(
                text("SELECT user_id FROM lorakus.core_users_with_tasks_due(:until, 'focus')"),
                {"until": until},
            )
        )
    totals = {"users": len(users), "emitted": 0, "withdrawn": 0, "crashed": 0}
    for user in users:
        try:
            async with database.transaction(user) as session:
                counts = await reconcile(session, user, now)
        except Exception:
            log.exception("deadline_watch_crashed")
            totals["crashed"] += 1
            continue
        totals["emitted"] += counts["emitted"]
        totals["withdrawn"] += counts["withdrawn"]
    return totals


@periodic("focus.deadline_watch", cron="*/10 * * * *")
async def deadline_watch(ctx: JobContext, payload: dict[str, Any]) -> None:
    totals = await watch_deadlines(ctx.database, datetime.now(UTC))
    if totals["emitted"] or totals["withdrawn"] or totals["crashed"]:
        log.info("deadline_watch_round", **totals)
