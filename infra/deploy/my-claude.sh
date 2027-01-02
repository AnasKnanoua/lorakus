#!/usr/bin/env bash
# « Mon Claude » SUR le serveur, avec l'utilisateur deploy (ADR 0047, docs/runbooks/my-claude.md).
#
#   my-claude.sh connect    installe, ou remplace le jeton (cree ici, saisi masque, verifie)
#   my-claude.sh measure    joue le banc complet par la passerelle installee (donnees inventees)
#   my-claude.sh status     ce qui est installe, et dans quel etat
#   my-claude.sh remove     retire le jeton, la passerelle et Claude Code
#   my-claude.sh refresh    met la passerelle a la version en service et la relance (deploy.sh le fait)
#
# Installe = le fichier du jeton existe. Sans lui, rien ne tourne et l'API n'en sait rien.
# Le jeton ne passe ni par un argument, ni par une variable d'environnement, ni par un journal.
set -euo pipefail
umask 022

ROOT="${LORAKUS_ROOT:-/opt/lorakus}"
APP="$ROOT/app"
RELEASE="$ROOT/release.env"
DIR="$ROOT/claude"           # ferme aux autres utilisateurs du serveur (700)
BIN="$DIR/bin"               # Claude Code, telecharge chez Anthropic
TOKEN="$DIR/token/token"     # lu par l'utilisateur 10001 du conteneur : 644 dans un dossier ferme
CANDIDATE="$DIR/candidate"   # un jeton pas encore verifie : jamais vu par la passerelle
DEPLOY="$APP/infra/deploy/deploy.sh"
MIN_DOCKER=28                # reseaux sans adresse sur l'hote (gateway_mode_ipv4: isolated)
MIN_DISK_MB=2048             # programme 343 Mo, image 150 Mo, et de la marge pour la base
MIN_MEMORY_MB=640            # limites de la passerelle et du mandataire (448 Mo), et une marge

say() { echo "==> $*"; }
fail() {
  echo >&2
  echo "ECHEC : $*" >&2
  exit 1
}

release_value() {
  if [ -f "$RELEASE" ]; then sed -n "s/^$1=//p" "$RELEASE"; fi
}

installed() { [ -s "$TOKEN" ]; }

# Sans image dans la version en service (publication en echec), l'etat et le retrait marchent encore.
claude_compose() {
  local image
  image=$(release_value LORAKUS_CLAUDE_IMAGE)
  LORAKUS_CLAUDE_DIR="$DIR" LORAKUS_CLAUDE_IMAGE="${image:-absente}" docker compose --project-directory "$APP" \
    -f "$APP/compose.claude.yml" --env-file "$RELEASE" "$@"
}

# Meme verrou que deploy.sh : jamais pendant un deploiement ou une sauvegarde.
take_lock() {
  if [ "${LORAKUS_DEPLOY_LOCKED:-}" = "1" ]; then return 0; fi
  exec 9>"$ROOT/deploy.lock"
  flock -n 9 || fail "un deploiement ou une sauvegarde est en cours. Recommence dans quelques minutes."
  export LORAKUS_DEPLOY_LOCKED=1
}

# Ce qu'il faut pour installer. Chaque refus dit quoi faire.
preflight() {
  local version free available tool
  [ -n "$(release_value LORAKUS_CLAUDE_IMAGE)" ] \
    || fail "la version en service n'a pas l'image de la passerelle. Il faut d'abord deployer (make deploy)."
  version=$(docker version --format '{{.Server.Version}}') || fail "Docker ne repond pas."
  # Une version illisible vaut 0 : refusee.
  [[ "${version%%.*}" =~ ^[0-9]+$ ]] || version="0 ($version)"
  [ "${version%%[. ]*}" -ge "$MIN_DOCKER" ] \
    || fail "Docker $version est trop vieux : il faut la version $MIN_DOCKER ou plus. Avant, la passerelle pourrait joindre ce serveur. Rien n'a ete installe."
  for tool in curl gpg python3 sha256sum; do
    command -v "$tool" >/dev/null || fail "il manque le programme « $tool » sur ce serveur. Rien n'a ete installe."
  done
  free=$(df --output=avail -m "$ROOT" | tail -n 1)
  free="${free// /}"
  [ "$free" -ge "$MIN_DISK_MB" ] || fail "il reste $free Mo sur le disque, il en faut $MIN_DISK_MB (docs/runbooks/disk-full.md)."
  # Deja lancee, sa memoire est deja comptee.
  if [ -z "$(docker ps --quiet --filter 'name=^lorakus-claude-claude-1$')" ]; then
    available=$(awk '$1 == "MemAvailable:" { print int($2 / 1024) }' /proc/meminfo)
    [ "$available" -ge "$MIN_MEMORY_MB" ] || fail "il reste $available Mo de memoire, il en faut $MIN_MEMORY_MB (docs/runbooks/host.md)."
  fi
}

