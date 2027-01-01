"""Le chemin entier, sans compte : boucle du chat, routeur, adaptateur, passerelle HTTP, vrai Claude
Code, faux serveur Anthropic."""

# ruff: noqa: S101

import json
import threading
import time
import uuid
from collections.abc import Iterator
from decimal import Decimal
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from typing import Any
from unicodedata import normalize

import anyio
import gateway as module
import pytest
from fake_api import FakeApi
from test_reply_behaviour import CASES, build_request

from lorakus.ai.catalog import Catalog
from lorakus.ai.port import (
    ChatMessage,
    ChatRequest,
    Completion,
    TextDelta,
    ToolDefinition,
    ToolResult,
    ToolUseEvent,
)
from lorakus.ai.providers.claude_code import DATA_RULE, ENVIRONMENT_RULE, ClaudeCodeProvider
from lorakus.ai.router import AIInterruptedError, AIUnavailableError, ModelRouter
from lorakus.ai.testing import FakeProvider
from lorakus.core.tools.spec import MAX_RESULT_CHARS

pytestmark = pytest.mark.anyio

MODEL = "claude-haiku-5-5"
LONGEST_RESULT = "NOTE-FAITE… ½ <b>".ljust(MAX_RESULT_CHARS, "é")
ROUTING = """
[providers.claude_code]
max_data_class = "personal"
[providers.fake]
max_data_class = "sensitive"
[tasks.chat]
chain = ["claude_code:claude-haiku-5-5", "fake:echo"]
max_input_tokens = 50000
max_output_tokens = 8192
"""
NOTE = ToolDefinition(
    name="assistant__remember",
    description="Note.",
    input_schema={"type": "object", "properties": {"texte": {"type": "string"}}},
)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def server(gateway: module.Gateway) -> Iterator[ThreadingHTTPServer]:
    instance = ThreadingHTTPServer(("127.0.0.1", 0), module.handler(gateway, "essai"))
    instance.daemon_threads = True
    threading.Thread(target=instance.serve_forever, daemon=True).start()
    yield instance
    instance.shutdown()
    instance.server_close()


@pytest.fixture
def provider(server: ThreadingHTTPServer) -> ClaudeCodeProvider:
    return ClaudeCodeProvider(f"http://127.0.0.1:{server.server_port}")


def request(*messages: ChatMessage, **changes: Any) -> ChatRequest:
    return ChatRequest(
        system="Tu es Lorakus.",
        messages=list(messages) or [ChatMessage(role="user", content="Retiens ceci")],
        tools=(NOTE,),
        **changes,
    )


async def test_a_tool_then_its_answer(
    provider: ClaudeCodeProvider, api: FakeApi, spawned: list[dict[str, Any]]
) -> None:
    api.mode = "tools"
    first = [e async for e in provider.chat_stream(MODEL, request())]
    [asked] = [e.tool_use for e in first if isinstance(e, ToolUseEvent)]
    assert (asked.name, asked.input) == ("assistant__remember", {"texte": "essai 1"})

    history = [
        ChatMessage(role="user", content="Retiens ceci"),
        ChatMessage(role="assistant", tool_uses=(asked,)),
        ChatMessage(
            role="user", tool_results=(ToolResult(tool_use_id=asked.id, content=LONGEST_RESULT),)
        ),
    ]
    second = [e async for e in provider.chat_stream(MODEL, request(*history))]
    assert "".join(e.text for e in second if isinstance(e, TextDelta)) == "Bonjour a toi. "
    assert isinstance(second[-1], Completion)
    assert second[-1].usage.output_tokens == 20
    assert len(spawned) == 1
    # Dans le processus garde, le resultat est un vrai tool_result, pas un texte de l'utilisateur.
    assert DATA_RULE not in json.dumps(api.requests[1]["body"], ensure_ascii=False)
    [block] = [b for b in api.requests[1]["body"]["messages"][-1]["content"] if "tool_use_id" in b]
    # Entier : au-dela de 50 000 caracteres, Claude Code le remplacerait par un nom de fichier.
    assert block["content"] == [{"type": "text", "text": LONGEST_RESULT}]
    system = json.dumps(api.requests[0]["body"]["system"], ensure_ascii=False)
    assert json.dumps(ENVIRONMENT_RULE, ensure_ascii=False)[1:-1] in system


