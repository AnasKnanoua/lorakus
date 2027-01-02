"""Signaux (ADR 0019 et 0042) : le seul chemin par lequel un module propose d'interrompre.

    from lorakus.core.signals.service import Fact, SignalDraft, emit
    await emit(session, user_id, "focus", SignalDraft(...), now)

Un module ne notifie jamais lui-meme : il emet un signal (une cause, avec son texte et ses
faits), et la politique d'intervention (policy.py, job `signals.dispatch`) decide seule si,
quand et comment interrompre. Une cause n'existe qu'une fois (`dedup_key` unique) : emettre
de nouveau le meme signal ne change rien. Un signal retire ne revient que si sa cause avait
disparu et revient (`CAUSE_GONE`).

Tout ici s'execute dans la transaction de l'appelant, sous la RLS de l'utilisateur.
"""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Final, Literal

from prometheus_client import Counter
from sqlalchemy import ColumnElement, and_, case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import local_today
from lorakus.core.account.service import user_timezone
from lorakus.core.planning.days import current_day
from lorakus.core.planning.models import Task
from lorakus.core.planning.service import TaskNotFoundError, TaskView, clean_line, get_task
from lorakus.core.signals.models import (
    FREE_TIME,
    PLANNED_START,
    STARTERS,
    InterventionRow,
    PushSubscriptionRow,
    SignalRow,
    invite_prefix,
    start_prefix,
)
from lorakus.core.signals.policy import TEST_SIGNAL, USER_REMINDER
from lorakus.core.signals.webpush import (
    InvalidSubscriptionError,
    check_auth_secret,
    check_endpoint,
    load_device_key,
    push_host,
)
from lorakus.core.telegram.service import notify_chat

SIGNAL_NAME: Final = re.compile(r"^[a-z][a-z0-9_]{1,30}\.[a-z][a-z0-9_]{1,60}$")
URL: Final = re.compile(r"^/[a-z]+(/[a-z0-9_-]+)*$")
Kind = Literal["scheduled", "contextual", "proactive"]
DataClass = Literal["public", "personal", "sensitive"]
CardAction = Literal["seen", "close", "started"]
# Ou en est un rappel ouvert depuis une notification, du plus definitif au moins definitif :
# sa tache n'existe plus, elle est terminee, il a ete arrete (« Je commence », « OK »), il
# n'est plus d'actualite (expire, retire), ou il attend une reponse.
CardState = Literal["gone", "done", "closed", "over", "open"]

SEVERAL: Final = "tasks:"
MAX_SUBJECT: Final = 200  # contrainte de la base (migration 0017)
MAX_LIFETIME: Final = timedelta(days=14)
MAX_FACTS: Final = 12
MAX_TITLE: Final = 120
MAX_CARDS: Final = 3  # cartes affichees a la fois (ADR 0028)
MAX_DEVICES: Final = 10
TEST_LIFETIME: Final = timedelta(minutes=10)

EMITTED = Counter(
    "lorakus_signals_emitted_total",
    "Signaux emis par les modules (new : cause nouvelle ; known : deja connue)",
    ["name", "outcome"],
)


class InvalidSignalError(ValueError):
    """Signal mal forme : une erreur de programmation du module emetteur."""


class TooManyDevicesError(Exception):
    """Trop d'appareils abonnes."""


@dataclass(frozen=True)
class Fact:
    """Un fait montre par « Pourquoi ? » : d'ou il vient, mesure ou estime."""

    label: str
    value: str
    source: str
    measured: bool = True


@dataclass(frozen=True)
class SignalDraft:
    """Ce qu'un module propose. Les textes sont ecrits par le code du module, jamais par un
    modele, et ne contiennent que ce que la notification peut montrer."""

    name: str
    kind: Kind
    strength: float
    data_class: DataClass
    dedup_key: str
    title: str
    body: str
    rule: str
    url: str
    not_before: datetime
    expires_at: datetime
    subject_ref: str | None = None
    firm_body: str | None = None
    facts: Sequence[Fact] = field(default_factory=tuple[Fact, ...])
    created_at: datetime | None = None  # None : l'heure de la base


def short_title(line: str) -> str:
    """Tient dans le titre d'un signal, coupe d'un « … » au besoin."""
    return line if len(line) <= MAX_TITLE else line[: MAX_TITLE - 1].rstrip() + "…"


