"""Traitement des signaux dus (ADR 0042) : un seul job pour tous les utilisateurs.

Chaque minute, `signals.dispatch` reserve les signaux dont le prochain examen est du
(fonction SECURITY DEFINER, qui ne rend que des identifiants), puis, pour chacun, sous la RLS
de son utilisateur :

1. verifie que la cause existe encore (module toujours active, tache toujours ouverte ; pour
   l'annonce d'une tache prevue, tout ce que dit starts.refresh ; pour la proposition du temps
   libre, free_time.refresh) ;
2. rassemble ce qu'il faut a la politique (urgence, budget, appareils : ADR 0044) ;
3. applique la decision : carte (niveau 1), notification (niveau 2), attente, fin, expiration.

Jamais deux fois la meme notification : la decision d'envoyer est enregistree (une ligne par
niveau, par signal et par report, unique) et validee AVANT l'envoi ; si deux processus
decidaient en meme temps, le second se heurterait a la contrainte et n'enverrait rien. Un
envoi interrompu n'est pas repris : mieux vaut un rappel manque qu'un rappel en double (la
carte, elle, reste).

Aucun appel a un modele de langage : les rappels continuent si le fournisseur d'IA est coupe
(scenario 8).
"""

import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final, Protocol

import structlog
from prometheus_client import Counter, Gauge
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lorakus.core.account.clock import day_bounds, local_today
from lorakus.core.account.service import user_timezone
from lorakus.core.modules.models import UserModule
from lorakus.core.outbound import OutboundError, OutboundHttp, PostResult
from lorakus.core.signals import free_time
from lorakus.core.signals.models import (
    FREE_TIME,
    PLANNED_START,
    STARTERS,
    InterventionRow,
    PushSubscriptionRow,
    SignalRow,
)
from lorakus.core.signals.policy import (
    SAME_MOMENT,
    START_LATE,
    TEST_SIGNAL,
    WEB_PUSH_ONLY,
    Decision,
    SignalState,
    Surroundings,
    decide,
)
from lorakus.core.signals.postpone import lock_budget, promised, pushes_between, task_urgency
from lorakus.core.signals.service import open_tasks_among, task_ref
from lorakus.core.signals.starts import planned_until, refresh, told_at
from lorakus.core.signals.webpush import VapidKeys, check_endpoint, encrypt
from lorakus.core.telegram.service import notify_chat
from lorakus.db.database import Database

log = structlog.get_logger("lorakus.signals")

CLAIM_BATCH: Final = 100
LEASE: Final = timedelta(minutes=2)
MAX_TTL_S: Final = 24 * 3600

INTERVENTIONS = Counter(
    "lorakus_interventions_total", "Interventions decidees", ["level", "reason"]
)
DUPLICATES = Counter(
    "lorakus_interventions_duplicate_total",
    "Interventions refusees par la contrainte d'unicite (doublon evite ; attendu : 0)",
)
PUSHES = Counter(
    "lorakus_push_sent_total",
    "Notifications envoyees, par issue (ok, gone : appareil desabonne, failed, error)",
    ["outcome"],
)
# Issues connues initialisees a 0 : sans cela, Prometheus ne verrait pas le premier echec
# (une serie qui nait a 1 n'a pas d'augmentation).
PUSH_OUTCOMES: Final = ("ok", "gone", "failed", "error", "telegram_ok", "telegram_failed")
for _outcome in PUSH_OUTCOMES:
    PUSHES.labels(outcome=_outcome)
DISPATCH_ERRORS = Counter(
    "lorakus_signals_dispatch_errors_total",
    "Signaux dont le traitement a plante (repris a l'expiration du bail ; attendu : 0)",
)
LAST_RUN = Gauge(
    "lorakus_signals_dispatch_last_run_timestamp_seconds", "Dernier passage de signals.dispatch"
)


class Pusher(Protocol):
    """Envoi d'une notification chiffree a un appareil (remplace dans les tests)."""

    async def send(self, device: PushSubscriptionRow, payload: dict[str, Any], ttl_s: int) -> int:
        """Statut HTTP rendu par le service de notification ; OutboundError si transport."""
        ...