async def test_the_next_call_may_come_before_the_gateway_has_settled(
    provider: ClaudeCodeProvider,
    api: FakeApi,
    spawned: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lorakus repond a un outil des qu'il lit la fin du tour : jamais « occupe »."""
    monkeypatch.setattr(module, "log", lambda *_, **__: time.sleep(0.3))
    api.mode = "tools"
    first = [e async for e in provider.chat_stream(MODEL, request())]
    [asked] = [e.tool_use for e in first if isinstance(e, ToolUseEvent)]
    result = ToolResult(tool_use_id=asked.id, content="fait")
    answer = request(ChatMessage(role="user", tool_results=(result,)))
    assert isinstance([e async for e in provider.chat_stream(MODEL, answer)][-1], Completion)
    assert len(spawned) == 1
    assert isinstance([e async for e in provider.chat_stream(MODEL, request())][-1], Completion)


async def test_a_lost_process_changes_nothing_for_the_loop(
    provider: ClaudeCodeProvider, api: FakeApi, gateway: module.Gateway
) -> None:
    api.mode = "tools"
    first = [e async for e in provider.chat_stream(MODEL, request())]
    [asked] = [e.tool_use for e in first if isinstance(e, ToolUseEvent)]
    gateway.close()
    api.mode = "ok"
    result = ToolResult(tool_use_id=asked.id, content="NOTE-FAITE")
    again = request(
        ChatMessage(role="user", content="Retiens ceci"),
        ChatMessage(role="assistant", tool_uses=(asked,)),
        ChatMessage(role="user", tool_results=(result,)),
    )
    second = [e async for e in provider.chat_stream(MODEL, again)]
    assert isinstance(second[-1], Completion)
    sent = json.dumps(api.requests[-1]["body"]["messages"], ensure_ascii=False)
    assert sent.index(DATA_RULE) < sent.index("NOTE-FAITE")


class _Ledger:
    async def month_cost(self, user_id: uuid.UUID) -> Decimal:
        return Decimal(0)

    async def record(self, user_id: uuid.UUID, **values: Any) -> None:
        assert values["cost_usd"] == 0


def _router(provider: ClaudeCodeProvider, *, backup: bool) -> ModelRouter:
    prices = '[models."claude_code:claude-haiku-5-5"]\n' + (
        'source="x"\ninput="0"\noutput="0"\ncache_read="0"\ncache_write="0"\n'
    )
    prices = (
        "checked_on = 2027-01-01\n"
        + prices
        + prices.replace("claude_code:claude-haiku-5-5", "fake:echo")
    )
    fallback = {"fake": FakeProvider(replies=["Par la cle."])} if backup else {}
    return ModelRouter(
        Catalog.from_toml(ROUTING, prices),
        {"claude_code": provider, **fallback},
        _Ledger(),
        monthly_budget_usd=Decimal(3),
    )


async def _ask(router: ModelRouter) -> list[Any]:
    stream = router.chat_stream(uuid.uuid4(), task="chat", data_class="personal", request=request())
    return [e async for e in stream]


@pytest.mark.parametrize("mode", ["401", "429", "529"])
async def test_a_failure_before_the_first_word_moves_to_the_next_target(
    provider: ClaudeCodeProvider, api: FakeApi, mode: str
) -> None:
    api.mode = mode
    assert (await _ask(_router(provider, backup=True)))[-1].provider == "fake"
    with pytest.raises(AIUnavailableError):
        await _ask(_router(provider, backup=False))


async def test_a_cut_after_the_first_word_is_an_interrupted_answer(
    provider: ClaudeCodeProvider, api: FakeApi
) -> None:
    api.mode = "cut"
    with pytest.raises(AIInterruptedError):
        await _ask(_router(provider, backup=True))


async def test_leaving_the_page_stops_claude_code(
    provider: ClaudeCodeProvider, api: FakeApi, spawned: list[dict[str, Any]]
) -> None:
    api.mode = "silent"
    with anyio.move_on_after(2):
        async for _ in provider.chat_stream(MODEL, request()):
            pass
    deadline = time.monotonic() + 5
    while spawned[0]["process"].poll() is None and time.monotonic() < deadline:  # noqa: ASYNC110
        await anyio.sleep(0.05)
    assert spawned[0]["process"].poll() is not None


@pytest.mark.parametrize(
    ("method", "path", "body", "status"),
    [
        ("GET", "/health", b"", 200),
        ("GET", "/", b"", 404),
        ("POST", "/v1/autre", b"{}", 404),
        ("POST", "/v1/turn", b"{", 422),
        ("POST", "/v1/turn", b"[]", 422),
        ("POST", "/v1/turn", b'{"model": 1}', 422),
    ],
)
def test_the_gateway_reads_nothing_else(
    server: ThreadingHTTPServer, method: str, path: str, body: bytes, status: int
) -> None:
    client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    client.request(method, path, body)
    assert client.getresponse().status == status


def test_a_huge_request_is_refused_unread(server: ThreadingHTTPServer) -> None:
    client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    client.putrequest("POST", "/v1/turn")
    client.putheader("content-length", str(module.MAX_BODY + 1))
    client.endheaders()
    assert client.getresponse().status == 413


async def test_every_message_of_the_bench_goes_through(
    provider: ClaudeCodeProvider, api: FakeApi
) -> None:
    """Le banc des reponses (backend/tests/evals) : chaque consigne et chaque definition d'outil
    arrivent entieres chez Anthropic. Le faux serveur ne juge pas les reponses."""
    for case in CASES:
        asked = build_request(case)
        api.requests.clear()
        events = [e async for e in provider.chat_stream(MODEL, asked)]
        assert isinstance(events[-1], Completion), case["id"]
        [sent] = [r["body"] for r in api.requests]
        tools = {t["name"]: (t["description"], t["input_schema"]) for t in sent["tools"]}
        # Claude Code normalise les descriptions (NFKC) : « … » devient « ... ».
        assert tools == {
            f"mcp__lorakus__{t.name}": (normalize("NFKC", t.description), dict(t.input_schema))
            for t in asked.tools
        }, case["id"]
        system = "".join(block["text"] for block in sent["system"])
        assert asked.system + ENVIRONMENT_RULE in system, case["id"]
