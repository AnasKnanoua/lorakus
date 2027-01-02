"""Job des cartes : effacer ce qu'une carte expiree demandait (D-AR). Importe par le worker."""

from typing import Any

import structlog

from lorakus.core.jobs.port import JobContext, periodic
from lorakus.core.tools.lasting import erase_expired

log = structlog.get_logger("lorakus.tools")


@periodic("tools.erase_expired", cron="23 * * * *")
async def erase(ctx: JobContext, payload: dict[str, Any]) -> None:
    erased = await erase_expired(ctx.database)
    if erased:
        log.info("expired_cards_erased", cards=erased)