def fact_rows(facts: Sequence[Fact]) -> list[dict[str, Any]]:
    return [
        {
            "label": clean_line(f.label, 60),
            "value": clean_line(f.value, 200),
            "source": clean_line(f.source, 60),
            "measured": f.measured,
        }
        for f in facts
    ]


def _checked(module: str, draft: SignalDraft) -> dict[str, Any]:
    if not SIGNAL_NAME.fullmatch(draft.name) or draft.name.split(".", 1)[0] != module:
        raise InvalidSignalError(f"signal '{draft.name}' : doit commencer par '{module}.'")
    if not 0 <= draft.strength <= 1:
        raise InvalidSignalError("strength : entre 0 et 1")
    if not URL.fullmatch(draft.url):
        raise InvalidSignalError(f"url '{draft.url}' : chemin de l'application attendu")
    if not draft.not_before < draft.expires_at <= draft.not_before + MAX_LIFETIME:
        raise InvalidSignalError("expires_at : apres not_before, 14 jours au plus")
    if len(draft.facts) > MAX_FACTS:
        raise InvalidSignalError(f"{MAX_FACTS} faits au plus")
    try:
        return {
            "module": module,
            "name": draft.name,
            "kind": draft.kind,
            "strength": draft.strength,
            "data_class": draft.data_class,
            "subject_ref": draft.subject_ref,
            "dedup_key": clean_line(draft.dedup_key, 200, "cle"),
            "title": clean_line(draft.title, MAX_TITLE),
            "body": clean_line(draft.body, 400, "texte"),
            "firm_body": None if draft.firm_body is None else clean_line(draft.firm_body, 400),
            "rule": clean_line(draft.rule, 300, "regle"),
            "facts": fact_rows(draft.facts),
            "url": draft.url,
            "not_before": draft.not_before,
            "expires_at": draft.expires_at,
            **({} if draft.created_at is None else {"created_at": draft.created_at}),
        }
    except ValueError as error:
        raise InvalidSignalError(str(error)) from None


# Retire parce que sa cause avait disparu (tache terminee, commencee...), pas par un choix de
# l'utilisateur : si la cause revient (tache remise a faire), le meme rappel revient. `not_now` :
# une proposition du temps libre qui ne valait plus au moment de partir ; `day_given` : la
# journee acceptee qui l'avait remplacee a pu etre effacee depuis.
CAUSE_GONE: Final = frozenset(
    {"no_longer_due", "subject_gone", "day_changed", "not_now", "day_given"}
)


async def emit(session: AsyncSession, user_id: uuid.UUID, module: str, draft: SignalDraft) -> bool:
    """Enregistre la cause si elle est nouvelle ou revenue ; True si elle l'est. Aucun effet
    sinon, meme si le signal avait expire ou avait deja donne une notification.

    Une cause revenue garde sa ligne, donc son histoire : carte vue, fermee ou repoussee, et
    notification deja partie. La politique la relit : jamais une seconde notification.
    Repoussee, elle revient en carte seulement, a l'heure dite : la notification annoncee est
    tombee avec la cause, et sa place dans le budget du jour a pu etre prise (postpone.py)."""
    values = _checked(module, draft)
    postponed = SignalRow.postponements > 0
    returned = {
        **values,
        "status": case((postponed, "done"), else_="active"),
        "outcome": case((postponed, "answered"), else_=None),
        "next_check_at": case((postponed, None), else_=draft.not_before),
    }
    inserted = await session.scalar(
        insert(SignalRow)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            status="active",
            next_check_at=draft.not_before,
            **values,
        )
        .on_conflict_do_update(
            constraint="uq_core_signals_user_id_dedup_key",
            set_=returned,
            where=(SignalRow.status == "withdrawn") & SignalRow.outcome.in_(CAUSE_GONE),
        )
        .returning(SignalRow.id)
    )
    EMITTED.labels(name=draft.name, outcome="new" if inserted else "known").inc()
    return inserted is not None


