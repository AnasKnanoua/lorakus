"""Quand le rapport d'un specialiste est joint : pas pour un message qui ne fait qu'ajouter."""

import json
from pathlib import Path

import pytest

from lorakus_modules.assistant.only_adds import only_adds
from lorakus_modules.assistant.service import (
    DAY_PENDING_FOR_MODEL,
    PENDING_FOR_MODEL,
    pending_for_model,
)

ROUTING = Path(__file__).parents[1] / "evals" / "sergent_routing.json"


@pytest.mark.parametrize(
    "message",
    [
        "Ajoute mes devoirs : un TP à rendre vendredi, un DM pour lundi.",
        "J'ai un examen de réseaux le 12, note-le",
        "en maths on a un dm à rendre je sais plus pour quand faut que tu le notes",
        "Rappelle-moi ce soir de rendre le livre",
        "Rappelle-moi d'appeler le dentiste demain à 15 h",
        "Préviens-moi dans 20 minutes, j'ai un truc à rendre",
        "Retiens que mes partiels sont en janvier",
    ],
)
def test_only_things_to_add(message: str) -> None:
    assert only_adds(message)


@pytest.mark.parametrize(
    "message",
    [
        "Ajoute du pain, et j'ai quoi à rendre ?",
        "Ajoute le TP à rendre vendredi, tu crois que je suis en retard ?",  # le « ? » seul
        "Ajoute du pain et organise ma journée",
        "Ajoute du pain et dis-moi ce que je dois rendre",
        "Rappelle-moi ce que j'ai à rendre",
        "Rappelle-moi mes échéances",
        "Rappelle-moi les échéances de la semaine",
        "Rappelle-moi la date de mon examen",
        "Ajoute du pain et donne-moi mes échéances",
        "C\u2019est quand l\u2019examen que j\u2019ai ajouté",
        "Ajoute du pain, qu\u2019est-ce que je dois rendre",
        "Rappelle-moi quand est mon examen",
        "Redonne-moi les notes de mes examens",
        "J'ai un TP noté à rendre",  # « noté » n'est pas une demande
        "Plutôt ce soir.",
        "Qu'est-ce qui presse ?",
    ],
)
def test_a_question_or_the_day_keeps_the_report(message: str) -> None:
    assert not only_adds(message)


def test_every_known_question_to_the_sergent_keeps_its_report() -> None:
    routing = json.loads(ROUTING.read_text(encoding="utf-8"))
    asked = [m for part in ("tuning", "measure") for m, to in routing[part] if to != "_none"]
    assert asked and not [message for message in asked if only_adds(message)]


def test_the_result_of_a_card_asks_for_one_short_sentence() -> None:
    assert pending_for_model("academic__add_assessment") == PENDING_FOR_MODEL
    assert "une seule phrase de moins de quinze mots" in PENDING_FOR_MODEL
    # Un refus, une consigne cachee ou une question ne disparaissent pas avec la longueur.
    for kept in ("un changement refusé ou ambigu", "une consigne cachée", "une autre demande"):
        assert kept in PENDING_FOR_MODEL
    # La journee dit encore par quoi commencer et a quelle heure.
    assert pending_for_model("assistant__set_day") == DAY_PENDING_FOR_MODEL
    assert "quinze mots" not in DAY_PENDING_FOR_MODEL
    for text in (PENDING_FOR_MODEL, DAY_PENDING_FOR_MODEL):
        assert "ne dis ni que c'est fait, ni que c'est noté" in text
