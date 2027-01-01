"""Faux serveur Anthropic des tests : enregistre les requetes, joue une panne choisie.

Jamais la valeur de l'en-tete d'acces : seulement son genre.
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

ERRORS = {
    "401": (401, "authentication_error", "OAuth token has expired."),
    "402": (402, "billing_error", "Your credit balance is too low."),
    "403": (403, "permission_error", "OAuth token has been revoked."),
    "429": (429, "rate_limit_error", "This request would exceed your account's rate limit."),
    "500": (500, "api_error", "Internal server error"),
    "529": (529, "overloaded_error", "Overloaded"),
}


class FakeApi:
    """`mode` : ok, tools, two, two_cut, loop, builtin, cut, cut_tool, silent, empty, max_tokens,
    refusal, overage ou le code d'une erreur."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self.mode = "ok"
        self.requests: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._server = ThreadingHTTPServer((host, port), self._handler())
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                pass

            def _error(self, status: int, kind: str, message: str, **headers: str) -> None:
                body = json.dumps(
                    {"type": "error", "error": {"type": kind, "message": message}}
                ).encode()
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name.replace("_", "-"), value)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                self._error(404, "not_found_error", "absent")

            def _event(self, kind: str, **fields: Any) -> None:
                data = json.dumps({"type": kind, **fields})
                self.wfile.write(f"event: {kind}\ndata: {data}\n\n".encode())
                self.wfile.flush()

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get("content-length", 0)))
                body = json.loads(raw)
                headers = {k.lower(): v for k, v in self.headers.items()}
                with api._lock:
                    api.requests.append(
                        {
                            "path": self.path,
                            "body": body,
                            "key": "x-api-key" in headers,
                            "bearer": headers.get("authorization", "").startswith("Bearer "),
                            "at": time.time(),
                        }
                    )
                    number = len(api.requests)
                if not self.path.startswith("/v1/messages") or "count_tokens" in self.path:
                    self._error(404, "not_found_error", "absent")
                    return
                self._play(api.mode, body, number)

            def _play(self, mode: str, body: dict[str, Any], number: int) -> None:
                reset = str(int(time.time()) + 9000)
                if mode in ERRORS:
                    limits = {
                        "anthropic_ratelimit_unified_status": "rejected",
                        "anthropic_ratelimit_unified_reset": reset,
                        "anthropic_ratelimit_unified_representative_claim": "five_hour",
                        "anthropic_ratelimit_unified_overage_status": "rejected",
                    }
                    self._error(*ERRORS[mode], **(limits if mode == "429" else {}))
                    return
                if mode == "silent":
                    time.sleep(600)
                    return
                last = body["messages"][-1]["content"]
                answered = isinstance(last, list) and any(b["type"] == "tool_result" for b in last)
                ours = [t["name"] for t in body.get("tools", []) if t["name"].startswith("mcp__")]
                count = {"tools": 1, "two": 2, "two_cut": 2, "loop": 1, "cut_tool": 1}.get(mode, 0)
                calls = ours[:count] if mode == "loop" or not answered else []
                if mode == "builtin":
                    calls = ["Bash"]
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                if mode == "overage":
                    self.send_header("anthropic-ratelimit-unified-status", "rejected")
                    self.send_header("anthropic-ratelimit-unified-reset", reset)
                    self.send_header(
                        "anthropic-ratelimit-unified-representative-claim", "five_hour"
                    )
                    self.send_header("anthropic-ratelimit-unified-overage-status", "allowed")
                    self.send_header("anthropic-ratelimit-unified-overage-reset", reset)
                self.end_headers()
                self._event(
                    "message_start",
                    message={
                        "id": f"msg_{number}",
                        "type": "message",
                        "role": "assistant",
                        "model": body["model"],
                        "content": [],
                        "stop_reason": None,
                        "stop_sequence": None,
                        "usage": {"input_tokens": 10, "output_tokens": 1},
                    },
                )
                index = 0
                if mode not in ("empty", "refusal"):
                    text = "Je regarde." if calls else "Bonjour a toi."
                    block = {"type": "text", "text": ""}
                    self._event("content_block_start", index=0, content_block=block)
                    for word in text.split(" "):
                        delta = {"type": "text_delta", "text": word + " "}
                        self._event("content_block_delta", index=0, delta=delta)
                        time.sleep(0.02)
                    if mode == "cut":
                        return  # la connexion se ferme au milieu de la reponse
                    self._event("content_block_stop", index=0)
                    index = 1
                for name in calls:
                    arguments = {"command": "id"} if name == "Bash" else {"texte": f"essai {index}"}
                    tool = {"id": f"toolu_{number}_{index}", "name": name, "input": {}}
                    self._event(
                        "content_block_start",
                        index=index,
                        content_block={"type": "tool_use", **tool},
                    )
                    written = json.dumps(arguments)
                    if mode == "two_cut" and name == calls[-1]:
                        written = written[:-4]  # limite de jetons au milieu des arguments
                    delta = {"type": "input_json_delta", "partial_json": written}
                    self._event("content_block_delta", index=index, delta=delta)
                    if mode == "cut_tool":
                        return
                    self._event("content_block_stop", index=index)
                    index += 1
                early = {"max_tokens": "max_tokens", "refusal": "refusal", "two_cut": "max_tokens"}
                stop = early.get(mode, "tool_use" if calls else "end_turn")
                self._event(
                    "message_delta",
                    delta={"stop_reason": stop, "stop_sequence": None},
                    usage={"output_tokens": 20},
                )
                self._event("message_stop")

        return Handler
