#!/usr/bin/env bash
# Cree ou complete le fichier des secrets de production, SUR le serveur.
#   init-env.sh [--generated-only] [FICHIER]      (par defaut : /opt/lorakus/.env)
# --generated-only : n'ajoute que les secrets tires au hasard, sans rien demander. deploy.sh
#   l'appelle a chaque deploiement : un nouveau secret interne arrive donc tout seul.
# - Les mots de passe internes sont tires au hasard ici meme : ils ne quittent jamais le serveur.
# - Les valeurs venant de services externes (Discord, Backblaze B2, age, Anthropic, Mistral, Groq,
#   Telegram) sont demandees au clavier.
# - Une valeur deja presente n'est JAMAIS modifiee : relancer le script est sans danger, et
#   PostgreSQL garde les mots de passe choisis a la creation de la base.
set -euo pipefail

ARGS="$*"  # pour les messages d'erreur, avant que les options soient consommees
GENERATED_ONLY=0
if [ "${1:-}" = "--generated-only" ]; then
  GENERATED_ONLY=1
  shift
fi
ENV_FILE="${1:-/opt/lorakus/.env}"

# Le script remplace le fichier (put) : le nouveau appartient a qui le lance. Lance par root
# (sudo), il rendait .env illisible pour deploy, et le deploiement suivant echouait
# (constate le 2026-11-12). On refuse donc root et tout autre utilisateur que le proprietaire.
if [ "$(id -u)" -eq 0 ]; then
  echo "Refuse : ne pas lancer ce script en root (sudo). Utiliser : sudo -iu deploy $0 $ARGS" >&2
  exit 1
fi
if [ -e "$ENV_FILE" ] && [ "$(stat -c %u "$ENV_FILE")" != "$(id -u)" ]; then
  owner=$(stat -c %U "$ENV_FILE")
  echo "Refuse : $ENV_FILE appartient a $owner. Lancer en tant que $owner : sudo -iu $owner $0 $ARGS" >&2
  exit 1
fi

# Le fichier n'est lisible que par son proprietaire (droits 600).
umask 077
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"

has() {
  grep -q "^$1=." "$ENV_FILE"
}

put() {
  # Retire une eventuelle ligne vide pour cette cle, puis ajoute la valeur.
  local tmp
  tmp=$(mktemp "$ENV_FILE.XXXXXX")
  grep -v "^$1=" "$ENV_FILE" > "$tmp" || true
  printf '%s=%s\n' "$1" "$2" >> "$tmp"
  mv "$tmp" "$ENV_FILE"
}

# 48 caracteres hexadecimaux tires du generateur aleatoire du noyau.
random_hex() {
  head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'
}

fixed() {
  if has "$1"; then
    [ "$GENERATED_ONLY" = 1 ] || echo "  conserve   $1"
  else
    put "$1" "$2"
    echo "  ajoute     $1"
  fi
}

generated() {
  if has "$1"; then
    [ "$GENERATED_ONLY" = 1 ] || echo "  conserve   $1"
  else
    put "$1" "${2:-$(random_hex)}"
    echo "  genere     $1"
  fi
}

# Cle de 32 octets (AES-256), en 64 caracteres hexadecimaux.
random_key() {
  head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'
}

# asked CLE "question" MOTIF secret|visible
# Un motif qui admet le vide rend la valeur facultative : Entree passe, sans rien ecrire.
asked() {
  local key="$1" question="$2" pattern="$3" mode="$4" value
  if has "$key"; then
    echo "  conserve   $key"
    return 0
  fi
  while true; do
    if [ "$mode" = "secret" ]; then
      # -s : la saisie ne s'affiche pas a l'ecran.
      read -r -s -p "$question : " value
      echo
    else
      read -r -p "$question : " value
    fi
    if [[ "$value" =~ $pattern ]]; then
      break
    fi
    echo "  Valeur refusee (format inattendu), recommence." >&2
  done
  if [ -z "$value" ]; then
    echo "  passe      $key"
    return 0
  fi
  put "$key" "$value"
  echo "  enregistre $key"
}

[ "$GENERATED_ONLY" = 1 ] || echo "Fichier : $ENV_FILE"

