"""Une carte annoncee existe : ce que le code lit dans la reponse du modele (announced.py)."""

import json

import pytest

from lorakus_modules.assistant.announced import (
    NO_CARD_SHOWN,
    announces_card,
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
