"""ModelRouter : seul point de passage vers un fournisseur d'IA (ADR 0006, 0007).

Pour chaque demande, dans cet ordre, avant de payer quoi que ce soit :

1. `no_ai` : refus (donnee dont la source interdit tout usage IA, ex. Strava).
2. Coupure generale (`ai_kill_switch`) : indisponible.
3. Prompt trop long pour la tache : refus (on ne paie jamais le palier superieur).
4. Fournisseurs autorises pour la classe de donnees : un fournisseur externe ne recoit
   jamais `sensitive`, quoi que dise routing.toml.
5. Abonnement (`subscription`, ADR 0047) : seulement pour qui l'a choisi, et pas pendant qu'il est
   ferme. Plafond mensuel de l'utilisateur : atteint, il ne reste que l'abonnement ; sans lui,
   indisponible.
6. Rythme de l'utilisateur (PR 35) : reponses simultanees, appels par minute et par jour ;
   indisponible au-dela (une rafale ne peut pas vider le budget en quelques secondes).
   Un appel de suite (`continuation`, tour suivant d'une boucle d'outils, PR 38) ne compte
   pas dans la limite par minute (un message = un appel) mais compte dans celle du jour,
   le budget et tous les refus ci-dessus.

Une requete avec des outils n'est confiee qu'aux fournisseurs qui savent les utiliser.

Puis les cibles de la chaine sont essayees dans l'ordre. Tant qu'aucun texte n'a ete
transmis, une panne fait passer a la cible suivante ; apres le premier morceau, la
reponse ne peut plus changer de modele et l'interruption est signalee a l'appelant. Quand la cle
API prend la place de l'abonnement, l'appelant le sait une fois par changement d'etat (KeyAnswers).

Les exceptions AIRefusedError et AIUnavailableError ne sont pas des erreurs du programme :
l'appelant repond alors par un gabarit (scenario 8 du MVP).
"""

import time
import uuid
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Final, Literal, NoReturn, Protocol

import structlog
from opentelemetry import trace
from opentelemetry.trace import StatusCode

from lorakus.ai.breaker import CircuitBreaker
from lorakus.ai.catalog import Catalog, split_target
from lorakus.ai.port import (
    DATA_CLASS_RANK,
    AIProvider,
    ChatRequest,
    Completion,
    DataClass,
    Exhausted,
    ProviderError,
    ProviderErrorKind,
    TextDelta,
    ToolUseEvent,
    Usage,
    request_tokens,
)
from lorakus.ai.usage import UsageLedger
from lorakus.observability.metrics import (
    AI_COST,
    AI_FIRST_TOKEN,
    AI_REFUSALS,
    AI_REQUESTS,
    AI_TOKENS,
    AI_USAGE_RECORD_FAILURES,
)

log = structlog.get_logger("lorakus.ai")
_TRACER = trace.get_tracer("lorakus.ai")

BUDGET_WARNING_RATIO: Final = Decimal("0.8")

RefusalReason = Literal["no_ai", "data_class", "too_long"]
UnavailableReason = Literal["kill_switch", "budget", "no_provider", "rate_limited"]


class AIRefusedError(Exception):
    """Demande refusee par une regle : la reessayer telle quelle donnerait le meme refus."""

    def __init__(self, reason: RefusalReason) -> None:
        super().__init__(reason)
        self.reason: RefusalReason = reason


class AIUnavailableError(Exception):
    """Aucune IA utilisable pour l'instant (coupure, budget atteint, fournisseurs en panne)."""

    def __init__(self, reason: UnavailableReason, closed: "Closed | None" = None) -> None:
        super().__init__(reason)
        self.reason: UnavailableReason = reason
        self.closed = closed  # l'abonnement choisi ne repond pas non plus


class AIInterruptedError(Exception):
    """Le fournisseur a echoue apres avoir commence a repondre : reponse incomplete."""


@dataclass(frozen=True)
class ChatResult:
    """Dernier evenement d'un flux reussi."""

    provider: str
    model: str
    usage: Usage
    cost_usd: Decimal
    budget_warning: bool  # 80 % du plafond mensuel atteint avec cet appel
    # Raison de fin donnee par le fournisseur (end_turn, tool_use, max_tokens, refusal...).
    stop_reason: str = "end_turn"
    metered: bool = True  # paye a l'appel ; faux : l'abonnement a repondu


