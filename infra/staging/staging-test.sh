#!/usr/bin/env bash
# Staging ephemere (ADR 0037) : rejoue sur une machine jetable, avec le vrai deploy.sh, tout ce
# que la production va vivre. Lance par deploy.yml avant la production, sur un runner ARM.
#
#   1. installe la version precedente (celle de la production), puis y ecrit une donnee temoin ;
#   2. deploie la nouvelle version par-dessus (sauvegarde avant migration, migrations, sante),
#      puis verifie l'acces public par Caddy (HTTPS avec un certificat local, origine, en-tetes) ;
#   3. retour arriere, puis redeploiement de la nouvelle version (sans objet quand on redeploie
#      la version deja en production : il n'y a pas de version precedente a retrouver) ;
#   4. « Mon Claude » (ADR 0047) : sans jeton, rien ; puis une passerelle impossible a installer ou en
#      panne, qui ne doit ni faire echouer ni annuler un deploiement ;
#   5. sauvegarde quotidienne et alerte de test ;
#   6. restauration de la derniere sauvegarde selon docs/runbooks/restore.md, donnee temoin verifiee.
#
# Variables attendues : PREV_COMMIT, PREV_API_DIGEST, PREV_BACKUP_DIGEST, PREV_WEB_DIGEST (peut
#                       etre vide : version anterieure a l'image web),
#                       NEW_COMMIT, NEW_API_DIGEST, NEW_BACKUP_DIGEST, NEW_WEB_DIGEST,
#                       NEW_CLAUDE_DIGEST (facultatif : sans lui, l'etape 4 est sautee).
#                       STAGING_CLAUDE_REQUIRED=1 (claude.yml) : une passerelle impossible a installer
#                       est un echec. Sans lui, un avertissement : Mon Claude ne bloque jamais l'API.
# Donnees synthetiques uniquement ; B2 est remplace par un dossier local, Discord par une adresse
# inerte. Aucun secret de production n'est utilise.
set -euo pipefail

for var in PREV_COMMIT PREV_API_DIGEST PREV_BACKUP_DIGEST NEW_COMMIT NEW_API_DIGEST NEW_BACKUP_DIGEST NEW_WEB_DIGEST; do
  [ -n "${!var:-}" ] || { echo "Variable manquante : $var" >&2; exit 2; }
done

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="${STAGING_WORK:-$(mktemp -d)}"
export LORAKUS_ROOT="$WORK/lorakus"
DEPLOY="$LORAKUS_ROOT/app/infra/deploy/deploy.sh"
READY_URL=http://127.0.0.1:8001/api/health/ready
# Nom a point : Java (ZAP) n'envoie pas de SNI pour "localhost" et Caddy refuse alors la
# poignee de main. curl resout tout nom en .localhost vers la machine (zap.yml, PR 57).
STAGING_HOST=lorakus.localhost
FAKE_B2="$WORK/fake-b2"
AGE_KEY="$WORK/age.key"

step() {
  echo
  echo "################ $*"
}

fail() {
  echo "STAGING EN ECHEC : $*" >&2
  exit 1
}

# docker compose de la version en service. On utilise le deploy.sh du commit TESTE (et non
# celui de la copie, qui change de version au fil des etapes) : il connait toujours "compose".
dc() {
  "$REPO/infra/deploy/deploy.sh" compose "$@"
}

release_commit() {
  sed -n 's/^LORAKUS_RELEASE_COMMIT=//p' "$LORAKUS_ROOT/release.env"
}

expect_release() {
  local got
  got=$(release_commit)
  [ "$got" = "$1" ] || fail "version en service $got, attendue $1"
  curl -fsS --max-time 5 "$READY_URL" >/dev/null || fail "/api/health/ready ne repond pas"
  echo "OK : version $1 en service et saine"
}

