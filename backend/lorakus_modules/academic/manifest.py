"""Manifeste du module Academic (MODULE_SYSTEM.md §2, PR 46)."""

from lorakus.core.modules.manifest import DataDeclaration, FrontendEntry, ModuleManifest, Signal
from lorakus.core.planning.service import (
    STEP_DELETED,
    TASK_COMPLETED,
    TASK_ESTIMATED,
    TASK_MOVED,
    TASK_REOPENED,
)

# Importer les handlers les abonne (@on) dans l'API et dans le worker.
from lorakus_modules.academic.events import (
    step_deleted,
    task_completed,
    task_estimated,
    task_moved,
)
from lorakus_modules.academic.export import export_academic
from lorakus_modules.academic.router import router
from lorakus_modules.academic.service import course_groups, revision_effects
from lorakus_modules.academic.tools import TOOLS

# Importer les jobs les inscrit (@periodic) dans le worker.
from lorakus_modules.academic.watch import STARTS, equip_exams, revision_start

__all__ = [
    "equip_exams",
    "manifest",
    "revision_start",
    "step_deleted",
    "task_completed",
    "task_estimated",
    "task_moved",
]


async def check_health() -> bool:
    """Le module n'a pas de dependance propre : des regles et PostgreSQL."""
    return True


manifest = ModuleManifest(
    id="academic",
    name="Cours",
    version="0.1.0",
    requires_core=">=0.3,<1.0",
    description="Cours et evaluations (devoirs, examens) : chacune cree sa tache.",
    permissions=["academic:read", "academic:write"],
    # Consommateur des evenements du planning (ADR 0018) : fin, retour a faire, duree,
    # echeance et seance supprimee.
    events_consumed=[TASK_COMPLETED, TASK_REOPENED, TASK_ESTIMATED, TASK_MOVED, STEP_DELETED],
    signals_produced=[
        Signal(
            name=STARTS,
            kind="scheduled",
            description="Premier jour des révisions d'un examen (D-AQ).",
        )
    ],
    api_router=router,
    models="lorakus_modules.academic.models",
    migrations="academic",
    data=DataDeclaration(
        table_prefix="acad_",
        tables=["acad_courses", "acad_assessments"],
        classes={"acad_courses": "personal", "acad_assessments": "personal"},
    ),
    frontend=FrontendEntry(route="/academic", label="Cours", icon="graduation-cap"),
    # Outil du chat (carte de confirmation), propose au modele par CHAT_TOOLS (ADR 0040).
    tools=TOOLS,
    # « Mes donnees » : cours et evaluations, meme module desactive.
    data_exporter=export_academic,
    # Ma journee : le cours d'une tache.
    task_groups=course_groups,
    # La carte d'une nouvelle date ou duree dit les seances qui suivront.
    task_effects=revision_effects,
    health=check_health,
)