@dataclass(frozen=True)
class WebPusher:
    """Envoi reel : chiffrement RFC 8291, jeton VAPID, client sortant protege (SSRF)."""

    keys: VapidKeys
    subject: str
    http: OutboundHttp

    async def send(self, device: PushSubscriptionRow, payload: dict[str, Any], ttl_s: int) -> int:
        endpoint = check_endpoint(device.endpoint)
        body = encrypt(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(),
            device.p256dh,
            device.auth,
        )
        result: PostResult = await self.http.post(
            endpoint,
            body,
            [
                ("Authorization", self.keys.authorization(endpoint, self.subject)),
                ("Content-Type", "application/octet-stream"),
                ("Content-Encoding", "aes128gcm"),
                ("TTL", str(ttl_s)),
                ("Urgency", "normal"),
            ],
        )
        return result.status


class TelegramSender(Protocol):
    async def send(self, chat_id: int, message: str) -> None: ...


@dataclass(frozen=True)
class TelegramChannel:
    """Second canal (PR 54) : les serveurs de Telegram lisent les messages d'un bot, donc
    jamais aucun detail, seulement « un rappel t'attend » et le lien vers l'application."""

    sender: TelegramSender
    app_url: str  # « https://app.lorakus.app »

    def message(self, test: bool) -> str:
        if test:
            return "Lorakus : notification de test. Les rappels arriveront aussi ici, sans détail."
        return f"Lorakus : un rappel t'attend. Ouvre Ma journée : {self.app_url}/today"

    async def notify(self, chat_id: int, test: bool) -> str:
        try:
            await self.sender.send(chat_id, self.message(test))
        except Exception as error:  # OutboundError, TelegramError : jamais le jeton
            log.warning("telegram_notify_failed", reason=getattr(error, "reason", "error"))
            return "failed"
        return "ok"