# Deploie la nouvelle version comme le fait deploy.yml : si le script en place ne connait pas
# encore l'image web (protocole 1), un premier passage l'installe, un second ajoute Caddy.
deploy_new() {
  local status
  status=$("$DEPLOY" status)
  if grep -qx 'LORAKUS_DEPLOY_PROTOCOL=2' <<<"$status"; then
    if [ -n "${NEW_CLAUDE_DIGEST:-}" ] && ! grep -qx 'LORAKUS_DEPLOY_CLAUDE=1' <<<"$status"; then
      echo "Script en place anterieur a Mon Claude : deploiement en deux passages"
      "$DEPLOY" deploy "$NEW_COMMIT" "$NEW_API_DIGEST" "$NEW_BACKUP_DIGEST" "$NEW_WEB_DIGEST"
    fi
    "$DEPLOY" deploy "$NEW_COMMIT" "$NEW_API_DIGEST" "$NEW_BACKUP_DIGEST" "$NEW_WEB_DIGEST" \
      ${NEW_CLAUDE_DIGEST:+"$NEW_CLAUDE_DIGEST"}
  else
    echo "Script en place anterieur a l'image web : deploiement en deux passages"
    "$DEPLOY" deploy "$NEW_COMMIT" "$NEW_API_DIGEST" "$NEW_BACKUP_DIGEST"
    "$DEPLOY" deploy "$NEW_COMMIT" "$NEW_API_DIGEST" "$NEW_BACKUP_DIGEST" "$NEW_WEB_DIGEST" \
      ${NEW_CLAUDE_DIGEST:+"$NEW_CLAUDE_DIGEST"}
  fi
  grep -q '^LORAKUS_WEB_IMAGE=' "$LORAKUS_ROOT/release.env" || fail "image web absente de la version en service"
}

# « Partager » sans service worker (D-AL, ADR 0038) : la page qui dit de recommencer, rien dans
# l'adresse. La version en service peut etre anterieure a cette regle (zap.yml teste main avec
# l'outillage de la PR ; redeploiement d'une ancienne version) : on lit le Caddyfile de SON commit.
check_share_fallback() {
  local url=https://$STAGING_HOST/partage caddyfile code
  caddyfile=$(git -C "$LORAKUS_ROOT/app" show "$(release_commit):infra/web/Caddyfile") \
    || fail "Caddyfile de la version en service illisible"
  if ! grep -qE '^[[:space:]]*path /partage$' <<<"$caddyfile"; then
    echo "SAUTE : partage sans service worker, la version $(release_commit) est anterieure a la regle /partage"
    return 0
  fi
  code=$(curl -sk -o /dev/null -w '%{http_code} %{redirect_url}' --form-string text=temoin-partage "$url")
  [ "$code" = "303 $url" ] || fail "partage sans service worker : $code au lieu de 303 $url"
  echo "OK : partage sans service worker (303 vers la page qui dit de recommencer)"
}

# Acces public par Caddy, avec le certificat de la CA locale (LORAKUS_TLS=internal).
check_public_access() {
  local https=https://$STAGING_HOST headers code published
  # Sans quoi le staging echouerait seulement sur les machines de GitHub qui occupent 127.0.0.2:443.
  published=$(docker port lorakus-web-1 8443/tcp) || fail "Caddy ne publie pas son port HTTPS"
  [ "$published" = "127.0.0.1:443" ] || fail "Caddy publie sur $published, attendu 127.0.0.1:443 (compose.staging.yml)"
  curl -fsSk --max-time 10 "$https/api/health/ready" >/dev/null || fail "API injoignable par Caddy en HTTPS"
  headers=$(curl -fsSk -D - -o /dev/null "$https/")
  grep -qiF "content-security-policy: default-src 'self'" <<<"$headers" || fail "CSP absente"
  # Ecriture depuis l'interface : passe le controle d'origine (401 : identifiants faux).
  code=$(curl -sk -o /dev/null -w '%{http_code}' -X POST -H "Origin: https://$STAGING_HOST" \
    -H 'Content-Type: application/json' -d '{"email":"x@example.com","password":"faux"}' \
    "$https/api/v1/auth/login")
  [ "$code" = "401" ] || fail "connexion depuis l'interface : code $code au lieu de 401"
  # Meme ecriture depuis un autre site : refusee avant la route.
  code=$(curl -sk -o /dev/null -w '%{http_code}' -X POST -H 'Origin: https://evil.example' \
    -H 'Content-Type: application/json' -d '{}' "$https/api/v1/auth/login")
  [ "$code" = "403" ] || fail "ecriture d'une autre origine : code $code au lieu de 403"
  check_share_fallback
  code=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $STAGING_HOST" http://127.0.0.1/)
  [ "$code" = "308" ] || fail "HTTP -> HTTPS : code $code au lieu de 308"
  echo "OK : acces public par Caddy (HTTPS, en-tetes, origine, redirection)"
}

