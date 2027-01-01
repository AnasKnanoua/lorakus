#!/usr/bin/env bash
# Deploiement de Lorakus. S'execute SUR le serveur, avec l'utilisateur deploy.
#
#   deploy.sh deploy COMMIT EMPREINTE_API EMPREINTE_SAUVEGARDE [EMPREINTE_WEB [EMPREINTE_CLAUDE]]
#                                                                met en service une version
#   deploy.sh rollback                                           revient a la version precedente
#   deploy.sh status                                             affiche la version en service
#   deploy.sh backup                                             sauvegarde (minuteur systemd quotidien)
#   deploy.sh alert-test                                         alerte de test vers Discord
#   deploy.sh compose ARGUMENTS...                               docker compose de la version en service
#   deploy.sh ssh                                                point d'entree de la cle de GitHub
#
# COMMIT : commit de la branche main (40 caracteres). Il fixe la CONFIGURATION (fichiers Compose,
#          Prometheus, Grafana...), recuperee depuis le depot public.
# EMPREINTE : sha256 de l'image publiee sur GHCR. Elle fixe le CODE execute.
# EMPREINTE_WEB (a partir de la PR 35) : image de Caddy et de l'interface. Une version sans
#          image web (anterieure) ne demarre pas le service web (profil Compose "web").
#
# EMPREINTE_CLAUDE : passerelle de « Mon Claude » (ADR 0047). Seulement notee, et demarree si un jeton
#          est installe (my-claude.sh). Elle ne fait jamais echouer ni annuler un deploiement.
#
# Protocole : `status` affiche LORAKUS_DEPLOY_PROTOCOL. Le workflow deploy.yml n'envoie
# l'empreinte web qu'a un serveur dont le script la connait (protocole 2) ; sinon il deploie
# d'abord sans elle, ce qui installe ce script, puis recommence avec elle. La ligne
# LORAKUS_DEPLOY_CLAUDE=1 dit de meme que ce script connait l'empreinte de la passerelle.
#
# Deroulement d'un deploiement : sauvegarde de la base encore en service -> demarrage de la
# nouvelle base -> migrations -> demarrage -> test de /api/health/ready. Avant la fin de la
# sauvegarde, aucun service n'est touche. Ensuite, si une etape echoue, la version precedente est
# remise en service.
set -euo pipefail

# Fichiers lisibles par les conteneurs (configuration montee en lecture seule).
umask 022

ROOT="${LORAKUS_ROOT:-/opt/lorakus}"
APP="$ROOT/app"                        # copie du depot, positionnee sur le commit deploye
ENV_FILE="$ROOT/.env"                  # secrets, crees par init-env.sh
RELEASE="$ROOT/release.env"            # version en service
PREVIOUS="$ROOT/release.previous.env"  # version precedente (pour rollback)
NEXT="$ROOT/release.next.env"          # version en cours de deploiement
LOCK="$ROOT/deploy.lock"
# Surcharges propres a un hote, hors depot (facultatif). Absent en production ; le staging
# ephemere de la CI s'en sert pour remplacer B2 par un dossier local (infra/staging/).
HOST_COMPOSE="$ROOT/compose.host.yml"
REGISTRY="${LORAKUS_REGISTRY:-ghcr.io/anasknanoua}"
READY_URL="${LORAKUS_READY_URL:-http://127.0.0.1:8001/api/health/ready}"
DEPLOY_PROTOCOL=2
DIGEST_RE='^sha256:[0-9a-f]{64}$'

say() {
  echo "==> $*"
}

fail() {
  echo "ECHEC : $*" >&2
  exit 1
}

# docker compose avec tous les fichiers de la production. $1 = fichier de version a utiliser.
# La commande est aussi disponible sous forme de tableau (COMPOSE_CMD), pour la passer a un
# autre script.
compose_command() {
  COMPOSE_CMD=(docker compose --project-directory "$APP"
    -f "$APP/compose.yml" -f "$APP/compose.observability.yml" -f "$APP/compose.prod.yml")
  if [ -f "$HOST_COMPOSE" ]; then
    COMPOSE_CMD+=(-f "$HOST_COMPOSE")
  fi
  # « Mon Claude » seulement s'il est installe. Le reseau est verifie ici : l'API refuserait de
  # demarrer sans lui. Le fichier l'est aussi : $APP peut etre sur une version anterieure.
  if [ -s "$ROOT/claude/token/token" ] && [ -f "$APP/compose.claude-api.yml" ] \
    && docker network inspect lorakus-claude >/dev/null 2>&1; then
    COMPOSE_CMD+=(-f "$APP/compose.claude-api.yml")
  fi
  # Caddy seulement si la version a une image web (sinon le profil reste inactif).
  if [ -n "$(release_value "$1" LORAKUS_WEB_IMAGE)" ]; then
    COMPOSE_CMD+=(--profile web)
  fi
  COMPOSE_CMD+=(--env-file "$ENV_FILE" --env-file "$1")
}

