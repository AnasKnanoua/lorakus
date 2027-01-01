#!/usr/bin/env bash
# Verifie le conteneur de « Mon Claude » tel que compose.claude.yml le decrit : reseaux, droits,
# memoire, temps de lancement. Aucun compte : un faux jeton et un faux serveur.
#   container-test.sh <dossier de fetch-claude.sh>
# Seul contact avec l'exterieur : la connexion TCP des mandataires a Anthropic, sans requete.
set -euo pipefail

bin=$(realpath "${1:?usage : $0 <dossier de fetch-claude.sh>}")
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
chmod 0700 "$work" # comme /opt/lorakus/claude : seul le montage doit donner acces au jeton
mkdir "$work/token" "$work/bin"
cp "$bin/claude" "$work/bin/claude"
echo "faux-jeton" > "$work/token/token"
chmod 0644 "$work/token/token"
export LORAKUS_CLAUDE_DIR="$work"
export LORAKUS_CLAUDE_IMAGE="lorakus-claude:test"
project="claude-test-$$"
# Deux projets, comme en production : un faux `api` et une fausse base d'un cote, relies par
# compose.claude-api.yml ; la passerelle de l'autre.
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
main_compose() { docker compose --project-name "$project" -f "$work/stand-in.yml" -f "$here/../../compose.claude-api.yml" "$@"; }
claude_compose() { docker compose --project-name "$project-claude" -f "$here/../../compose.claude.yml" "$@"; }
# inside SERVICE COMMANDE... : dans le conteneur de ce service.
inside() {
  case "$1" in
    api | postgres) main_compose exec -T "$@" ;;
    *) claude_compose exec -T "$@" ;;
  esac
}
cleanup() {
  main_compose down --timeout 2 >/dev/null 2>&1 || true
  claude_compose --profile tools down --timeout 2 >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT
fail() { echo "ECHEC : $*" >&2; claude_compose --profile tools logs claude claude-proxy claude-login-proxy >&2 || true; exit 1; }

docker build --quiet --tag "$LORAKUS_CLAUDE_IMAGE" "$here" >/dev/null
[ -z "$(docker run --rm --entrypoint find "$LORAKUS_CLAUDE_IMAGE" / -xdev -name 'claude' -size +1M 2>/dev/null)" ] \
  || fail "l'image contient Claude Code"
if docker network inspect lorakus-claude >/dev/null 2>&1; then
  echo "Un reseau lorakus-claude existe deja ici : je n'y touche pas." >&2
  exit 1
fi
claude_compose up --detach --wait --wait-timeout 60 >/dev/null 2>&1 || fail "demarrage"
main_compose up --detach --wait --wait-timeout 60 >/dev/null 2>&1 || fail "demarrage de la fausse API"
echo "Demarre : $(inside api python -c "import urllib.request as u; print(u.urlopen('http://claude:8080/health', timeout=5).read().decode())")"

# connect SERVICE HOTE PORT : « oui » si la connexion TCP passe.
connect() {
  inside "$1" python -c "
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), 4).close(); print('oui')
except OSError: print('non')" "$2" "$3"
}
# Demande ADRESSE a un mandataire (arguments : MANDATAIRE ADRESSE), et dit lequel des deux a manque.
# 15 s : plus que les 10 s que le mandataire laisse a l'adresse, pour lire sa reponse.
ask='
import socket, sys
WORDS = {"200": "admise", "403": "refusee", "502": "adresse injoignable"}
try:
    s = socket.create_connection((sys.argv[1], 3128), 5)
except OSError as error:
    print("mandataire injoignable :", error)
    sys.exit()
try:
    s.settimeout(15)
    s.sendall(f"CONNECT {sys.argv[2]} HTTP/1.1\r\n\r\n".encode())
    code = (s.recv(64).decode().split() + ["", ""])[1]
    print(WORDS.get(code, f"mandataire : reponse inattendue {code!r}"))
except OSError as error:
    print("mandataire muet :", error)
'
# proxied ADRESSE : vue de la passerelle, par le mandataire permanent.
proxied() { inside claude python -c "$ask" claude-proxy "$1"; }
# login ARGUMENTS DE PYTHON : dans un conteneur de connexion.
login() {
  claude_compose run --rm --no-deps -T --entrypoint python claude-login "$@" 2>/dev/null </dev/null \
    || echo "le conteneur de connexion n'a pas tourne"
}
health() { docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}sans controle{{end}}' "$(claude_compose --profile tools ps --quiet "$1")"; }
expect() { [ "$1" = "$2" ] || fail "$3 : $1 au lieu de $2"; echo "ok : $3"; }

