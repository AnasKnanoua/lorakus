"""Processus worker : jobs (Procrastinate) et livraison des evenements (outbox).

    python -m lorakus.worker

Meme image que l'API, autre commande (service `worker` de compose.yml). Expose ses
metriques sur LORAKUS_METRICS_PORT ; son test de sante lit un battement de coeur mis a
jour a chaque tour de boucle (un worker bloque est donc vu, pas seulement un worker mort).

Si la file de jobs s'arrete toute seule (PostgreSQL redemarre, par exemple), le processus se
termine en erreur et Docker le relance (restart: unless-stopped). C'est plus sur que de se
reconnecter ici : l'etat repart de zero, quelle que soit la cause. Base absente : chaque essai
attend la connexion 30 s avant d'echouer, donc pas de boucle serree.
"""

import asyncio
import signal
import sys
import time
from importlib.metadata import version
from pathlib import Path
from typing import Final

import structlog
from prometheus_client import Gauge

from lorakus.ai.catalog import Catalog
from lorakus.ai.providers import build_providers, build_speech
from lorakus.ai.router import ModelRouter
from lorakus.ai.speech import Transcriber
from lorakus.ai.usage import UsageStore
from lorakus.core.events.bus import bus
from lorakus.core.events.relay import OutboxRelay
from lorakus.core.identity.crypto import FieldCipher
from lorakus.core.jobs.port import registry as job_registry
from lorakus.core.jobs.procrastinate_queue import JobsStoppedError, ProcrastinateQueue
from lorakus.core.modules.registry import ModuleRegistry
from lorakus.core.ratelimit.service import AICallQuota, RateLimiter, SpeechCallQuota
from lorakus.core.signals import jobs as signal_jobs
from lorakus.core.telegram import jobs as telegram_jobs
from lorakus.core.telegram import setup as telegram_setup
from lorakus.core.telegram.understand import Understanding
from lorakus.core.tools import jobs as tool_jobs
from lorakus.db.database import Database
from lorakus.observability.logging import configure_logging
from lorakus.observability.metrics import start_metrics_server
from lorakus.observability.telemetry import configure_telemetry, instrument_database
from lorakus.settings import Settings, get_settings

# Fichier touche a chaque tour : le test de sante du conteneur verifie son age.
HEARTBEAT_FILE: Final = Path("/tmp/lorakus-worker-heartbeat")  # noqa: S108 (tmpfs du conteneur)
HEARTBEAT_MAX_AGE_S: Final = 60
# Le Core lance un job chaque minute (signals.dispatch) : ce silence veut dire que plus rien ne
# tourne. Meme seuil que l'alerte LorakusSignalsDispatchLate.
JOBS_MAX_SILENCE_S: Final = 300

HEARTBEAT = Gauge("lorakus_worker_heartbeat_timestamp_seconds", "Dernier tour de boucle du worker")
log = structlog.get_logger("lorakus.worker")


async def _heartbeat(stop: asyncio.Event, queue: ProcrastinateQueue) -> None:
    """Bat tant que la boucle tourne ET que des jobs se terminent."""
    while not stop.is_set():
        if queue.seconds_since_last_job() <= JOBS_MAX_SILENCE_S:
            HEARTBEAT.set_to_current_time()
            HEARTBEAT_FILE.touch()
        else:
            log.error("worker_no_job_ended", seconds=round(queue.seconds_since_last_job()))
        try:
            await asyncio.wait_for(stop.wait(), 10)
        except TimeoutError:
            continue


