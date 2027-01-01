"""L'etat de la passerelle de « Mon Claude », pour les alertes (ADR 0047).

Prometheus ne voit pas la passerelle : elle est sur un reseau a part. L'API lui demande donc son
etat, sans appel a Anthropic. Un fil a part : une passerelle muette ne doit pas ralentir la page des
metriques, sinon c'est l'API qui serait declaree en panne.

Sans passerelle installee, rien de tout cela n'existe : aucune serie, donc aucune alerte.
"""

import json
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from http.client import HTTPException
from typing import Any, Final, cast

from prometheus_client import REGISTRY, CollectorRegistry
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

EVERY_S: Final = 30.0
TIMEOUT_S: Final = 5.0

_lock = threading.Lock()
_watched: set[str] = set()


def _read(url: str) -> dict[str, Any] | None:
    """L'etat, ou None si la passerelle ne repond pas comme prevu."""
    # Jamais par un mandataire trouve dans l'environnement.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{url}/health", timeout=TIMEOUT_S) as response:
            state = json.load(response)
    except (OSError, ValueError, HTTPException):  # HTTPException : reponse coupee
        return None
    return cast("dict[str, Any]", state) if isinstance(state, dict) else None


class MyClaudeCollector(Collector):
    def __init__(self, read: Callable[[], dict[str, Any] | None]) -> None:
        self._read = read
        self._families: list[GaugeMetricFamily] = []

    def refresh(self) -> None:
        state = self._read()
        families = [
            GaugeMetricFamily(
                "lorakus_my_claude_up",
                "La passerelle de Mon Claude repond",
                value=0 if state is None else 1,
            )
        ]
        if state is not None:
            families += [
                GaugeMetricFamily(
                    "lorakus_my_claude_token_refused",
                    "Anthropic a refuse le jeton en place",
                    value=1 if state.get("token_refused") is True else 0,
                ),
                GaugeMetricFamily(
                    "lorakus_my_claude_failures",
                    "Messages de suite restes sans reponse, sur la derniere heure",
                    value=float(state.get("failures") or 0),
                ),
            ]
            if isinstance(since := state.get("token_since"), int | float):
                families.append(
                    GaugeMetricFamily(
                        "lorakus_my_claude_token_timestamp_seconds",
                        "Date de saisie du jeton (il dure un an)",
                        value=since,
                    )
                )
        self._families = families  # remplace d'un coup : la page lit l'ancien etat ou le nouveau

    def collect(self) -> Iterator[GaugeMetricFamily]:
        yield from self._families


def watch_my_claude(
    url: str, *, registry: CollectorRegistry = REGISTRY, every: float = EVERY_S
) -> None:
    """Suit cette passerelle tant que l'API tourne. Une seule fois par adresse."""
    with _lock:
        if url in _watched:
            return
        _watched.add(url)
    collector = MyClaudeCollector(lambda: _read(url))
    registry.register(collector)

    def loop() -> None:
        while True:
            collector.refresh()
            time.sleep(every)

    threading.Thread(target=loop, name="my-claude", daemon=True).start()
