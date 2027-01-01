"""Mandataire de « Mon Claude » : ne laisse passer que l'API d'Anthropic (ADR 0047).

Seul service qui relie la passerelle a Internet. Il n'admet que CONNECT vers api.anthropic.com:443 :
le contenu reste chiffre de bout en bout, il ne voit ni le jeton ni les messages.

Chaque argument admet une adresse de plus. Seul le mandataire de la connexion en recoit une, le
temps de creer un jeton (compose.claude.yml).
"""

import asyncio
import contextlib
import sys
from collections.abc import Collection
from typing import Final

ALLOWED: Final = "api.anthropic.com:443"
PORT: Final = 3128
HEAD_S: Final = 10.0
IDLE_S: Final = 300.0
MAX_CLIENTS: Final = 32


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError, TimeoutError):
        while data := await asyncio.wait_for(reader.read(65536), IDLE_S):
            writer.write(data)
            await writer.drain()
    writer.close()


class Proxy:
    def __init__(self, allowed: Collection[str] = (ALLOWED,)) -> None:
        self._allowed = frozenset(allowed)
        self._clients = 0

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._clients += 1
        try:
            await self._serve(reader, writer)
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            self._clients -= 1
            writer.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_S)
        verb, target, *_ = [*head.decode("latin-1").split(" ", 2), "", ""]
        if verb != "CONNECT" or target not in self._allowed or self._clients > MAX_CLIENTS:
            # repr : une adresse ne peut pas ecrire une fausse ligne dans le journal.
            print("refuse", repr(verb[:10]), repr(target[:80]), file=sys.stderr, flush=True)
            writer.write(b"HTTP/1.1 403 Forbidden\r\ncontent-length: 0\r\n\r\n")
            await writer.drain()
            return
        host, _, port = target.rpartition(":")
        try:
            up_reader, up_writer = await asyncio.wait_for(
                asyncio.open_connection(host, int(port)), HEAD_S
            )
        except (OSError, TimeoutError):
            print("injoignable", file=sys.stderr, flush=True)
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\ncontent-length: 0\r\n\r\n")
            await writer.drain()
            return
        writer.write(b"HTTP/1.1 200 OK\r\n\r\n")
        await writer.drain()
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))


async def main(extra: Collection[str] = ()) -> None:
    proxy = Proxy((ALLOWED, *extra))
    server = await asyncio.start_server(proxy.serve, "0.0.0.0", PORT)  # noqa: S104
    await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
