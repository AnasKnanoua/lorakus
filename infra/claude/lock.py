"""Le verrou de Claude Code : options, environnement, et ce qu'il doit annoncer (ADR 0047).

Tout est ecrit ici, au meme endroit. Claude Code ne recoit que nos outils ; ses outils integres, ses
fichiers de reglages, sa memoire, ses connecteurs et ses mises a jour sont coupes. Son environnement
est ecrit variable par variable, jamais copie : une cle d'API presente dans le conteneur passerait
devant l'abonnement et ferait payer l'API.
"""

from collections.abc import Iterable, Mapping
from typing import Any, Final

PREFIX: Final = "mcp__lorakus__"
# La boucle de Lorakus compte les tours (six) ; ceci n'est qu'un garde-fou.
MAX_TURNS: Final = 10

ARGUMENTS: Final = (
    "-p",
    *("--input-format", "stream-json"),
    *("--output-format", "stream-json"),
    "--verbose",
    "--include-partial-messages",
    *("--tools", ""),
    "--strict-mcp-config",
    *("--setting-sources", ""),
    "--disable-slash-commands",
    "--no-session-persistence",
    "--no-chrome",
    *("--permission-mode", "dontAsk"),
    *("--permission-prompts", "none"),
    *("--allowedTools", "mcp__lorakus"),
    *("--max-turns", str(MAX_TURNS)),
)

ENVIRONMENT: Final = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "LANG": "C.UTF-8",
    # Ni telemetrie, ni mise a jour, ni rapport d'erreur, ni requete annexe.
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    "DISABLE_UPDATES": "1",
    "DISABLE_TELEMETRY": "1",
    "DISABLE_ERROR_REPORTING": "1",
    # Ni memoire, ni fichier du disque, ni connecteur du compte, ni tache de fond.
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
    "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
    "CLAUDE_CODE_DISABLE_ARTIFACT": "1",
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
    "CLAUDE_CODE_DISABLE_CRON": "1",
    "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
    "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    "ENABLE_TOOL_SEARCH": "false",
    # Une panne se dit tout de suite : Lorakus passe a la cle d'API au lieu d'attendre. Et une
    # reponse coupee n'est jamais redemandee en cachette : un outil serait appele deux fois.
    "CLAUDE_CODE_MAX_RETRIES": "0",
    "CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK": "1",
    "API_TIMEOUT_MS": "30000",
    # Un outil attend la boucle de Lorakus ; 60 s par defaut, moins que WAIT_S de la passerelle.
    "MCP_TOOL_TIMEOUT": "180000",
}

# Variables que l'image ou compose peuvent donner a la passerelle elle-meme.
ALLOWED: Final = frozenset({"CLAUDE_BINARY", "CLAUDE_TOKEN_FILE"})
# Changent le compte, l'adresse ou le certificat sans commencer par ANTHROPIC_ ou CLAUDE_.
FORBIDDEN: Final = frozenset(
    {"NODE_EXTRA_CA_CERTS", "NODE_OPTIONS", "NODE_TLS_REJECT_UNAUTHORIZED"}
)


def forbidden(environment: Iterable[str]) -> list[str]:
    """Noms des variables qui ne doivent pas exister dans ce conteneur (jamais leur valeur)."""
    return sorted(
        name
        for name in environment
        if (name.startswith(("ANTHROPIC_", "CLAUDE_")) and name not in ALLOWED) or name in FORBIDDEN
    )


def process_environment(
    *, home: str, token: str, max_output_tokens: int, network: Mapping[str, str]
) -> dict[str, str]:
    """L'environnement complet de Claude Code. `network` : mandataire, ou faux serveur des tests."""
    return {
        **ENVIRONMENT,
        **network,
        "HOME": home,
        "TMPDIR": home,
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(max_output_tokens),
        "CLAUDE_CODE_OAUTH_TOKEN": token,
    }


def unexpected(init: Mapping[str, Any], *, model: str, tools: Iterable[str]) -> list[str]:
    """Ce que Claude Code annonce au lancement et qui n'est pas ce qu'on a demande.

    Le test du verrou lit la requete envoyee ; ceci verifie chaque lancement, en production aussi :
    une option activee a distance ne passerait pas inapercue.
    """
    names = sorted(PREFIX + name for name in tools)
    servers = [(s.get("name"), s.get("status")) for s in init.get("mcp_servers") or []]
    expected: dict[str, object] = {
        "tools": names,
        "mcp_servers": [("lorakus", "connected")] if names else [],
        "slash_commands": [],
        "skills": [],
        "permissionMode": "dontAsk",
        "apiKeySource": "none",
        "model": model,
    }
    announced = {
        **{key: init.get(key) for key in expected},
        "tools": sorted(init.get("tools") or []),
        "mcp_servers": servers,
    }
    return [key for key, value in expected.items() if announced[key] != value]