# Programme et image, a la version du depot. Ne touche pas a ce qui tourne.
prepare() {
  mkdir -p "$DIR" && chmod 700 "$DIR" && mkdir -p "$BIN" "$DIR/token" || return 1
  # L'image d'abord : la passerelle en service lit ce dossier, et ne doit pas lancer un nouveau
  # programme avec l'ancien verrou parce que l'image manquait.
  say "Image de la passerelle"
  claude_compose pull --quiet claude claude-proxy || return 1
  say "Claude Code (telecharge chez Anthropic et verifie)"
  "$APP/infra/claude/fetch-claude.sh" "$BIN" || return 1
}

# --force-recreate : le programme a pu changer sans que la configuration change.
start_gateway() {
  claude_compose up -d --wait --wait-timeout 90 --force-recreate --remove-orphans claude claude-proxy
}

# L'API prend ou perd la passerelle selon que le jeton est la (deploy.sh, compose_command).
restart_api() {
  "$DEPLOY" compose up -d --wait --no-deps api
}

# Le choix fait dans Reglages. Lecture seule ; vide si la base ne repond pas.
chosen() {
  "$DEPLOY" compose exec -T postgres psql -U lorakus_admin -d lorakus -qtA -c \
    "select coalesce(c.choice, 'my_claude') from lorakus.core_users u left join lorakus.core_my_claude c on c.user_id = u.id where u.role = 'owner'" </dev/null 2>/dev/null || true
}

# Rend la main quand ce mandataire ecoute : sinon une connexion refusee passerait pour un jeton ou
# un service en panne.
start_proxy() {
  claude_compose up -d --wait --wait-timeout 60 --no-deps "$1" >/dev/null 2>&1
}

require_key_chosen() {
  case "$(chosen)" in
    api_key) ;;
    my_claude) fail "choisis d'abord « Cle API » dans Lorakus (Reglages, « Qui repond »), puis relance cette commande. Sinon, tes vrais messages partiraient vers Claude avant la mesure. Clique meme si la ligne est deja cochee." ;;
    *) fail "impossible de lire ton choix dans Lorakus : la base repond-elle ? (docs/runbooks/my-claude.md)" ;;
  esac
}

# Lit un jeton dans ENTERED. Le terminal le coupe souvent en deux lignes : on recolle jusqu'a une
# ligne vide. Les lignes vides d'avant ne comptent pas : il peut en rester de l'etape precedente.
ENTERED=""
read_token() {
  local line
  while true; do
    ENTERED=""
    while IFS= read -r -s line; do
      # Ce que certains terminaux ajoutent autour d'un texte colle.
      line="${line//$'\e[200~'/}"
      line="${line//$'\e[201~'/}"
      line="${line//[[:space:]]/}"
      if [ -z "$line" ]; then
        if [ -n "$ENTERED" ]; then break; fi
        continue
      fi
      ENTERED+="$line"
    done
    if [[ "$ENTERED" =~ ^sk-ant-oat[0-9]{2}-[A-Za-z0-9_-]{60,}$ ]]; then return 0; fi
    if [ -z "$ENTERED" ]; then return 1; fi # fin de la saisie
    echo "Ce n'est pas un jeton complet (il commence par sk-ant-oat). Recolle-le, puis appuie deux fois sur Entree."
  done
}

# Saisie sans aucun affichage, meme entre deux lignes (read -s seul la retablit a chaque ligne).
TERMINAL=""
SHOWN=0 # le jeton est peut-etre a l'ecran
hide_typing() {
  if [ -t 0 ]; then TERMINAL=$(stty -g) && stty -echo; fi
}
show_typing() {
  if [ -n "$TERMINAL" ]; then stty "$TERMINAL"; fi
  TERMINAL=""
}
clear_screen() {
  if [ "$SHOWN" = 1 ] && [ -t 1 ]; then printf '\033[H\033[2J\033[3J'; fi # ecran et defilement
  SHOWN=0
}

# Le jeton a verifier, dans un conteneur jetable : la passerelle en service ne le voit pas.
try_candidate() {
  claude_compose run --rm --no-deps -T -v "$CANDIDATE:/run/claude:ro" claude \
    python /app/check.py </dev/null 2>/dev/null | tail -n 1
}

