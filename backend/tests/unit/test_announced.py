"""Une carte annoncee existe : ce que le code lit dans la reponse du modele (announced.py)."""

import json

import pytest

from lorakus_modules.assistant.announced import (
    NO_CARD_SHOWN,
    announces_card,
    asks_for_a_plan,
    asks_to_confirm_plan,
    plan_card,
)


@pytest.mark.parametrize(
    ("reply", "announced"),
    [
        ("La carte du plan est ci-dessous. Ça te va ?", True),  # le vrai modele, 2026-12-25
        ("Je te propose de le retenir : confirme-le ci-dessous.", True),
        ("Tu peux la confirmer juste en dessous.", True),
        ("Ci-dessous, la carte à valider.", True),
        ("Voici ta nouvelle carte.", True),
        ("La carte de confirmation est affichée.", True),
        ("You can confirm the card below.", True),
        ("Here\u2019s the card.", True),
        ("Je te propose de 18 h à 19 h.", False),
        ("Aucune carte n'est affichée ci-dessous.", False),
        ("Je n'ai pas de carte à te montrer ci-dessous.", False),
        ("Ta carte étudiant est dans ton sac.", False),
        ("Voici ce que je te propose.", False),
        # Deux phrases sans lien : ni l'une ni l'autre n'annonce une carte.
        ("Prends ta carte de bus. La liste est ci-dessous.", False),
        ("Confirme ta présence. Les horaires sont ci-dessous.", False),
        (NO_CARD_SHOWN, False),
    ],
)
def test_an_announced_card_is_recognised(reply: str, announced: bool) -> None:
    assert announces_card(reply) is announced


def test_a_plan_waits_for_an_answer_too() -> None:
    assert asks_to_confirm_plan("Le TP 2 de 18 h à 19 h. Ça te va ?")
    assert asks_to_confirm_plan("Confirme ci-dessous.")
    assert not asks_to_confirm_plan("Tu commences par le TP 2, à 18 h.")
    assert not announces_card("Le TP 2 de 18 h à 19 h. Ça te va ?")


def test_the_card_of_a_plan_comes_from_the_tool_result_only() -> None:
    today = {"day": "aujourd_hui", "start": "18:00", "end": "19:00", "breaks": []}
    tomorrow = {**today, "day": "demain"}
    assert plan_card(json.dumps({"cadre_propose": today})) == today
    assert plan_card(json.dumps({"demain": {"cadre_propose": tomorrow}})) == tomorrow
    both = {"cadre_propose": today, "demain": {"cadre_propose": tomorrow}}
    assert plan_card(json.dumps(both)) == today
    for nothing in ("{}", "[]", "texte", json.dumps({"cadre": "x", "demain": {"plan": []}})):
        assert plan_card(nothing) is None


@pytest.mark.parametrize(
    "message",
    [
        "Organise ma journée",
        "Tu peux organiser ma soirée ?",
        "Salut ! Planifie-moi ça.",
        "Propose-moi quand travailler",
        "Fais-moi un planning pour demain",
        "Montre-moi la carte",
        "Non, pas avant 18 h.",
        "Plutôt ce soir.",
        "Je préfère demain matin",
        "Un peu plus tard",
        "Moins de travail, je suis fatigué",
        "Je bosse de 15 h à 3 h",
        "À partir de 20 h, je suis rentré",
        "Plan my day",
        "Not before 6 pm",
    ],
)
def test_he_asks_for_a_plan_or_discusses_it(message: str) -> None:
    assert asks_for_a_plan(message)


@pytest.mark.parametrize(
    "message",
    [
        "C'est quoi mon plan ?",
        "C\u2019est quoi mon plan",
        "Qu'est-ce que je dois faire aujourd'hui ?",
        "Qu'est-ce que tu as prévu de 18 h à 20 h",
        "J'ai quoi à partir de 18 h",
        "Mon plan de ce soir ?",
        "Je travaille plutôt ce soir ?",
        "Programme de demain ?",
        "Comment organiser mes révisions ?",
        "Et ce soir ?",
        "Tu as organisé ma journée ?",
        "Oui",
        "Merci",
        "",
    ],
)
def test_a_simple_question_is_not_a_request(message: str) -> None:
    assert not asks_for_a_plan(message)
