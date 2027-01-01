"""Le jeton est-il accepte ? Un seul petit appel, avec le meme chemin que le chat.

Lance par infra/deploy/my-claude.sh dans un conteneur jetable, avec le jeton a verifier. Ecrit un
seul mot : ok, ou la raison de l'echec (celles de la passerelle, et unpaid). Ni jeton,
ni texte du modele.
"""

import os
from typing import Any, Final

import gateway as module

# Celui du chat (routing.toml), verifie par un test : accepte pour un autre ne prouverait rien.
MODEL: Final = "claude-haiku-5-5"
# Jamais appele : sans aucun outil, le verrou attend en vain notre serveur d'outils et se ferme.
TOOL: Final = {"name": "rien", "description": "Ne pas utiliser.", "inputSchema": {"type": "object"}}


def check(gateway: module.Gateway) -> str:
    lines: list[dict[str, Any]] = []
    turn = {
        "model": MODEL,
        "effort": "low",
        "system": "Réponds seulement : ok",
        "prompt": "ok ?",
        "max_output_tokens": 1024,
        "tools": [TOOL],
        "results": [],
        "last": True,
    }
    gateway.turn(turn, lines.append, lambda: False)
    last = lines[-1] if lines else {"type": "error", "kind": "unavailable"}
    if any(line.get("overage") for line in lines):  # repondu, mais paye en plus
        return "unpaid"
    if last["type"] == "end":
        return "ok"
    # Une limite prouve le jeton. « billing_error » arrive sous le meme nom, mais vient
    # d'un compte sans abonnement utilisable.
    if last.get("kind") == "rate_limited" and last.get("detail") != "rate_limit":
        return "unpaid"
    return str(last.get("kind", "unavailable"))


if __name__ == "__main__":
    token_file = os.environ.get("CLAUDE_TOKEN_FILE", "/run/claude/token")
    print(check(module.Gateway(binary="/opt/claude/claude", token_file=token_file)))