# --- « Mon Claude ». Un faux jeton : rien n'est demande a Anthropic (le programme, lui, est
# telecharge chez eux). my-claude.sh est celui de la version en service.
CLAUDE_DIR="$LORAKUS_ROOT/claude"
NOWHERE=http://127.0.0.1:9

# expect_gateway_url oui|non : l'API en service connait-elle la passerelle ?
expect_gateway_url() {
  local got=non
  if docker inspect -f '{{json .Config.Env}}' lorakus-api-1 | grep -qF LORAKUS_CLAUDE_GATEWAY_URL; then got=oui; fi
  [ "$got" = "$1" ] || fail "l'API connait la passerelle : $got, attendu $1"
}

claude_containers() {
  docker ps --quiet --filter label=com.docker.compose.project=lorakus-claude | wc -l
}

# Redeploie la nouvelle version et exige : deploiement reussi, API saine, avertissement ecrit.
deploy_despite() {
  local output
  output=$("$@" "$DEPLOY" deploy "$NEW_COMMIT" "$NEW_API_DIGEST" "$NEW_BACKUP_DIGEST" "$NEW_WEB_DIGEST" \
    "$NEW_CLAUDE_DIGEST" 2>&1) || { echo "$output"; fail "Mon Claude en panne a fait echouer un deploiement"; }
  echo "$output" | tail -n 12
  grep -qF "ATTENTION : Mon Claude n'a pas ete mis a jour" <<<"$output" || fail "panne de Mon Claude passee sous silence"
  expect_release "$NEW_COMMIT"
}

# Le banc demarre dans l'image de production (ni pytest, ni base). Adresse sans personne derriere :
# aucun message ne part. Il doit le dire, et finir en « non atteint ».
measure_starts() {
  local output image
  image=$(sed -n 's/^LORAKUS_CLAUDE_IMAGE=//p' "$LORAKUS_ROOT/release.env")
  if output=$(LORAKUS_CLAUDE_DIR="$CLAUDE_DIR" LORAKUS_CLAUDE_IMAGE="$image" timeout 120 docker compose \
    --project-directory "$LORAKUS_ROOT/app" -f "$LORAKUS_ROOT/app/compose.claude.yml" \
    --env-file "$LORAKUS_ROOT/release.env" run --rm --no-deps -T claude-bench \
    python /bench/gateway_measure.py "$NOWHERE" </dev/null 2>&1); then
    echo "mesure reussie sans passerelle"
    return 1
  fi
  if ! grep -qF "Cas pieges, processus perdu, 5 fois chacun : 0 sur 70" <<<"$output"; then
    echo "$output"
    return 1
  fi
  echo "OK : la mesure demarre dans l'image de production"
}

gateway_answers() {
  local state
  state=$(dc exec -T api python -c \
    "import urllib.request as u; print(u.urlopen('http://claude:8080/health', timeout=5).read().decode())" </dev/null) \
    || return 1
  echo "$state"
  grep -qF '"token_refused": false' <<<"$state"
}