compose() {
  local -a COMPOSE_CMD
  compose_command "$1"
  shift
  "${COMPOSE_CMD[@]}" "$@"
}

# Une seule operation a la fois (deploiement, retour arriere, sauvegarde).
# Le verrou reste tenu quand le script se relance lui-meme.
# $1 (facultatif) : secondes d'attente si le verrou est pris ; sans valeur, refus immediat.
take_lock() {
  local wait="${1:-}"
  if [ "${LORAKUS_DEPLOY_LOCKED:-}" = "1" ]; then
    return 0
  fi
  exec 9>"$LOCK"
  if [ -n "$wait" ]; then
    flock -w "$wait" 9 || fail "verrou toujours pris apres $wait s (deploiement bloque ?)"
  else
    flock -n 9 || fail "un autre deploiement est deja en cours"
  fi
  export LORAKUS_DEPLOY_LOCKED=1
}

# Place la copie du depot sur un commit, apres avoir verifie qu'il appartient bien a main.
checkout_commit() {
  local commit="$1"
  git -C "$APP" fetch --quiet origin main
  git -C "$APP" merge-base --is-ancestor "$commit" origin/main \
    || fail "le commit $commit n'appartient pas a la branche main"
  git -C "$APP" checkout --quiet --force --detach "$commit"
}

release_value() {
  [ -f "$1" ] || return 0
  sed -n "s/^$2=//p" "$1"
}

