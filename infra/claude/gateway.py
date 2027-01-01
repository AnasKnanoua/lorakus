"""Passerelle de « Mon Claude » : un message du chat devient un processus Claude Code (ADR 0047).

POST /v1/turn recoit la consigne, les outils et le message, et rend des lignes JSON :
  {"type": "text", "text": ...}, {"type": "tool", "id", "name", "input"}, {"type": "limit", ...},
  puis {"type": "end", "stop_reason", "usage"} ou {"type": "error", "kind", "detail"}.
Une reponse sans `end` ni `error` a ete coupee.

La boucle de Lorakus decide de tout. Quand Claude Code appelle un outil, l'appel ATTEND ici ; la
ligne `tool` part a Lorakus, et la reponse de l'outil arrive avec la requete suivante (`results`).
Si le processus n'est plus la, la requete suivante repart de `prompt`, qui contient toute la
conversation.

Un seul processus a la fois. Rien n'est garde : dossier personnel neuf, efface ensuite. Aucun
contenu de conversation ni jeton dans le journal.
"""

import contextlib
import json
import os
import queue
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Final

import lock

PORT: Final = 8080
MAX_BODY: Final = 2_000_000
# Sans rien recevoir de Claude Code pendant ce temps : en panne.
SILENCE_S: Final = 30.0
# Un tour entier, quoi qu'il arrive.
TURN_S: Final = 120.0
# Un outil dont Lorakus ne rend pas le resultat (page fermee) : on arrete le processus.
WAIT_S: Final = 120.0
# Lorakus enchaine des qu'il lit `end`, ou apres une page fermee : le tour d'avant se range encore.
SETTLE_S: Final = 2.0
# Des echecs plus vieux ne disent plus rien d'aujourd'hui : /health les oublie.
FORGET_S: Final = 3600.0
# L'usage de l'abonnement arrive juste apres la fin de la reponse (mesure : moins de 10 ms).
USAGE_S: Final = 1.0

KINDS: Final = {
    "rate_limit": "rate_limited",
    "billing_error": "rate_limited",
    "authentication_failed": "misconfigured",
    "oauth_org_not_allowed": "misconfigured",
    "account_on_hold": "misconfigured",
    "invalid_request": "rejected",
    "model_not_found": "rejected",
}


def log(event: str, **fields: object) -> None:
    print(json.dumps({"event": event, **fields}), file=sys.stderr, flush=True)


class TurnError(Exception):
    def __init__(self, kind: str, detail: str) -> None:
        super().__init__(detail)
        self.kind, self.detail = kind, detail


class Gone(Exception):  # noqa: N818
    """Lorakus a ferme la connexion."""