# Un defaut de Mon Claude lui-meme (Anthropic injoignable, passerelle cassee). Exige : un echec. Sinon
# un avertissement, et on le retire : ce n'est jamais une raison de ne pas deployer l'API.
give_up_on_claude() {
  [ "${STAGING_CLAUDE_REQUIRED:-}" != 1 ] || fail "$1"
  echo "::warning::Staging : $1. L'API, elle, se deploie."
  rm -rf "$CLAUDE_DIR"
  dc up -d --wait --no-deps api || fail "l'API ne demarre plus sans Mon Claude"
  docker ps --all --quiet --filter label=com.docker.compose.project=lorakus-claude \
    | xargs -r docker rm --force >/dev/null || true
  expect_gateway_url non
  expect_release "$NEW_COMMIT"
}

check_my_claude() {
  local my_claude="$LORAKUS_ROOT/app/infra/deploy/my-claude.sh"
  grep -q '^LORAKUS_CLAUDE_IMAGE=' "$LORAKUS_ROOT/release.env" || fail "image de Mon Claude absente de la version"

  echo "--- sans jeton : rien n'est installe"
  expect_gateway_url non
  [ "$(claude_containers)" = 0 ] || fail "la passerelle tourne sans jeton"
  [ ! -e "$CLAUDE_DIR" ] || fail "un deploiement sans jeton a cree $CLAUDE_DIR"

  echo "--- jeton la, programme introuvable : l'API se deploie"
  mkdir "$CLAUDE_DIR" && chmod 700 "$CLAUDE_DIR"
  mkdir "$CLAUDE_DIR/token"
  echo "faux-jeton-de-staging" > "$CLAUDE_DIR/token/token"
  deploy_despite env CLAUDE_RELEASES_URL="$NOWHERE"
  expect_gateway_url non

  echo "--- installation, puis l'API rejoint la passerelle"
  if ! timeout 300 "$my_claude" refresh; then
    give_up_on_claude "la passerelle de Mon Claude ne s'installe pas"
    return 0
  fi
  deploy_new
  expect_release "$NEW_COMMIT"
  expect_gateway_url oui
  if ! gateway_answers; then
    give_up_on_claude "l'API ne joint pas la passerelle de Mon Claude"
    return 0
  fi
  if ! measure_starts; then
    give_up_on_claude "la mesure de Mon Claude ne demarre pas"
    return 0
  fi
  docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}' | grep -E 'NAME|claude|api' || true

  echo "--- passerelle et mandataire arretes, programme perdu : l'API se deploie et demarre"
  docker stop --time 5 lorakus-claude-claude-1 lorakus-claude-claude-proxy-1 >/dev/null
  rm -f "$CLAUDE_DIR/bin/claude"
  dc up -d --wait --force-recreate --no-deps api
  deploy_despite env CLAUDE_RELEASES_URL="$NOWHERE"
  expect_gateway_url oui

  echo "--- retrait"
  if ! "$my_claude" remove; then
    give_up_on_claude "retrait de Mon Claude impossible"
    return 0
  fi
  expect_gateway_url non
  [ "$(claude_containers)" = 0 ] || fail "la passerelle tourne encore apres son retrait"
  [ ! -e "$CLAUDE_DIR" ] || fail "il reste un dossier apres le retrait de Mon Claude"
  expect_release "$NEW_COMMIT"
  echo "OK : Mon Claude ne touche jamais au deploiement de l'API"
}

backups() {
  find "$FAKE_B2/daily" -name 'lorakus-*.dump.age' 2>/dev/null | sort
}

marker() {
  dc exec -T postgres psql -U lorakus_admin -d lorakus -qtA \
    -c "select note from lorakus.staging_marker order by id" </dev/null
}

# Qui tient les ports du staging, conteneurs ou programmes de la machine : un port deja pris fait
# echouer le tout premier deploiement, avant qu'une version soit en service.
show_ports() {
  echo "---- conteneurs et ports publies"
  docker ps --all --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}' || true
  echo "---- programmes a l'ecoute sur les ports 80, 443 et 8001"
  sudo -n ss -ltnp '( sport = :80 or sport = :443 or sport = :8001 )' || true
}