fixed LORAKUS_ENVIRONMENT production
fixed POSTGRES_DB lorakus
fixed POSTGRES_USER lorakus_admin
generated POSTGRES_PASSWORD
generated LORAKUS_MIGRATOR_DB_PASSWORD
generated LORAKUS_APP_DB_PASSWORD
generated GRAFANA_ADMIN_PASSWORD
# Chiffrement des secrets TOTP en base. A COPIER aussi dans le gestionnaire de mots de
# passe : elle n'est pas dans les sauvegardes, et sans elle les secrets TOTP sont perdus.
generated LORAKUS_FIELD_ENCRYPTION_KEY "$(random_key)"
# Chiffrement des adresses ICS secretes (ADR 0041) : API et worker. Hors sauvegardes ; la
# perdre oblige seulement a recopier les adresses des calendriers.
generated LORAKUS_CONNECTOR_ENCRYPTION_KEY "$(random_key)"
# Paire VAPID des notifications Web Push (ADR 0042), courbe P-256, en hexadecimal : la cle
# privee (64 caracteres) au seul worker, la publique (130) a l'API et au worker. Hors
# sauvegardes ; la perdre oblige seulement a reactiver les notifications sur chaque appareil.
vapid_pair() {
  if has LORAKUS_VAPID_PRIVATE_KEY; then
    has LORAKUS_VAPID_PUBLIC_KEY || { echo "LORAKUS_VAPID_PUBLIC_KEY manquante" >&2; exit 1; }
    [ "$GENERATED_ONLY" = 1 ] || echo "  conserve   LORAKUS_VAPID_PRIVATE_KEY"
    return 0
  fi
  local der
  # Cle EC au format SEC1 (DER) : 30 77 02 01 01 04 20 <32 octets prives> ... 03 42 00 <65>.
  der=$(openssl ecparam -name prime256v1 -genkey -noout -outform DER | od -An -tx1 | tr -d ' \n')
  if [ "${#der}" -ne 242 ] || [ "${der:0:14}" != "30770201010420" ] || [ "${der:112:2}" != "04" ]; then
    echo "cle VAPID : format OpenSSL inattendu" >&2
    exit 1
  fi
  put LORAKUS_VAPID_PRIVATE_KEY "${der:14:64}"
  put LORAKUS_VAPID_PUBLIC_KEY "${der:112:130}"
  echo "  genere     LORAKUS_VAPID_PRIVATE_KEY et LORAKUS_VAPID_PUBLIC_KEY"
}
vapid_pair

if [ "$GENERATED_ONLY" = 1 ]; then
  chmod 600 "$ENV_FILE"
  exit 0
fi

asked DISCORD_OPS_WEBHOOK_URL "URL du webhook Discord (#lorakus-infra)" '^https://(discord|discordapp)\.com/api/webhooks/[0-9]+/[A-Za-z0-9_-]+$' secret
asked B2_KEY_ID "Identifiant de la cle B2 (keyID)" '^[A-Za-z0-9]+$' visible
asked B2_APP_KEY "Cle d'application B2 (applicationKey)" '^[A-Za-z0-9/+_-]+$' secret
asked B2_BUCKET "Nom du bucket B2" '^[a-z0-9][a-z0-9-]+$' visible
asked BACKUP_AGE_RECIPIENT "Cle PUBLIQUE age (commence par age1)" '^age1[a-z0-9]+$' visible
# Cle d'API Anthropic (D-D) : creer une cle dediee « lorakus-prod » dans la console, avec un
# credit prepaye et le rechargement automatique desactive.
asked LORAKUS_ANTHROPIC_API_KEY "Cle d'API Anthropic (commence par sk-ant-)" '^sk-ant-[A-Za-z0-9_-]{20,}$' secret
# Cle d'API Mistral (PR 63b, ADR 0045) : transcription de la voix, moteur par defaut. Refuser
# l'entrainement sur les donnees dans le compte avant de creer la cle. Mistral ne documente pas
# le format de ses cles : la regle n'ecarte qu'une saisie coupee ou avec des espaces.
# Facultative : sans elle, Groq transcrit.
asked LORAKUS_MISTRAL_API_KEY "Cle d'API Mistral (Entree pour passer)" '^([A-Za-z0-9_-]{20,})?$' secret
# Cle d'API Groq (PR 63, ADR 0045) : autre moteur de transcription. Compte gratuit, sans carte
# bancaire ; activer « Zero Data Retention » (Settings > Data Controls) avant de creer la cle.
asked LORAKUS_GROQ_API_KEY "Cle d'API Groq (commence par gsk_)" '^gsk_[A-Za-z0-9]{20,}$' secret
asked HEALTHCHECKS_PING_URL "Adresse de ping healthchecks.io (sentinelle externe)" '^https://hc-ping\.com/[0-9a-f-]{36}$' secret
# Bot Telegram (P5, PR 54) : jeton donne par BotFather (« 123456789:AA... »), au seul worker.
asked TELEGRAM_BOT_TOKEN "Jeton du bot Telegram (BotFather)" '^[0-9]{5,15}:[A-Za-z0-9_-]{30,60}$' secret

chmod 600 "$ENV_FILE"
echo "Termine. Aucun secret n'a ete affiche."