write_release() {
  local file="$1" commit="$2" api="$3" backup="$4" web="${5:-}" claude="${6:-}" tmp
  tmp=$(mktemp "$file.XXXXXX")
  {
    echo "LORAKUS_RELEASE_COMMIT=$commit"
    echo "LORAKUS_API_IMAGE=$api"
    echo "LORAKUS_BACKUP_IMAGE=$backup"
    if [ -n "$web" ]; then
      echo "LORAKUS_WEB_IMAGE=$web"
    fi
    if [ -n "$claude" ]; then
      echo "LORAKUS_CLAUDE_IMAGE=$claude"
    fi
    echo "LORAKUS_RELEASED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  } > "$tmp"
  chmod 644 "$tmp"
  mv "$tmp" "$file"
}

same_release() {
  [ -f "$1" ] && [ -f "$2" ] \
    && [ "$(release_value "$1" LORAKUS_RELEASE_COMMIT)" = "$(release_value "$2" LORAKUS_RELEASE_COMMIT)" ] \
    && [ "$(release_value "$1" LORAKUS_API_IMAGE)" = "$(release_value "$2" LORAKUS_API_IMAGE)" ] \
    && [ "$(release_value "$1" LORAKUS_BACKUP_IMAGE)" = "$(release_value "$2" LORAKUS_BACKUP_IMAGE)" ] \
    && [ "$(release_value "$1" LORAKUS_WEB_IMAGE)" = "$(release_value "$2" LORAKUS_WEB_IMAGE)" ] \
    && [ "$(release_value "$1" LORAKUS_CLAUDE_IMAGE)" = "$(release_value "$2" LORAKUS_CLAUDE_IMAGE)" ]
}

wait_ready() {
  local attempt
  for attempt in $(seq 1 15); do
    if curl -fsS --max-time 5 -o /dev/null "$READY_URL"; then
      say "API prete (essai $attempt)"
      return 0
    fi
    sleep 2
  done
  return 1
}

# Les services d'observabilite lisent leur configuration (fichiers du depot montes en lecture
# seule) au demarrage seulement : docker compose ne les recree pas quand seuls ces fichiers
# changent. On les recree donc a chaque mise en service (leurs donnees restent dans les volumes).
OBSERVABILITY_SERVICES=(prometheus alertmanager grafana)

start_services() {
  local release_file="$1"
  # La base d'abord, puis un worker NEUF : dans les versions sans JobsStoppedError, un worker sous
  # lequel PostgreSQL redemarre n'execute plus aucun job (rappels, Telegram) tout en paraissant sain.
  # Un retour arriere peut ramener une telle version, et Compose ne recree le worker que si son image
  # ou ses reglages changent.
  compose "$release_file" up -d --wait postgres || return 1
  compose "$release_file" up -d --no-deps --force-recreate worker || return 1
  compose "$release_file" up -d --wait --remove-orphans || return 1
  compose "$release_file" up -d --wait --no-deps --force-recreate "${OBSERVABILITY_SERVICES[@]}" || return 1
}

# Met une version en service. Renvoie 1 a la premiere etape en echec (rien n'est masque).
activate() {
  local mode="$1" release_file="$2"
  if [ "$mode" = "deploy" ]; then
    say "Demarrage de PostgreSQL"
    compose "$release_file" up -d --wait postgres || return 1
    say "Migrations"
    compose "$release_file" run --rm -T migrate </dev/null || return 1
  fi
  say "Demarrage des services"
  start_services "$release_file" || return 1
  say "Test de $READY_URL"
  wait_ready || return 1
}

# Supprime les images Lorakus qui ne servent plus : tout ce qui, dans NOTRE registre, n'est ni
# la version en service ni la precedente (gardee pour un retour arriere sans telechargement).
# Sans cela, chaque deploiement laisse ses images sur le disque jusqu'a le remplir.
# Jamais un volume, jamais une image d'un autre projet ou d'un autre registre. docker refuse de
# lui-meme une image qu'un conteneur utilise encore. Au mieux : une erreur ici ne change rien
# au deploiement, deja reussi.
prune_images() {
  local file keep="" ref removed=0
  for file in "$RELEASE" "$PREVIOUS"; do
    if [ -f "$file" ]; then
      keep+=$(sed -n 's/^LORAKUS_[A-Z]*_IMAGE=//p' "$file")$'\n'
    fi
  done
  # Sans version connue, on ne sait pas quoi garder : on ne supprime rien.
  if ! grep -q . <<<"$keep"; then
    return 0
  fi
  while read -r ref; do
    case "$ref" in
      "$REGISTRY"/lorakus-*@sha256:*) ;;
      *) continue ;;
    esac
    if grep -qxF -- "$ref" <<<"$keep"; then
      continue
    fi
    if docker image rm "$ref" >/dev/null 2>&1; then
      removed=$((removed + 1))
    fi
  done < <(docker image ls --digests --format '{{.Repository}}@{{.Digest}}' 2>/dev/null || true)
  say "Anciennes images supprimees : $removed"
}

# Remet la configuration (copie du depot) sur la version enregistree dans release.env.
checkout_release() {
  local commit
  commit=$(release_value "$RELEASE" LORAKUS_RELEASE_COMMIT)
  git -C "$APP" checkout --quiet --force --detach "$commit"
}

STALE_CONFIG="ATTENTION : $APP est reste sur la nouvelle configuration ; le remettre sur le commit de $RELEASE avant toute autre commande (docs/runbooks/deploy-failed.md, action 5)"

# Abandon avant d'avoir demarre la nouvelle version. La configuration de la nouvelle version est deja en
# place : la laisser ferait changer l'image de PostgreSQL a la prochaine commande compose, par
# exemple la sauvegarde de nuit.
abandon() {
  trap - EXIT
  rm -f "$NEXT"
  if [ -f "$RELEASE" ] && ! checkout_release; then
    fail "$1 (la nouvelle version n'a pas ete demarree). $STALE_CONFIG"
  fi
  fail "$1 (la nouvelle version n'a pas ete demarree)"
}

# Arret imprevu (disque plein, connexion coupee) avant d'avoir demarre la nouvelle version : meme
# remise en place, sans message garanti.
abandon_on_exit() {
  rm -f "$NEXT" || true
  if [ -f "$RELEASE" ]; then
    checkout_release || true
  fi
}

