"""Export des donnees du module Révisions (« Mes donnees ») : les réglages, SANS le lien.

Le lien peut suffire a ouvrir une page privee : « jamais de secret » dans un export
(MODULE_SYSTEM.md §6.1), comme l'adresse d'un calendrier. L'export dit seulement s'il existe.
"""

from typing import Any

from sqlalchemy import select

from lorakus.core.data.export import DataExportContext
from lorakus_modules.revision.models import RevisionSettings


async def export_revision(context: DataExportContext) -> dict[str, Any]:
    async with context.open_transaction() as session:
        row = await session.scalar(select(RevisionSettings))
    if row is None:
        return {"settings": None}
    return {
        "settings": {
            "enabled": row.enabled,
            "remind_at": f"{row.remind_at:%H:%M}",
            "days": sorted(row.days),
            "link_saved": row.url_ciphertext is not None,
            "scheduled_at": row.scheduled_at,
            "last_done_on": row.last_done_on,
        }
    }
