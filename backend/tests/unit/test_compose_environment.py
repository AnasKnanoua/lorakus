"""Chaque secret ne va qu'aux services qui en ont besoin (compose.yml).

Garde-fou ajoute apres le 2026-11-11 : la cle de chiffrement avait ete donnee a PostgreSQL
au lieu de l'API ; l'API refusait de demarrer en staging, et la cle sortait de son perimetre.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml

COMPOSE = Path(__file__).resolve().parents[3] / "compose.yml"

# Secret -> services autorises a le recevoir.
ALLOWED = {
    "LORAKUS_FIELD_ENCRYPTION_KEY": {"api"},
    "LORAKUS_CONNECTOR_ENCRYPTION_KEY": {"api", "worker"},
    # Moteur IA : l'api (chat) et le worker (messages Telegram, PR 61).
    "LORAKUS_ANTHROPIC_API_KEY": {"api", "worker"},
    # Transcription (PR 63) : la dictee (api) et les messages vocaux Telegram (worker).
    "LORAKUS_MISTRAL_API_KEY": {"api", "worker"},
    "LORAKUS_GROQ_API_KEY": {"api", "worker"},
    # Meme moteur des deux cotes : le reglage va aux memes services que les cles.
    "LORAKUS_SPEECH_PROVIDER": {"api", "worker"},
    "LORAKUS_APP_DB_PASSWORD": {"postgres", "api", "worker"},
    "BACKUP_AGE_RECIPIENT": {"backup"},
    # Notifications (ADR 0042) : le worker envoie ; l'API ne voit que la cle publique.
    "LORAKUS_VAPID_PRIVATE_KEY": {"worker"},
    "LORAKUS_VAPID_PUBLIC_KEY": {"api", "worker"},
    # Bot Telegram (PR 54) : le jeton au seul worker ; l'API sait seulement s'il existe.
    "LORAKUS_TELEGRAM_BOT_TOKEN": {"worker"},
    # « Mon Claude » (ADR 0047) : le chat seulement ; Telegram et la memoire restent sur la cle.
    "LORAKUS_CLAUDE_GATEWAY_URL": {"api"},
}


# Dans un fichier a part, pas encore dans la pile de production.
NOT_IN_PRODUCTION = {"LORAKUS_CLAUDE_GATEWAY_URL"}


def _services() -> dict[str, Any]:
    return yaml.safe_load(COMPOSE.read_text("utf-8"))["services"]


@pytest.mark.parametrize("secret", sorted(ALLOWED.keys() - NOT_IN_PRODUCTION))
def test_secret_reaches_only_its_services(secret: str) -> None:
    receivers = {
        name
        for name, service in _services().items()
        if secret in (service.get("environment") or {})
    }
    assert receivers == ALLOWED[secret]


@pytest.mark.parametrize(
    "variant", sorted(COMPOSE.parent.glob("compose.*.yml")), ids=lambda p: p.name
)
def test_a_variant_never_gives_a_secret_to_another_service(variant: Path) -> None:
    """compose.prod.yml et les autres completent compose.yml : memes regles."""
    text = variant.read_text("utf-8").replace("!reset", "").replace("!override", "")
    for name, service in (yaml.safe_load(text).get("services") or {}).items():
        for secret in (service or {}).get("environment") or {}:
            assert name in ALLOWED.get(secret, {name}), f"{secret} donne a {name}"


def test_the_backup_image_uses_the_same_postgres_as_the_database() -> None:
    """pg_dump vient de l'image de sauvegarde : meme empreinte que la base.

    Dependabot ne met a jour que compose.yml : sans ce test, la sauvegarde resterait en silence
    sur l'ancienne version (PR 102, PostgreSQL 18.7).
    """
    dockerfile = (COMPOSE.parent / "infra" / "backup" / "Dockerfile").read_text("utf-8")
    pinned = [
        line.removeprefix("ARG PG_IMAGE=")
        for line in dockerfile.splitlines()
        if line.startswith("ARG PG_IMAGE=")
    ]
    assert pinned == [_services()["postgres"]["image"]]
    assert "@sha256:" in pinned[0]


def test_my_claude_sees_neither_the_database_nor_any_key() -> None:
    """Le conteneur de Claude Code (ADR 0047) : une cle API y passerait devant l'abonnement."""
    stack = yaml.safe_load((COMPOSE.parent / "compose.claude.yml").read_text("utf-8"))
    services, networks = stack["services"], stack["networks"]
    assert services["claude"]["environment"] == {
        "HTTPS_PROXY": "http://claude-proxy:3128",
        "NO_PROXY": "127.0.0.1",
    }
    assert "environment" not in services["claude-proxy"]
    for name in ("claude", "claude-proxy"):
        assert "env_file" not in services[name] and "ports" not in services[name]
        assert services[name]["read_only"] and services[name]["cap_drop"] == ["ALL"]
    # Le jeton : un fichier, pour la passerelle seule.
    assert [n for n, s in services.items() if "secrets" in s] == ["claude"]
    # Chacun ne voit que son voisin, et seul le mandataire sort.
    assert {n: s["networks"] for n, s in services.items()} == {
        "api": ["claude"],
        "claude": ["claude", "claude-proxy"],
        "claude-proxy": ["claude-proxy", "claude-out"],
    }
    closed = {
        "internal": True,
        # Sans cela, la machine hote reste joignable par l'adresse du pont.
        "driver_opts": {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"},
    }
    assert networks == {"claude": closed, "claude-proxy": closed, "claude-out": None}


def test_my_claude_uses_the_same_python_as_the_api() -> None:
    root = COMPOSE.parent
    gateway = (root / "infra/claude/Dockerfile").read_text("utf-8")
    api = (root / "backend/Dockerfile").read_text("utf-8")
    [image] = [line.split()[1] for line in gateway.splitlines() if line.startswith("FROM ")]
    assert "@sha256:" in image
    assert f"ARG PYTHON_IMAGE={image}\n" in api