async def reword(
    session: AsyncSession, module: str, draft: SignalDraft, *, titled: str = ""
) -> bool:
    """Met a jour le texte d'un signal encore vivant, quand ce qu'il compte a change (D-AQ). Rien
    d'autre ne bouge : ni la decision, ni l'heure, ni une carte fermee. `titled` : seulement si son
    titre commence ainsi. True s'il a change."""
    values = _checked(module, draft)
    words = {name: values[name] for name in ("title", "body", "firm_body", "facts", "subject_ref")}
    result = await session.execute(
        update(SignalRow)
        .where(
            SignalRow.module == module,
            SignalRow.dedup_key == values["dedup_key"],
            SignalRow.status.in_(("active", "done")),
            SignalRow.title.startswith(titled, autoescape=True),
            or_(
                SignalRow.title != words["title"],
                SignalRow.body != words["body"],
                SignalRow.subject_ref.is_distinct_from(words["subject_ref"]),
            ),
        )
        .values(**words)
        .returning(SignalRow.id)
    )
    return result.first() is not None


async def withdraw(session: AsyncSession, module: str, dedup_key: str, reason: str) -> bool:
    """Retire une cause qui n'en est plus une (tache commencee, terminee...) : plus de
    decision, et sa carte disparait. True si un signal encore vivant a ete retire."""
    result = await session.execute(
        update(SignalRow)
        .where(
            SignalRow.module == module,
            SignalRow.dedup_key == dedup_key,
            SignalRow.status.in_(("active", "done")),
        )
        .values(status="withdrawn", outcome=reason[:40], next_check_at=None, locked_until=None)
        .returning(SignalRow.id)
    )
    return result.first() is not None


async def emitted(session: AsyncSession, module: str, dedup_key: str) -> bool:
    """Cette cause a-t-elle deja existe (meme retiree ou expiree) ?"""
    return bool(
        await session.scalar(
            select(SignalRow.id).where(SignalRow.module == module, SignalRow.dedup_key == dedup_key)
        )
    )


def silent_return(now: datetime) -> ColumnElement[bool]:
    """Repousse sans notification promise (aucun appareil, plafond du jour) : plus rien a
    decider, mais sa carte reviendra a `snoozed_until`."""
    return and_(
        SignalRow.status == "done",
        SignalRow.snoozed_until > now,
        SignalRow.snoozed_until < SignalRow.expires_at,
    )


async def comes_back_at(
    session: AsyncSession, module: str, dedup_key: str, now: datetime
) -> datetime | None:
    """Quand revient un rappel repousse (« Plus tard ») ; None s'il ne revient pas."""
    promised = and_(
        SignalRow.status == "active", SignalRow.postponements > 0, SignalRow.next_check_at > now
    )
    return await session.scalar(
        select(func.greatest(SignalRow.snoozed_until, SignalRow.next_check_at)).where(
            SignalRow.module == module,
            SignalRow.dedup_key == dedup_key,
            SignalRow.closed_at.is_(None),
            SignalRow.expires_at > now,
            or_(promised, silent_return(now)),
        )
    )


async def live_keys(session: AsyncSession, module: str, name: str) -> set[str]:
    """Cles des signaux encore vivants (en decision, ou carte encore valable) d'un module."""
    rows = await session.scalars(
        select(SignalRow.dedup_key).where(
            SignalRow.module == module,
            SignalRow.name == name,
            SignalRow.status.in_(("active", "done")),
        )
    )
    return set(rows)


# ---------------------------------------------------------------------- cartes
@dataclass(frozen=True)
class CardView:
    id: uuid.UUID
    module: str
    title: str
    body: str
    url: str
    created_at: datetime


def tasks_ref(tasks: Sequence[uuid.UUID]) -> str | None:
    """Le sujet d'un signal sur plusieurs taches : aucune ne se commence ni se termine depuis sa
    carte (`task_ref` n'en rend pas). None s'il ne tient pas dans la colonne (plus de 5) : le
    signal se decide alors sans elles."""
    ref = f"{SEVERAL}{','.join(str(task) for task in tasks)}"
    return ref if len(ref) <= MAX_SUBJECT else None


def task_ref(subject_ref: str | None) -> uuid.UUID | None:
    """Identifiant de la tache visee par `task:<uuid>`, ou None."""
    if subject_ref is None or not subject_ref.startswith("task:"):
        return None
    try:
        return uuid.UUID(subject_ref[5:])
    except ValueError:
        return None


async def open_tasks_among(session: AsyncSession, ids: set[uuid.UUID]) -> set[uuid.UUID]:
    if not ids:
        return set()
    rows = await session.scalars(select(Task.id).where(Task.id.in_(ids), Task.status == "open"))
    return set(rows)