on_exit() {
  local status=$?
  if [ "$status" -ne 0 ]; then
    show_ports
  fi
  if [ "$status" -ne 0 ] && [ -f "$LORAKUS_ROOT/release.env" ]; then
    echo "---- etat des services"
    dc ps -a || true
    echo "---- journaux (fin)"
    dc logs --tail 40 api migrate postgres backup || true
    dc logs --tail 40 web 2>/dev/null || true
  fi
  exit "$status"
}
trap on_exit EXIT

step "Preparation de l'hote jetable"
mkdir -p "$LORAKUS_ROOT" "$FAKE_B2"
# Le conteneur de sauvegarde (utilisateur postgres) doit pouvoir ecrire dans le faux B2.
chmod 777 "$FAKE_B2"
# Depot "origin" local dont main est le commit a deployer : deploy.sh verifie l'appartenance a main.
git init --quiet --bare "$WORK/origin.git"
git -C "$REPO" push --quiet "$WORK/origin.git" "$NEW_COMMIT:refs/heads/main"
git -C "$WORK/origin.git" symbolic-ref HEAD refs/heads/main
git clone --quiet "$WORK/origin.git" "$LORAKUS_ROOT/app"
git -C "$LORAKUS_ROOT/app" checkout --quiet --detach "$PREV_COMMIT"
cp "$REPO/infra/staging/compose.staging.yml" "$LORAKUS_ROOT/compose.host.yml"

