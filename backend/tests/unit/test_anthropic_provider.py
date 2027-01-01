"""Adaptateur Anthropic : le vrai SDK, face a un faux serveur HTTP (aucun appel reseau).

Le faux serveur repond avec le format de flux de l'API Messages (Server-Sent Events) :
le SDK le lit comme en production, seul le transport HTTP est remplace.
"""

import json
import uuid
from collections.abc import AsyncIterator, Callable
from decimal import Decimal
from typing import Any

import anthropic
import httpx2
import pytest
from structlog.testing import capture_logs

from lorakus.ai.breaker import CircuitBreaker
from lorakus.ai.catalog import Catalog
from lorakus.ai.port import (
    ChatMessage,
    ChatRequest,
    Completion,
    ProviderError,
    TextDelta,
    ToolDefinition,
    ToolResult,
    ToolUse,
    ToolUseEvent,
    Usage,
)
from lorakus.ai.providers.anthropic import AnthropicProvider
from lorakus.ai.router import AIInterruptedError, AIUnavailableError, ModelRouter
from lorakus.ai.testing import FakeProvider

pytestmark = pytest.mark.anyio

SECRET = "sk-ant-ne-doit-jamais-apparaitre"


def sse(*events: tuple[str, dict[str, object]]) -> bytes:
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode()


HAPPY_STREAM = sse(
    (
        "message_start",
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-haiku-5-5",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {
                    "input_tokens": 42,
                    "output_tokens": 1,
                    "cache_read_input_tokens": 7,
                    "cache_creation_input_tokens": 0,
                },
            },
        },
    ),
    (
        "content_block_start",
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    ),
    (
        "content_block_delta",
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Bon"}},
    ),
    ("ping", {"type": "ping"}),
    (
        "content_block_delta",
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": "jour"},
        },
    ),
    ("content_block_stop", {"type": "content_block_stop", "index": 0}),
    (
        "message_delta",
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 5},
        },
    ),
    ("message_stop", {"type": "message_stop"}),
)


def make_provider(
    handler: Callable[[httpx2.Request], httpx2.Response],
) -> tuple[AnthropicProvider, list[httpx2.Request]]:
    seen: list[httpx2.Request] = []

    def recording(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return handler(request)

    client = anthropic.AsyncAnthropic(
        api_key=SECRET,
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(recording)),
    )
    return AnthropicProvider("", client=client), seen


def streaming(body: bytes) -> Callable[[httpx2.Request], httpx2.Response]:
    return lambda _: httpx2.Response(
        200, content=body, headers={"content-type": "text/event-stream"}
    )


def error(status: int, kind: str) -> Callable[[httpx2.Request], httpx2.Response]:
    payload = {"type": "error", "error": {"type": kind, "message": "refus"}}
    return lambda _: httpx2.Response(status, json=payload)


REQUEST = ChatRequest(
    system="Tu es Lorakus.",
    messages=[
        ChatMessage(role="user", content="Salut"),
        ChatMessage(role="assistant", content="Bonjour !"),
        ChatMessage(role="user", content="Ca va ?"),
    ],
    max_output_tokens=256,
)


async def test_streams_text_and_reports_usage() -> None:
    provider, _ = make_provider(streaming(HAPPY_STREAM))

    events = [e async for e in provider.chat_stream("claude-haiku-5-5", REQUEST)]

    assert events[:2] == [TextDelta("Bon"), TextDelta("jour")]
    completion = events[-1]
    assert isinstance(completion, Completion)
    assert completion.stop_reason == "end_turn"
    assert completion.usage.input_tokens == 42
    assert completion.usage.output_tokens == 5
    assert completion.usage.cache_read_tokens == 7


