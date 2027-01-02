"""Les revisions, entretenues par le worker (D-AQ). Des regles, aucun LLM.

- `academic.equip_exams` : un examen a venir, ouvert et sans seances en recoit. Ce sont ceux notes
  avant les seances de revision, ou quand il n'y avait plus de place. Passe, termine ou sans date :
  rien. Retirees par l'utilisateur, elles ne reviennent pas. Rejouer ne change rien.
- `academic.revision_start` : une notification le premier jour des revisions, une seule par jour
  meme si plusieurs examens commencent. Un examen note ce jour-la n'en donne pas : sa carte vient
  de le dire. A trois jours ou moins non plus : le rappel d'echeance le dit deja. Retiree si les
  seances partent, si la date change ou si une seance est faite. Une journee acceptee qui les
  place deja : la carte seulement, « C'est l'heure » previent (`starts.planned_until`).
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import day_bounds, local_today
from lorakus.core.account.dates import french_date
from lorakus.core.account.service import user_timezone
from lorakus.core.jobs.port import JobContext, periodic
from lorakus.core.planning.service import TaskView
from lorakus.core.planning.spread import slots
from lorakus.core.signals.service import (
    Fact,
    SignalDraft,
    emit,
    live_keys,
    reword,
    tasks_ref,
    withdraw,
)
from lorakus.db.database import Database
from lorakus_modules.academic.models import Assessment
from lorakus_modules.academic.service import MODULE_ID, TASKS, counted_tasks, equip

log = structlog.get_logger(__name__)

STARTS: Final = "academic.revision_start"
START_AT: Final = time(9)  # un choix : le matin, avant la premiere seance
LAST_AT: Final = time(20)  # « aujourd'hui » n'aide plus tard le soir
NAMED: Final = 3
NEAR_DAYS: Final = 3  # le rappel d'echeance (focus) parle deja de ses seances
RULE: Final = (
    "Premier jour des révisions d'un examen : une seule notification, sans attendre 24 h, dans la "
    "limite de trois par jour."
)


def _short(title: str) -> str:
    return title if len(title) <= 80 else title[:79].rstrip() + "…"


def draft(exams: list[TaskView], day: date, now: datetime, end_of_day: datetime) -> SignalDraft:
    """Le signal du jour. Un seul examen : son nom dans le titre, la carte coupe la ligne du
    dessous."""
    if len(exams) == 1:
        [exam] = exams
        title = f"Réviser {_short(exam.title)}"
        body = f"{exam.subtasks} séance{'s' if exam.subtasks > 1 else ''}, dès aujourd'hui."
    else:
        title = f"{len(exams)} examens à réviser dès aujourd'hui"
        more = len(exams) - NAMED
        body = ", ".join(_short(exam.title) for exam in exams[:NAMED])
        body += f" et {more} autre{'s' if more > 1 else ''}." if more > 0 else "."
    return SignalDraft(
        name=STARTS,
        kind="scheduled",
        strength=0.6,
        data_class="personal",
        dedup_key=f"{STARTS}:{day.isoformat()}",
        subject_ref=tasks_ref([exam.id for exam in exams]),
        title=title,
        body=body,
        rule=RULE,
        url="/today",
        not_before=now,
        expires_at=end_of_day,
        facts=tuple(
            Fact("Examen", f"{_short(task.title)}, {french_date(task.due_on)}", "Cours")
            for task in exams[:NAMED]
            if task.due_on is not None
        ),
    )


async def _starting(session: AsyncSession, today: date, since: datetime) -> list[TaskView]:
    """Les examens dont la premiere seance est pour aujourd'hui, aucune faite, notes avant."""
    refs = await session.scalars(
        select(Assessment.id)
        .where(
            Assessment.status == "open",
            Assessment.sessions.is_not(None),
            Assessment.due_on > today + timedelta(days=NEAR_DAYS),
            Assessment.created_at < since,
        )
        .order_by(Assessment.due_on, Assessment.created_at)
    )
    wanted = [str(ref) for ref in refs]
    found = await counted_tasks(session, await TASKS.steps_of(session, wanted))
    return [
        task
        for ref in wanted
        if (task := found.get(ref)) is not None
        and task.spread_from is not None
        and task.due_on is not None
        and 0 < task.subtasks == task.open_subtasks
        and slots(task.spread_from, task.due_on, task.subtasks)[0] == today
    ]


async def announce(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> bool:
    """Met la notification du jour en accord avec les examens ; True si elle est nouvelle."""
    tz = await user_timezone(session)
    today = local_today(now, tz)
    start, end = day_bounds(today, tz)
    exams = await _starting(session, today, start)
    if not exams:
        for gone in await live_keys(session, MODULE_ID, STARTS):
            await withdraw(session, MODULE_ID, gone, "no_longer_due")
        return False
    signal = draft(exams, today, now, end)
    if START_AT <= now.astimezone(tz).time() < LAST_AT and await emit(
        session, user_id, MODULE_ID, signal
    ):
        return True
    await reword(session, MODULE_ID, signal)
    return False


async def _each_user(
    database: Database,
    now: datetime,
    act: Callable[[AsyncSession, uuid.UUID, datetime], Awaitable[int]],
) -> dict[str, int]:
    """Tous les utilisateurs du module, chacun sous sa RLS ; un echec n'arrete pas les autres."""
    async with database.transaction(None) as session:
        users = list(
            await session.scalars(
                text("SELECT user_id FROM lorakus.core_users_with_module(:module)"),
                {"module": MODULE_ID},
            )
        )
    totals = {"users": len(users), "changed": 0, "crashed": 0}
    for user in users:
        try:
            async with database.transaction(user) as session:
                totals["changed"] += await act(session, user, now)
        except Exception:
            log.exception("academic_watch_crashed")
            totals["crashed"] += 1
    return totals


async def equip_all(database: Database, now: datetime) -> dict[str, int]:
    return await _each_user(database, now, equip)


async def announce_all(database: Database, now: datetime) -> dict[str, int]:
    return await _each_user(database, now, announce)


@periodic("academic.equip_exams", cron="7 * * * *")
async def equip_exams(ctx: JobContext, payload: dict[str, Any]) -> None:
    totals = await equip_all(ctx.database, datetime.now(UTC))
    if totals["changed"] or totals["crashed"]:
        log.info("equip_exams_round", **totals)


@periodic("academic.revision_start", cron="*/10 * * * *")
async def revision_start(ctx: JobContext, payload: dict[str, Any]) -> None:
    totals = await announce_all(ctx.database, datetime.now(UTC))
    if totals["changed"] or totals["crashed"]:
        log.info("revision_start_round", **totals)