# Sauvegarde avant migration, sur la base ENCORE EN SERVICE.
# - La base est (re)demarree avec la configuration de la version en service. Sans effet si elle
#   tourne deja, ce qui est le cas normal.
# - --no-deps : sinon Compose applique d'abord la nouvelle configuration a postgres, dont la
#   sauvegarde depend, et remplace la base avant de la sauvegarder (vu le 2026-12-25).
# - Image de sauvegarde de la NOUVELLE version. Celle en service peut etre plus ancienne que le
#   schema (apres un retour arriere) et ne plus savoir le lire : ex. pg_dump sans
#   --enable-row-security. Et pg_dump lit un serveur de sa version majeure ou d'une plus ancienne,
#   jamais d'une plus recente : la nouvelle image convient donc a la base en service.
backup_before_deploy() {
  local commit="$1"
  checkout_release || abandon "configuration de la version en service introuvable : deploiement annule"
  if ! compose "$RELEASE" up -d --wait postgres; then
    # La base en service etait deja arretee ou en panne : dire son etat, pas « rien n'a change ».
    compose "$RELEASE" ps -a postgres || true
    database_failure "$RELEASE"
    trap - EXIT
    rm -f "$NEXT"
    fail "la base de la version en service n'est pas en bon etat (voir ci-dessus) : pas de sauvegarde, deploiement annule. La nouvelle version n'a pas ete demarree"
  fi
  git -C "$APP" checkout --quiet --force --detach "$commit" \
    || abandon "configuration de la nouvelle version introuvable : deploiement annule"
  compose "$NEXT" run --rm --no-deps -T backup </dev/null \
    || abandon "sauvegarde impossible : deploiement annule"
}

# Pourquoi la base a refuse de demarrer. Seulement les erreurs fatales : ces lignes finissent dans
# le journal public de GitHub, et une erreur SQL ordinaire peut citer une donnee. Le motif porte sur
# le niveau de la ligne (« date heure fuseau [processus] FATAL: »), jamais sur son texte.
database_failure() {
  compose "$1" logs --no-color --no-log-prefix --tail 200 postgres 2>/dev/null \
    | grep -E '^[0-9-]+ [0-9:.]+ [A-Z]+ \[[0-9]+\] (FATAL|PANIC):|^Error: ' | tail -n 5 || true
}

# Remet en service la version enregistree dans release.env.
restore_current() {
  checkout_release || return 1
  start_services "$RELEASE" || return 1
  wait_ready || return 1
}

