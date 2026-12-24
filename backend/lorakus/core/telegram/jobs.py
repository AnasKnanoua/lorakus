"""Job du bot Telegram (P5, PR 54) : un seul releve pour tous les utilisateurs.

Chaque minute, `telegram.poll` releve les messages pendant 45 secondes au plus (attente
longue : une reponse arrive en quelques secondes). Sans jeton (developpement, ou bot pas
encore configure) : rien. Importe par le worker, qui l'enregistre a son demarrage.
"""

from datetime import UTC, datetime
from functools import cache
from typing import Any, Final

import structlog

from lorakus.ai.speech import Transcriber
from lorakus.core.jobs.port import JobContext, periodic
from lorakus.core.modules.registry import ModuleRegistry
from lorakus.core.telegram.inbox import CONFIGURED, PollState, poll_round
from lorakus.core.telegram.setup import bot
from lorakus.core.telegram.understand import Understanding

log = structlog.get_logger("lorakus.telegram")

STATE = PollState()
# Le modele pour comprendre les messages (PR 61), pose par le worker a son demarrage ; None :
# tout texte reste une idee.
UNDERSTANDING: Understanding | None = None
# La transcription des messages vocaux (PR 63), posee aussi par le worker ; None : un message
# vocal recoit une explication.
TRANSCRIBER: Transcriber | None = None
DEFAULT_APP_URL: Final = "https://app.lorakus.app"


@cache
def registry() -> ModuleRegistry:
    return ModuleRegistry.from_entry_points()


@periodic("telegram.poll", cron="* * * * *")
async def poll(ctx: JobContext, payload: dict[str, Any]) -> None:
    current = bot()
    CONFIGURED.set(0 if current is None else 1)  # l'alerte de releve arretee ne vaut qu'avec un bot
    if current is None:
        return
    counts = await poll_round(
        ctx.database,
        current,
        registry(),
        STATE,
        lambda: datetime.now(UTC),
        understanding=UNDERSTANDING,
        transcriber=TRANSCRIBER,
    )
    if counts:
        log.info("telegram_poll_round", **counts)