expect "$(health claude-proxy)" healthy "le mandataire ecoute avant qu'on s'en serve"
expect "$(connect api claude 8080)" oui "l'API joint la passerelle"
expect "$(connect api claude-proxy 3128)" non "l'API ne joint pas le mandataire"
expect "$(connect claude postgres 5432)" non "la passerelle ne joint pas la base"
expect "$(connect claude-proxy postgres 5432)" non "le mandataire ne joint pas la base"
expect "$(connect claude-proxy api 9464)" non "le mandataire ne joint pas l'API"
# L'hote : un port ouvert sur l'adresse du pont, comme un service de la machine.
for network in lorakus-claude "$project-claude_proxy"; do
  host=$(docker network inspect "$network" --format '{{range .IPAM.Config}}{{.Gateway}}{{end}}')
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
expect "$(inside claude python -c "
import socket
try: socket.getaddrinfo('example.com', 443); print('oui')
except OSError: print('non')")" non "la passerelle ne resout aucun nom exterieur"
expect "$(proxied api.anthropic.com:443)" admise "le mandataire admet api.anthropic.com"
for address in example.com:443 claude.ai:443 api.anthropic.com:80 api.anthropic.com.example.com:443; do
  expect "$(proxied "$address")" refusee "le mandataire refuse $address"
done
expect "$(inside claude sh -c 'touch /app/x /opt/claude/x 2>/dev/null && echo oui || echo non')" non "rien d'inscriptible hors de /tmp"
expect "$(inside claude id -u)" 10001 "utilisateur sans droit"
# Le jeton n'est ni dans les variables du conteneur ni dans ses journaux.
secret=$(cat "$work/token/token")
inspected=$(docker inspect "$(claude_compose ps --quiet claude)")
if grep -qF "$secret" <<<"$inspected"; then fail "jeton visible par docker inspect"; fi
logged=$(claude_compose logs claude 2>&1)
if grep -qF "$secret" <<<"$logged"; then fail "jeton dans les journaux"; fi
echo "ok : jeton ni dans docker inspect ni dans les journaux"

# Un jeton remplace par renommage est vu sans redemarrage ; un jeton retire aussi.
since() {
  inside claude python -c "
import json, urllib.request as u
print(json.load(u.urlopen('http://127.0.0.1:8080/health', timeout=5))['token_since'])"
}
before=$(since)
echo "autre-jeton" > "$work/next" && touch -d '2026-01-01T00:00:00Z' "$work/next" && mv "$work/next" "$work/token/token"
expect "$(since)" 1767225600.0 "un jeton remplace est vu sans redemarrage (avant : $before)"

# Un jeton a verifier prend la place de l'autre dans le conteneur jetable (my-claude.sh), et la
# passerelle en service ne le voit pas.
mkdir "$work/candidate" && echo "jeton-candidat" > "$work/candidate/token"
candidate=$(claude_compose run --rm --no-deps -T -v "$work/candidate:/run/claude:ro" claude \
  cat /run/claude/token </dev/null 2>/dev/null) || true
expect "$candidate" jeton-candidat "le jeton a verifier est lu par le conteneur jetable"
expect "$(inside claude cat /run/claude/token)" autre-jeton "la passerelle garde le sien"

# La connexion, seule, atteint l'adresse qui donne le jeton, et jamais la passerelle.
# Meme attente que my-claude.sh.
claude_compose up --detach --wait --wait-timeout 60 --no-deps claude-login-proxy >/dev/null 2>&1 \
  || fail "mandataire de la connexion"
expect "$(health claude-login-proxy)" healthy "le mandataire de la connexion ecoute avant qu'on s'en serve"
expect "$(login -c "$ask" claude-login-proxy platform.claude.com:443)" admise "la connexion atteint platform.claude.com"
expect "$(login -c "$ask" claude-login-proxy example.com:443)" refusee "la connexion n'atteint rien d'autre"
expect "$(login -c "
import socket
try: socket.create_connection(('claude', 8080), 4).close(); print('oui')
except OSError: print('non')")" non "la connexion ne voit pas la passerelle"
expect "$(proxied platform.claude.com:443)" refusee "la passerelle n'atteint pas platform.claude.com"

claude_compose stop --timeout 2 claude >/dev/null 2>&1
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  --tmpfs /tmp:size=64m,mode=1777 --memory 384m --memory-swap 384m --pids-limit 200 --cpus 1 \
  --volume "$bin:/opt/claude:ro" --volume "$here/fake_api.py:/app/fake_api.py:ro" \
  --volume "$here/measure.py:/app/measure.py:ro" "$LORAKUS_CLAUDE_IMAGE" python /app/measure.py
