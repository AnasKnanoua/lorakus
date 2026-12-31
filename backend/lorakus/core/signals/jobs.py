"""Jobs de la politique d'intervention (MODULE_SYSTEM.md §11, ADR 0042).

`signals.dispatch`, chaque minute, examine les signaux dus de TOUS les utilisateurs ;
`signals.free_time`, toutes les 5 minutes, emet la proposition du temps libre (D-AK). Aucun
minuteur par utilisateur. Importes par le worker, qui les enregistre a son demarrage.
"""

from datetime import UTC, datetime
from functools import cache
from typing import Any

import structlog

from lorakus.core.jobs.port import JobContext, periodic
from lorakus.core.outbound import OutboundHttp
from lorakus.core.signals.dispatch import TelegramChannel, WebPusher, dispatch_due
from lorakus.core.signals.free_time import invite_due
from lorakus.core.signals.webpush import VapidKeys
from lorakus.core.telegram.setup import bot as telegram_bot
from lorakus.settings import get_settings

log = structlog.get_logger("lorakus.signals")

# Identite donnee aux services de notification (RFC 8292) : notre adresse publique.
DEFAULT_SUBJECT = "https://app.lorakus.app"


@cache
def pusher() -> WebPusher | None:
    """L'envoi reel, ou None sans cles VAPID (developpement : cartes seulement)."""
    settings = get_settings()
    private = settings.vapid_private_key.get_secret_value()
    if not private:
        log.warning("push_without_vapid_keys")
        return None
    keys = VapidKeys.from_hex(private, settings.vapid_public_key or None)
    return WebPusher(keys, settings.public_origin or DEFAULT_SUBJECT, OutboundHttp())


@cache
def telegram() -> TelegramChannel | None:
    """Second canal (PR 54) : le bot, s'il est configure."""
    current = telegram_bot()
    if current is None:
        return None
    return TelegramChannel(current, get_settings().public_origin or DEFAULT_SUBJECT)


@periodic("signals.dispatch", cron="* * * * *")
async def dispatch(ctx: JobContext, payload: dict[str, Any]) -> None:
    outcomes = await dispatch_due(ctx.database, pusher(), datetime.now(UTC), telegram=telegram())
    if outcomes:
        log.info("signals_dispatch_round", **outcomes)


# Decale : la veille des echeances (toutes les 10 minutes pile) et l'envoi de ses rappels passent
# avant, et la proposition les voit.
@periodic("signals.free_time", cron="3-59/5 * * * *")
async def propose_free_time(ctx: JobContext, payload: dict[str, Any]) -> None:
    outcomes = await invite_due(ctx.database, datetime.now(UTC))
    if outcomes:
        log.info("free_time_round", **outcomes)
