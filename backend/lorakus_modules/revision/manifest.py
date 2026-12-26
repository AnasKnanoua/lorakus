"""Manifeste du module Révisions (MODULE_SYSTEM.md §2)."""

from lorakus.core.modules.manifest import DataDeclaration, FrontendEntry, ModuleManifest, Signal
from lorakus_modules.revision.export import export_revision

# Importer le job l'enregistre (@periodic) dans l'API et dans le worker.
from lorakus_modules.revision.reminder import read_recurring, revision_remind
from lorakus_modules.revision.router import router
from lorakus_modules.revision.service import SIGNAL

__all__ = ["manifest", "revision_remind"]


async def check_health() -> bool:
    """Le module n'a pas de dependance propre : des regles et PostgreSQL."""
    return True


manifest = ModuleManifest(
    id="revision",
    name="Révisions",
    version="0.1.0",
    requires_core=">=0.4,<1.0",
    description="Un rappel par jour, à l'heure choisie, vers ta page de révision.",
    permissions=["revision:read", "revision:write"],
    signals_produced=[
        Signal(
            name=SIGNAL,
            kind="scheduled",
            description="Session de révision du jour, à l'heure choisie, si elle n'est pas faite.",
        ),
    ],
    api_router=router,
    models="lorakus_modules.revision.models",
    migrations="revision",
    data=DataDeclaration(
        table_prefix="rev_", tables=["rev_settings"], classes={"rev_settings": "personal"}
    ),
    # Atteinte par le rappel et par le menu du profil, jamais par la barre laterale.
    frontend=FrontendEntry(route="/revisions", label="Révisions", icon="book-open-check"),
    data_exporter=export_revision,
    recurring_reminders=read_recurring,
    health=check_health,
)