# Appelee a la sortie, quoi qu'il arrive.
# shellcheck disable=SC2317 # par trap
cleanup_connect() {
  ENTERED=""
  show_typing
  clear_screen
  rm -rf "$CANDIDATE" "$DIR"/previous.*
  # Par etiquette : Compose ne retrouve pas un conteneur laisse par « run » (fenetre fermee).
  local service
  for service in claude-login claude-login-proxy; do
    docker ps --all --quiet --filter label=com.docker.compose.project=lorakus-claude \
      --filter "label=com.docker.compose.service=$service" | xargs -r docker rm --force >/dev/null 2>&1 || true
  done
  if ! installed; then
    claude_compose --profile tools down --remove-orphans --timeout 5 >/dev/null 2>&1 || true
  fi
}

cmd_connect() {
  local first=1 answer previous=""
  preflight
  if installed; then first=0; else require_key_chosen; fi
  prepare || fail "l'installation n'a pas pu se faire (voir ci-dessus). Lorakus continue avec la cle API."
  trap cleanup_connect EXIT
  docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true \
    --tmpfs /tmp:size=64m,mode=1777 -e HOME=/tmp -v "$BIN:/opt/claude:ro" \
    "$(release_value LORAKUS_CLAUDE_IMAGE)" /opt/claude/claude --version >/dev/null 2>&1 \
    || fail "Claude Code ne demarre pas sur ce serveur (pages memoire de $(getconf PAGESIZE) octets). Copie ce message dans la conversation."
  start_proxy claude-login-proxy || fail "l'acces a Internet de la connexion ne demarre pas. Rien n'a change."

  echo
  echo "1. Une adresse va s'afficher. Ouvre-la dans ton navigateur et accepte avec ton compte Claude."
  echo "2. La page donne un code : colle-le ici, puis Entree."
  echo "3. Claude affiche alors un jeton (il commence par sk-ant-oat). Selectionne-le et copie-le."
  echo
  SHOWN=1
  claude_compose run --rm claude-login \
    || echo "La connexion ne s'est pas terminee. Si tu as deja un jeton, tu peux quand meme le coller."
  echo
  echo "4. Colle le jeton ici, puis appuie DEUX fois sur Entree. Rien ne s'affiche, c'est voulu."
  hide_typing
  read_token || ENTERED=""
  show_typing
  clear_screen
  [ -n "$ENTERED" ] || fail "aucun jeton saisi : rien n'a change."

  take_lock
  # Un deploiement a pu changer la version pendant la connexion.
  prepare || fail "l'installation n'a pas pu se faire (voir ci-dessus). Rien n'a change."
  mkdir -p "$CANDIDATE"
  printf '%s\n' "$ENTERED" > "$CANDIDATE/token"
  ENTERED=""
  say "Verification du jeton (un tout petit message a Claude)"
  start_proxy claude-proxy || fail "l'acces a Internet de la passerelle ne demarre pas : le jeton n'a pas ete verifie. Rien n'a change."
  answer=$(try_candidate) || answer=""
  case "$answer" in
    ok) ;;
    rate_limited) say "Jeton accepte, mais la limite de ton abonnement est atteinte pour l'instant." ;;
    unpaid) fail "Ce compte Claude n'a pas d'abonnement utilisable, ou son usage payant est allume. Verifie que tu t'es connecte avec le bon compte. Rien n'a change." ;;
    misconfigured) fail "Claude refuse ce jeton. Il a peut-etre ete copie en partie : relance la commande. Rien n'a change." ;;
    *) fail "Claude n'a pas repondu (${answer:-aucune reponse}) : le jeton n'a pas pu etre verifie. Relance la commande dans quelques minutes. Rien n'a change." ;;
  esac

  # Renommage : la passerelle ne lit jamais un jeton a moitie ecrit. Sa date est celle de la saisie.
  if [ "$first" = 0 ]; then previous=$(mktemp "$DIR/previous.XXXXXX") && cp -p "$TOKEN" "$previous"; fi
  mv "$CANDIDATE/token" "$TOKEN"
  say "Demarrage de la passerelle"
  if ! start_gateway || ! restart_api; then
    say "Echec : remise en l'etat d'avant"
    if [ -n "$previous" ]; then mv "$previous" "$TOKEN"; else rm -f "$TOKEN"; fi
    restart_api || fail "l'API n'a pas redemarre : docs/runbooks/api-down.md."
    fail "la passerelle ne demarre pas (docs/runbooks/my-claude.md, « Diagnostiquer »). La cle API repond."
  fi
  if [ -n "$previous" ]; then rm -f "$previous"; fi
  echo
  echo "CONNECTE. Le jeton dure un an ; une alerte previendra un mois avant."
  if [ "$first" = 1 ]; then
    echo "Tes messages passent toujours par la cle API. Etape suivante : la mesure."
    echo "  $APP/infra/deploy/my-claude.sh measure"
  fi
}