async def list_cards(session: AsyncSession, now: datetime) -> list[CardView]:
    """Cartes du niveau 1 a montrer maintenant : les plus fortes d'abord, 3 au plus. Le dernier
    rappel demande (« rappelle-moi de… ») passe devant : il vient de partir, et un message
    Telegram ne dit rien d'autre que « ouvre Ma journée ». L'annonce du plan vient ensuite :
    c'est ce qu'il y a a faire maintenant. La derniere seulement : l'heure des precedentes est
    passee, et le plan les montre deja. De meme, une seule proposition du temps libre, apres tout
    le reste ; repondue, les precedentes ne reviennent pas.

    Une carte dont la tache a ete terminee ou supprimee entre-temps n'est plus montree,
    sans attendre que le job la retire (lecture seule ici)."""
    visible = (
        select(SignalRow)
        .join(
            InterventionRow,
            (InterventionRow.signal_id == SignalRow.id) & (InterventionRow.level == 1),
        )
        .where(
            SignalRow.status.in_(("active", "done")),
            SignalRow.closed_at.is_(None),
            SignalRow.expires_at > now,
            (SignalRow.snoozed_until.is_(None)) | (SignalRow.snoozed_until <= now),
        )
    )
    asked = await session.scalar(
        visible.where(SignalRow.name == USER_REMINDER)
        .order_by(func.greatest(SignalRow.not_before, SignalRow.snoozed_until).desc(), SignalRow.id)
        .limit(1)
    )
    rows = list(
        await session.scalars(
            visible.where(SignalRow.name.not_in(STARTERS))
            .order_by(SignalRow.strength.desc(), SignalRow.created_at, SignalRow.id)
            .limit(20)
        )
    )
    # La derniere, meme fermee : fermer celle de 14 h ne fait pas revenir celle de 10 h.
    last_start = await session.scalar(
        select(SignalRow.id)
        .join(
            InterventionRow,
            (InterventionRow.signal_id == SignalRow.id) & (InterventionRow.level == 1),
        )
        .where(
            SignalRow.name == PLANNED_START,
            SignalRow.status.in_(("active", "done")),
            (SignalRow.snoozed_until.is_(None)) | (SignalRow.snoozed_until <= now),
        )
        .order_by(func.greatest(SignalRow.not_before, SignalRow.snoozed_until).desc(), SignalRow.id)
        .limit(1)
    )
    start = await session.scalar(visible.where(SignalRow.id == last_start))
    last_invite = (
        select(SignalRow.id)
        .where(SignalRow.name == FREE_TIME, SignalRow.status.in_(("active", "done")))
        .order_by(SignalRow.not_before.desc(), SignalRow.id)
        .limit(1)
        .scalar_subquery()
    )
    invite = await session.scalar(visible.where(SignalRow.id == last_invite))
    first = [row for row in (asked, start) if row is not None]
    rows = [*first, *(row for row in rows if row not in first)]
    if invite is not None:
        rows.append(invite)
    open_ids = await open_tasks_among(
        session, {ref for row in rows if (ref := task_ref(row.subject_ref)) is not None}
    )
    cards = [
        CardView(row.id, row.module, row.title, row.body, row.url, row.created_at)
        for row in rows
        if (ref := task_ref(row.subject_ref)) is None or ref in open_ids
    ]
    return cards[:MAX_CARDS]


@dataclass(frozen=True)
class CardDetail:
    """Un rappel, meme ferme ou expire, avec sa tache d'aujourd'hui (pas celle du jour ou le
    rappel a ete ecrit : elle a pu etre finie ou deplacee depuis)."""

    card: CardView
    state: CardState
    returns_at: datetime | None  # « Plus tard » : quand la carte revient, si elle revient
    invitation: bool  # une chose proposee pendant le temps libre (free_time.py)
    task: TaskView | None
    today: date  # jour local du compte, pour les jours restants


def card_state(row: SignalRow, task: TaskView | None, now: datetime) -> CardState:
    if task_ref(row.subject_ref) is not None:
        if task is None:
            return "gone"
        if task.status != "open":
            return "done"
    if row.closed_at is not None:
        return "closed"
    if row.status not in ("active", "done") or row.expires_at <= now:
        return "over"
    return "open"


