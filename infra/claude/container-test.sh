#!/usr/bin/env bash
# Verifie le conteneur de « Mon Claude » tel que compose.claude.yml le decrit : reseaux, droits,
# memoire, temps de lancement. Aucun compte : un faux jeton et un faux serveur.
#   container-test.sh <dossier de fetch-claude.sh>
# Seul contact avec l'exterieur : la connexion TCP du mandataire a api.anthropic.com, sans requete.
set -euo pipefail

bin=$(realpath "${1:?usage : $0 <dossier de fetch-claude.sh>}")
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
echo "faux-jeton" > "$work/token"
chmod 0644 "$work/token"
export LORAKUS_CLAUDE_BIN_DIR="$bin" LORAKUS_CLAUDE_TOKEN_FILE="$work/token"
export LORAKUS_CLAUDE_IMAGE="lorakus-claude:test"
project="claude-test-$$"
# compose.claude.yml complete compose.yml : ici, un faux `api` et une fausse base la remplacent.
cat > "$work/stand-in.yml" <<YML
services:
  api:
    image: $LORAKUS_CLAUDE_IMAGE
    command: ["python", "-m", "http.server", "9464", "--directory", "/app"]
    networks: [internal]
  postgres:
    image: $LORAKUS_CLAUDE_IMAGE
    command: ["python", "-m", "http.server", "5432", "--directory", "/app"]
    networks: [internal]
networks:
  internal:
YML
compose() { docker compose --project-name "$project" -f "$work/stand-in.yml" -f "$here/../../compose.claude.yml" "$@"; }
cleanup() { compose down --timeout 2 >/dev/null 2>&1 || true; rm -rf "$work"; }
trap cleanup EXIT
fail() { echo "ECHEC : $*" >&2; compose logs claude claude-proxy >&2 || true; exit 1; }

docker build --quiet --tag "$LORAKUS_CLAUDE_IMAGE" "$here" >/dev/null
[ -z "$(docker run --rm --entrypoint find "$LORAKUS_CLAUDE_IMAGE" / -xdev -name 'claude' -size +1M 2>/dev/null)" ] \
  || fail "l'image contient Claude Code"
compose up --detach --wait --wait-timeout 60 >/dev/null 2>&1 || fail "demarrage"
echo "Demarre : $(compose exec -T api python -c "import urllib.request as u; print(u.urlopen('http://claude:8080/health', timeout=5).read().decode())")"

# connect SERVICE HOTE PORT : « oui » si la connexion TCP passe.
connect() {
  compose exec -T "$1" python -c "
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), 4).close(); print('oui')
except OSError: print('non')" "$2" "$3"
}
# proxied ADRESSE : reponse du mandataire a CONNECT, vue de la passerelle.
proxied() {
  compose exec -T claude python -c "
import socket, sys
s = socket.create_connection(('claude-proxy', 3128), 5)
s.sendall(f'CONNECT {sys.argv[1]} HTTP/1.1\r\n\r\n'.encode()); print(s.recv(64).split()[1].decode())" "$1"
}
expect() { [ "$1" = "$2" ] || fail "$3 : $1 au lieu de $2"; echo "ok : $3"; }

expect "$(connect api claude 8080)" oui "l'API joint la passerelle"
expect "$(connect api claude-proxy 3128)" non "l'API ne joint pas le mandataire"
expect "$(connect claude postgres 5432)" non "la passerelle ne joint pas la base"
expect "$(connect claude-proxy postgres 5432)" non "le mandataire ne joint pas la base"
expect "$(connect claude-proxy api 9464)" non "le mandataire ne joint pas l'API"
# L'hote : un port ouvert sur l'adresse du pont, comme un service de la machine.
for network in claude claude-proxy; do
  host=$(docker network inspect "${project}_$network" --format '{{range .IPAM.Config}}{{.Gateway}}{{end}}')
  if [ -n "$host" ] && python3 -c "import socket,sys; socket.create_server((sys.argv[1], 0)).close()" "$host" 2>/dev/null; then
    python3 -m http.server 18099 --bind "$host" --directory "$work" >/dev/null 2>&1 &
    listener=$!
    sleep 1
    reached=$(connect claude "$host" 18099)
    kill "$listener"
    expect "$reached" non "la passerelle ne joint pas l'hote ($network)"
  else
    echo "ok : l'hote n'a aucune adresse sur $network"
  fi
done
expect "$(connect claude 1.1.1.1 443)" non "la passerelle n'a pas d'acces direct a Internet"
expect "$(compose exec -T claude python -c "
import socket
try: socket.getaddrinfo('example.com', 443); print('oui')
except OSError: print('non')")" non "la passerelle ne resout aucun nom exterieur"
expect "$(proxied api.anthropic.com:443)" 200 "le mandataire admet api.anthropic.com"
for address in example.com:443 claude.ai:443 api.anthropic.com:80 api.anthropic.com.example.com:443; do
  expect "$(proxied "$address")" 403 "le mandataire refuse $address"
done
expect "$(compose exec -T claude sh -c 'touch /app/x /opt/claude/x 2>/dev/null && echo oui || echo non')" non "rien d'inscriptible hors de /tmp"
expect "$(compose exec -T claude id -u)" 10001 "utilisateur sans droit"
# Le jeton n'est ni dans les variables du conteneur ni dans ses journaux.
id=$(compose ps --quiet claude)
if docker inspect "$id" | grep -q "$(cat "$work/token")"; then fail "jeton visible par docker inspect"; fi
if compose logs claude 2>&1 | grep -q "$(cat "$work/token")"; then fail "jeton dans les journaux"; fi
echo "ok : jeton ni dans docker inspect ni dans les journaux"

compose stop --timeout 2 claude >/dev/null 2>&1
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  --tmpfs /tmp:size=64m,mode=1777 --memory 384m --memory-swap 384m --pids-limit 200 --cpus 1 \
  --volume "$bin:/opt/claude:ro" --volume "$here/fake_api.py:/app/fake_api.py:ro" \
  --volume "$here/measure.py:/app/measure.py:ro" "$LORAKUS_CLAUDE_IMAGE" python /app/measure.py
