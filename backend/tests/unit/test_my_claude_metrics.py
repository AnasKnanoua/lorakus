"""Les metriques de la passerelle de « Mon Claude » : ce que lisent ses alertes (ADR 0047)."""

import json
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import Any

import pytest
from prometheus_client import CollectorRegistry, generate_latest

from lorakus.observability.my_claude import MyClaudeCollector, watch_my_claude

HEALTHY: dict[str, Any] = {
    "claude": "2.1.352",
    "token_since": 1798800000.5,
    "token_refused": False,
    "failures": 0,
}


def _page(state: dict[str, Any] | None) -> dict[str, float]:
    registry = CollectorRegistry()
    collector = MyClaudeCollector(lambda: state)
    registry.register(collector)
    assert generate_latest(registry) == b""  # rien tant que rien n'est su
    collector.refresh()
    return _values(registry)


def _values(registry: CollectorRegistry) -> dict[str, float]:
    lines = generate_latest(registry).decode().splitlines()
    return {k: float(v) for k, v in (x.split(" ") for x in lines if not x.startswith("#"))}


def test_a_healthy_gateway() -> None:
    assert _page(HEALTHY) == {
        "lorakus_my_claude_up": 1,
        "lorakus_my_claude_token_refused": 0,
        "lorakus_my_claude_failures": 0,
        "lorakus_my_claude_token_timestamp_seconds": 1798800000.5,
    }


def test_a_refused_token_and_failures_are_shown() -> None:
    page = _page({**HEALTHY, "token_refused": True, "failures": 4})
    assert page["lorakus_my_claude_token_refused"] == 1
    assert page["lorakus_my_claude_failures"] == 4


def test_a_silent_gateway_says_only_that() -> None:
    assert _page(None) == {"lorakus_my_claude_up": 0}


def test_an_absent_token_has_no_date() -> None:
    assert "lorakus_my_claude_token_timestamp_seconds" not in _page(
        {**HEALTHY, "token_since": None}
    )


@pytest.fixture
def gateway() -> Iterator[tuple[str, Callable[[bytes], None]]]:
    body = [json.dumps(HEALTHY).encode()]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            self.send_response(200 if self.path == "/health" else 404)
            if body[0] == b"coupe":  # plus court qu'annonce : la connexion tombe au milieu
                self.send_header("content-length", "999")
            self.end_headers()
            self.wfile.write(body[0])

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", lambda new: body.__setitem__(0, new)
    server.shutdown()
    server.server_close()


def _until(registry: CollectorRegistry, up: float) -> dict[str, float]:
    for _ in range(200):
        if (values := _values(registry)).get("lorakus_my_claude_up") == up:
            return values
        time.sleep(0.02)
    raise AssertionError(f"jamais {up}")


def test_the_gateway_is_followed_over_http(
    gateway: tuple[str, Callable[[bytes], None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Un mandataire de l'environnement ne doit pas etre suivi.
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    url, answer = gateway
    registry = CollectorRegistry()
    watch_my_claude(url, registry=registry, every=0.01)
    watch_my_claude(url, registry=registry, every=0.01)  # une seconde fois : sans effet
    assert _until(registry, 1)["lorakus_my_claude_token_refused"] == 0
    answer(b"coupe")
    assert _until(registry, 0) == {"lorakus_my_claude_up": 0}
    answer(json.dumps(HEALTHY).encode())
    _until(registry, 1)
    answer(b"pas du json")
    assert _until(registry, 0) == {"lorakus_my_claude_up": 0}