async def run() -> None:
    settings = get_settings()
    formatter = configure_logging(log_format=settings.log_format, level=settings.log_level)
    telemetry = configure_telemetry(
        service_name="lorakus-worker",
        version=version("lorakus"),
        environment=settings.environment,
        traces_endpoint=settings.otel_traces_endpoint,
        logs_endpoint=settings.otel_logs_endpoint,
        log_formatter=formatter,
    )
    if settings.metrics_port is not None:
        start_metrics_server(settings.metrics_port)
    # Cle des secrets des connecteurs (ADR 0041) : absente en staging ou en production, le
    # worker refuse de demarrer (ValueError) plutot que d'echouer a chaque synchronisation.
    FieldCipher.for_connectors(settings)
    # Cles VAPID (ADR 0042) : une paire incoherente empeche de demarrer, plutot que d'echouer
    # a chaque notification. Absentes : cartes seulement, sans notification.
    signal_jobs.pusher()
    # Bot Telegram (PR 54) : un jeton mal forme empeche de demarrer ; absent, aucun releve.
    # Importer telegram_jobs enregistre le job telegram.poll.
    telegram_setup.bot()
    log.info("telegram_poll_registered", job=telegram_jobs.poll.__name__)
    log.info("expired_cards_erase_registered", job=tool_jobs.erase.__name__)
    # Importer les manifestes enregistre les handlers (@on) et les jobs (@job) des modules.
    modules = ModuleRegistry.from_entry_points()
    database = Database.connect(settings)
    if telemetry is not None:
        instrument_database(database.engine)
    telegram_jobs.UNDERSTANDING = understanding(settings, database)
    log.info("telegram_understanding", enabled=telegram_jobs.UNDERSTANDING is not None)
    telegram_jobs.TRANSCRIBER = transcriber(settings, database)
    log.info("telegram_voice", enabled=telegram_jobs.TRANSCRIBER.available)
    queue = ProcrastinateQueue(settings, database, job_registry)
    relay = OutboxRelay(database, bus)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stop.set)

    await queue.open()
    log.info("worker_started", modules=len(modules), jobs=len(job_registry.jobs))
    try:
        await asyncio.gather(
            queue.run_worker(stop), relay.run_forever(stop), _heartbeat(stop, queue)
        )
    except JobsStoppedError:
        log.error("worker_jobs_stopped", action="arret du processus, relance par Docker")
        raise
    finally:
        await queue.close()
        await database.close()
        log.info("worker_stopped")
        if telemetry is not None:
            telemetry.shutdown()


def understanding(settings: Settings, database: Database) -> Understanding | None:
    """Le modele pour les messages Telegram (PR 61) : meme routage, meme plafond mensuel et
    memes limites par utilisateur que l'API (comptes en base). Sans cle : aucun, et tout
    message reste une idee, comme avant."""
    providers = build_providers(settings)
    if not providers:
        return None
    router = ModelRouter(
        Catalog.load(),
        providers,
        UsageStore(database),
        monthly_budget_usd=settings.ai_monthly_budget_usd,
        kill_switch=settings.ai_kill_switch,
        quota=AICallQuota(
            RateLimiter(database),
            per_minute=settings.ai_calls_per_minute,
            per_day=settings.ai_calls_per_day,
        ),
        max_concurrent_per_user=settings.ai_concurrent_calls,
    )
    return Understanding(router, settings.public_origin or telegram_jobs.DEFAULT_APP_URL)


def transcriber(settings: Settings, database: Database) -> Transcriber:
    """La transcription des messages vocaux Telegram (PR 63) : meme fournisseur, meme coupure
    et memes limites par utilisateur que la dictee de l'application (comptes en base)."""
    return Transcriber(
        build_speech(settings),
        SpeechCallQuota(
            RateLimiter(database),
            per_minute=settings.speech_calls_per_minute,
            per_day=settings.speech_calls_per_day,
        ),
        kill_switch=settings.ai_kill_switch,
    )


def healthy() -> bool:
    """Test de sante du conteneur : battement de coeur recent."""
    try:
        return time.time() - HEARTBEAT_FILE.stat().st_mtime < HEARTBEAT_MAX_AGE_S
    except FileNotFoundError:
        return False


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["healthcheck"]:
        return 0 if healthy() else 1
    asyncio.run(run())
    return 0


if __name__ == "__main__":
    sys.exit(main())