async def test_sends_exactly_the_conversation_and_nothing_else() -> None:
    provider, seen = make_provider(streaming(HAPPY_STREAM))

    _ = [e async for e in provider.chat_stream("claude-haiku-5-5", REQUEST)]

    body = json.loads(seen[0].content)
    assert seen[0].url.path == "/v1/messages"
    assert body == {
        "model": "claude-haiku-5-5",
        "max_tokens": 256,
        "system": "Tu es Lorakus.",
        "messages": [
            {"role": "user", "content": "Salut"},
            {"role": "assistant", "content": "Bonjour !"},
            {"role": "user", "content": "Ca va ?"},
        ],
        "stream": True,
    }
    # Le SDK 2.3 transmet la cle en en-tete Authorization, jamais dans le corps.
    assert seen[0].headers["authorization"] == f"Bearer {SECRET}"
    assert SECRET not in seen[0].content.decode()


@pytest.mark.parametrize(
    ("status", "kind", "expected"),
    [
        (429, "rate_limit_error", "rate_limited"),
        (401, "authentication_error", "misconfigured"),
        (403, "permission_error", "misconfigured"),
        (400, "invalid_request_error", "rejected"),
        (500, "api_error", "unavailable"),
        (529, "overloaded_error", "unavailable"),
    ],
)
async def test_http_errors_become_provider_errors(status: int, kind: str, expected: str) -> None:
    provider, _ = make_provider(error(status, kind))

    with pytest.raises(ProviderError) as raised:
        _ = [e async for e in provider.chat_stream("claude-haiku-5-5", REQUEST)]

    assert raised.value.kind == expected
    assert SECRET not in str(raised.value)
    assert raised.value.__cause__ is None  # le detail du SDK (requete, en-tetes) ne remonte pas


async def test_error_in_the_middle_of_the_stream_is_a_provider_error() -> None:
    broken = HAPPY_STREAM.split(b"event: content_block_stop")[0] + sse(
        ("error", {"type": "error", "error": {"type": "overloaded_error", "message": "surcharge"}})
    )
    provider, _ = make_provider(streaming(broken))
    received: list[object] = []

    with pytest.raises(ProviderError):
        async for event in provider.chat_stream("claude-haiku-5-5", REQUEST):
            received.append(event)

    assert received == [TextDelta("Bon"), TextDelta("jour")]