cmd_refresh() {
  if ! installed; then
    say "Mon Claude : pas installe, rien a faire"
    return 0
  fi
  say "Mon Claude : mise a jour de la passerelle"
  take_lock # deja tenu quand deploy.sh appelle
  preflight
  prepare || fail "programme ou image indisponible : la passerelle deja la continue"
  start_gateway || fail "la passerelle ne demarre pas"
}

cmd_measure() {
  local peak killed report="$DIR/measure.txt"
  installed || fail "Mon Claude n'est pas installe : my-claude.sh connect"
  preflight
  require_key_chosen
  take_lock
  say "233 messages inventes, l'un apres l'autre. Laisse cette fenetre ouverte."
  # Repart de zero : le pic de memoire sera celui de la mesure.
  start_gateway >/dev/null 2>&1 || fail "la passerelle ne demarre pas"
  # Les objectifs manques sont un resultat, pas une panne : le rapport le dit, on continue.
  claude_compose run --rm --no-deps -T claude-bench </dev/null | tee "$report" || true
  peak=$(claude_compose exec -T claude cat /sys/fs/cgroup/memory.peak </dev/null 2>/dev/null) || peak=""
  killed=$(claude_compose exec -T claude sh -c 'sed -n "s/^oom_kill //p" /sys/fs/cgroup/memory.events' </dev/null 2>/dev/null) || killed=""
  {
    # Bridee a 384 Mo par Docker : aucun arret force veut dire que l'objectif est tenu. Le pic exact
    # n'est donne que par un noyau assez recent.
    if [[ "$peak" =~ ^[0-9]+$ ]]; then peak="$((peak / 1048576)) Mo"; else peak="non donne par ce noyau"; fi
    echo "- Memoire de la passerelle (bridee a 384 Mo) : arrets forces : ${killed:-inconnu}, pic : $peak"
    echo "Claude Code et passerelle : $(release_value LORAKUS_CLAUDE_IMAGE), $(uname -m)"
  } | tee -a "$report"
  echo
  echo "Copie tout ce resultat dans la conversation. Il est aussi garde dans $report."
  echo "Rien n'a change pour tes messages : la cle API repond toujours."
}

cmd_status() {
  local since
  echo "Docker : $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo injoignable)"
  if ! installed; then
    echo "Mon Claude : pas installe (aucun jeton)"
    return 0
  fi
  since=$(stat -c %Y "$TOKEN")
  echo "Jeton saisi le $(date -d "@$since" +%F), expire vers le $(date -d "@$((since + 365 * 86400))" +%F)"
  echo "Choix dans Lorakus : $(chosen)"
  claude_compose ps -a
  # Ni jeton, ni contenu : version, jeton refuse ou non, pannes de suite depuis une heure.
  claude_compose exec -T claude python -c \
    "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8080/health', timeout=5).read().decode())" \
    </dev/null || echo "La passerelle ne repond pas."
}

cmd_remove() {
  take_lock
  say "Retrait du jeton"
  rm -rf "$DIR/token" "$CANDIDATE"
  # L'API d'abord : elle lache le reseau, puis la passerelle peut disparaitre.
  restart_api || fail "l'API n'a pas redemarre : docs/runbooks/api-down.md. Le jeton, lui, est efface."
  say "Arret de la passerelle"
  claude_compose --profile tools down --remove-orphans --timeout 5 || fail "la passerelle n'a pas pu etre retiree. Le jeton, lui, est efface."
  rm -rf "$DIR"
  echo
  echo "RETIRE. La cle API repond. Le jeton efface ici reste valable chez Anthropic : voir docs/runbooks/my-claude.md."
}

main() {
  if [ "$(id -u)" -eq 0 ]; then fail "ne pas lancer en root. Utiliser : sudo -iu deploy $0 ${1:-}"; fi
  [ -f "$RELEASE" ] || fail "aucune version de Lorakus en service dans $ROOT"
  case "${1:-}" in
    connect) cmd_connect ;;
    refresh) cmd_refresh ;;
    measure) cmd_measure ;;
    status) cmd_status ;;
    remove) cmd_remove ;;
    *) fail "usage : my-claude.sh connect | measure | status | remove | refresh" ;;
  esac
}

# Lu en entier avant d'etre execute : un deploiement peut remplacer ce fichier pendant qu'il tourne.
main "$@"
exit