age-keygen -o "$AGE_KEY" 2>/dev/null
random_hex() { head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
umask 077
cat > "$LORAKUS_ROOT/.env" <<ENV
LORAKUS_ENVIRONMENT=staging
LORAKUS_PUBLIC_HOST=$STAGING_HOST
LORAKUS_TLS=internal
POSTGRES_DB=lorakus
POSTGRES_USER=lorakus_admin
POSTGRES_PASSWORD=$(random_hex)
LORAKUS_MIGRATOR_DB_PASSWORD=$(random_hex)
LORAKUS_APP_DB_PASSWORD=$(random_hex)
GRAFANA_ADMIN_PASSWORD=$(random_hex)
DISCORD_OPS_WEBHOOK_URL=http://127.0.0.1:9/staging-sans-discord
HEALTHCHECKS_PING_URL=http://127.0.0.1:9/staging-sans-sentinelle
B2_KEY_ID=staging
B2_APP_KEY=staging
B2_BUCKET=/fake-b2
BACKUP_AGE_RECIPIENT=$(age-keygen -y "$AGE_KEY")
STAGING_FAKE_B2_DIR=$FAKE_B2
ENV
umask 022

step "1/7 Installation de la version de production ($PREV_COMMIT)"
"$DEPLOY" deploy "$PREV_COMMIT" "$PREV_API_DIGEST" "$PREV_BACKUP_DIGEST" ${PREV_WEB_DIGEST:+"$PREV_WEB_DIGEST"}
expect_release "$PREV_COMMIT"
dc exec -T postgres psql -v ON_ERROR_STOP=1 -U lorakus_migrator -d lorakus -q \
  -c "create table lorakus.staging_marker (id serial primary key, note text not null);
      insert into lorakus.staging_marker (note) values ('ecrite-avant-la-mise-a-jour');" </dev/null
[ "$(marker)" = "ecrite-avant-la-mise-a-jour" ] || fail "donnee temoin non ecrite"

step "2/7 Mise a jour vers la nouvelle version ($NEW_COMMIT)"
postgres_before=$(docker inspect -f '{{.Id}}' lorakus-postgres-1)
deploy_new
expect_release "$NEW_COMMIT"
check_public_access
[ "$(backups | wc -l)" -ge 1 ] || fail "aucune sauvegarde avant migration"
# Si l'image de PostgreSQL a change, la sauvegarde doit etre finie avant le demarrage de la nouvelle.
if [ "$(docker inspect -f '{{.Id}}' lorakus-postgres-1)" != "$postgres_before" ]; then
  postgres_started=$(date -d "$(docker inspect -f '{{.State.StartedAt}}' lorakus-postgres-1)" +%s)
  [ "$(stat -c %Y "$(backups | head -n 1)")" -le "$postgres_started" ] \
    || fail "PostgreSQL a ete remplace avant la sauvegarde"
  echo "OK : base sauvegardee avant le remplacement de PostgreSQL"
fi
[ "$(marker)" = "ecrite-avant-la-mise-a-jour" ] || fail "donnee temoin perdue pendant la mise a jour"

step "3/7 Retour arriere puis redeploiement"
if [ "$PREV_COMMIT" = "$NEW_COMMIT" ]; then
  # Redeploiement de la version deja en production (make deploy relance, reparation) : deploy.sh
  # complete la version en service sans creer de version precedente (meme commit). Le retour
  # arriere n'a donc rien a retrouver ; il a ete verifie au deploiement de cette version.
  echo "Version deja en production : redeploiement, retour arriere sans objet"
  if [ -f "$LORAKUS_ROOT/release.previous.env" ]; then
    fail "un redeploiement du meme commit a cree une version precedente"
  fi
else
  "$DEPLOY" rollback
  expect_release "$PREV_COMMIT"
  if [ -z "${PREV_WEB_DIGEST:-}" ]; then
    # Version d'avant l'image web : Caddy doit avoir disparu avec le retour arriere.
    [ -z "$(docker ps -q --filter name=lorakus-web-1)" ] || fail "Caddy tourne encore apres le retour arriere"
  fi
  deploy_new
  expect_release "$NEW_COMMIT"
  check_public_access
fi

step "4/7 Mon Claude"
if [ -n "${NEW_CLAUDE_DIGEST:-}" ]; then
  check_my_claude
else
  echo "SAUTE : pas d'image de Mon Claude pour cette version"
fi

step "5/7 Sauvegarde quotidienne et alerte de test"
before=$(backups | wc -l)
# Les noms de sauvegarde sont a la seconde pres.
sleep 1
"$DEPLOY" backup
[ "$(backups | wc -l)" -gt "$before" ] || fail "la sauvegarde quotidienne n'a rien produit"
backup_metrics=$(dc exec -T node-exporter cat /textfile/lorakus_backup.prom </dev/null) \
  || fail "fichier de metriques de sauvegarde illisible"
grep -qx 'lorakus_backup_last_success 1' <<<"$backup_metrics" \
  || fail "metrique de sauvegarde absente ou en echec"
"$DEPLOY" alert-test

step "6/7 Restauration (docs/runbooks/restore.md)"
dc exec -T postgres psql -v ON_ERROR_STOP=1 -U lorakus_admin -d lorakus -q \
  -c "insert into lorakus.staging_marker (note) values ('ecrite-apres-la-sauvegarde')" </dev/null
latest=$(backups | tail -n 1)
age --decrypt --identity "$AGE_KEY" --output "$WORK/restore.dump" "$latest"
dc stop api worker
dc exec -T postgres psql -v ON_ERROR_STOP=1 -U lorakus_admin -d lorakus \
  -c 'DROP SCHEMA IF EXISTS lorakus CASCADE' </dev/null
dc exec -T postgres pg_restore -U lorakus_admin -d lorakus --single-transaction --exit-on-error < "$WORK/restore.dump"
dc run --rm -T migrate </dev/null
dc up -d --wait api worker
expect_release "$NEW_COMMIT"
check_public_access
[ "$(marker)" = "ecrite-avant-la-mise-a-jour" ] \
  || fail "apres restauration, la base ne contient pas exactement l'etat sauvegarde : $(marker | tr '\n' ' ')"
[ "$(dc exec -T postgres psql -U lorakus_app -d lorakus -qtA -c 'select count(*) from lorakus.staging_marker' </dev/null)" = "1" ] \
  || fail "lorakus_app ne lit plus les donnees restaurees"

step "7/7 Termine"
echo "Staging reussi : mise a jour, acces public, retour arriere, sauvegarde et restauration verifies."