async def test_network_failure_is_unavailable() -> None:
    def down(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("reseau coupe", request=request)

    provider, _ = make_provider(down)

    with pytest.raises(ProviderError) as raised:
        _ = [e async for e in provider.chat_stream("claude-haiku-5-5", REQUEST)]

    assert raised.value.kind == "unavailable"


class _Cut(httpx2.AsyncByteStream):
    """Un corps de reponse qui s'arrete : erreur du reseau, ou fin nette si error est None."""

    def __init__(self, sent: bytes, error: Exception | None) -> None:
        self._sent, self._error = sent, error

    async def __aiter__(self) -> AsyncIterator[bytes]:
        if self._sent:
            yield self._sent
        if self._error is not None:
            raise self._error


START = HAPPY_STREAM.split(b"event: content_block_start")[0]
HALF = HAPPY_STREAM.split(b"event: content_block_stop")[0]
ALMOST = HAPPY_STREAM.split(b"event: message_stop")[0]
CUTS = {
    "silence": httpx2.ReadTimeout("x-api-key: " + SECRET),
    "connexion coupee": httpx2.ReadError("coupee"),
    "corps incomplet": httpx2.RemoteProtocolError("incomplet"),
    "fin nette": None,
}


def cutting(sent: bytes, error: Exception | None) -> Callable[[httpx2.Request], httpx2.Response]:
    return lambda _: httpx2.Response(
        200, stream=_Cut(sent, error), headers={"content-type": "text/event-stream"}
    )


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize(
    "sent", [b"", START, HALF, HALF + b'event: message_delta\ndata: {"ty', ALMOST]
)
async def test_a_cut_stream_is_an_unavailable_provider(cut: str, sent: bytes) -> None:
    provider, _ = make_provider(cutting(sent, CUTS[cut]))
    received: list[object] = []

    with pytest.raises(ProviderError) as raised:
        async for event in provider.chat_stream("claude-haiku-5-5", REQUEST):
            received.append(event)

    assert raised.value.kind == "unavailable"
    assert SECRET not in str(raised.value)
    assert raised.value.__cause__ is None
    assert received == ([TextDelta("Bon"), TextDelta("jour")] if HALF in sent else [])


@pytest.mark.parametrize("cut", CUTS)
async def test_a_cut_after_the_end_keeps_the_answer(cut: str) -> None:
    provider, _ = make_provider(cutting(HAPPY_STREAM, CUTS[cut]))

    events = [e async for e in provider.chat_stream("claude-haiku-5-5", REQUEST)]

    assert events[:-1] == [TextDelta("Bon"), TextDelta("jour")]
    assert isinstance(events[-1], Completion)


@pytest.mark.parametrize("data", [b"{oups", b'{"a": "\xff"}', "é".encode()[:1]])
async def test_an_unreadable_event_is_an_unavailable_provider(data: bytes) -> None:
    unreadable = b"event: content_block_start\ndata: " + data + b"\n\n"
    provider, _ = make_provider(streaming(START + unreadable))

    with pytest.raises(ProviderError) as raised:
        _ = [e async for e in provider.chat_stream("claude-haiku-5-5", REQUEST)]

    assert raised.value.kind == "unavailable"


def _routed(provider: AnthropicProvider) -> tuple[ModelRouter, CircuitBreaker]:
    breaker = CircuitBreaker(threshold=1)
    router = ModelRouter(
        Catalog.load(),
        {"anthropic": provider, "fake": FakeProvider()},
        _Ledger(),
        monthly_budget_usd=Decimal(3),
        breaker=breaker,
    )
    return router, breaker


@pytest.mark.parametrize("cut", CUTS)
async def test_a_cut_before_the_first_word_moves_to_the_next_target(cut: str) -> None:
    provider, _ = make_provider(cutting(START, CUTS[cut]))
    router, breaker = _routed(provider)

    events = [
        e
        async for e in router.chat_stream(
            uuid.uuid4(), task="chat", data_class="personal", request=REQUEST
        )
    ]

    assert events[-1].provider == "fake"  # type: ignore[union-attr]
    assert not breaker.allows("anthropic")


@pytest.mark.parametrize("cut", CUTS)
async def test_a_cut_after_the_first_word_is_an_interrupted_answer(cut: str) -> None:
    provider, _ = make_provider(cutting(HALF, CUTS[cut]))
    router, breaker = _routed(provider)
    received: list[object] = []

    with pytest.raises(AIInterruptedError):
        async for event in router.chat_stream(
            uuid.uuid4(), task="chat", data_class="personal", request=REQUEST
        ):
            received.append(event)

    assert received == [TextDelta("Bon"), TextDelta("jour")]
    assert not breaker.allows("anthropic")


def test_refuses_to_start_without_a_key() -> None:
    with pytest.raises(ValueError, match="cle Anthropic absente"):
        AnthropicProvider("")


def test_is_declared_external() -> None:
    provider, _ = make_provider(streaming(HAPPY_STREAM))

    assert provider.capabilities().external
    assert provider.name == "anthropic"


# ------------------------------------------------------------- outils (PR 38)
def _start(index: int, block: dict[str, object]) -> tuple[str, dict[str, object]]:
    return (
        "content_block_start",
        {"type": "content_block_start", "index": index, "content_block": block},
    )


def _json(index: int, partial: str) -> tuple[str, dict[str, object]]:
    return (
        "content_block_delta",
        {
            "type": "content_block_delta",
            "index": index,
            "delta": {"type": "input_json_delta", "partial_json": partial},
        },
    )


def _stop(index: int) -> tuple[str, dict[str, object]]:
    return ("content_block_stop", {"type": "content_block_stop", "index": index})


TOOL_STREAM = sse(
    (
        "message_start",
        {
            "type": "message_start",
            "message": {
                "id": "msg_2",
                "type": "message",
                "role": "assistant",
                "model": "claude-haiku-5-5",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 120, "output_tokens": 1},
            },
        },
    ),
    _start(0, {"type": "text", "text": ""}),
    (
        "content_block_delta",
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": "Je cherche."},
        },
    ),
    _stop(0),
    _start(
        1, {"type": "tool_use", "id": "toolu_A", "name": "assistant__search_memory", "input": {}}
    ),
    _json(1, '{"quest'),
    _json(1, 'ion": "mat'),
    _json(1, 'in"}'),
    _stop(1),
    _start(2, {"type": "tool_use", "id": "toolu_B", "name": "assistant__remember", "input": {}}),
    _json(2, '{"content": tronque'),
    _stop(2),
    (
        "message_delta",
        {
            "type": "message_delta",
            "delta": {"stop_reason": "tool_use", "stop_sequence": None},
            "usage": {"output_tokens": 30},
        },
    ),
    ("message_stop", {"type": "message_stop"}),
)

