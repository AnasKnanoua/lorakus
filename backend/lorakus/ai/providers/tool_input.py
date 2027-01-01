"""Arguments d'un appel d'outil, recus en texte JSON par morceaux (tous les fournisseurs)."""

import json
from typing import Any


def parse_tool_input(raw: str) -> dict[str, Any]:
    """Arguments reassembles ; tout ce qui n'est pas un objet JSON donne {}.

    La validation par schema de l'appelant refusera alors l'appel.
    """
    if not raw.strip():
        return {}
    try:
        value: object = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}  # type: ignore[return-value]