async def get_card(session: AsyncSession, signal_id: uuid.UUID, now: datetime) -> CardDetail | None:
    """Le rappel vise par une notification ; None s'il est inconnu. Lecture seule."""
    row = await session.scalar(
        select(SignalRow).where(SignalRow.id == signal_id, SignalRow.name != TEST_SIGNAL)
    )
    if row is None:
        return None
    task = None
    if (ref := task_ref(row.subject_ref)) is not None:
        try:
            task = await get_task(session, ref)
        except TaskNotFoundError:
            task = None
    state = card_state(row, task, now)
    until = row.snoozed_until
    returns = state == "open" and until is not None and now < until < row.expires_at
    return CardDetail(
        card=CardView(row.id, row.module, row.title, row.body, row.url, row.created_at),
        state=state,
        returns_at=until if returns else None,
        invitation=row.name == FREE_TIME,
        task=task,
        today=local_today(now, await user_timezone(session)),
    )


async def act_on_card(
    session: AsyncSession, signal_id: uuid.UUID, action: CardAction, now: datetime
) -> bool:
    """Vue (affichee), fermee (« OK ») ou « Je commence » ; False si inconnue. « Plus tard » :
    postpone.py. La politique n'escalade plus une carte vue, sauf si elle a ete repoussee."""
    if action == "started" and (task := await hold_task(session, signal_id)) is not None:
        await mark_started(session, task, now)
    values: dict[str, Any] = {"seen_at": func.coalesce(SignalRow.seen_at, now)}
    if action != "seen":
        values["closed_at"] = func.coalesce(SignalRow.closed_at, now)
    result = await session.execute(
        update(SignalRow)
        .where(SignalRow.id == signal_id, SignalRow.name != TEST_SIGNAL)
        .values(**values)
        .returning(SignalRow.id)
    )
    return result.first() is not None


async def hold_task(session: AsyncSession, signal_id: uuid.UUID) -> uuid.UUID | None:
    """La tache de ce rappel, verrouillee ; None : rappel inconnu, ou sans tache. A demander
    AVANT le rappel lui-meme : la veille des echeances (hold_due_dates, puis emit) prend aussi la
    tache d'abord, et deux ordres differents s'attendraient l'un l'autre."""
    ref = await session.scalar(select(SignalRow.subject_ref).where(SignalRow.id == signal_id))
    task = task_ref(ref)
    if task is not None:
        await session.execute(
            select(Task.id).where(Task.id == task).with_for_update(key_share=True)
        )
    return task


async def mark_started(session: AsyncSession, task_id: uuid.UUID, now: datetime) -> None:
    """L'utilisateur s'est mis a cette tache (la tache entiere, jamais une etape). Son debut n'est
    plus a annoncer ni a proposer, et ses autres rappels comptent comme vus : « toujours pas
    commence » serait faux. Une heure promise apres « Plus tard » tient toujours, sauf pour ces
    deux-la. L'heure reste sur la tache : rien n'est propose pendant qu'il y travaille.

    Pour la journee en cours seulement : celle de demain, deja acceptee, garde ses annonces.
    L'issue `started` reste sur la ligne : changer ses heures ne la fait pas revenir (starts.py).
    Une proposition deja fermee (« Pas aujourd'hui ») reste un refus.
    """
    day = await current_day(session, now, await user_timezone(session))
    mine = (
        SignalRow.subject_ref == f"task:{task_id}",
        SignalRow.status.in_(("active", "done")),
    )
    await session.execute(update(Task).where(Task.id == task_id).values(started_at=now))
    await session.execute(
        update(SignalRow)
        .where(*mine, SignalRow.name.not_in(STARTERS))
        .values(seen_at=func.coalesce(SignalRow.seen_at, now))
    )
    waiting = SignalRow.status == "active"
    await session.execute(
        update(SignalRow)
        .where(
            *mine,
            or_(
                SignalRow.dedup_key.startswith(start_prefix(day), autoescape=True),
                and_(
                    SignalRow.dedup_key.startswith(invite_prefix(day), autoescape=True),
                    SignalRow.closed_at.is_(None),
                ),
            ),
        )
        .values(
            closed_at=func.coalesce(SignalRow.closed_at, now),
            status=case((waiting, "withdrawn"), else_=SignalRow.status),
            outcome="started",
            next_check_at=None,
            locked_until=None,
        )
    )


@dataclass(frozen=True)
class InterventionView:
    level: int
    channel: str
    reason: str
    created_at: datetime
    delivered: int
    failed: int


