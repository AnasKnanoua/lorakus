"""Mesure hors ligne, dans le vrai conteneur : lancement de Claude Code et pic de memoire.

Lancee par container-test.sh. Le faux serveur et cette mesure comptent dans le pic. Le programme
lui-meme n'y compte que s'il n'etait pas deja en cache sur la machine (le noyau peut le reprendre).
"""

import contextlib
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Final

import gateway as module
from fake_api import FakeApi

ROUNDS: Final = 10
# Objectif de l'ADR 0047, fixe avant toute mesure.
MEMORY_MB: Final = 384
# Seuil ecrit avant la mesure sur ARM : au-dela, le premier mot ne tiendra pas son objectif.
LAUNCH_S: Final = 0.5


def main() -> None:
    api = FakeApi()
    original = module.subprocess.Popen

    def popen(command: list[str], **options: Any) -> Any:
        options["env"] = {**options["env"], "ANTHROPIC_BASE_URL": api.url}
        return original(command, **options)

    module.subprocess.Popen = popen  # type: ignore[assignment, misc]
    token = Path(tempfile.mkdtemp()) / "token"
    token.write_text("faux-jeton")
    gateway = module.Gateway(binary="/opt/claude/claude", token_file=str(token))
    # La taille du vrai chat : environ 20 outils et 25 000 caracteres de definitions.
    schema = {"type": "object", "properties": {"texte": {"type": "string"}}}
    tools = [
        {"name": f"outil__{n}", "description": "d" * 1200, "inputSchema": schema} for n in range(20)
    ]
    launches, resumes = [], []
    for _ in range(ROUNDS):
        turn = {
            "model": "claude-haiku-5-5",
            "effort": "low",
            "system": "consigne " * 1000,
            "prompt": "Bonjour",
            "max_output_tokens": 8192,
            "tools": tools,
            "results": [],
            "last": False,
        }
        lines: list[dict[str, Any]] = []
        api.requests.clear()
        api.mode = "tools"
        started = time.time()
        gateway.turn(turn, lines.append, lambda: False)
        launches.append(api.requests[0]["at"] - started)
        results = [
            {"id": line["id"], "content": "fait", "is_error": False}
            for line in lines
            if line["type"] == "tool"
        ]
        started = time.time()
        gateway.turn({**turn, "results": results}, lines.append, lambda: False)
        resumes.append(api.requests[1]["at"] - started)
        if lines[-1]["type"] != "end":
            sys.exit(f"reponse inattendue : {lines[-1]}")
    peak = 0
    with contextlib.suppress(OSError):
        peak = int(Path("/sys/fs/cgroup/memory.peak").read_text()) // 1_000_000
    print(
        f"lancement jusqu'a la requete : mediane {statistics.median(launches):.2f} s, "
        f"au pire {max(launches):.2f} s ; d'un outil a la requete suivante : "
        f"{statistics.median(resumes):.3f} s ; pic de memoire : {peak} Mo"
    )
    if not 0 < peak <= MEMORY_MB:
        sys.exit(f"pic de memoire au-dela de {MEMORY_MB} Mo, ou illisible")
    if statistics.median(launches) > LAUNCH_S:
        print(
            f"::warning::lancement au-dela de {LAUNCH_S} s : l'objectif du premier mot est menace"
        )


if __name__ == "__main__":
    main()