cmd_deploy() {
  local commit="${1:-}" api_digest="${2:-}" backup_digest="${3:-}" web_digest="${4:-}"
  local claude_digest="${5:-}" web="" claude=""
  [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || fail "commit invalide (40 caracteres hexadecimaux attendus)"
  [[ "$api_digest" =~ $DIGEST_RE ]] || fail "empreinte de l'image API invalide"
  [[ "$backup_digest" =~ $DIGEST_RE ]] || fail "empreinte de l'image de sauvegarde invalide"
  if [ -n "$web_digest" ]; then
    [[ "$web_digest" =~ $DIGEST_RE ]] || fail "empreinte de l'image web invalide"
    web="$REGISTRY/lorakus-web@$web_digest"
  fi
  if [ -n "$claude_digest" ]; then
    [[ "$claude_digest" =~ $DIGEST_RE ]] || fail "empreinte de l'image de Mon Claude invalide"
    claude="$REGISTRY/lorakus-claude@$claude_digest"
  fi
  [ -f "$ENV_FILE" ] || fail "$ENV_FILE absent : lancer d'abord infra/deploy/init-env.sh"

  take_lock
  say "Configuration : commit $commit"
  checkout_commit "$commit"
  # On relance le script tel qu'il existe dans le commit deploye.
  exec "$APP/infra/deploy/deploy.sh" apply deploy "$commit" \
    "$REGISTRY/lorakus-api@$api_digest" "$REGISTRY/lorakus-backup@$backup_digest" "$web" "$claude"
}

cmd_rollback() {
  [ -f "$PREVIOUS" ] || fail "aucune version precedente enregistree"
  local commit api backup web claude
  commit=$(release_value "$PREVIOUS" LORAKUS_RELEASE_COMMIT)
  api=$(release_value "$PREVIOUS" LORAKUS_API_IMAGE)
  backup=$(release_value "$PREVIOUS" LORAKUS_BACKUP_IMAGE)
  web=$(release_value "$PREVIOUS" LORAKUS_WEB_IMAGE)
  claude=$(release_value "$PREVIOUS" LORAKUS_CLAUDE_IMAGE)

  take_lock
  say "Retour a la version precedente : commit $commit"
  checkout_commit "$commit"
  exec "$APP/infra/deploy/deploy.sh" apply rollback "$commit" "$api" "$backup" "$web" "$claude"
}

# Etape interne, lancee par deploy et rollback une fois la configuration en place.
cmd_apply() {
  local mode="${1:-}" commit="${2:-}" api="${3:-}" backup="${4:-}" web="${5:-}" claude="${6:-}"
  [ "${LORAKUS_DEPLOY_LOCKED:-}" = "1" ] || fail "apply est une etape interne : utiliser deploy ou rollback"
  [ "$mode" = "deploy" ] || [ "$mode" = "rollback" ] || fail "mode inconnu : $mode"

  trap abandon_on_exit EXIT

  # Nouveaux secrets internes de cette version, avant tout demarrage. Lance depuis le
  # commit deploye : une nouvelle version apporte elle-meme ses secrets (jamais une valeur
  # existante n'est modifiee).
  "$APP/infra/deploy/init-env.sh" --generated-only "$ENV_FILE" \
    || abandon "creation des nouveaux secrets impossible"

  write_release "$NEXT" "$commit" "$api" "$backup" "$web" "$claude"

  say "Telechargement des images"
  compose "$NEXT" --profile tools pull --quiet || abandon "telechargement des images impossible"

  # Pas de sauvegarde au premier deploiement (la base n'existe pas encore).
  if [ "$mode" = "deploy" ] && [ -f "$RELEASE" ] && [ "${LORAKUS_DEPLOY_SKIP_BACKUP:-}" != "1" ]; then
    say "Sauvegarde avant migration (base encore en service)"
    backup_before_deploy "$commit"
  fi

  # A partir d'ici, des services changent : un echec passe par le retour automatique.
  trap - EXIT
  if ! activate "$mode" "$NEXT"; then
    if [ -f "$RELEASE" ]; then
      # Avant de la remplacer : ce que la version refusee a dit (sinon ses journaux disparaissent).
      # release.next.env est encore la : compose en a besoin pour lire ces journaux.
      say "Echec : journaux de la nouvelle version"
      compose "$NEXT" ps -a || true
      compose "$NEXT" logs --no-color --tail 80 api migrate || true
      database_failure "$NEXT"
      if [ -n "$web" ]; then
        compose "$NEXT" logs --no-color --tail 40 web || true
      fi
      rm -f "$NEXT"
      say "Echec : remise en service de la version en place avant ce deploiement"
      if ! checkout_release; then
        fail "retour automatique impossible : des services de la nouvelle version tournent peut-etre encore. $STALE_CONFIG"
      fi
      if ! restore_current; then
        compose "$RELEASE" ps -a || true
        database_failure "$RELEASE"
        if curl -fsS --max-time 5 -o /dev/null "$READY_URL"; then
          fail "retour automatique incomplet : l'API de la version precedente repond, mais un service au moins n'est pas en bon etat (voir ci-dessus)"
        fi
        fail "le retour automatique a aussi echoue : le site est en panne. Etat des services ci-dessus, version attendue dans $RELEASE ; intervention manuelle necessaire"
      fi
      fail "la nouvelle version n'a pas demarre correctement ; la version precedente est de nouveau en service"
    fi
    rm -f "$NEXT"
    fail "premier deploiement en echec : voir les journaux avec docker compose logs"
  fi

  # Succes : la version en service devient la precedente, la nouvelle devient la version en service.
  # Meme commit avec d'autres images (second passage d'un deploiement en deux temps, ou image
  # ajoutee) : la version en service est seulement completee. La precedente reste la vraie
  # version d'avant, sinon un retour arriere ramenerait l'etat intermediaire du premier passage.
  if same_release "$NEXT" "$RELEASE"; then
    rm -f "$NEXT"
  elif [ "$(release_value "$NEXT" LORAKUS_RELEASE_COMMIT)" = "$(release_value "$RELEASE" LORAKUS_RELEASE_COMMIT)" ]; then
    mv "$NEXT" "$RELEASE"
  else
    if [ -f "$RELEASE" ]; then
      mv "$RELEASE" "$PREVIOUS"
    fi
    mv "$NEXT" "$RELEASE"
  fi
  say "Version en service :"
  cat "$RELEASE"
  # Apres coup, et au mieux : l'API est deja en service, et la cle d'API repond sans la passerelle.
  timeout "${LORAKUS_CLAUDE_TIMEOUT:-300}" "$APP/infra/deploy/my-claude.sh" refresh </dev/null \
    || say "ATTENTION : Mon Claude n'a pas ete mis a jour (voir ci-dessus). Le deploiement est reussi ; docs/runbooks/my-claude.md"
  prune_images || say "Nettoyage des anciennes images impossible (sans effet sur le deploiement)"
}

# Sauvegarde de la version en service. Lancee chaque nuit par le minuteur lorakus-backup.timer.
# Si un deploiement est en cours, elle attend qu'il se termine (30 minutes au plus).
cmd_backup() {
  [ -f "$RELEASE" ] || fail "aucune version deployee : rien a sauvegarder"
  [ -f "$ENV_FILE" ] || fail "$ENV_FILE absent"
  take_lock 1800
  say "Sauvegarde de la version en service"
  # -T et </dev/null : docker compose run ne doit jamais lire l'entree standard.
  compose "$RELEASE" run --rm -T backup </dev/null
}

# Alerte de test : verifie la chaine Alertmanager -> Discord et le label d'environnement.
cmd_alert_test() {
  [ -f "$RELEASE" ] || fail "aucune version deployee"
  local -a COMPOSE_CMD
  compose_command "$RELEASE"
  "$APP/infra/observability/alert-test.sh" "${COMPOSE_CMD[@]}"
}

# docker compose avec la configuration de la version en service (runbooks, staging).
cmd_compose() {
  [ -f "$RELEASE" ] || fail "aucune version deployee"
  compose "$RELEASE" "$@"
}

cmd_status() {
  # Lu par deploy.yml : ce script accepte-t-il l'empreinte de l'image web ?
  echo "LORAKUS_DEPLOY_PROTOCOL=$DEPLOY_PROTOCOL"
  # Ligne a part : changer le numero ferait croire a un ancien workflow que ce script est trop vieux.
  echo "LORAKUS_DEPLOY_CLAUDE=1"
  if [ -f "$RELEASE" ]; then
    echo "--- en service"
    cat "$RELEASE"
  else
    echo "Aucune version deployee."
  fi
  if [ -f "$PREVIOUS" ]; then
    echo "--- precedente"
    cat "$PREVIOUS"
  fi
}

# La cle SSH confiee a GitHub est limitee a ce point d'entree (voir DEPLOYMENT.md) : elle ne peut
# pas ouvrir de terminal. La commande demandee est lue mot par mot, jamais executee telle quelle.
cmd_ssh() {
  local -a words
  read -r -a words <<< "${SSH_ORIGINAL_COMMAND:-}"
  case "${words[0]:-}" in
    deploy)
      [ "${#words[@]}" -ge 4 ] && [ "${#words[@]}" -le 6 ] \
        || fail "usage : deploy COMMIT EMPREINTE_API EMPREINTE_SAUVEGARDE [EMPREINTE_WEB [EMPREINTE_CLAUDE]]"
      cmd_deploy "${words[1]}" "${words[2]}" "${words[3]}" "${words[4]:-}" "${words[5]:-}"
      ;;
    rollback)
      [ "${#words[@]}" -eq 1 ] || fail "usage : rollback"
      cmd_rollback
      ;;
    status)
      [ "${#words[@]}" -eq 1 ] || fail "usage : status"
      cmd_status
      ;;
    *) fail "commande refusee (autorisees : deploy, rollback, status)" ;;
  esac
}

main() {
  local command="${1:-}"
  if [ "$#" -gt 0 ]; then
    shift
  fi
  case "$command" in
    deploy) cmd_deploy "$@" ;;
    rollback) cmd_rollback ;;
    apply) cmd_apply "$@" ;;
    status) cmd_status ;;
    backup) cmd_backup ;;
    alert-test) cmd_alert_test ;;
    compose) cmd_compose "$@" ;;
    ssh) cmd_ssh ;;
    *) fail "usage : deploy.sh deploy COMMIT EMPREINTE_API EMPREINTE_SAUVEGARDE [EMPREINTE_WEB [EMPREINTE_CLAUDE]] | rollback | status | backup | alert-test | compose ..." ;;
  esac
}

# Tout le script est lu avant d'etre execute (fonction main + exit) : il peut ainsi changer
# de version sous ses propres pieds pendant un deploiement sans se melanger les lignes.
main "$@"
exit