class Tools:
    """Serveur MCP local (127.0.0.1) : nos outils, dont chaque appel attend son resultat."""

    def __init__(self, tools: list[dict[str, Any]]) -> None:
        self._tools = tools
        self._results: dict[str, dict[str, Any]] = {}
        self._closed = False
        self._ready = threading.Condition()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: object) -> None:
                pass

            def _send(self, status: int, body: bytes = b"") -> None:
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                self._send(405)

            def do_DELETE(self) -> None:
                self._send(405)

            def do_POST(self) -> None:
                call = json.loads(self.rfile.read(int(self.headers["content-length"])))
                if "id" not in call:
                    self._send(202)
                    return
                answer = owner.answer(call["method"], call.get("params") or {})
                body = {"jsonrpc": "2.0", "id": call["id"], "result": answer}
                with contextlib.suppress(OSError):
                    self._send(200, json.dumps(body).encode())

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        # Intervalle court : c'est aussi le temps que prend son arret, a la fin de chaque message.
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()
        url = f"http://127.0.0.1:{self._server.server_port}/mcp"
        self.config = json.dumps({"mcpServers": {"lorakus": {"type": "http", "url": url}}})

    def answer(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            return {
                "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "lorakus", "version": "1"},
            }
        if method == "tools/list":
            return {"tools": self._tools}
        if method == "tools/call":
            return self._wait((params.get("_meta") or {}).get("claudecode/toolUseId", ""))
        return {}

    def _wait(self, call_id: str) -> dict[str, Any]:
        with self._ready:
            self._ready.wait_for(lambda: self._closed or call_id in self._results)
            result = self._results.pop(call_id, {"content": "interrompu", "is_error": True})
        return {
            "content": [{"type": "text", "text": result["content"]}],
            "isError": result["is_error"],
        }

    def give(self, results: list[dict[str, Any]]) -> None:
        with self._ready:
            self._results.update({r["id"]: r for r in results})
            self._ready.notify_all()

    def unread(self) -> bool:
        """Vrai si un resultat donne n'a ete demande par aucun appel."""
        with self._ready:
            return bool(self._results)

    def close(self) -> None:
        with self._ready:
            self._closed = True
            self._ready.notify_all()
        self._server.shutdown()
        self._server.server_close()


class Process:
    """Un Claude Code lance pour un message, avec son dossier personnel jetable."""

    def __init__(self, turn: Mapping[str, Any], *, binary: str, token: str) -> None:
        self.waiting: frozenset[str] = frozenset()
        self._turn = turn
        self._announced = False  # Claude Code a dit ce qu'il a charge, et c'est ce qu'on attend
        self._events: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._home = tempfile.mkdtemp(prefix="claude-")
        self._tools = Tools(turn["tools"])
        try:
            self._process = self._launch(turn, binary=binary, token=token)
        except OSError:
            # Rien ne reste d'un lancement rate : la consigne contient des souvenirs.
            self._clean()
            raise TurnError("unavailable", "lancement") from None
        threading.Thread(target=self._read, daemon=True).start()
        # Dans un fil : si Claude Code ne lit pas, les delais de `play` s'appliquent quand meme.
        threading.Thread(target=self._write, args=(turn["prompt"],), daemon=True).start()

    def _launch(
        self, turn: Mapping[str, Any], *, binary: str, token: str
    ) -> "subprocess.Popen[bytes]":
        system = Path(self._home) / "system.txt"
        # Un fichier, pas un argument : la consigne contient des souvenirs, et la liste des
        # processus du serveur montrerait les arguments.
        system.write_text(turn["system"], "utf-8")
        network = {k: os.environ[k] for k in ("HTTPS_PROXY", "NO_PROXY") if k in os.environ}
        # Aucun `--effort` : Claude Code envoie alors `medium` (teste). Avec `low`, une consigne
        # cachee dans un souvenir a ete suivie (ADR 0047, mesure du 2027-01-01).
        return subprocess.Popen(  # noqa: S603
            [
                binary,
                *lock.ARGUMENTS,
                *("--model", turn["model"]),
                *("--system-prompt-file", str(system)),
                *("--mcp-config", self._tools.config),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=self._home,
            start_new_session=True,  # arrete avec tout ce qu'il aurait lance
            env=lock.process_environment(
                home=self._home,
                token=token,
                max_output_tokens=turn["max_output_tokens"],
                network=network,
            ),
        )

    def _write(self, prompt: str) -> None:
        message = {
            "type": "user",
            "message": {"role": "user", "content": prompt},
            "parent_tool_use_id": None,
        }
        assert self._process.stdin is not None  # noqa: S101 (pour le verificateur de types)
        with contextlib.suppress(OSError):  # mort au lancement : vu par la fin de sa sortie
            self._process.stdin.write(json.dumps(message).encode() + b"\n")
            self._process.stdin.flush()

    def _read(self) -> None:
        assert self._process.stdout is not None  # noqa: S101 (pour le verificateur de types)
        for line in self._process.stdout:
            with contextlib.suppress(ValueError):
                event = json.loads(line)
                if isinstance(event, dict):
                    self._events.put(event)
        self._events.put(None)

    def give(self, results: list[dict[str, Any]]) -> None:
        self._tools.give(results)

    def _next(self, client_gone: Callable[[], bool], deadline: float) -> dict[str, Any]:
        silent_at = time.monotonic() + SILENCE_S
        while True:
            if client_gone():
                raise Gone
            left = min(silent_at, deadline) - time.monotonic()
            if left <= 0:
                raise TurnError("unavailable", "silence")
            try:
                event = self._events.get(timeout=min(left, 0.5))
            except queue.Empty:
                continue
            if event is None:
                raise TurnError("unavailable", "processus termine")
            return event

    def play(self, send: Callable[[dict[str, Any]], None], client_gone: Callable[[], bool]) -> None:
        """Un appel au modele, jusqu'a sa fin. Remplit `waiting` si des outils attendent.

        Sur une connexion coupee, Claude Code ferme lui-meme les blocs et le message. Seule la
        raison de fin (`message_delta`) vient d'Anthropic : sans elle, la reponse est coupee. Les
        outils ne partent qu'apres elle : les arguments d'un appel coupe ont l'air complets.
        """
        deadline = time.monotonic() + TURN_S
        usage: dict[str, Any] = {}
        partial: dict[int, tuple[str, str, list[str]]] = {}
        calls: list[dict[str, Any]] = []
        stop = ""
        while True:
            event = self._next(client_gone, deadline)
            kind = event.get("type")
            if kind == "system" and event.get("subtype") == "init":
                names = [t["name"] for t in self._turn["tools"]]
                wrong = lock.unexpected(event, model=self._turn["model"], tools=names)
                if wrong:
                    raise TurnError("locked", "verrou : " + ", ".join(wrong))
                self._announced = True
            elif kind == "rate_limit_event":
                self._limit(event.get("rate_limit_info") or {}, send)
            elif kind == "assistant" and event.get("error"):
                error = str(event["error"])
                raise TurnError(KINDS.get(error, "unavailable"), error)
            elif kind == "result":
                # Fini sans passer par message_stop : erreur, ou garde-fou des tours atteint.
                raise TurnError("unavailable", str(event.get("subtype")))
            if kind != "stream_event":
                continue
            if not self._announced:
                raise TurnError("locked", "verrou : aucune annonce")
            part = event["event"]
            name = part["type"]
            if name == "message_start":
                if self._tools.unread():
                    # Claude Code a repondu lui-meme a un appel que Lorakus a execute : le modele
                    # le redemanderait, et l'outil agirait deux fois.
                    raise TurnError("unavailable", "resultat jamais demande")
                usage = dict(part["message"]["usage"])
            elif name == "content_block_start" and part["content_block"]["type"] == "tool_use":
                block = part["content_block"]
                if not block["name"].startswith(lock.PREFIX):
                    raise TurnError("unavailable", "outil inconnu de Lorakus")
                partial[part["index"]] = (block["id"], block["name"], [])
            elif name == "content_block_delta":
                delta = part["delta"]
                if delta["type"] == "text_delta" and delta["text"]:
                    send({"type": "text", "text": delta["text"]})
                elif delta["type"] == "input_json_delta" and part["index"] in partial:
                    partial[part["index"]][2].append(delta["partial_json"])
            elif name == "content_block_stop" and part["index"] in partial:
                call_id, tool, chunks = partial.pop(part["index"])
                calls.append(
                    {
                        "type": "tool",
                        "id": call_id,
                        "name": tool.removeprefix(lock.PREFIX),
                        "input": "".join(chunks),
                    }
                )
            elif name == "message_delta":
                usage.update({k: v for k, v in part["usage"].items() if v is not None})
                stop = part["delta"].get("stop_reason") or stop
            elif name == "message_stop":
                if not stop:
                    raise TurnError("unavailable", "reponse coupee")
                for call in calls:
                    send(call)
                # Coupee par la limite de jetons, Claude Code repond lui-meme aux appels et continue
                # seul : rien a garder, la suite repartira de toute la conversation.
                if stop == "tool_use":
                    self.waiting = frozenset(call["id"] for call in calls)
                elif not calls:
                    self._usage(send)
                send({"type": "end", "stop_reason": stop, "usage": usage})
                return

    def _usage(self, send: Callable[[dict[str, Any]], None]) -> None:
        """Apres une reponse finie : l'usage de l'abonnement, sans rien changer a la reponse."""
        deadline = time.monotonic() + USAGE_S
        with contextlib.suppress(queue.Empty):
            while (left := deadline - time.monotonic()) > 0:
                event = self._events.get(timeout=left)
                if event is None or event.get("type") == "result":
                    return
                if event.get("type") == "rate_limit_event":
                    with contextlib.suppress(TurnError):  # deja paye : `overage` le dit
                        self._limit(event.get("rate_limit_info") or {}, send)

    @staticmethod
    def _limit(info: dict[str, Any], send: Callable[[dict[str, Any]], None]) -> None:
        windows = {
            name: {"used": w.get("utilization"), "resets_at": w.get("resetsAt")}
            for name, w in (info.get("unifiedWindows") or {}).items()
        }
        send(
            {
                "type": "limit",
                "status": info.get("status"),
                "resets_at": info.get("resetsAt"),
                "overage": bool(info.get("isUsingOverage")),
                "windows": windows,
            }
        )
        if info.get("isUsingOverage"):
            raise TurnError("rate_limited", "usage supplementaire payant")

    def close(self) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self._process.pid, signal.SIGKILL)
        self._process.wait()
        self._clean()

    def _clean(self) -> None:
        self._tools.close()
        shutil.rmtree(self._home, ignore_errors=True)


class Gateway:
    def __init__(
        self, *, binary: str, token_file: str, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._binary, self._token_file, self._clock = binary, token_file, clock
        self._refused_since: float | None = None  # date du jeton qu'Anthropic a refuse
        self._failures = 0  # pannes de suite
        self._failed_at = 0.0
        self._busy = threading.Lock()  # une reponse s'ecrit
        self._guard = threading.Lock()  # protege _process et _timer
        self._process: Process | None = None
        self._timer: threading.Timer | None = None

    def _token(self) -> str:
        """Relu a chaque lancement : un jeton remplace sert sans redemarrage."""
        try:
            token = Path(self._token_file).read_text("utf-8").strip()
        except OSError:
            token = ""
        if not token:
            raise TurnError("misconfigured", "aucun jeton")
        return token

    def _token_since(self) -> float | None:
        """Quand le jeton a ete saisi : la date de son fichier. Rien sans jeton."""
        try:
            return Path(self._token_file).stat().st_mtime
        except OSError:
            return None

    def _learn(self, kind: str) -> None:
        """Ce que ce message dit de l'etat, pour la surveillance. Une limite atteinte est normale :
        Anthropic a repondu. « Occupe » et une page fermee ne disent rien."""
        if kind == "gone":
            return
        self._refused_since = self._token_since() if kind == "misconfigured" else None
        if kind in ("ok", "rate_limited", "misconfigured"):
            self._failures = 0
        else:
            self._failures += 1
            self._failed_at = self._clock()

    def health(self) -> dict[str, Any]:
        """Lu par l'API pour ses alertes (ni jeton, ni contenu, ni appel a Anthropic)."""
        since = self._token_since()
        recent = self._clock() - self._failed_at < FORGET_S
        return {
            "token_since": since,
            # Un jeton remplace n'est plus celui qui a ete refuse.
            "token_refused": since is not None and since == self._refused_since,
            "failures": self._failures if recent else 0,
        }

    def _drop(self, expired: Process | None = None) -> None:
        """Arrete le processus. `expired` : la minuterie ne tue que s'il attend toujours."""
        with self._guard:
            process = self._process
            if process is None or (
                expired is not None and (process is not expired or not process.waiting)
            ):
                return
            self._process = None
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
        process.close()

    def _take(self, results: list[dict[str, Any]]) -> Process | None:
        """Le processus qui attend exactement ces resultats, sinon aucun."""
        with self._guard:
            process = self._process
            if process is None or not results:
                return None
            if process.waiting != {r["id"] for r in results}:
                return None
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            process.waiting = frozenset()
            return process

    def turn(
        self,
        turn: dict[str, Any],
        send: Callable[[dict[str, Any]], None],
        client_gone: Callable[[], bool],
    ) -> None:
        if not self._busy.acquire(timeout=SETTLE_S):
            # Passager : jamais confondu avec la limite de l'abonnement ni avec une panne.
            send({"type": "error", "kind": "busy", "detail": "occupe"})
            return
        keep = False
        started = time.monotonic()
        outcome = "ok"
        try:
            process = self._take(turn["results"])
            resumed = process is not None
            if process is None:
                self._drop()  # un nouveau message remplace un processus qui attendait encore
                process = Process(turn, binary=self._binary, token=self._token())
                with self._guard:
                    self._process = process
            else:
                process.give(turn["results"])
            process.play(send, client_gone)
            keep = bool(process.waiting) and not turn["last"]
            if keep:
                with self._guard:
                    self._timer = threading.Timer(WAIT_S, self._drop, (process,))
                    self._timer.daemon = True
                    self._timer.start()
            log("turn", resumed=resumed, kept=keep, ms=int((time.monotonic() - started) * 1000))
        except TurnError as error:
            outcome = error.kind
            log("turn_failed", kind=error.kind, detail=error.detail)
            with contextlib.suppress(OSError):
                send({"type": "error", "kind": error.kind, "detail": error.detail})
        except (Gone, OSError) as error:
            outcome = "gone"
            log("turn_dropped", reason=type(error).__name__)
        finally:
            if not keep or outcome != "ok":
                self._drop()
            self._learn(outcome)
            self._busy.release()

    def close(self) -> None:
        self._drop()


REQUIRED: Final[dict[str, type]] = {
    "model": str,
    "system": str,
    "prompt": str,
    "max_output_tokens": int,
    "tools": list,
    "results": list,
    "last": bool,
}


def _closed(connection: socket.socket) -> bool:
    """Vrai si Lorakus a ferme : sa requete est lue en entier, il n'a plus rien a envoyer."""
    try:
        readable, _, _ = select.select([connection], [], [], 0)
        return bool(readable) and connection.recv(1, socket.MSG_PEEK) == b""
    except OSError:
        return True


def handler(gateway: Gateway, version: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, format: str, *args: object) -> None:
            pass

        def _json(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._json(200, {"claude": version, **gateway.health()})
            else:
                self._json(404, {"detail": "inconnu"})

        def do_POST(self) -> None:
            length = self.headers.get("content-length", "")
            if self.path != "/v1/turn":
                self._json(404, {"detail": "inconnu"})
                return
            if not length.isdigit() or int(length) > MAX_BODY:
                self._json(413, {"detail": "trop long"})
                return
            try:
                turn = json.loads(self.rfile.read(int(length)))
            except ValueError:
                turn = None
            if not isinstance(turn, dict) or any(
                not isinstance(turn.get(key), kind) for key, kind in REQUIRED.items()
            ):
                self._json(422, {"detail": "requete illisible"})
                return
            self.send_response(200)
            self.send_header("content-type", "application/x-ndjson")
            self.end_headers()

            def send(line: dict[str, Any]) -> None:
                self.wfile.write(json.dumps(line).encode() + b"\n")
                self.wfile.flush()

            gateway.turn(turn, send, lambda: _closed(self.connection))

    return Handler


def main() -> None:
    wrong = lock.forbidden(os.environ)
    if wrong:
        log("refused_to_start", variables=wrong)
        raise SystemExit(1)
    binary = os.environ.get("CLAUDE_BINARY", "/opt/claude/claude")
    token_file = os.environ.get("CLAUDE_TOKEN_FILE", "/run/claude/token")
    with tempfile.TemporaryDirectory() as home:
        version = subprocess.run(  # noqa: S603
            [binary, "--version"],
            env={**lock.ENVIRONMENT, "HOME": home},
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        ).stdout.split(" ")[0]
    gateway = Gateway(binary=binary, token_file=token_file)
    log("started", claude=version)
    server = ThreadingHTTPServer(("0.0.0.0", PORT), handler(gateway, version))  # noqa: S104
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
