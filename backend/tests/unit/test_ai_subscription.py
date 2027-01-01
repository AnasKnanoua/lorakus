"""« Mon Claude » dans le ModelRouter : choix, fermeture, secours par la cle, plafond (ADR 0047)."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from lorakus.ai.breaker import CircuitBreaker
from lorakus.ai.catalog import Catalog
from lorakus.ai.port import (
    ChatMessage,
    ChatRequest,
    Completion,
    Exhausted,
    ProviderError,
    ProviderErrorKind,
    StreamEvent,
    TextDelta,
)
from lorakus.ai.router import (
    Access,
    AIInterruptedError,
    AIUnavailableError,
    ChatResult,
    Closed,
    KeyAnswers,
    ModelRouter,
    RouterEvent,
)
from lorakus.ai.testing import FakeProvider, FakeReply

pytestmark = pytest.mark.anyio

USER = uuid.uuid4()
BACK = datetime(2026, 11, 20, 13, 30, tzinfo=UTC)
LIMIT = Closed("limit", BACK)


class Gate:
    """Etat en memoire ; la version PostgreSQL a ses propres tests (test_my_claude.py)."""

    def __init__(
        self, chosen: bool = True, closed: Closed | None = None, broken: bool = False
    ) -> None:
        self.state = Access(chosen, closed)
        self.news = self.last = closed
        self.broken = broken
        self.notes: list[object] = []
        self.asked = 0

    async def access(self, user_id: uuid.UUID) -> Access:
        self.asked += 1
        return self.state

    async def answered(self, user_id: uuid.UUID, exhausted: Exhausted | None) -> None:
        if self.broken:
            raise RuntimeError("base indisponible")
        self.notes.append(exhausted or "ok")

    async def failed(self, user_id: uuid.UUID, closed: Closed) -> None:
        if self.broken:
            raise RuntimeError("base indisponible")
        self.notes.append(closed)
        if closed != self.last:
            self.news = self.last = closed

    async def announce(self, user_id: uuid.UUID) -> Closed | None:
        if self.broken:
            raise RuntimeError("base indisponible")
        news, self.news = self.news, None
        return news


class Ledger:
    def __init__(self, spent: str) -> None:
        self.spent = Decimal(spent)
        self.records: list[tuple[object, object]] = []

    async def month_cost(self, user_id: uuid.UUID) -> Decimal:
        return self.spent

    async def record(self, user_id: uuid.UUID, **values: object) -> None:
        self.records.append((values["provider"], values["cost_usd"]))


class Quota:
    def __init__(self, allowed: bool) -> None:
        self.allowed = allowed

    async def allow(self, user_id: uuid.UUID, *, continuation: bool = False) -> bool:
        return self.allowed


def claude(**options: object) -> FakeProvider:
    return FakeProvider(
        replies=["Bonjour de Claude"],
        external=True,
        provider_name="claude_code",
        **options,  # pyright: ignore[reportArgumentType]
    )


def key() -> FakeProvider:
    return FakeProvider(replies=["Bonjour de la cle"], external=True, provider_name="anthropic")


def router(
    gate: Gate | None,
    mine: FakeProvider | None,
    api: FakeProvider | None,
    *,
    spent: str = "0",
    ledger: Ledger | None = None,
    breaker: CircuitBreaker | None = None,
    kill_switch: bool = False,
    quota: Quota | None = None,
) -> ModelRouter:
    providers = {p.name: p for p in (mine, api) if p is not None}
    return ModelRouter(
        Catalog.load(),
        providers,
        ledger or Ledger(spent),
        monthly_budget_usd=Decimal(3),
        breaker=breaker,
        kill_switch=kill_switch,
        quota=quota,
        gate=gate,
    )


async def ask(model: ModelRouter, *, metered_only: bool = False) -> list[RouterEvent]:
    request = ChatRequest(
        system="Tu es Lorakus.", messages=[ChatMessage(role="user", content="Salut")]
    )
    stream = model.chat_stream(
        USER, task="chat", data_class="personal", request=request, metered_only=metered_only
    )
    return [event async for event in stream]


def text(events: list[RouterEvent]) -> str:
    return "".join(e.text for e in events if isinstance(e, TextDelta))


def news(events: list[RouterEvent]) -> list[Closed]:
    return [e.closed for e in events if isinstance(e, KeyAnswers)]


async def test_it_answers_alone_when_chosen() -> None:
    gate, mine, api, ledger = Gate(), claude(), key(), Ledger("0")
    events = await ask(router(gate, mine, api, ledger=ledger))
    assert (text(events), news(events), api.calls) == ("Bonjour de Claude", [], [])
    assert gate.notes == ["ok"]
    assert ledger.records == [("claude_code", Decimal(0))]


@pytest.mark.parametrize("gate", [None, Gate(chosen=False)])
async def test_not_chosen_nothing_leaves_for_it(gate: Gate | None) -> None:
    mine, api = claude(), key()
    events = await ask(router(gate, mine, api))
    assert (text(events), news(events), mine.calls) == ("Bonjour de la cle", [], [])
    assert gate is None or gate.notes == []


async def test_without_a_gateway_the_key_answers_as_before() -> None:
    gate, api = Gate(closed=LIMIT), key()
    events = await ask(router(gate, None, api))
    assert (text(events), news(events)) == ("Bonjour de la cle", [])
    assert gate.asked == 0  # pas meme une lecture de l'etat


@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        ("rate_limited", "limit"),
        ("misconfigured", "refused"),
        ("unavailable", "down"),
        ("rejected", "down"),
        ("locked", "down"),
    ],
)
async def test_the_key_answers_the_same_message_and_it_is_said_once(
    kind: ProviderErrorKind, reason: str
) -> None:
    gate, mine, api = Gate(), claude(), key()
    mine.fail_before = ProviderError(kind, "raison", until=BACK)
    model = router(gate, mine, api)
    events = await ask(model)
    assert isinstance(events[0], KeyAnswers)  # avant le premier mot
    assert news(events) == [Closed(reason, BACK)]  # pyright: ignore[reportArgumentType]
    assert text(events) == "Bonjour de la cle"
    assert gate.notes == [Closed(reason, BACK)]  # pyright: ignore[reportArgumentType]
    assert news(await ask(model)) == []  # meme etat, deja dit


async def test_busy_with_another_message_is_neither_a_breakdown_nor_news() -> None:
    gate, mine, api = Gate(), claude(), key()
    mine.fail_before = ProviderError("busy", "occupe")
    model = router(gate, mine, api, breaker=CircuitBreaker(threshold=1))
    events = await ask(model)
    assert (text(events), news(events), gate.notes) == ("Bonjour de la cle", [], [])
    mine.fail_before = None
    assert text(await ask(model)) == "Bonjour de Claude"  # le disjoncteur n'a rien compte


async def test_busy_and_alone_it_asks_to_come_back_in_a_minute() -> None:
    """Plafond atteint ou pas de cle : il repondra bientot, et non « le mois prochain »."""
    for api, spent in ((key(), "3"), (None, "0")):
        gate, mine = Gate(), claude()
        mine.fail_before = ProviderError("busy", "occupe")
        with pytest.raises(AIUnavailableError) as raised:
            await ask(router(gate, mine, api, spent=spent))
        assert (raised.value.reason, raised.value.closed, gate.notes) == ("rate_limited", None, [])
    mine, api = claude(), key()
    mine.fail_before, api.fail_before = (ProviderError(k, "") for k in ("busy", "unavailable"))
    with pytest.raises(AIUnavailableError) as raised:
        await ask(router(Gate(), mine, api))
    assert raised.value.reason == "no_provider"  # la cle aussi a echoue


async def test_once_the_key_answers_it_finishes_the_message() -> None:
    gate, mine, api = Gate(), claude(), key()
    model = router(gate, mine, api)
    first = await ask(model)
    assert [e.metered for e in first if isinstance(e, ChatResult)] == [False]
    rest = await ask(model, metered_only=True)
    assert [e.metered for e in rest if isinstance(e, ChatResult)] == [True]
    assert (text(rest), news(rest)) == ("Bonjour de la cle", [])
    assert (len(mine.calls), gate.asked) == (1, 1)


async def test_past_the_cap_claude_may_finish_the_message_of_the_key() -> None:
    """Il etait occupe, la cle a commence puis atteint son plafond."""
    gate, mine, api = Gate(), claude(), key()
    events = await ask(router(gate, mine, api, spent="3"), metered_only=True)
    assert (text(events), api.calls) == ("Bonjour de Claude", [])


async def test_the_paid_usage_told_as_an_error_is_noted_as_paid() -> None:
    gate, mine = Gate(), claude()
    mine.fail_before = ProviderError("rate_limited", "", paid=True)
    await ask(router(gate, mine, key()))
    assert gate.notes == [Closed("limit", None, True)]


async def test_at_rest_a_refused_token_is_still_said_as_refused() -> None:
    gate, mine, api = Gate(), claude(), key()
    gate.state = Access(True, None, "refused")
    mine.fail_before = ProviderError("misconfigured", "")
    model = router(gate, mine, api, spent="3", breaker=CircuitBreaker(threshold=1))
    for _ in range(2):
        with pytest.raises(AIUnavailableError) as raised:
            await ask(model)
        assert raised.value.closed == Closed("refused")
    assert len(mine.calls) == 1


async def test_closed_it_is_not_even_called() -> None:
    gate, mine, api = Gate(closed=LIMIT), claude(), key()
    model = router(gate, mine, api)
    assert news(await ask(model)) == [LIMIT]
    assert news(await ask(model)) == []
    assert (len(api.calls), mine.calls) == (2, [])


async def test_a_breakdown_after_the_first_word_stays_an_interrupted_answer() -> None:
    gate, mine, api = Gate(), claude(fail_after_chunks=1), key()
    with pytest.raises(AIInterruptedError):
        await ask(router(gate, mine, api))
    assert (gate.notes, api.calls) == ([Closed("down")], [])


async def test_the_paid_usage_closes_it_for_the_next_message() -> None:
    class Paying(FakeProvider):
        async def chat_stream(self, model: str, request: ChatRequest) -> AsyncIterator[StreamEvent]:
            async for event in super().chat_stream(model, request):
                if isinstance(event, Completion):
                    event = Completion(event.usage, event.stop_reason, Exhausted(BACK))
                yield event

    gate = Gate()
    paying = Paying(replies=["Entiere"], external=True, provider_name="claude_code")
    events = await ask(router(gate, paying, key()))
    assert (text(events), news(events), gate.notes) == ("Entiere", [], [Exhausted(BACK)])


async def test_the_monthly_cap_only_blocks_the_key() -> None:
    gate, mine, api = Gate(), claude(), key()
    events = await ask(router(gate, mine, api, spent="3"))
    assert text(events) == "Bonjour de Claude"
    [result] = [e for e in events if isinstance(e, ChatResult)]
    assert result.budget_warning is False  # l'avis ne parle que de la cle

    mine.fail_before = ProviderError("rate_limited", "", until=BACK)
    with pytest.raises(AIUnavailableError) as raised:
        await ask(router(gate, mine, api, spent="3"))
    assert (raised.value.reason, raised.value.closed) == ("budget", LIMIT)
    assert api.calls == []


@pytest.mark.parametrize("gate", [Gate(closed=LIMIT), Gate(chosen=False)])
async def test_at_the_cap_a_closed_or_unchosen_claude_does_not_open_the_key(gate: Gate) -> None:
    mine, api = claude(), key()
    with pytest.raises(AIUnavailableError) as raised:
        await ask(router(gate, mine, api, spent="3"))
    assert (raised.value.reason, raised.value.closed) == ("budget", gate.state.closed)
    assert (mine.calls, api.calls) == ([], [])


async def test_the_warning_still_comes_with_the_key() -> None:
    events = await ask(router(Gate(chosen=False), claude(), key(), spent="2.5"))
    assert [e.budget_warning for e in events if isinstance(e, ChatResult)] == [True]


async def test_the_switch_and_the_rhythm_stop_it_too() -> None:
    for options, reason in (
        ({"kill_switch": True}, "kill_switch"),
        ({"quota": Quota(False)}, "rate_limited"),
    ):
        mine = claude()
        with pytest.raises(AIUnavailableError) as raised:
            await ask(router(Gate(), mine, key(), **options))  # pyright: ignore[reportArgumentType]
        assert (raised.value.reason, mine.calls) == (reason, [])


async def test_without_a_key_its_failure_is_said_as_unavailable() -> None:
    mine = claude()
    mine.fail_before = ProviderError("unavailable", "")
    with pytest.raises(AIUnavailableError) as raised:
        await ask(router(Gate(), mine, None))
    assert raised.value.reason == "no_provider"
    with pytest.raises(AIUnavailableError) as raised:
        await ask(router(Gate(closed=LIMIT), claude(), None))
    assert raised.value.reason == "no_provider"


async def test_an_unwritten_state_never_spoils_the_answer() -> None:
    gate, mine, api = Gate(broken=True), claude(), key()
    assert text(await ask(router(gate, mine, api))) == "Bonjour de Claude"
    mine.fail_before = ProviderError("unavailable", "")
    events = await ask(router(gate, mine, api))
    assert (text(events), news(events)) == ("Bonjour de la cle", [])


async def test_after_repeated_breakdowns_it_rests_then_comes_back() -> None:
    now = [0.0]
    breaker = CircuitBreaker(threshold=2, cooldown_s=60, clock=lambda: now[0])
    gate, mine, api = Gate(), claude(), key()
    mine.fail_before = ProviderError("unavailable", "")
    model = router(gate, mine, api, breaker=breaker)
    for _ in range(3):
        await ask(model)
    assert len(mine.calls) == 2
    now[0], mine.fail_before = 61, None
    assert text(await ask(model)) == "Bonjour de Claude"


async def test_an_empty_answer_of_the_key_says_nothing_about_claude() -> None:
    gate, api = Gate(closed=LIMIT), FakeProvider(replies=[FakeReply()], provider_name="anthropic")
    assert news(await ask(router(gate, claude(), api))) == []
    assert gate.news == LIMIT  # a dire avec la prochaine vraie reponse


@pytest.mark.parametrize(
    ("mine", "api", "spent", "expected"),
    [
        (claude(), key(), "0", (True, True, False, False)),
        (None, key(), "3", (False, True, True, False)),
        (claude(), None, "0", (True, False, False, False)),
    ],
)
async def test_the_overview_for_the_settings(
    mine: FakeProvider | None,
    api: FakeProvider | None,
    spent: str,
    expected: tuple[bool, bool, bool, bool],
) -> None:
    found = await router(Gate(), mine, api, spent=spent).overview(USER, "chat")
    assert (found.subscription, found.metered, found.capped, found.paused) == expected
    assert (await router(None, mine, api).overview(USER, "chat")).subscription is False
    assert (await router(None, mine, api, kill_switch=True).overview(USER, "chat")).paused is True