# Pourquoi un abonnement ne repond pas : limite atteinte, jeton refuse, ou panne.
ClosedReason = Literal["limit", "refused", "down"]


@dataclass(frozen=True)
class Closed:
    reason: ClosedReason
    until: datetime | None = None  # limite : l'heure du retour, si elle est connue
    paid: bool = False  # limite : l'usage payant a commence, un essai se paierait


@dataclass(frozen=True)
class KeyAnswers:
    """La cle API repond a la place de l'abonnement choisi. Une fois par changement d'etat, avant
    le premier mot de la cle."""

    closed: Closed


RouterEvent = TextDelta | ToolUseEvent | KeyAnswers | ChatResult


@dataclass(frozen=True)
class Access:
    """chosen : l'utilisateur a droit a l'abonnement et l'a choisi. closed : limite en cours.
    trouble : ce que le dernier appel a donne, s'il n'a pas marche ; il est quand meme reessaye."""

    chosen: bool
    closed: Closed | None = None
    trouble: ClosedReason | None = None


class SubscriptionGate(Protocol):
    """Qui utilise l'abonnement, et dans quel etat il est. L'etat survit a un redemarrage."""

    async def access(self, user_id: uuid.UUID) -> Access: ...

    async def answered(self, user_id: uuid.UUID, exhausted: Exhausted | None) -> None:
        """Il a repondu ; `exhausted` : ferme pour les messages suivants."""
        ...

    async def failed(self, user_id: uuid.UUID, closed: Closed) -> None: ...

    async def announce(self, user_id: uuid.UUID) -> Closed | None:
        """L'etat a dire, une seule fois par changement ; ensuite None."""
        ...


# « busy » manque expres : deja occupe avec un autre message n'est ni une panne ni un changement.
_CLOSED_BY: Final[dict[ProviderErrorKind, ClosedReason]] = {
    "rate_limited": "limit",
    "misconfigured": "refused",
    "unavailable": "down",
    "rejected": "down",
    "locked": "down",
}


@dataclass(frozen=True)
class Overview:
    """Ce qui peut repondre a une tache (page Reglages)."""

    subscription: bool  # un abonnement est installe ici
    metered: bool  # un fournisseur paye a l'appel est configure
    capped: bool  # plafond du mois atteint : ne bloque que les fournisseurs payes a l'appel
    paused: bool  # coupure generale


@dataclass(frozen=True)
class _Plan:
    """Cibles d'une demande, une fois les regles appliquees."""

    targets: list[str]
    spent: Decimal
    capped: bool
    access: Access


class CallQuota(Protocol):
    """Rythme des appels d'un utilisateur. Compte l'appel et dit s'il est autorise.

    continuation : appel de suite d'un meme message (boucle d'outils) ; il ne compte que dans
    les limites longues (jour), pas dans celle par minute.
    """

    async def allow(self, user_id: uuid.UUID, *, continuation: bool = False) -> bool: ...


def _prompt_tokens(request: ChatRequest) -> int:
    return request_tokens(request)