async def claim_due(
    database: Database, now: datetime, limit: int = CLAIM_BATCH
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    async with database.transaction(None) as session:
        rows = await session.execute(
            text("SELECT id, user_id FROM lorakus.core_signals_claim_due(:now, :limit, :lease)"),
            {"now": now, "limit": limit, "lease": LEASE},
        )
        return [(row[0], row[1]) for row in rows]


async def dispatch_due(
    database: Database,
    pusher: Pusher | None,
    now: datetime,
    limit: int = CLAIM_BATCH,
    telegram: TelegramChannel | None = None,
) -> dict[str, int]:
    """Tout ce qui est du maintenant ; rend les issues comptees. Un signal en echec
    n'empeche jamais les suivants (son bail expire seul, il sera repris)."""
    outcomes: dict[str, int] = {}
    for signal_id, user_id in await claim_due(database, now, limit):
        try:
            outcome = await process(database, pusher, signal_id, user_id, now, telegram)
        except Exception:
            log.exception("signal_dispatch_crashed", signal=str(signal_id))
            DISPATCH_ERRORS.inc()
            outcome = "crashed"
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    LAST_RUN.set_to_current_time()
    return outcomes


async def _state(session: AsyncSession, row: SignalRow) -> SignalState:
    result = await session.execute(
        select(InterventionRow.level, InterventionRow.round, InterventionRow.created_at).where(
            InterventionRow.signal_id == row.id
        )
    )
    done = {(level, number): created for level, number, created in result}
    return SignalState(
        name=row.name,
        data_class=row.data_class,
        not_before=row.not_before,
        expires_at=row.expires_at,
        seen_at=row.seen_at or row.snoozed_until,
        closed_at=row.closed_at,
        # Repousse avant D-Y (aucun report compte) : l'ecran avait dit « sans notification ».
        snoozed_until=row.snoozed_until if row.postponements else None,
        level1_at=done.get((1, 0)),
        level2_done=(2, row.postponements) in done,
    )


async def _surroundings(
    session: AsyncSession, row: SignalRow, now: datetime, pushed: int, chats: int
) -> Surroundings:
    """`pushed` : appareils Web Push ; `chats` : 1 si Telegram recoit les rappels."""
    tz = await user_timezone(session)
    today = local_today(now, tz)
    start, next_day = day_bounds(today, tz)
    others = await promised(session, row.id, "budget")
    start_row, invite_row = row.name == PLANNED_START, row.name == FREE_TIME
    told = False
    if start_row:
        told = await _told(session, row, now, pushed, chats)
    elif invite_row:
        told = await _crowded(session, row, now, pushed, chats)
    # Urgence : seulement pour un signal lie a une tache qui a une echeance (meme calcul que
    # pour juger une reponse a un rappel : postpone.task_urgency).
    context = await task_urgency(session, row, now)
    return Surroundings(
        next_day_start=next_day,
        pushes_today=await pushes_between(session, start, next_day, "ceiling"),
        budget_used=await pushes_between(session, start, next_day, "budget"),
        reserved_today=sum(start <= moment < next_day for moment in others),
        devices=pushed if row.name in WEB_PUSH_ONLY else pushed + chats,
        urgency=context.urgency,
        starts_today=await pushes_between(session, start, next_day, "starts") if start_row else 0,
        invites_today=await pushes_between(session, start, next_day, "invites")
        if invite_row
        else 0,
        told=told,
        start_told_at=None
        if row.name in STARTERS
        else await told_at(session, row, now - SAME_MOMENT, starts=True),
        planned_until=await planned_until(session, row, now),
    )


async def _told(
    session: AsyncSession, row: SignalRow, now: datetime, pushed: int, chats: int
) -> bool:
    """Un autre rappel de la meme tache fait deja le travail de cette annonce : il vient de
    partir, il est promis dans la demi-heure (« Plus tard »), ou il part a cette minute. Lui peut
    partir sur Telegram : il est juge avec tous ses canaux."""
    if await told_at(session, row, now - SAME_MOMENT, starts=False) is not None:
        return True
    others = await session.scalars(
        select(SignalRow).where(
            SignalRow.subject_ref == row.subject_ref,
            SignalRow.name.not_in(STARTERS),
            SignalRow.status == "active",
            SignalRow.closed_at.is_(None),
            SignalRow.next_check_at < now + SAME_MOMENT,
        )
    )
    for other in others.all():
        if other.postponements > 0 and other.next_check_at is not None:
            return True
        if other.next_check_at is None or other.next_check_at > now:
            continue
        if await _leaves(session, other, now, pushed, chats):
            return True
    return False


async def _leaves(
    session: AsyncSession, other: SignalRow, now: datetime, pushed: int, chats: int
) -> bool:
    """La notification de cet autre rappel part-elle a cet instant ?"""
    if await _gone(session, other, now) is not None:
        return False
    around = await _surroundings(session, other, now, pushed, chats)
    state = await _state(session, other)
    decision = decide(state, around, now)
    if decision.action == "app":  # sa carte nait a cette minute ; et ensuite ?
        decision = decide(replace(state, level1_at=now), around, now)
    return decision.action == "push"


async def _crowded(
    session: AsyncSession, row: SignalRow, now: datetime, pushed: int, chats: int
) -> bool:
    """Un autre rappel, quelle que soit sa tache, est parti il y a moins de SAME_MOMENT, ou part
    d'ici la : la proposition du temps libre attend. Un signal dit toujours quand il sera examine
    (`next_check_at`) ; sa decision est donc calculee pour cet instant."""
    recent = await session.scalar(
        select(InterventionRow.id)
        .join(SignalRow, SignalRow.id == InterventionRow.signal_id)
        .where(
            InterventionRow.level == 2,
            InterventionRow.created_at > now - SAME_MOMENT,
            SignalRow.name.not_in({FREE_TIME, TEST_SIGNAL}),
        )
        .limit(1)
    )
    if recent is not None:
        return True
    others = await session.scalars(
        select(SignalRow).where(
            SignalRow.name.not_in({*STARTERS, TEST_SIGNAL}),
            SignalRow.status == "active",
            SignalRow.closed_at.is_(None),
            SignalRow.next_check_at < now + SAME_MOMENT,
        )
    )
    for other in others.all():
        moment = max(now, other.next_check_at or now)
        if await _leaves(session, other, moment, pushed, chats):
            return True
    return False


async def _gone(session: AsyncSession, row: SignalRow, now: datetime) -> str | None:
    """Raison de retirer un signal dont la cause n'existe plus, ou None."""
    if row.module != "core":
        enabled = await session.scalar(
            select(UserModule.enabled).where(UserModule.module_id == row.module)
        )
        if not enabled:
            return "module_disabled"
    ref = task_ref(row.subject_ref)
    if ref is not None and not await open_tasks_among(session, {ref}):
        return "subject_gone"
    if row.name == PLANNED_START:
        return await refresh(session, row, now)
    if row.name == FREE_TIME:
        return await free_time.refresh(session, row, now)
    return None


def _record(decision: Decision, around: Surroundings) -> dict[str, Any]:
    """Ce qui justifie la decision (ADR 0044) : jamais un texte de l'utilisateur."""
    urgency = around.urgency
    return {
        "reason": decision.reason,
        "pushes_today": around.pushes_today,
        "budget_used": around.budget_used,
        "reserved_today": around.reserved_today,
        "devices": around.devices,
        "urgency": {
            "level": urgency.level,
            "overdue": urgency.overdue,
            "free_minutes": urgency.free_minutes,
            "minutes": urgency.minutes,
            "assumed": urgency.assumed,
        },
    }


async def _intervene(
    session: AsyncSession,
    row: SignalRow,
    level: int,
    decision: Decision,
    record: dict[str, Any],
    now: datetime,
) -> uuid.UUID | None:
    """Enregistre la decision ; None si ce niveau existait deja pour ce signal et ce
    report (doublon)."""
    created = await session.scalar(
        insert(InterventionRow)
        .values(
            id=uuid.uuid4(),
            user_id=row.user_id,
            signal_id=row.id,
            level=level,
            round=0 if level == 1 else row.postponements,
            channel="app" if level == 1 else "push",
            reason=decision.reason,
            decision=record,
            created_at=now,
        )
        .on_conflict_do_nothing(constraint="uq_core_interventions_signal_id_level")
        .returning(InterventionRow.id)
    )
    if created is None:
        DUPLICATES.inc()
        log.warning("intervention_duplicate_refused", signal=str(row.id), level=level)
        return None
    INTERVENTIONS.labels(level=str(level), reason=decision.reason).inc()
    return created


def _settle(row: SignalRow, decision: Decision) -> None:
    """Etat du signal apres une decision qui n'envoie rien."""
    row.locked_until = None
    if decision.action == "wait":
        row.next_check_at = decision.next_check
        row.outcome = decision.reason
    elif decision.action in ("done", "expire"):
        row.status = "expired" if decision.action == "expire" else "done"
        row.outcome = decision.reason
        row.next_check_at = None


async def process(
    database: Database,
    pusher: Pusher | None,
    signal_id: uuid.UUID,
    user_id: uuid.UUID,
    now: datetime,
    telegram: TelegramChannel | None = None,
) -> str:
    """Examine un signal ; rend l'issue (pour les metriques)."""
    async with database.transaction(user_id) as session:
        await lock_budget(session, user_id)
        row = await session.scalar(
            select(SignalRow).where(SignalRow.id == signal_id).with_for_update()
        )
        if row is None or row.status != "active":
            return "skipped"
        if row.next_check_at is not None and row.next_check_at > now:
            row.locked_until = None  # repousse depuis qu'il a ete reserve : son heure est dite
            return "skipped"
        gone = await _gone(session, row, now)
        if gone is not None:
            row.status, row.outcome = "withdrawn", gone
            row.next_check_at = row.locked_until = None
            return gone
        # Appareils joignables : Web Push (si les cles VAPID sont la) et Telegram (si
        # l'utilisateur a choisi d'y recevoir aussi les rappels, et si le bot est configure).
        pushed = 0
        if pusher is not None:
            pushed = (
                await session.scalar(select(func.count()).select_from(PushSubscriptionRow)) or 0
            )
        chat = await notify_chat(session) if telegram is not None else None
        around = await _surroundings(session, row, now, pushed, 0 if chat is None else 1)
        decision = decide(await _state(session, row), around, now)
        if decision.action == "app":
            await _intervene(session, row, 1, decision, _record(decision, around), now)
            # Decision suivante tout de suite (le plus souvent : attendre 24 h).
            decision = decide(await _state(session, row), around, now)
        if decision.action != "push":
            _settle(row, decision)
            return decision.reason
        intervention = await _intervene(session, row, 2, decision, _record(decision, around), now)
        devices = list(await session.scalars(select(PushSubscriptionRow))) if pusher else []
        test = row.name == TEST_SIGNAL
        payload = {
            "title": row.title,
            "body": row.firm_body or row.body,
            "url": f"{row.url}?signal={row.id}",
            "tag": str(row.id),
        }
        ttl = max(60, min(MAX_TTL_S, int((row.expires_at - now).total_seconds())))
        if row.name == PLANNED_START:
            # Un telephone rallume plus tard ne la recoit pas : « c'est l'heure » serait faux.
            late = (row.snoozed_until or row.not_before) + START_LATE
            ttl = max(1, int((late - now).total_seconds()))
        elif row.name == FREE_TIME:
            ttl = int((await free_time.ttl(session, now)).total_seconds())
        row.locked_until = None
        # Notification de test : fini apres l'envoi. Sinon, plus rien a decider (une par cause).
        row.status, row.outcome, row.next_check_at = "done", decision.reason, None
    if intervention is None:
        return "duplicate"
    # Decision enregistree et validee : l'envoi se fait hors de la transaction.
    results = await _send_all(pusher, devices, payload, ttl) if pusher is not None else {}
    extra: list[str] = []
    if telegram is not None and chat is not None and row.name not in WEB_PUSH_ONLY:
        extra.append(await telegram.notify(chat, test))
    async with database.transaction(user_id) as session:
        await _account(session, intervention, results, now, extra)
    return decision.reason


async def _send_all(
    pusher: Pusher, devices: Sequence[PushSubscriptionRow], payload: dict[str, Any], ttl: int
) -> dict[uuid.UUID, str]:
    results: dict[uuid.UUID, str] = {}
    for device in devices:
        try:
            status = await pusher.send(device, payload, ttl)
        except OutboundError as error:
            log.warning("push_transport_failed", reason=error.reason)
            results[device.id] = "error"
            continue
        except ValueError:  # adresse ou cles devenues invalides
            results[device.id] = "gone"
            continue
        if 200 <= status < 300:
            results[device.id] = "ok"
        elif status in (404, 410):  # abonnement expire ou retire par le navigateur
            results[device.id] = "gone"
        else:
            log.warning("push_refused", status=status)
            results[device.id] = "failed"
    return results


async def _account(
    session: AsyncSession,
    intervention: uuid.UUID,
    results: dict[uuid.UUID, str],
    now: datetime,
    extra: Sequence[str] = (),
) -> None:
    """Bilan de l'envoi : intervention, appareils (un appareil desabonne est oublie), et
    Telegram (`extra`)."""
    for device_id, outcome in results.items():
        PUSHES.labels(outcome=outcome).inc()
        device = await session.get(PushSubscriptionRow, device_id)
        if device is None:
            continue
        if outcome == "gone":
            await session.delete(device)
        elif outcome == "ok":
            device.last_success_at, device.failures = now, 0
        else:
            device.last_failure_at, device.failures = now, device.failures + 1
    for outcome in extra:
        PUSHES.labels(outcome=f"telegram_{outcome}").inc()
    outcomes = [*results.values(), *extra]
    row = await session.get(InterventionRow, intervention)
    if row is not None:
        row.delivered = sum(1 for o in outcomes if o == "ok")
        row.failed = sum(1 for o in outcomes if o != "ok")
