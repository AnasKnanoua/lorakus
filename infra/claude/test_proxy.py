"""Le mandataire n'admet qu'une adresse. Ici, un serveur local joue api.anthropic.com."""

# ruff: noqa: S101

import asyncio
from pathlib import Path
from typing import Any

import proxy
import pytest
import yaml

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def _through(head: bytes, body: bytes = b"") -> tuple[bytes, list[bytes]]:
    received: list[bytes] = []

    async def echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        received.append(await reader.read(100))
        writer.write(b"reponse")
        writer.close()

    target = await asyncio.start_server(echo, "127.0.0.1", 0)
    port = target.sockets[0].getsockname()[1]
    gate = await asyncio.start_server(proxy.Proxy([f"127.0.0.1:{port}"]).serve, "127.0.0.1", 0)
    reader, writer = await asyncio.open_connection(*gate.sockets[0].getsockname())
    writer.write(head.replace(b"ADMIS", f"127.0.0.1:{port}".encode()) + b"\r\n\r\n")
    answer = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
    if b" 200 " in answer:
        writer.write(body)
        answer += await asyncio.wait_for(reader.read(), 5)
    writer.close()
    gate.close()
    target.close()
    return answer, received


async def test_the_allowed_address_passes_untouched() -> None:
    answer, received = await _through(b"CONNECT ADMIS HTTP/1.1", b"octets chiffres")
    assert answer.startswith(b"HTTP/1.1 200") and answer.endswith(b"reponse")
    assert received == [b"octets chiffres"]


@pytest.mark.parametrize(
    "head",
    [
        b"CONNECT claude.ai:443 HTTP/1.1",
        b"CONNECT ADMIS.exemple.com HTTP/1.1",
        b"CONNECT ADMIS@exemple.com:443 HTTP/1.1",
        b"CONNECT 127.0.0.1:1 HTTP/1.1",
        b"GET http://ADMIS/ HTTP/1.1",
        b"POST ADMIS HTTP/1.1",
        b"n'importe quoi",
    ],
)
async def test_everything_else_is_refused(head: bytes) -> None:
    answer, received = await _through(head)
    assert answer.startswith(b"HTTP/1.1 403")
    assert received == []


async def test_a_refused_address_cannot_write_a_line_in_the_log(
    capsys: pytest.CaptureFixture[str],
) -> None:
    await _through(b"CONNECT a\nfausse-ligne:443 HTTP/1.1")
    assert len(capsys.readouterr().err.splitlines()) == 1


def test_the_only_address_is_anthropics_api() -> None:
    assert proxy.ALLOWED == "api.anthropic.com:443"


def test_only_the_login_admits_one_more_address() -> None:
    compose: dict[str, Any] = yaml.safe_load(
        (Path(__file__).parents[2] / "compose.claude.yml").read_text()
    )
    commands = {
        name: service["command"]
        for name, service in compose["services"].items()
        if "/app/proxy.py" in service.get("command", [])
    }
    assert commands == {
        "claude-proxy": ["python", "/app/proxy.py"],
        "claude-login-proxy": ["python", "/app/proxy.py", "platform.claude.com:443"],
    }
    # Et la passerelle ne parle qu'au mandataire permanent.
    assert "login" not in compose["services"]["claude"]["networks"]