TOOLS_REQUEST = ChatRequest(
    system="Tu es Lorakus.",
    messages=[
        ChatMessage(role="user", content="Quand est-ce que je révise ?"),
        ChatMessage(
            role="assistant",
            content="Je regarde.",
            tool_uses=(
                ToolUse(
                    id="toolu_0", name="assistant__search_memory", input={"question": "réviser"}
                ),
            ),
        ),
        ChatMessage(
            role="user",
            tool_results=(ToolResult(tool_use_id="toolu_0", content='{"souvenirs": []}'),),
        ),
    ],
    tools=(
        ToolDefinition(
            name="assistant__search_memory",
            description="Cherche.",
            input_schema={"type": "object", "properties": {"question": {"type": "string"}}},
        ),
    ),
    tool_choice="none",
)


async def test_tool_calls_are_reassembled_from_json_fragments() -> None:
    provider, _ = make_provider(streaming(TOOL_STREAM))

    events = [e async for e in provider.chat_stream("claude-haiku-5-5", REQUEST)]

    assert events[0] == TextDelta("Je cherche.")
    assert events[1] == ToolUseEvent(
        ToolUse(id="toolu_A", name="assistant__search_memory", input={"question": "matin"})
    )
    # JSON illisible : appel sans argument, que la validation par schema refusera ensuite.
    assert events[2] == ToolUseEvent(ToolUse(id="toolu_B", name="assistant__remember", input={}))
    completion = events[-1]
    assert isinstance(completion, Completion) and completion.stop_reason == "tool_use"


async def test_tools_history_and_choice_are_sent_in_the_api_format() -> None:
    provider, seen = make_provider(streaming(HAPPY_STREAM))

    _ = [e async for e in provider.chat_stream("claude-haiku-5-5", TOOLS_REQUEST)]

    body = json.loads(seen[0].content)
    assert body["tools"] == [
        {
            "name": "assistant__search_memory",
            "description": "Cherche.",
            "input_schema": {"type": "object", "properties": {"question": {"type": "string"}}},
        }
    ]
    assert body["tool_choice"] == {"type": "none"}
    assert body["messages"][1] == {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "Je regarde."},
            {
                "type": "tool_use",
                "id": "toolu_0",
                "name": "assistant__search_memory",
                "input": {"question": "réviser"},
            },
        ],
    }
    assert body["messages"][2] == {
        "role": "user",
        "content": [
            {
                "type": "tool_result",
                "tool_use_id": "toolu_0",
                "content": '{"souvenirs": []}',
                "is_error": False,
            }
        ],
    }


async def test_reasoning_off_disables_thinking_and_auto_sends_nothing() -> None:
    provider, seen = make_provider(streaming(HAPPY_STREAM))
    quiet = REQUEST.model_copy(update={"reasoning": "off"})
    _ = [e async for e in provider.chat_stream("claude-haiku-5-5", quiet)]
    _ = [e async for e in provider.chat_stream("claude-haiku-5-5", REQUEST)]
    assert json.loads(seen[0].content)["thinking"] == {"type": "disabled"}
    assert "thinking" not in json.loads(seen[1].content)


async def test_no_tools_means_no_tool_fields() -> None:
    provider, seen = make_provider(streaming(HAPPY_STREAM))
    _ = [e async for e in provider.chat_stream("claude-haiku-5-5", REQUEST)]
    body = json.loads(seen[0].content)
    assert "tools" not in body and "tool_choice" not in body