class ModelRouter:
    def __init__(
        self,
        catalog: Catalog,
        providers: Mapping[str, AIProvider],
        usage: UsageLedger,
        *,
        monthly_budget_usd: Decimal,
        kill_switch: bool = False,
        breaker: CircuitBreaker | None = None,
        quota: CallQuota | None = None,
        max_concurrent_per_user: int | None = None,
        gate: SubscriptionGate | None = None,
    ) -> None:
        self._catalog = catalog
        self._providers = dict(providers)
        self._usage = usage
        self._budget = monthly_budget_usd
        self._kill_switch = kill_switch
        self._breaker = breaker or CircuitBreaker()
        self._quota = quota
        self._max_concurrent = max_concurrent_per_user
        self._gate = gate  # absent : aucun abonnement ne sert
        # Reponses en cours par utilisateur, dans ce processus (une seule API aujourd'hui).
        self._in_flight: dict[uuid.UUID, int] = {}

    def available_targets(
        self, task: str, data_class: DataClass, *, needs_tools: bool = False
    ) -> list[str]:
        """Cibles de la tache utilisables pour cette classe de donnees, dans l'ordre."""
        targets: list[str] = []
        for target in self._catalog.route(task).chain:
            name, _ = split_target(target)
            provider = self._providers.get(name)
            if provider is None:
                continue  # fournisseur non configure ici (cle absente, fake hors dev)
            if needs_tools and not provider.capabilities().tools:
                continue  # ne saurait pas lire les outils ni l'historique qui en contient
            if data_class == "sensitive" and provider.capabilities().external:
                continue  # refus structurel : rien de sensible ne quitte le serveur
            allowed = self._catalog.policy(name).max_data_class
            if DATA_CLASS_RANK[data_class] > DATA_CLASS_RANK[allowed]:
                continue
            targets.append(target)
        return targets

    def _subscription(self, target: str) -> bool:
        return self._catalog.policy(split_target(target)[0]).subscription

    async def overview(self, user_id: uuid.UUID, task: str) -> Overview:
        kinds = [
            self._subscription(t)
            for t in self._catalog.route(task).chain
            if split_target(t)[0] in self._providers
        ]
        return Overview(
            subscription=self._gate is not None and True in kinds,
            metered=False in kinds,
            capped=await self._usage.month_cost(user_id) >= self._budget,
            paused=self._kill_switch,
        )

    async def _plan(
        self, user_id: uuid.UUID, task: str, targets: list[str], metered_only: bool
    ) -> _Plan:
        """Ecarte l'abonnement pas choisi ou ferme, puis, plafond atteint, tout le reste."""
        spent = await self._usage.month_cost(user_id)
        capped = spent >= self._budget
        access = Access(chosen=False)
        if (
            self._gate is not None
            # Plafond franchi en cours de message : lui seul peut encore le finir.
            and (capped or not metered_only)
            and any(self._subscription(t) for t in targets)
        ):
            access = await self._gate.access(user_id)
        if not access.chosen or access.closed is not None:
            targets = [t for t in targets if not self._subscription(t)]
        if capped:
            targets = [t for t in targets if self._subscription(t)]
        if not targets:
            reason = "budget" if capped else "no_provider"
            self._refuse(task, AIUnavailableError(reason, access.closed))
        return _Plan(targets, spent, capped, access)

    def _refuse(self, task: str, error: AIRefusedError | AIUnavailableError) -> NoReturn:
        AI_REFUSALS.labels(task=task, reason=error.reason).inc()
        log.info("ai_refused", task=task, reason=error.reason)
        raise error

    async def chat_stream(
        self,
        user_id: uuid.UUID,
        *,
        task: str,
        data_class: DataClass,
        request: ChatRequest,
        no_ai: bool = False,
        continuation: bool = False,
        metered_only: bool = False,
    ) -> AsyncGenerator[RouterEvent]:
        """Reponse en flux : des TextDelta et ToolUseEvent, puis un ChatResult.

        continuation : tour suivant d'une boucle d'outils pour le meme message (voir l'en-tete).
        metered_only : la cle a deja pris la place de l'abonnement pour ce message. Elle le finit :
        une panne muette ne s'attend qu'une fois, et la reponse ne change plus de voix.

        Leve AIRefusedError ou AIUnavailableError avant tout texte, AIInterruptedError si la reponse
        s'arrete en cours de route. Un generateur : l'appelant le ferme (aclose) si le client
        s'en va, ce qui libere le fournisseur et le disjoncteur.
        """
        route = self._catalog.route(task)
        if no_ai:
            self._refuse(task, AIRefusedError("no_ai"))
        if self._kill_switch:
            self._refuse(task, AIUnavailableError("kill_switch"))
        if _prompt_tokens(request) > route.max_input_tokens:
            self._refuse(task, AIRefusedError("too_long"))

        configured = [t for t in route.chain if split_target(t)[0] in self._providers]
        needs_tools = bool(request.tools) or any(
            m.tool_uses or m.tool_results for m in request.messages
        )
        targets = self.available_targets(task, data_class, needs_tools=needs_tools)
        if not configured:
            self._refuse(task, AIUnavailableError("no_provider"))
        if not targets:
            self._refuse(task, AIRefusedError("data_class"))

        plan = await self._plan(user_id, task, targets, metered_only)

        # Le compteur de reponses en cours d'abord : un refus pour cause de reponse deja en
        # cours ne consomme pas le quota par minute.
        in_flight = self._in_flight.get(user_id, 0)
        if self._max_concurrent is not None and in_flight >= self._max_concurrent:
            self._refuse(task, AIUnavailableError("rate_limited"))
        if self._quota is not None and not await self._quota.allow(
            user_id, continuation=continuation
        ):
            self._refuse(task, AIUnavailableError("rate_limited"))

        self._in_flight[user_id] = self._in_flight.get(user_id, 0) + 1
        stream = self._stream(user_id, task, data_class, request, plan)
        try:
            async for event in stream:
                yield event
        finally:
            # Ferme le flux interne tout de suite (client parti) : le disjoncteur et le
            # fournisseur sont liberes avant que le compteur ne redescende.
            await stream.aclose()
            remaining = self._in_flight.get(user_id, 1) - 1
            if remaining > 0:
                self._in_flight[user_id] = remaining
            else:
                self._in_flight.pop(user_id, None)

    async def _stream(
        self,
        user_id: uuid.UUID,
        task: str,
        data_class: DataClass,
        request: ChatRequest,
        plan: _Plan,
    ) -> AsyncGenerator[RouterEvent]:
        """Essaie les cibles dans l'ordre (contrats decrits dans chat_stream)."""
        route = self._catalog.route(task)
        bounded = request.model_copy(
            update={"max_output_tokens": min(request.max_output_tokens, route.max_output_tokens)}
        )
        closed = plan.access.closed  # pourquoi l'abonnement choisi ne repond pas
        busy = False
        for target in plan.targets:
            name, model = split_target(target)
            subscription = self._subscription(target)
            if not self._breaker.allows(name):
                if subscription:
                    closed = Closed(plan.access.trouble or "down")
                continue
            completion: Completion | None = None
            emitted = False
            started = time.monotonic()
            # Span de l'appel (PR 40) : cree sans devenir « courant », car ce generateur est
            # suspendu a chaque morceau de texte ; il est ferme explicitement plus bas.
            span = _TRACER.start_span(
                "ai.call",
                attributes={
                    "lorakus.ai.task": task,
                    "lorakus.ai.provider": name,
                    "lorakus.ai.model": model,
                    "lorakus.ai.tools": len(bounded.tools),
                },
            )
            try:
                async for event in self._providers[name].chat_stream(model, bounded):
                    if (
                        closed is not None
                        and not subscription
                        and not emitted
                        and not isinstance(event, Completion)
                        and (news := await self._announce(user_id)) is not None
                    ):
                        yield KeyAnswers(news)
                    if isinstance(event, ToolUseEvent):
                        emitted = True  # deja transmis : la reponse ne peut plus changer de modele
                        yield event
                    elif isinstance(event, TextDelta):
                        if not emitted:
                            emitted = True
                            AI_FIRST_TOKEN.labels(provider=name, model=model).observe(
                                time.monotonic() - started
                            )
                        yield event
                    else:
                        completion = event
                if completion is None:
                    raise ProviderError("unavailable", "flux termine sans fin de reponse")
            except ProviderError as error:
                if error.kind == "busy":
                    busy = True
                    self._breaker.abandoned(name)
                else:
                    self._breaker.failure(name)
                if subscription and (reason := _CLOSED_BY.get(error.kind)) is not None:
                    closed = Closed(reason, error.until, error.paid)
                    await self._note_failure(user_id, closed)
                outcome = "interrupted" if emitted else "error"
                span.set_attribute("lorakus.ai.outcome", outcome)
                span.set_attribute("lorakus.ai.error_kind", error.kind)
                span.set_status(StatusCode.ERROR)
                span.end()
                AI_REQUESTS.labels(task=task, provider=name, model=model, outcome=outcome).inc()
                log.warning("ai_provider_failed", task=task, target=target, kind=error.kind)
                if emitted:
                    raise AIInterruptedError(str(error)) from error
                continue
            except BaseException:
                # Client parti (annulation) ou bogue : pas de verdict sur le fournisseur.
                self._breaker.abandoned(name)
                span.set_attribute("lorakus.ai.outcome", "abandoned")
                span.end()
                raise

            self._breaker.success(name)
            if subscription:
                await self._note_answer(user_id, completion.exhausted)
            duration_ms = int((time.monotonic() - started) * 1000)
            cost = self._catalog.price(target).cost(completion.usage)
            self._observe(task, name, model, completion.usage, cost)
            await self._record(
                user_id, task, name, model, data_class, completion.usage, cost, duration_ms
            )
            span.set_attributes(
                {
                    "lorakus.ai.outcome": "ok",
                    "lorakus.ai.input_tokens": completion.usage.input_tokens,
                    "lorakus.ai.output_tokens": completion.usage.output_tokens,
                    "lorakus.ai.cache_read_tokens": completion.usage.cache_read_tokens,
                    "lorakus.ai.cache_write_tokens": completion.usage.cache_write_tokens,
                    "lorakus.ai.cost_usd": float(cost),
                    "lorakus.ai.stop_reason": completion.stop_reason,
                }
            )
            span.end()
            log.info(
                "ai_call",
                task=task,
                target=target,
                input_tokens=completion.usage.input_tokens,
                output_tokens=completion.usage.output_tokens,
                # Avec le cache, input_tokens ne compte que la partie ni lue ni ecrite en cache.
                cache_read_tokens=completion.usage.cache_read_tokens,
                cache_write_tokens=completion.usage.cache_write_tokens,
                cost_usd=str(cost),
                duration_ms=duration_ms,
                stop_reason=completion.stop_reason,
            )
            yield ChatResult(
                provider=name,
                model=model,
                usage=completion.usage,
                cost_usd=cost,
                budget_warning=not subscription
                and plan.spent + cost >= self._budget * BUDGET_WARNING_RATIO,
                stop_reason=completion.stop_reason,
                metered=not subscription,
            )
            return

        if busy and len(plan.targets) == 1:
            # Seul a pouvoir repondre, il finit un autre message : a redemander dans une minute.
            self._refuse(task, AIUnavailableError("rate_limited"))
        self._refuse(task, AIUnavailableError("budget" if plan.capped else "no_provider", closed))

    # L'etat de l'abonnement ne doit jamais gacher une reponse : un echec d'ecriture se voit au
    # journal, et le message suivant redecouvre l'etat.
    async def _announce(self, user_id: uuid.UUID) -> Closed | None:
        try:
            return await self._gate.announce(user_id) if self._gate is not None else None
        except Exception as error:
            log.error("ai_subscription_state_failed", step="announce", error=type(error).__name__)
            return None

    async def _note_failure(self, user_id: uuid.UUID, closed: Closed) -> None:
        try:
            if self._gate is not None:
                await self._gate.failed(user_id, closed)
        except Exception as error:
            log.error("ai_subscription_state_failed", step="failed", error=type(error).__name__)

    async def _note_answer(self, user_id: uuid.UUID, exhausted: Exhausted | None) -> None:
        try:
            if self._gate is not None:
                await self._gate.answered(user_id, exhausted)
        except Exception as error:
            log.error("ai_subscription_state_failed", step="answered", error=type(error).__name__)

    @staticmethod
    def _observe(task: str, provider: str, model: str, usage: Usage, cost: Decimal) -> None:
        AI_REQUESTS.labels(task=task, provider=provider, model=model, outcome="ok").inc()
        for kind, count in (
            ("input", usage.input_tokens),
            ("output", usage.output_tokens),
            ("cache_read", usage.cache_read_tokens),
            ("cache_write", usage.cache_write_tokens),
        ):
            AI_TOKENS.labels(provider=provider, model=model, kind=kind).inc(count)
        AI_COST.labels(provider=provider, model=model).inc(float(cost))

    async def _record(
        self,
        user_id: uuid.UUID,
        task: str,
        provider: str,
        model: str,
        data_class: DataClass,
        usage: Usage,
        cost: Decimal,
        duration_ms: int,
    ) -> None:
        # La reponse est deja chez l'utilisateur : un echec d'ecriture ne doit pas la faire
        # echouer, mais il est visible (journal et metrique, alerte en PR 33).
        try:
            await self._usage.record(
                user_id,
                task=task,
                provider=provider,
                model=model,
                data_class=data_class,
                usage=usage,
                cost_usd=cost,
                duration_ms=duration_ms,
            )
        except Exception as error:
            AI_USAGE_RECORD_FAILURES.inc()
            log.error("ai_usage_record_failed", error=type(error).__name__)
