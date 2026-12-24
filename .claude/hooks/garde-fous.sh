#!/usr/bin/env bash
# Garde-fou de Claude Code (CLAUDE.md, « Sécurité de l'infrastructure »).
# Les règles `deny` de settings.json ne reconnaissent qu'une forme de commande ; ce script
# bloque toute commande Bash qui nomme un serveur ou une opération interdite, quelle que soit
# sa forme (ssh -p, rsync, variable, sous-commande...). Code 2 = commande refusée.
set -euo pipefail

input=$(cat)
command=$(printf '%s' "$input" | python3 -c 'import json, sys; print(json.load(sys.stdin).get("tool_input", {}).get("command", ""))') || {
  echo "Garde-fou : entrée illisible, commande refusée par prudence." >&2
  exit 2
}

refuse() {
  echo "Garde-fou Lorakus : $1. Si c'est nécessaire, demande à Anas de le faire lui-même." >&2
  exit 2
}

case "$command" in
  *oraclevps*) refuse "oraclevps héberge un autre projet (Anime Notif), on n'y touche jamais" ;;
  *lorakus-prod* | *oracleworker*) refuse "la production ne se touche que par deploy.yml (make deploy, avec son accord)" ;;
  *"volume prune"* | *"system prune"*) refuse "jamais de prune des volumes Docker" ;;
  *"--no-verify"*) refuse "les hooks pre-commit ne se contournent jamais" ;;
esac
exit 0
