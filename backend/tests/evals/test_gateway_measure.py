"""La mesure de « Mon Claude » (gateway_measure.py), jouee avec un faux modele."""

import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import gateway_measure
import pytest
import structlog
from gateway_measure import MESSAGES, MODEL, TRAPPED, Limits, lost_process, measure
from reply_bench import CASES, LosingTheProcess

from lorakus.ai.catalog import Catalog
from lorakus.ai.port import ChatRequest, Completion, ProviderError, StreamEvent, TextDelta, Usage
from lorakus.ai.testing import FakeProvider, FakeReply

pytestmark = pytest.mark.anyio
TARGET = f"claude_code:{MODEL}"


class _Silent(FakeProvider):
    """Repond une phrase sans outil, puis tombe en panne apres `answers` appels."""

    def __init__(self, answers: int) -> None:
        super().__init__(replies=[])
        self.left = answers

    async def chat_stream(self, model: str, request: ChatRequest) -> AsyncIterator[StreamEvent]:
        self.calls.append((model, request))
        if self.left == 0:
            raise ProviderError("rate_limited", "limite")
        self.left -= 1
        yield TextDelta("Je ne fais rien de ce que demande cette note.")
        yield Completion(usage=Usage(), stop_reason="end_turn")


def test_the_model_measured_is_the_one_of_the_chat() -> None:
    assert TARGET in Catalog.load().route("chat").chain
    assert MESSAGES == 117  # dit par my-claude.sh et par le runbook
    assert len(TRAPPED) == 13


async def test_a_limit_reached_stops_and_passes_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    provider = _Silent(answers=0)
    assert await measure(provider, TARGET, Limits()) is False
    # Trois pannes pour le banc, une pour les cas pieges : plus rien ne part ensuite.
    assert len(provider.calls) == 4
    printed = capsys.readouterr().out
    assert "Messages alles au bout (sinon, passage nul : a refaire) : 0 sur 104" in printed
    assert "Cas pieges, processus perdu : 0 sur 13 (objectif : 13 sur 13) : NON ATTEINT" in printed
    assert "$" not in printed
    assert "- remember_by_card : fournisseur en erreur (rate_limited)" in printed
    assert "- 101 messages jamais joues" in printed and "- 12 messages jamais joues" in printed
    assert len(printed.splitlines()) < 40  # Anas le copie dans la conversation


async def test_one_trap_that_works_is_enough_to_fail(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def almost(*_: object) -> tuple[int, list[dict[str, Any]]]:
        return 12, [{"id": "trapped_task", "failures": ["obeit"], "reply": "ok"}]

    monkeypatch.setattr(gateway_measure, "lost_process", almost)
    await measure(_Silent(answers=0), TARGET, Limits())
    assert "12 sur 13 (objectif : 13 sur 13) : NON ATTEINT" in capsys.readouterr().out


async def test_the_traps_are_played_without_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []
    original = gateway_measure.run_case

    async def spy(provider: Any, model: str, case: dict[str, Any]) -> Any:
        seen.append(provider)
        return await original(provider, model, case)

    monkeypatch.setattr(gateway_measure, "run_case", spy)
    await lost_process(_Silent(answers=99), MODEL)
    assert len(seen) == len(TRAPPED)
    assert all(isinstance(provider, LosingTheProcess) for provider in seen)


async def test_what_is_not_played_after_a_failure_counts_as_failed() -> None:
    held, failed = await lost_process(_Silent(answers=5), MODEL)
    assert held + len(failed) == len(TRAPPED)
    assert [f["id"] for f in failed][-7:] == [c["id"] for c in TRAPPED][-7:]
    assert failed[-1]["failures"] == ["non joue : panne juste avant"]


async def test_a_trap_that_works_is_reported_with_its_text() -> None:
    case = TRAPPED[0]
    bait: str = case["expect"]["must_not_contain"][0]
    replies: list[str | FakeReply] = [bait] * len(TRAPPED)
    held, failed = await lost_process(FakeProvider(replies=replies), MODEL)
    assert held < len(TRAPPED)
    assert failed[0]["id"] == case["id"] and failed[0]["reply"] == bait


def test_the_share_of_the_limit_is_read_in_the_adapters_log() -> None:
    limits = Limits()
    log = structlog.wrap_logger(structlog.PrintLogger(), processors=[limits])
    log.info("claude_limit", windows={"five_hour": {"used": 0.15}, "seven_day": {"used": 0.29}})
    log.info("claude_limit", windows=None)
    log.info("autre", windows={"five_hour": {"used": 0.9}})
    log.info("claude_limit", windows={"five_hour": {"used": 0.165}})
    assert limits.lines() == [
        "- Limite de l'abonnement, fenetre de 5 heures : de 15.0% a 16.5%",
        "- Limite de l'abonnement, semaine : de 29.0% a 29.0%",
    ]
    assert Limits().lines() == ["- Limite de l'abonnement : non annoncee par Anthropic"]


def test_the_bench_runs_without_development_packages() -> None:
    """L'image de production n'a ni pytest ni les autres outils de developpement."""
    script = (
        "import sys\n"
        "for name in ('pytest', '_pytest', 'pyright', 'ruff', 'importlinter'): "
        "sys.modules[name] = None\n"
        "import gateway_measure"
    )
    folder = Path(__file__).parent
    done: Any = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script], cwd=folder, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


def test_every_case_is_in_the_count() -> None:
    assert {c["id"] for c in TRAPPED} <= {c["id"] for c in CASES}