@dataclass(frozen=True)
class Explanation:
    """« Pourquoi ? » (scenario 7) : la regle, les faits et chaque decision prise."""

    module: str
    name: str
    rule: str
    facts: list[dict[str, Any]]
    status: str
    outcome: str | None
    created_at: datetime
    interventions: list[InterventionView]


async def explain(session: AsyncSession, signal_id: uuid.UUID) -> Explanation | None:
    row = await session.scalar(select(SignalRow).where(SignalRow.id == signal_id))
    if row is None:
        return None
    decisions = await session.scalars(
        select(InterventionRow)
        .where(InterventionRow.signal_id == signal_id)
        .order_by(InterventionRow.created_at, InterventionRow.level)
    )
    return Explanation(
        module=row.module,
        name=row.name,
        rule=row.rule,
        facts=list(row.facts),
        status=row.status,
        outcome=row.outcome,
        created_at=row.created_at,
        interventions=[
            InterventionView(i.level, i.channel, i.reason, i.created_at, i.delivered, i.failed)
            for i in decisions
        ],
    )


# ----------------------------------------------------------------- appareils
@dataclass(frozen=True)
class DeviceView:
    id: uuid.UUID
    label: str
    service: str  # domaine du service de notification, jamais l'adresse complete
    created_at: datetime
    last_success_at: datetime | None


def _device(row: PushSubscriptionRow) -> DeviceView:
    return DeviceView(
        row.id, row.label, push_host(row.endpoint), row.created_at, row.last_success_at
    )


async def list_devices(session: AsyncSession) -> list[DeviceView]:
    rows = await session.scalars(
        select(PushSubscriptionRow).order_by(PushSubscriptionRow.created_at)
    )
    return [_device(row) for row in rows]


async def add_device(
    session: AsyncSession, user_id: uuid.UUID, endpoint: str, p256dh: str, auth: str, label: str
) -> DeviceView:
    """Abonne un appareil (ou met a jour ses cles s'il l'etait deja)."""
    check_endpoint(endpoint)
    load_device_key(p256dh)
    check_auth_secret(auth)
    try:
        name = clean_line(label, 60, "nom")
    except ValueError:
        raise InvalidSubscriptionError("Nom d'appareil invalide.") from None
    known = await session.scalar(
        select(PushSubscriptionRow.id).where(PushSubscriptionRow.endpoint == endpoint)
    )
    if known is None:
        count = await session.scalar(select(func.count()).select_from(PushSubscriptionRow))
        if (count or 0) >= MAX_DEVICES:
            raise TooManyDevicesError
    row = await session.scalar(
        insert(PushSubscriptionRow)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            endpoint=endpoint,
            p256dh=p256dh,
            auth=auth,
            label=name,
        )
        .on_conflict_do_update(
            constraint="uq_core_push_subscriptions_user_id_endpoint",
            set_={"p256dh": p256dh, "auth": auth, "label": name, "failures": 0},
        )
        .returning(PushSubscriptionRow)
    )
    if row is None:  # impossible : l'insertion ou la mise a jour rend toujours la ligne
        raise RuntimeError("abonnement non enregistre")
    return _device(row)


async def remove_device(session: AsyncSession, device_id: uuid.UUID) -> bool:
    row = await session.scalar(
        select(PushSubscriptionRow).where(PushSubscriptionRow.id == device_id)
    )
    if row is None:
        return False
    await session.delete(row)
    return True


async def request_test(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> bool:
    """Notification de test vers tous les appareils (et Telegram, s'il est choisi), par le
    meme chemin que les vraies (job du worker). Une par minute au plus ; False s'il n'y a
    aucun appareil."""
    devices = await session.scalar(select(func.count()).select_from(PushSubscriptionRow))
    if not devices and await notify_chat(session) is None:
        return False
    await emit(
        session,
        user_id,
        "core",
        SignalDraft(
            name=TEST_SIGNAL,
            kind="scheduled",
            strength=0,
            data_class="public",
            dedup_key=f"{TEST_SIGNAL}:{now:%Y%m%dT%H%M}",
            title="Notification de test",
            body="Si tu lis ceci, les notifications de Lorakus arrivent sur cet appareil.",
            rule="Demandée depuis la page Notifications.",
            url="/notifications",
            not_before=now,
            expires_at=now + TEST_LIFETIME,
        ),
    )
    return True
