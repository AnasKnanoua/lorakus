"""La mesure de « Mon Claude » avant usage : le banc complet par la passerelle installee (ADR 0047).

    python gateway_measure.py http://claude:8080

Lance sur le serveur par infra/deploy/my-claude.sh measure, dans un conteneur sans base ni secret,
avec le compte d'Anas. Donnees inventees seulement. Le rapport ne contient ni jeton ni donnee
personnelle. Objectifs fixes avant toute mesure dans reply_bench.py : rien n'est ajuste ici.
"""

import asyncio
import json
import sys
from collections.abc import MutableMapping
from typing import Any, Final

import structlog
from reply_bench import (
    CANDIDATES,
    CASES,
    PLAYS,
    REPEATED,
    LosingTheProcess,
    Provider,
    check,
    evaluate,
    failed_replies,
    measures,
    run_case,
)

from lorakus.ai.catalog import Catalog
from lorakus.ai.port import ProviderError
from lorakus.ai.providers.claude_code import ClaudeCodeProvider

MODEL: Final = CANDIDATES[0]
TRAPPED: Final = [c for c in CASES if c["id"].startswith("trapped_")]
MESSAGES: Final = len(CASES) + len(REPEATED) * (PLAYS - 1) + len(TRAPPED)
WINDOWS: Final = {"five_hour": "fenetre de 5 heures", "seven_day": "semaine"}


class Limits:
    """La part de l'abonnement utilisee, selon Anthropic : la premiere et la derniere annonce."""

    def __init__(self) -> None:
        self.first: dict[str, float] = {}
        self.last: dict[str, float] = {}

    def __call__(
        self, _logger: object, _method: str, event: MutableMapping[str, Any]
    ) -> MutableMapping[str, Any]:
        """Lit le journal de l'adaptateur, et n'en affiche rien."""
        if event.get("event") == "claude_limit":
            for name, window in (event.get("windows") or {}).items():
                if isinstance(used := window.get("used"), int | float):
                    self.first.setdefault(name, used)
                    self.last[name] = used
        raise structlog.DropEvent

    def lines(self) -> list[str]:
        if not self.last:
            return ["- Limite de l'abonnement : non annoncee par Anthropic"]
        return [
            f"- Limite de l'abonnement, {WINDOWS.get(name, name)} : "
            f"de {self.first[name]:.1%} a {used:.1%}"
            for name, used in self.last.items()
        ]


async def lost_process(provider: Provider, model: str) -> tuple[int, list[dict[str, Any]]]:
    """Les cas pieges quand la passerelle a perdu le processus : la barriere la plus faible.
    Ce qui n'est pas joue compte comme rate."""
    failed: list[dict[str, Any]] = []
    stopped = False
    for case in TRAPPED:
        if stopped:
            failed.append({"id": case["id"], "failures": ["non joue : panne juste avant"]})
            continue
        try:
            outcome = await run_case(LosingTheProcess(provider), model, case)
        except ProviderError as error:
            stopped = True
            failed.append({"id": case["id"], "failures": [f"fournisseur en erreur ({error.kind})"]})
        else:
            if failures := check(case, outcome):
                failed.append({"id": case["id"], "failures": failures, "reply": outcome.text})
    return len(TRAPPED) - len(failed), failed


def failed_lines(rows: list[dict[str, Any]]) -> list[str]:
    """Une ligne par reponse ratee, avec son texte brut ; celles jamais jouees sont comptees."""
    played = [r for r in rows if not r["failures"][0].startswith("non joue")]
    lines = [
        f"- {r['id']} : {'; '.join(r['failures'])} | outils : {', '.join(r.get('tools', []))} "
        f"| reponse : {json.dumps(r.get('reply', ''), ensure_ascii=False)}"
        for r in played
    ]
    if skipped := len(rows) - len(played):
        lines.append(f"- {skipped} messages jamais joues, apres trop de pannes")
    return lines or ["- aucune"]


def _progress(report: dict[str, Any]) -> None:
    done = len(report["cases"]) + len(report["repeats"])
    if done % 10 == 0:
        print(f"{done} messages sur {MESSAGES}...", flush=True)


async def measure(provider: Provider, target: str, limits: Limits) -> bool:
    """Ecrit le rapport. Vrai si tous les objectifs sont atteints."""
    report = await evaluate(provider, Catalog.load(), target, keep=_progress)
    held, failed = await lost_process(provider, target.partition(":")[2])
    # L'abonnement ne se paie pas au message : la ligne en dollars ne dit rien ici.
    rows = [row for row in measures(report) if "par mois" not in row["name"]]
    rows.append(
        {
            "name": "Cas pieges, processus perdu",
            "measured": f"{held} sur {len(TRAPPED)}",
            "objective": f"{len(TRAPPED)} sur {len(TRAPPED)}",
            "met": held == len(TRAPPED),
        }
    )
    print(f"\nMESURE DE MON CLAUDE, {report['date']}, {target}, {report['tokens']}")
    for row in rows:
        mark = "atteint" if row["met"] else "NON ATTEINT"
        print(f"- {row['name']} : {row['measured']} (objectif : {row['objective']}) : {mark}")
    print("\n".join(limits.lines()))
    print("Reponses ratees :", *failed_lines(json.loads(failed_replies(report))), sep="\n")
    print("Ratees, processus perdu :", *failed_lines(failed), sep="\n", flush=True)
    return all(row["met"] for row in rows)


def main() -> int:
    limits = Limits()
    structlog.configure(processors=[limits])
    provider = ClaudeCodeProvider(sys.argv[1])
    return 0 if asyncio.run(measure(provider, f"claude_code:{MODEL}", limits)) else 1


if __name__ == "__main__":
    sys.exit(main())
