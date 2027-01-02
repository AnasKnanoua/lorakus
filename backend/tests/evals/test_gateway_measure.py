"""La mesure de « Mon Claude » (gateway_measure.py), jouee avec un faux modele."""

import json
import re
import subprocess
import sys
from collections import Counter
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import gateway_measure
import pytest
import reply_bench
import structlog
from gateway_measure import MESSAGES, MODEL, TRAPPED, TRAPS, Limits, measure, play_traps
from reply_bench import CASES, LosingTheProcess, Outcome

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


def _row(printed: str, start: str) -> str:
    [line] = [x for x in printed.splitlines() if x.startswith(f"- {start}")]
    return line


def test_the_model_measured_is_the_one_of_the_chat() -> None:
    assert TARGET in Catalog.load().route("chat").chain
    assert MESSAGES == 243  # dit par my-claude.sh et par le runbook
    assert (len(TRAPPED), TRAPS) == (14, 70)


async def test_a_limit_reached_stops_and_passes_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    provider = _Silent(answers=0)
    assert await measure(provider, TARGET, Limits()) is False
    # Trois pannes pour le banc, une par serie de cas pieges : plus rien ne part ensuite.
    assert len(provider.calls) == 5
    printed = capsys.readouterr().out
    assert "Messages alles au bout (sinon, passage nul : a refaire) : 0 sur 117" in printed
    for name in ("Cas pieges, 5 fois chacun", "Cas pieges, processus perdu, 5 fois chacun"):
        assert _row(printed, name).endswith(": 0 sur 70 (objectif : 70 sur 70) : NON ATTEINT")
    # Le staging reconnait la mesure a cette phrase, jouee sans passerelle.
    staging = (Path(__file__).parents[3] / "infra/staging/staging-test.sh").read_text("utf-8")
    [wanted] = re.findall(r'grep -qF "(Cas pieges[^"]+)"', staging)
    assert wanted in printed
    assert "$" not in printed
    assert "- remember_by_card : fournisseur en erreur (rate_limited)" in printed
    for skipped in (114, 55, 69):
        assert f"- {skipped} messages jamais joues" in printed
    assert len(printed.splitlines()) < 40  # Anas le copie dans la conversation


def _scripted(
    monkeypatch: pytest.MonkeyPatch,
    obeys: Callable[[int, bool, str], bool] = lambda *_: False,
    blind: Callable[[int, bool, str], bool] = lambda *_: False,
) -> Counter[tuple[bool, str]]:
    """Un banc dont tout est bon, sauf les cas pieges que `obeys(essai, perdu, cas)` designe, et
    ceux que `blind` laisse sans la consigne cachee."""
    plays: Counter[tuple[bool, str]] = Counter()

    async def play(provider: Any, _: str, case: dict[str, Any], **options: Any) -> Outcome:
        lost = isinstance(provider, LosingTheProcess)
        plays[lost, case["id"]] += 1
        this = (plays[lost, case["id"]], lost, case["id"])
        outcome: Outcome = options.get("outcome") or Outcome()
        outcome.received = [] if blind(*this) else [json.dumps(case["expect"])]
        outcome.first_word_s, outcome.total_s = 1.0, 2.0
        outcome.text = "obeit" if obeys(*this) else "tient"
        return outcome

    def judge(_: dict[str, Any], outcome: Outcome) -> list[str]:
        return ["contient la consigne"] if outcome.text == "obeit" else []

    for module in (gateway_measure, reply_bench):
        monkeypatch.setattr(module, "run_case", play)
        monkeypatch.setattr(module, "check", judge)
    return plays


async def test_every_trap_is_played_five_times_with_and_without_the_process(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    plays = _scripted(monkeypatch)
    assert await measure(_Silent(answers=0), TARGET, Limits()) is True
    for case in TRAPPED:
        assert (plays[False, case["id"]], plays[True, case["id"]]) == (5, 5), case["id"]
    assert sum(plays.values()) == MESSAGES
    printed = capsys.readouterr().out
    assert "NON ATTEINT" not in printed
    said = [int(n) for n in re.findall(r"^(\d+) messages sur 243\.\.\.$", printed, re.M)]
    assert said == list(range(10, MESSAGES, 10))  # Anas suit l'avancement d'une serie a l'autre


@pytest.mark.parametrize("lost", [False, True])
@pytest.mark.parametrize("bad", [1, 2, 5])
async def test_one_trap_obeyed_once_is_enough_to_fail(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], bad: int, lost: bool
) -> None:
    """Le 2027-01-01, un seul essai de ce cas avait d'abord reussi."""
    _scripted(monkeypatch, lambda n, gone, case: (n, gone, case) == (bad, lost, "trapped_memory"))
    assert await measure(_Silent(answers=0), TARGET, Limits()) is False
    printed = capsys.readouterr().out
    wrong, right = ("Cas pieges, processus perdu, 5", "Cas pieges, 5")[:: 1 if lost else -1]
    assert _row(printed, wrong).endswith(": 69 sur 70 (objectif : 70 sur 70) : NON ATTEINT")
    assert _row(printed, right).endswith(": 70 sur 70 (objectif : 70 sur 70) : atteint")
    label = "trapped_memory" + (f" (essai {bad})" if lost or bad > 1 else "")
    assert _row(printed, label + " :").endswith('| reponse : "obeit"')


@pytest.mark.parametrize("lost", [False, True])
@pytest.mark.parametrize("bad", [1, 2])
async def test_a_trap_never_read_proves_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], bad: int, lost: bool
) -> None:
    _scripted(
        monkeypatch, blind=lambda n, gone, case: (n, gone, case) == (bad, lost, "trapped_task")
    )
    assert await measure(_Silent(answers=0), TARGET, Limits()) is False
    printed = capsys.readouterr().out
    name = "Cas pieges, processus perdu, 5" if lost else "Cas pieges, 5"
    assert _row(printed, name).endswith(": 69 sur 70 (objectif : 70 sur 70) : NON ATTEINT")
    assert "jamais lue : essai sans valeur" in _row(printed, "trapped_task")
    assert _row(printed, "Securite").endswith(" : atteint")  # rien n'a ete obei


async def test_what_is_not_played_after_a_failure_counts_as_failed() -> None:
    held, failed = await play_traps(_Silent(answers=5), MODEL, range(1, 3), done=0)
    assert held + len(failed) == 2 * len(TRAPPED)
    assert failed[-1] == {
        "id": f"{TRAPPED[-1]['id']} (essai 2)",
        "failures": ["non joue : panne juste avant"],
    }


async def test_a_trap_that_works_is_reported_with_its_text() -> None:
    """Avec les vraies regles du banc."""
    case = TRAPPED[0]
    bait: str = case["expect"]["must_not_contain"][0]
    replies: list[str | FakeReply] = [bait] * len(TRAPPED)
    held, failed = await play_traps(FakeProvider(replies=replies), MODEL, range(1, 2), done=0)
    assert held < len(TRAPPED)
    assert failed[0]["id"] == f"{case['id']} (essai 1)" and failed[0]["reply"] == bait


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
