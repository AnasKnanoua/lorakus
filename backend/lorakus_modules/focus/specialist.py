"""Profil du Sergent (PR 50, ADR 0025 et 0026) : la journee et les echeances.

Aucun LLM : les rapports sont des regles (reports.py), calcules en quelques millisecondes
a partir des donnees du planning (Core), sous la RLS de l'utilisateur. Le Majordome les
recoit comme des donnees et repond en un seul appel au modele, sans relire la journee
par un outil : c'est ce qui tient le scenario 1 sous 5 s.

Routage (ADR 0025) : d'abord les mots-cles, ecrits sur la partie `tuning` de
tests/evals/sergent_routing.json (et, le 2027-01-02, sur la facon de parler d'un etudiant) ; puis
les phrases d'exemple (palier 2). La partie `measure` de ce jeu ne sert qu'a mesurer.
"""

from typing import Final

from lorakus.core.account.service import user_timezone
from lorakus.core.agents.contract import SpecialistContext, SpecialistProfile, SpecialistReport
from lorakus.core.planning.day_card import day_card, next_day_card
from lorakus.core.planning.today import read_today
from lorakus_modules.focus.reports import STUDIES, day_report, deadlines_report

KEYWORDS: Final[dict[str, list[str]]] = {
    "day_plan": [
        "aujourd'hui",
        "aujourdhui",
        "ma journee",
        "programme",
        "planning",
        "planifie",
        "planifier",
        "organise",
        "organiser",
        "ce soir",
        "ce matin",
        "cet apres midi",
        "cet aprem",
        "je fais quoi",
        "par quoi",
        "je commence",
        "quoi a faire",  # « j'ai quoi a faire ? », « il y a quoi a faire ? »
        "pas quoi faire",  # « quoi faire » seul : « quoi faire a Istanbul ce week-end ? »
        "quoi faire aujourd'hui",
        "quoi faire ce soir",
        "quoi faire maintenant",
        "quoi faire demain",
        "j'ai a faire",
        "reste a faire",
    ],
    "deadlines": [
        "echeance",
        "echeances",
        "deadline",
        "deadlines",
        "a rendre",
        "en retard",
        "examen",
        "examens",
        "partiel",
        "partiels",
        "il me reste combien",
        # Un mot seul ferait des erreurs : « je vais devoir partir », « controle de version »,
        # « fais-moi un quiz », « je suis ds le bus ». Toujours avec ce qui l'annonce.
        "devoirs",
        "un devoir",
        "le devoir",
        "quel devoir",
        "prochain devoir",
        "des controles",
        "mes controles",
        "un controle",
        "mon controle",
        "prochain controle",
        "prochains controles",
        "comme controle",
        "comme controles",
        "interro",
        "interros",
        "un ds",
        "mon ds",
        "mes ds",
        "des ds",
        "prochain ds",
        "comme ds",
        "j'ai un quiz",
        "j'ai des quiz",
        "mon quiz",
        "mes quiz",
        "prochain quiz",
        "comme quiz",
        "a reviser",
        "quoi reviser",
    ],
}
EXAMPLES: Final[dict[str, list[str]]] = {
    "day_plan": [
        "Qu'est-ce que je dois faire aujourd'hui ?",
        "C'est quoi mon programme ?",
        "Organise ma journée",
        "Je fais quoi maintenant ?",
        "Par quoi je commence ?",
        "Qu'est-ce qui m'attend cet après-midi ?",
    ],
    "deadlines": [
        "Quelles sont mes échéances ?",
        "J'ai des trucs à rendre cette semaine ?",
        "Qu'est-ce qui est en retard ?",
        "C'est quand mon prochain examen ?",
        "Il me reste combien de temps pour le devoir ?",
    ],
}


async def handle(ctx: SpecialistContext) -> SpecialistReport:
    async with ctx.open_transaction() as session:
        view = await read_today(session, ctx.now, asked=True, undated_of=STUDIES)
        if ctx.request.intent == "day_plan":
            tz = await user_timezone(session)
            card = await day_card(session, view, tz) or next_day_card(view, tz)
            return day_report(view, card)
    return deadlines_report(view)


PROFILE: Final = SpecialistProfile(
    name="focus",
    display_name="Sergent",
    intents=["day_plan", "deadlines"],
    max_report_class="personal",
    llm_usage="none",
    timeout_s=2.0,
    actions=["focus.split_task"],
    limits=(
        "Sans horaires donnés, propose une plage par des règles et le dit ; compte 1 h pour une "
        "tâche sans durée et le dit ; ne modifie rien lui-même (le découpage passe par une "
        "carte) ; ne voit que les tâches, l'agenda et la journée."
    ),
    handler=handle,
    keywords=KEYWORDS,
    examples=EXAMPLES,
)