# ---------------------------------------------------------- cache du prompt (ADR 0046)
CACHED = {"type": "ephemeral"}


async def _body(request: ChatRequest) -> dict[str, Any]:
    provider, seen = make_provider(streaming(HAPPY_STREAM))
    _ = [e async for e in provider.chat_stream("claude-haiku-5-5", request)]
    return json.loads(seen[0].content)


def _two_tools(**changes: Any) -> ChatRequest:
    second = ToolDefinition(name="z_last", description="Liste.", input_schema={"type": "object"})
    tools = (*TOOLS_REQUEST.tools, second)
    return TOOLS_REQUEST.model_copy(update={"tools": tools, "tool_choice": "auto", **changes})


async def test_the_cache_ends_after_the_tools_and_at_the_end_of_the_request() -> None:
    plain, cached = await _body(_two_tools()), await _body(_two_tools(cache=True))
    assert cached["tools"][-1].pop("cache_control") == CACHED
    assert cached.pop("cache_control") == CACHED
    # Rien d'autre ne change : memes outils, meme consigne, memes messages, dans le meme ordre.
    assert json.dumps(cached) == json.dumps(plain)
    assert "cache_control" not in json.dumps(plain)


async def test_the_last_turn_reads_the_tools_and_writes_nothing_more() -> None:
    body = await _body(_two_tools(cache=True, tool_choice="none"))
    assert body["tools"][-1]["cache_control"] == CACHED
    assert "cache_control" not in body
    assert json.dumps(body).count("cache_control") == 1


async def test_no_tools_means_no_cache() -> None:
    assert await _body(REQUEST.model_copy(update={"cache": True})) == await _body(REQUEST)


def _usage_stream(**usage: int) -> bytes:
    start = {"type": "message", "id": "m", "role": "assistant", "model": "x", "content": []}
    return sse(
        (
            "message_start",
            {"type": "message_start", "message": {**start, "usage": {**usage, "output_tokens": 1}}},
        ),
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 200},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    )


class _Ledger:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    async def month_cost(self, user_id: uuid.UUID) -> Decimal:
        return sum((r["cost_usd"] for r in self.rows), Decimal(0))

    async def record(self, user_id: uuid.UUID, **values: Any) -> None:
        self.rows.append(values)


async def test_cached_tokens_are_paid_recorded_and_count_towards_the_budget() -> None:
    """Du flux du fournisseur au journal d'usage, puis au plafond, avec les vrais prix."""
    usage = {
        "input_tokens": 10,
        "cache_read_input_tokens": 7_000,
        "cache_creation_input_tokens": 3_000,
    }
    provider, seen = make_provider(streaming(_usage_stream(**usage)))
    ledger = _Ledger()
    budget = Decimal("0.0011")
    router = ModelRouter(Catalog.load(), {"anthropic": provider}, ledger, monthly_budget_usd=budget)

    async def ask() -> list[Any]:
        stream = router.chat_stream(
            uuid.uuid4(), task="chat", data_class="personal", request=_two_tools(cache=True)
        )
        return [e async for e in stream]

    with capture_logs() as logs:
        await ask()
    [call] = [entry for entry in logs if entry["event"] == "ai_call"]
    assert (call["cache_read_tokens"], call["cache_write_tokens"]) == (7_000, 3_000)
    [row] = ledger.rows
    assert row["usage"] == Usage(
        input_tokens=10, output_tokens=200, cache_read_tokens=7_000, cache_write_tokens=3_000
    )
    # Haiku : 10 x 0,10 + 7 000 x 0,01 + 3 000 x 0,125 + 200 x 0,50, par million.
    assert row["cost_usd"] == Decimal("0.000546")
    await ask()
    await ask()  # 0,001092 $ : encore sous le plafond
    with pytest.raises(AIUnavailableError) as refused:
        await ask()
    assert refused.value.reason == "budget"
    assert len(seen) == 3
