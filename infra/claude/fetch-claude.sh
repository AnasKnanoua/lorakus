#!/usr/bin/env bash
# Telecharge Claude Code chez Anthropic, a la version epinglee, et le verifie (ADR 0047).
#   fetch-claude.sh <dossier> [amd64|arm64]     cree <dossier>/claude
#
# Jamais dans une image ni un artefact de CI : le depot est public, ce serait le redistribuer.
# Deux controles, contre des valeurs ecrites ici : la signature du manifeste par Anthropic, et la
# somme du programme. Changer de version : une version publiee depuis au moins 14 jours, les deux
# sommes lues dans son manifeste signe, puis `make claude-check` (le verrou peut avoir change).
set -euo pipefail

VERSION="2.1.352" # construite le 2026-12-17
SHA_AMD64="8bc94a846d365351c589c3e249b3c15de0f4fa7b17e32b903ad137d9cfdfa2fa"
SHA_ARM64="c8cb45c2b0d99c8ff8c8d5c82bee3164a367da500de74635afb656278edf8588"
# Empreinte publique de la cle qui signe, chez Anthropic : https://code.claude.com/docs/en/setup
SIGNER_FINGERPRINT="31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE"
# Autre adresse : pour les tests seulement.
SOURCE="${CLAUDE_RELEASES_URL:-https://downloads.claude.ai}"

dest="${1:?usage : $0 <dossier> [amd64|arm64]}"
case "${2:-$(uname -m)}" in
  amd64 | x86_64) platform=linux-x64 sha="$SHA_AMD64" ;;
  arm64 | aarch64) platform=linux-arm64 sha="$SHA_ARM64" ;;
  *) echo "Architecture inconnue : ${2:-$(uname -m)}" >&2; exit 2 ;;
esac

fail() { echo "ECHEC : $*" >&2; exit 1; }

mkdir -p "$dest"
if [ -f "$dest/claude" ] && echo "$sha  $dest/claude" | sha256sum --check --status; then
  echo "Claude Code $VERSION deja la, somme verifiee."
  exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work" "$dest/claude.part"' EXIT
mkdir -m 700 "$work/gnupg"
export GNUPGHOME="$work/gnupg"

# Une connexion qui n'avance plus (moins de 10 ko/s pendant 30 s) est un echec, pas une attente.
get() { curl --fail --silent --show-error --location --retry 3 --connect-timeout 15 \
  --speed-limit 10000 --speed-time 30 --output "$2" "$SOURCE/$1"; }
release="claude-code-releases/$VERSION"
get keys/claude-code.asc "$work/key.asc"
get "$release/manifest.json" "$work/manifest.json"
get "$release/manifest.json.sig" "$work/manifest.json.sig"

gpg --batch --quiet --import "$work/key.asc" 2>/dev/null || fail "cle de signature illisible"
# VALIDSIG se termine par l'empreinte de la cle principale : celle d'Anthropic, et aucune autre.
status=$(gpg --batch --status-fd 1 --verify "$work/manifest.json.sig" "$work/manifest.json" 2>/dev/null) \
  || fail "signature du manifeste refusee"
grep -q "^\[GNUPG:\] VALIDSIG .* $SIGNER_FINGERPRINT\$" <<<"$status" || fail "manifeste signe par une autre cle"

read -r version listed < <(python3 - "$work/manifest.json" "$platform" <<'PY'
import json, sys
manifest = json.load(open(sys.argv[1]))
print(manifest["version"], manifest["platforms"][sys.argv[2]]["checksum"])
PY
)
[ "$version" = "$VERSION" ] || fail "manifeste d'une autre version ($version)"
[ "$listed" = "$sha" ] || fail "la somme du manifeste n'est pas celle du depot"

get "$release/$platform/claude" "$dest/claude.part"
echo "$sha  $dest/claude.part" | sha256sum --check --status || fail "somme du programme incorrecte"
chmod 0755 "$dest/claude.part"
mv "$dest/claude.part" "$dest/claude"
echo "Claude Code $VERSION ($platform) verifie dans $dest"
